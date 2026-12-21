import os
import time
import zipfile

import pytest

from wflash.core.artifact_cache import ArtifactCache, NamedArtifactCache, build_cache_path, debug_cache_path, safe_segment
from wflash.core.errors import ArtifactError


def make_zip(path, members):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def test_miss_then_store_then_hit(tmp_path):
    cache = ArtifactCache(tmp_path / "cache")
    assert cache.get(1, 10) is None
    z = make_zip(tmp_path / "a.zip", {"out/App.s3": "S0", "out/x.elf": "ELF"})
    files = cache.store_zip(1, 10, z)
    assert (files / "out" / "App.s3").read_text() == "S0"
    assert files == tmp_path / "cache" / "1" / "10" / "files"
    assert cache.get(1, 10) == files


def test_bad_zip_raises_and_leaves_no_entry(tmp_path):
    cache = ArtifactCache(tmp_path / "cache")
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(ArtifactError):
        cache.store_zip(1, 10, bad)
    assert cache.get(1, 10) is None
    assert cache.entries() == []


def test_zip_slip_rejected(tmp_path):
    cache = ArtifactCache(tmp_path / "cache")
    z = make_zip(tmp_path / "evil.zip", {"../../evil.txt": "x"})
    with pytest.raises(ArtifactError, match="Unsafe") as exc_info:
        cache.store_zip(1, 10, z)
    assert not (tmp_path / "evil.txt").exists()
    assert "unsafe" in exc_info.value.hint.lower()


def test_prune_keeps_most_recent(tmp_path):
    cache = ArtifactCache(tmp_path / "cache", max_jobs=2)
    z = make_zip(tmp_path / "a.zip", {"f.s3": "x"})
    for job in (1, 2):
        cache.store_zip(5, job, z)
        marker = cache.job_dir(5, job) / ".complete"
        os.utime(marker, (time.time() - 100 + job, time.time() - 100 + job))
    cache.store_zip(5, 3, z)
    assert cache.get(5, 1) is None
    assert cache.get(5, 2) is not None
    assert cache.get(5, 3) is not None


def test_clear(tmp_path):
    cache = ArtifactCache(tmp_path / "cache")
    cache.store_zip(1, 1, make_zip(tmp_path / "a.zip", {"f": "x"}))
    cache.clear()
    assert cache.entries() == []


def test_missing_zip_raises_and_no_tmp_left(tmp_path):
    cache = ArtifactCache(tmp_path / "cache")
    with pytest.raises(ArtifactError):
        cache.store_zip(1, 10, tmp_path / "nonexistent.zip")
    assert cache.get(1, 10) is None
    assert cache.entries() == []
    assert not list(tmp_path.glob("cache/**/*.tmp"))


def test_restore_same_job_replaces_content(tmp_path):
    cache = ArtifactCache(tmp_path / "cache")
    z1 = make_zip(tmp_path / "a.zip", {"f.s3": "content1"})
    files = cache.store_zip(1, 10, z1)
    assert (files / "f.s3").read_text() == "content1"
    z2 = make_zip(tmp_path / "b.zip", {"f.s3": "content2", "g.elf": "elf_data"})
    files2 = cache.store_zip(1, 10, z2)
    assert files2 == files
    assert (files / "f.s3").read_text() == "content2"
    assert (files / "g.elf").read_text() == "elf_data"


def test_leftover_tmp_and_incomplete_dirs_cleaned(tmp_path):
    cache = ArtifactCache(tmp_path / "cache")
    root = tmp_path / "cache"
    (root / "1" / "5.tmp").mkdir(parents=True)
    (root / "1" / "6").mkdir(parents=True)
    z = make_zip(tmp_path / "a.zip", {"f.s3": "x"})
    cache.store_zip(1, 7, z)
    assert cache.get(1, 5) is None
    assert cache.get(1, 6) is None
    assert cache.get(1, 7) is not None
    assert not (root / "1" / "5.tmp").exists()
    assert not (root / "1" / "6").exists()


def test_artifact_with_tmp_folder_survives_prune(tmp_path):
    cache = ArtifactCache(tmp_path / "cache")
    z = make_zip(tmp_path / "a.zip", {"out/build.tmp/x.txt": "data"})
    files = cache.store_zip(1, 10, z)
    assert (files / "out" / "build.tmp" / "x.txt").read_text() == "data"
    z2 = make_zip(tmp_path / "b.zip", {"f.s3": "y"})
    cache.store_zip(2, 20, z2)
    assert (files / "out" / "build.tmp" / "x.txt").read_text() == "data"


def test_clear_removes_only_cache_layout_entries(tmp_path):
    root = tmp_path / "cache"
    (root / "42" / "7" / "files").mkdir(parents=True)
    (root / "42" / "7" / ".complete").write_text("x")
    (root / "42" / "8.tmp" / "files").mkdir(parents=True)
    (root / "42" / "keep.txt").write_text("k")
    (root / "notes.txt").write_text("n")
    (root / "Documents").mkdir()
    (root / "Documents" / "a.doc").write_text("d")
    (root / "43" / "9" / "files").mkdir(parents=True)
    ArtifactCache(root).clear()
    assert not (root / "42" / "7").exists() and not (root / "42" / "8.tmp").exists()
    assert not (root / "43").exists()  # emptied project dir is removed
    assert (root / "42" / "keep.txt").exists()  # non-empty project dir stays
    assert (root / "notes.txt").exists() and (root / "Documents" / "a.doc").exists()
    assert root.exists()


