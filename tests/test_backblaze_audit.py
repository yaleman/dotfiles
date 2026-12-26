import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from backblaze_audit import Candidate, Configuration, discover, missing_candidates, proposal


def make_config(
    root: Path,
    folders: list[str] | None = None,
    extensions: str = "pyc,o",
    rule: str = "",
) -> Configuration:
    root.mkdir()
    info = ET.Element("bzinfo")
    ET.SubElement(info, "globalexcludes", excludefiletypes=extensions)
    ET.SubElement(info, "bzdirfilter", dir="/", whichfiles="all")
    for path in folders or []:
        ET.SubElement(info, "bzdirfilter", dir=path, whichfiles="none")
    ET.ElementTree(info).write(root / "bzinfo.xml")
    (root / "bzexcluderules_editable.xml").write_text("<bzexclusions>" + rule + "</bzexclusions>")
    (root / "bzexcluderules_mandatory.xml").write_text("<bzexclusions/>")
    return Configuration.read(root)


def rule(contains: str, extension: str = "*", negation: str = "*", os_version: str = "*") -> str:
    return (
        f'<excludefname_rule plat="mac" osVers="{os_version}" ruleIsOptional="t" '
        'skipFirstCharThenStartsWith="users/" '
        f'contains_1="{contains}" contains_2="*" doesNotContain="{negation}" '
        f'endsWith="*" hasFileExtension="{extension}"/>'
    )


def test_directory_coverage_is_case_insensitive_and_boundary_aware(tmp_path: Path) -> None:
    cfg = make_config(tmp_path / "config", ["/Users/Foo/.cache/"])
    assert cfg.covered(Path("/users/foo/.CACHE/uv"))
    assert not cfg.covered(Path("/users/foo/.cache-other/uv"))
    assert cfg.extension_covered("pyc")
    assert not cfg.extension_covered("pyo")


def test_proven_xml_rules_only(tmp_path: Path) -> None:
    cfg = make_config(
        tmp_path / "config",
        rule=rule("/.venv/")
        + rule("/node_modules/", "js")
        + rule("/target/", negation="saved")
        + rule("/__pycache__/", os_version="10.11"),
    )
    assert cfg.covered(Path("/Users/Foo/Projects/x/.venv"))
    assert not cfg.covered(Path("/Volumes/external/.venv"))
    assert not cfg.covered(Path("/Users/Foo/Projects/x/node_modules"))
    assert not cfg.covered(Path("/Users/Foo/Projects/x/target"))
    assert not cfg.covered(Path("/Users/Foo/Projects/x/__pycache__"))


def test_malformed_xml_fails_closed(tmp_path: Path) -> None:
    root = tmp_path / "config"
    make_config(root)
    (root / "bzexcluderules_editable.xml").write_text("<bzexclusions>")
    with pytest.raises(ET.ParseError):
        Configuration.read(root)


def test_proposal_is_sorted_and_contains_only_additions(tmp_path: Path) -> None:
    cfg = make_config(tmp_path / "config")
    candidates = [
        Candidate(Path("/users/foo/projects/b/.venv"), "venv"),
        Candidate(Path("/users/foo/projects/a/.work/sub/__pycache__"), "bytecode"),
        Candidate(Path("/users/foo/projects/a/.work"), "work"),
    ]
    missing = missing_candidates(cfg, candidates)
    assert proposal(cfg, missing) == {
        "settings": {
            "bzdirfilter_add": [
                {"dir": "/users/foo/projects/a/.work/", "whichfiles": "none"},
                {"dir": "/users/foo/projects/b/.venv/", "whichfiles": "none"},
            ],
            "excludefiletypes_add": [{"ext": "pyo"}],
        }
    }
    assert proposal(cfg, missing_candidates(cfg, list(reversed(candidates)))) == proposal(cfg, missing)


def test_discovery_only_safe_git_candidates(tmp_path: Path) -> None:
    home = tmp_path / "home"
    repo = home / "Projects" / "test"
    repo.mkdir(parents=True)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    (repo / ".gitignore").write_text("target/\nnode_modules/\n.venv/\n__pycache__/\n")
    (repo / "Cargo.toml").write_text("[package]\nname = 'test'\n")
    (repo / "package.json").write_text("{}")
    for relative in ("target", "node_modules", ".venv", "fake/target", "keep/node_modules", "__pycache__"):
        (repo / relative).mkdir(parents=True)
    (repo / ".venv" / "pyvenv.cfg").touch()
    (repo / "keep" / "package.json").write_text("{}")
    (repo / "keep/node_modules/unique.txt").write_text("tracked")
    subprocess.run(["git", "-C", str(repo), "add", "-f", "keep/node_modules/unique.txt"], check=True)
    (repo / "alias").symlink_to(repo / ".venv", target_is_directory=True)
    (repo / "ignored").mkdir()
    (repo / "ignored" / "node_modules").mkdir()
    found = {c.path.relative_to(repo).as_posix() for c in discover(home, home / "Projects")}
    assert found == {"target", "node_modules", ".venv", "__pycache__"}


def test_explicit_nested_inclusion_not_suggested(tmp_path: Path) -> None:
    root = tmp_path / "config"
    make_config(root, ["/Users/Foo/Projects/test/"])
    info = ET.parse(root / "bzinfo.xml")
    ET.SubElement(info.getroot(), "bzdirfilter", dir="/Users/Foo/Projects/test/target/keep/", whichfiles="all")
    info.write(root / "bzinfo.xml")
    cfg = Configuration.read(root)
    path = Path("/Users/Foo/Projects/test/target")
    assert not cfg.covered(path)
    assert cfg.conflicts_with_inclusion(path)
    assert missing_candidates(cfg, [Candidate(path, "test")]) == []
