from pathlib import Path

from wflash.core.artifact_cache import MARKER
from wflash.core.file_matcher import find_files, match_pattern


def make_tree(root: Path, files: list[str]) -> None:
    for rel in files:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


def test_match_pattern_rules():
    assert match_pattern("out/bin/App.s3", "**/*App*.s3")
    assert match_pattern("App.s3", "**/*App*.s3")
    assert match_pattern("OUT/APP.S3", "**/*app*.s3")
    assert match_pattern("out/App.s3", "*.s3")
    assert not match_pattern("out/App.elf", "**/*App*.s3")


def test_find_files_returns_every_match_sorted_and_skips_the_cache_marker(tmp_path):
    make_tree(tmp_path, ["b/App.s3", "a/App.s3", "x.elf", MARKER])
    assert find_files(tmp_path, "**/App.s3") == [tmp_path / "a" / "App.s3", tmp_path / "b" / "App.s3"]
    assert find_files(tmp_path, "*") and MARKER not in [p.name for p in find_files(tmp_path, "*")]
    assert find_files(tmp_path, "**/nope.s3") == []
