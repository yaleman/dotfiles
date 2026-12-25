from pathlib import Path

from cleanup_estimate import Estimate, Kind, allocated_bytes, subtotal


def test_subtotal_excludes_nested_bounds_and_opt_in(tmp_path: Path) -> None:
    root = tmp_path / "cache"
    child = root / "nested"
    rows = [
        Estimate("nested", child, 100, Kind.CACHE),
        Estimate("root", root, 200, Kind.CACHE),
        Estimate("other", tmp_path / "other", 50, Kind.CACHE),
        Estimate("bound", tmp_path / "bound", 1000, Kind.UPPER_BOUND),
        Estimate("javascript", tmp_path / "js", 500, Kind.OPT_IN),
        Estimate("unknown", None, None, Kind.UNKNOWN),
    ]
    assert subtotal(rows) == 250


def test_allocated_missing_and_symlink(tmp_path: Path) -> None:
    assert allocated_bytes(tmp_path / "absent") == 0
    target = tmp_path / "real"
    target.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(target, target_is_directory=True)
    assert allocated_bytes(alias) is None
