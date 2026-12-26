"""Report deterministic opportunities for regenerable Backblaze exclusions."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

DEFAULT_CONFIG = Path("/Library/Backblaze.bzpkg/bzdata")
HOME_CACHES = {
    ".cache/uv": "uv package cache",
    ".cache/pip": "pip package cache",
    ".cargo/registry": "Cargo registry cache",
    ".cargo/git": "Cargo Git dependency cache",
    ".npm/_cacache": "npm download cache",
    "Library/Caches": "macOS user application caches",
    "Library/Developer/CoreSimulator/Caches": "simulator cache",
    "Library/Developer/CoreSimulator/Temp": "simulator temporary data",
    "Library/Developer/Xcode/DerivedData": "Xcode build products",
    "Library/Developer/Xcode/DocumentationCache": "Xcode documentation cache",
    "Library/Developer/Xcode/DocumentationIndex": "Xcode documentation index",
    "Library/pnpm/store": "pnpm dependency cache",
    "Library/pnpm/package-manager-store": "pnpm package manager cache",
}
SAFE_EXTENSIONS = {"pyc": "Python bytecode", "pyo": "optimized Python bytecode", "o": "compiler object files"}
# This one is explicitly approved in this repo's workflow. Still require Git safety checks.
PROJECT_SPECIAL = {"librarian-avatar/voice-training/.work": "Piper generated work tree"}
SKIP_DIRS = {".git", ".hg", ".svn", ".ssh", ".aws", ".gnupg", "CloudStorage", "Mobile Documents"}
RULE_FIELDS = (
    "skipFirstCharThenStartsWith",
    "contains_1",
    "contains_2",
    "doesNotContain",
    "endsWith",
    "hasFileExtension",
)


def normalized(path: str) -> str:
    """Backblaze macOS paths are case-insensitive, folder slash terminated."""
    return path.rstrip("/").lower() + "/"


@dataclass(frozen=True)
class Candidate:
    path: Path
    reason: str


@dataclass(frozen=True)
class Configuration:
    directory_exclusions: frozenset[str]
    directory_inclusions: frozenset[str]
    extensions: frozenset[str]
    rules: tuple[dict[str, str], ...]

    @classmethod
    def read(cls, root: Path) -> Configuration:
        info = ET.parse(root / "bzinfo.xml").getroot()
        if info.tag != "bzinfo":
            raise ValueError("Unexpected bzinfo.xml root")
        filters = list(info.iter("bzdirfilter"))
        if not filters:
            raise ValueError("Missing directory filter configuration")
        folders: set[str] = set()
        includes: set[str] = set()
        for entry in filters:
            path = entry.get("dir", "")
            mode = entry.get("whichfiles")
            if not path.startswith("/") or mode not in {"none", "all"}:
                raise ValueError("Unrecognized directory filter")
            if mode == "none":
                folders.add(normalized(path))
            else:
                includes.add(normalized(path))
        if folders & includes:
            raise ValueError("Contradictory directory filters")
        global_excludes = list(info.iter("globalexcludes"))
        if len(global_excludes) != 1 or "excludefiletypes" not in global_excludes[0].attrib:
            raise ValueError("Missing or ambiguous file type configuration")
        extensions = frozenset(
            ext.strip().lower().lstrip(".")
            for ext in global_excludes[0].attrib["excludefiletypes"].split(",")
            if ext.strip()
        )
        rules = []
        for filename in ("bzexcluderules_mandatory.xml", "bzexcluderules_editable.xml"):
            tree = ET.parse(root / filename).getroot()
            if tree.tag != "bzexclusions":
                raise ValueError(f"Unexpected {filename} root")
            for rule in tree.iter("excludefname_rule"):
                if not all(key in rule.attrib for key in RULE_FIELDS):
                    raise ValueError(f"Incomplete rule in {filename}")
                known = set(RULE_FIELDS) | {"plat", "osVers", "ruleIsOptional", "bzmergeblock"}
                if rule.get("plat") in ("mac", "*") and not (rule.attrib.keys() - known):
                    rules.append(dict(rule.attrib))
        return cls(frozenset(folders), frozenset(includes), extensions, tuple(rules))

    def covered(self, path: Path) -> bool:
        candidate = normalized(str(path))
        # A more-specific inclusion may override an exclusion. A candidate
        # with any explicitly re-included subtree is not wholly excluded.
        excluded = [parent for parent in self.directory_exclusions if candidate.startswith(parent)]
        included = [parent for parent in self.directory_inclusions if candidate.startswith(parent)]
        descendant_inclusion = any(parent.startswith(candidate) for parent in self.directory_inclusions)
        if excluded and len(max(excluded, key=len)) > max(map(len, included), default=-1) and not descendant_inclusion:
            return True
        for rule in self.rules:
            # Prove full directory coverage only: unknown restriction, OS-specific,
            # filename, negation, or extension checks are not equivalent to this.
            if rule.get("osVers") != "*" or any(
                rule[k] != "*" for k in ("doesNotContain", "endsWith", "hasFileExtension")
            ):
                continue
            prefix = rule["skipFirstCharThenStartsWith"].lower()
            if prefix != "*" and not candidate[1:].startswith(prefix):
                continue
            if all(rule[k] == "*" or rule[k].lower() in candidate for k in ("contains_1", "contains_2")):
                return True
        return False

    def conflicts_with_inclusion(self, path: Path) -> bool:
        # Do not propose hiding an explicitly preserved directory even when
        # it appears to contain regenerable cache data.
        candidate = normalized(str(path))
        return any(parent.startswith(candidate) for parent in self.directory_inclusions)

    def extension_covered(self, extension: str) -> bool:
        return extension in self.extensions or any(
            rule.get("osVers") == "*"
            and rule["hasFileExtension"].lower() == extension
            and all(rule[key] == "*" for key in RULE_FIELDS if key != "hasFileExtension")
            for rule in self.rules
        )


def local_directory(path: Path, base_device: int) -> bool:
    try:
        return not path.is_symlink() and path.is_dir() and path.stat().st_dev == base_device
    except OSError:
        return False


def git_safe(path: Path) -> bool:
    """Require Git ignore and an empty tracked descendant list, never guessing."""

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(path.parent), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    if (path / ".git").exists() or (path / ".git").is_symlink():
        return False
    ignored = git("check-ignore", "-q", "--", path.name + "/")
    if ignored.returncode != 0:
        return False
    tracked = git("--literal-pathspecs", "ls-files", "--", path.name + "/")
    return tracked.returncode == 0 and not tracked.stdout


def discover(home: Path, projects: Path) -> list[Candidate]:
    """Only inspect explicit home cache paths and known kinds in local project trees."""
    device = home.stat().st_dev
    results = [
        Candidate(home / relative, reason)
        for relative, reason in HOME_CACHES.items()
        if local_directory(home / relative, device)
        and not any(parent.is_symlink() for parent in (home / relative).parents)
    ]
    if not local_directory(projects, device) or any(parent.is_symlink() for parent in projects.parents):
        return results
    for root, dirs, _files in os.walk(projects, followlinks=False):
        base = Path(root)
        for name in sorted(dirs):
            path = base / name
            if name in SKIP_DIRS or not local_directory(path, device):
                dirs.remove(name)
                continue
            relative = path.relative_to(projects).as_posix()
            reason = PROJECT_SPECIAL.get(relative)
            if reason is None:
                if name == "target" and (base / "Cargo.toml").is_file():
                    reason = "Rust build target"
                elif name in {"node_modules", ".pnpm-store", ".node_modules"}:
                    # Require a package manifest for Node dependencies; pnpm
                    # store may live at a monorepo root with its own lockfile.
                    if any((base / marker).is_file() for marker in ("package.json", "pnpm-lock.yaml")):
                        reason = "JavaScript dependency cache"
                elif name == "__pycache__":
                    reason = "Python bytecode directory"
                elif re.fullmatch(r"\.venv(?:[-_][a-zA-Z0-9_-]+)?", name) and (path / "pyvenv.cfg").is_file():
                    reason = "Python virtual environment"
            if reason or name in {"target", "node_modules", ".pnpm-store", ".node_modules", "__pycache__"}:
                # Never traverse cache/build trees, even if unsafe to exclude.
                dirs.remove(name)
            if reason and git_safe(path):
                results.append(Candidate(path, reason))
    return sorted(results, key=lambda item: normalized(str(item.path)))


def missing_candidates(config: Configuration, candidates: list[Candidate]) -> list[Candidate]:
    result = []
    selected: set[str] = set()
    for candidate in sorted(candidates, key=lambda c: normalized(str(c.path))):
        path = normalized(str(candidate.path))
        if (
            not config.covered(candidate.path)
            and not config.conflicts_with_inclusion(candidate.path)
            and not any(path.startswith(parent) for parent in selected)
        ):
            selected.add(path)
            result.append(candidate)
    return result


class FolderFilter(TypedDict):
    dir: str
    whichfiles: str


class ExtensionFilter(TypedDict):
    ext: str


class Settings(TypedDict):
    bzdirfilter_add: list[FolderFilter]
    excludefiletypes_add: list[ExtensionFilter]


class Proposal(TypedDict):
    settings: Settings


def proposal(config: Configuration, candidates: list[Candidate]) -> Proposal:
    return {
        "settings": {
            "bzdirfilter_add": [{"dir": normalized(str(c.path)), "whichfiles": "none"} for c in candidates],
            "excludefiletypes_add": [
                {"ext": ext} for ext in sorted(SAFE_EXTENSIONS) if not config.extension_covered(ext)
            ],
        }
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-dir", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--projects", type=Path, help="Local project scan root (defaults to ~/Projects)")
    parser.add_argument("--json", action="store_true", help="Print only a reviewable bzcli JSON proposal")
    args = parser.parse_args()
    try:
        config = Configuration.read(args.config_dir)
        home = args.home.absolute()
        projects = (args.projects or home / "Projects").absolute()
        candidates = missing_candidates(config, discover(home, projects))
    except (ET.ParseError, OSError, ValueError) as error:
        # Do not emit untrusted XML or the whole configuration; it can contain account details.
        print(
            f"Cannot safely inspect Backblaze configuration or local directories ({type(error).__name__}).",
            file=sys.stderr,
        )
        return 1
    if args.json:
        print(json.dumps(proposal(config, candidates), sort_keys=True, indent=2))
        return 0
    print("Missing explicit or provably covering exclusions (review only):")
    for candidate in candidates:
        print(f"{candidate.path}: {candidate.reason}")
    if not candidates:
        print("No missing directory exclusions found.")
    for ext, reason in sorted(SAFE_EXTENSIONS.items()):
        status = "covered" if config.extension_covered(ext) else "missing"
        print(f"*.{ext}: {status} ({reason})")
    print("Conditional/OS-specific rules not proven to cover a complete candidate are not assumed effective.")
    print("No changes made. Review a JSON proposal with --json before applying.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
