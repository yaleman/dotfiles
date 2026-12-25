#!/usr/bin/env python3
"""Report allocated cache sizes and cleanup candidates without deleting anything.

Directory sizes can overlap, contain hard links or be retained by APFS
snapshots. Only disjoint cache roots count toward the conservative subtotal;
pruning and project-derived candidates are reported separately.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class Kind(Enum):
    CACHE = "cache"
    UPPER_BOUND = "upper bound"
    OPT_IN = "opt-in"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Estimate:
    name: str
    path: Path | None
    size: int | None
    kind: Kind
    note: str = ""


def allocated_bytes(path: Path) -> int | None:
    if not path.exists():
        return 0
    if path.is_symlink():
        return None
    try:
        proc = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True, check=True)
        return int(proc.stdout.split()[0]) * 1024
    except (OSError, ValueError, subprocess.CalledProcessError, IndexError):
        return None


def command_path(args: list[str]) -> Path | None:
    if shutil.which(args[0]) is None:
        return None
    try:
        result = subprocess.run(args, capture_output=True, text=True, check=True, timeout=15)
        value = result.stdout.strip()
        if not value or "\n" in value:
            return None
        path = Path(value).expanduser()
        return path if path.is_absolute() else None
    except (OSError, subprocess.SubprocessError):
        return None


def report(home: Path, projects: Path) -> list[Estimate]:
    caches = home / "Library" / "Caches"
    developer = home / "Library" / "Developer"
    rows: list[Estimate] = []

    def add(name: str, path: Path | None, kind: Kind, note: str = "") -> None:
        rows.append(Estimate(name, path, allocated_bytes(path) if path is not None else None, kind, note))

    add("Xcode DerivedData", developer / "Xcode/DerivedData", Kind.CACHE)
    sccache = Path(os.environ.get("SCCACHE_DIR", str(caches / "Mozilla.sccache")))
    add("sccache", sccache, Kind.CACHE if sccache == caches / "Mozilla.sccache" else Kind.OPT_IN)
    add("Go build/test cache", command_path(["go", "env", "GOCACHE"]), Kind.CACHE)
    add("Go module cache", command_path(["go", "env", "GOMODCACHE"]), Kind.CACHE)
    add("pip", command_path(["pip", "cache", "dir"]), Kind.CACHE)
    add("mise cache", command_path(["mise", "cache", "path"]), Kind.CACHE)
    add("Trivy", home / ".cache/trivy", Kind.CACHE)
    add("Poetry", caches / "pypoetry", Kind.CACHE)
    add("uv", command_path(["uv", "cache", "dir"]), Kind.UPPER_BOUND, "prune removes only unused entries")
    add("Homebrew", command_path(["brew", "--cache"]), Kind.UPPER_BOUND, "brew cleanup dry-run is authoritative")
    add(
        "Codex crash reports", home / "Library/Application Support/Codex/Crashpad", Kind.UPPER_BOUND, "only above 1 GiB"
    )
    add("JavaScript pnpm", caches / "pnpm", Kind.OPT_IN, "excluded from regular cleanup")
    add("Hugging Face model downloads", home / ".cache/huggingface", Kind.OPT_IN, "models deliberately retained")
    add(
        "Xcode simulator data",
        developer / "CoreSimulator",
        Kind.OPT_IN,
        "do not clear simulator devices indiscriminately",
    )
    add("Xcode device support", developer / "Xcode/iOS DeviceSupport", Kind.OPT_IN)
    # Scan project-derived root directories once; do not descend into matches.
    # Report as bounds because installed environments may be in active use.
    project_caches: dict[str, list[Path]] = {
        "Rust targets": [],
        "Python environments": [],
        "Python bytecode": [],
        "JS dependency trees (excluded)": [],
        "Swift builds": [],
    }
    for root, dirs, _files in os.walk(projects, followlinks=False):
        for name in list(dirs):
            candidate = Path(root) / name
            if candidate.is_symlink() or name == ".git":
                dirs.remove(name)
                continue
            category = (
                "Rust targets"
                if name == "target"
                else "Python environments"
                if name.startswith(".venv")
                else "Python bytecode"
                if name == "__pycache__"
                else "JS dependency trees (excluded)"
                if name in {"node_modules", ".node_modules", ".pnpm"}
                else "Swift builds"
                if name == ".build"
                else None
            )
            if category:
                project_caches[category].append(candidate)
                dirs.remove(name)
    for category, paths in project_caches.items():
        values = [allocated_bytes(path) for path in paths]
        size = sum(v for v in values if v is not None) if all(v is not None for v in values) else None
        rows.append(
            Estimate(
                category,
                None,
                size,
                Kind.OPT_IN if category.startswith("JS") else Kind.UPPER_BOUND,
                f"{len(paths)} candidate directories",
            )
        )
    rows.append(
        Estimate("Docker", None, None, Kind.UNKNOWN, "docker system df -v if daemon already running; no daemon started")
    )
    rows.append(
        Estimate("mise unused runtimes", None, None, Kind.UNKNOWN, "mise prune may remove additional tool versions")
    )
    return rows


def subtotal(rows: list[Estimate]) -> int:
    """Avoid counting nested cache roots twice; opt-in and bounds do not count."""
    roots: list[Path] = []
    total = 0
    eligible = sorted(
        (r for r in rows if r.kind is Kind.CACHE and r.path is not None and r.size is not None),
        key=lambda row: len(row.path.parts) if row.path is not None else 0,
    )
    for row in eligible:
        if row.path is None or row.size is None:
            continue
        path = row.path.resolve()
        if any(path == root or path.is_relative_to(root) for root in roots):
            continue
        roots.append(path)
        total += row.size
    return total


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projects", type=Path, default=Path.home() / "Projects")
    args = parser.parse_args()
    rows = report(Path.home(), args.projects)
    print(f"{'Category':36} {'Allocated GiB':>13}  {'Type':12}  Notes")
    for row in rows:
        size = "unknown" if row.size is None else f"{row.size / 2**30:.2f}"
        print(f"{row.name:36} {size:>13}  {row.kind.value:12}  {row.note}")
    print(
        f"Disjoint fully clearable cache subtotal: {subtotal(rows) / 2**30:.2f} GiB (not guaranteed physical reclaim)"
    )
    print("APFS snapshots, clones and hard links can retain blocks; no files were deleted.")


if __name__ == "__main__":
    main()