def test_clear_failure_raises_after_removing_the_rest(tmp_path, monkeypatch):
    import shutil

    root = tmp_path / "cache"
    for job in ("1", "2", "3"):
        (root / "42" / job / "files").mkdir(parents=True)
    real = shutil.rmtree

    def flaky(path, *args, **kwargs):
        if str(path).endswith("2"):
            raise PermissionError("locked")
        return real(path, *args, **kwargs)

    monkeypatch.setattr("wflash.core.artifact_cache.shutil.rmtree", flaky)
    with pytest.raises(ArtifactError, match="Could not clear 1 cached") as info:
        ArtifactCache(root).clear()
    assert "Close programs" in info.value.hint
    assert isinstance(info.value.__cause__, PermissionError)
    assert not (root / "42" / "1").exists() and not (root / "42" / "3").exists()
    assert (root / "42" / "2").exists()


def test_has_does_not_touch_the_marker(tmp_path):
    cache = ArtifactCache(tmp_path / "cache")
    assert not cache.has(1, 10)
    cache.store_zip(1, 10, make_zip(tmp_path / "a.zip", {"f.s3": "x"}))
    marker = cache.job_dir(1, 10) / ".complete"
    os.utime(marker, (1000, 1000))
    assert cache.has(1, 10)
    assert marker.stat().st_mtime == 1000


def named_zip(tmp_path):
    path = tmp_path.parent / f"{tmp_path.name}_named.zip"
    make_zip(path, {"out/a.s3": b"S0"})
    return path


def test_safe_segment_replaces_characters_windows_refuses():
    assert safe_segment("feature/rfe:clock") == "feature_rfe_clock"
    assert safe_segment("..") == "_"


def test_build_cache_path_uses_branch_commit_and_build():
    assert build_cache_path("Release/1", "8ebd595dabc", "strx", "FFI").as_posix() == "Release_1/8ebd595d_strx/FFI"
    assert build_cache_path("", "8ebd595dabc", "strx", "ELF").as_posix() == "detached/8ebd595d_strx/ELF"


def test_build_cache_path_shortens_a_very_long_branch():
    path = build_cache_path("x" * 300, "8ebd595d", "b", "FFI")
    assert len(path.parts[0]) <= 60
    assert path != build_cache_path("x" * 301, "8ebd595d", "b", "FFI")


def test_named_cache_stores_and_finds_an_entry(tmp_path):
    cache = NamedArtifactCache(tmp_path)
    rel = build_cache_path("main", "abcdef12", "b", "FFI")
    path = cache.store_zip(rel, named_zip(tmp_path))
    assert path == tmp_path / rel and cache.get(rel) == path


def test_named_cache_prunes_the_oldest_but_keeps_what_is_asked(tmp_path):
    cache = NamedArtifactCache(tmp_path, max_entries=1)
    first = build_cache_path("main", "11111111", "b", "FFI")
    second = build_cache_path("main", "22222222", "b", "FFI")
    cache.store_zip(first, named_zip(tmp_path))
    cache.store_zip(second, named_zip(tmp_path), keep=[first])
    assert cache.has(first) and cache.has(second)
    old = (tmp_path / first / ".complete").stat().st_mtime - 100
    os.utime(tmp_path / first / ".complete", (old, old))
    cache.prune()
    assert not cache.has(first) and cache.has(second)


def test_named_cache_prune_ignores_a_store_still_in_progress(tmp_path, monkeypatch):
    # Two parts load at once: another thread's `<entry>.tmp` holds a marker until it is renamed.
    cache = NamedArtifactCache(tmp_path, max_entries=0)
    busy = tmp_path / "BM" / "main" / "ac763ece_build.tmp"
    busy.mkdir(parents=True)
    (busy / ".complete").write_text("x")
    cache.prune()
    assert (busy / ".complete").is_file()
    assert cache.entries() == []
    # An entry whose marker vanished between listing and sorting (renamed or pruned meanwhile).
    monkeypatch.setattr(NamedArtifactCache, "entries", lambda self: [tmp_path / "FFI" / "gone"])
    cache.prune()


def test_named_cache_clear_removes_entries_and_the_old_layout_only(tmp_path):
    cache = NamedArtifactCache(tmp_path)
    cache.store_zip(build_cache_path("main", "11111111", "b", "FFI"), named_zip(tmp_path))
    (tmp_path / "42" / "7" / "files").mkdir(parents=True)
    (tmp_path / "42" / "7" / ".complete").write_text("x")
    (tmp_path / "keep.txt").write_text("not ours")
    cache.clear()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["keep.txt"]


def test_debug_cache_path_keeps_each_role_apart():
    assert debug_cache_path("bm", "feature/x", "41c7a0deffff", "build_STRX").as_posix() == "BM/feature_x/41c7a0de_build_STRX"
