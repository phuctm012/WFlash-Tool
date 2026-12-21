import json

import pytest

from wflash.core.artifact_cache import NamedArtifactCache
from wflash.core.backups import KEEP, BackupStore
from wflash.core.errors import ArtifactError

WS = r"C:\work\SAF85xx\SAF85xx.xjrf"


def snap(path="a.s3"):
    return {"symbol_app": "App_M7",
            "downloads": [{"Path": path, "Enabled": "true", "Offset": "0x0", "OffsetSub": "0x0", "Partition": "0",
                           "Type": "Auto"}],
            "symbols": [{"Path": r"C:\a.elf", "Load": "true"}, {"Path": r"C:\b.elf", "Load": "false"}]}


def test_save_and_load(tmp_path):
    store = BackupStore(tmp_path / "winidea_backups")
    path = store.save_if_new(WS, snap())
    assert path is not None and path.parent == tmp_path / "winidea_backups"
    assert path.name.endswith("_SAF85xx.json")
    content = json.loads(path.read_text(encoding="utf-8"))
    assert set(content) == {"workspace", "saved_at", "snapshot"}
    assert store.load(path) == (WS, snap())
    [backup] = store.list()
    assert (backup.path, backup.workspace, backup.downloads, backup.symbols) == (path, WS, 1, 2)
    assert backup.saved_at == content["saved_at"]


def test_save_if_new_skips_what_wflash_wrote_last(tmp_path):
    store = BackupStore(tmp_path)
    store.record_written(WS, snap("written.s3"))
    assert store.last_written(WS) == snap("written.s3")
    assert store.save_if_new(WS, snap("written.s3")) is None
    assert store.list() == []
    assert store.save_if_new(WS, snap("changed by hand.s3")) is not None


def test_last_written_key_is_normalized(tmp_path):
    store = BackupStore(tmp_path)
    store.record_written(WS, snap())
    assert store.last_written("  c:/WORK/saf85xx/SAF85xx.XJRF ") == snap()
    assert store.last_written(r"C:\other\x.xjrf") is None
    [record] = (tmp_path / "last_written").glob("*.json")
    assert len(record.stem) == 12
    assert json.loads(record.read_text(encoding="utf-8"))["workspace"] == WS


def test_list_newest_first_and_prune(tmp_path):
    store = BackupStore(tmp_path, keep=KEEP)
    paths = [store.save_if_new(WS, snap(f"{i}.s3")) for i in range(KEEP + 3)]
    listed = store.list()
    assert len(listed) == KEEP == 20
    assert [b.path for b in listed] == list(reversed(paths[3:]))
    assert not any(p.exists() for p in paths[:3])


def test_unreadable_backup_skipped_in_list(tmp_path, caplog):
    store = BackupStore(tmp_path)
    good = store.save_if_new(WS, snap())
    (tmp_path / "20990101_000000_000000_bad.json").write_text("{not json", encoding="utf-8")
    assert [b.path for b in store.list()] == [good]
    assert any(r.levelname == "WARNING" for r in caplog.records)


@pytest.mark.parametrize("text", ["{not json", json.dumps({"workspace": WS}),
                                  json.dumps({"workspace": WS, "saved_at": "x", "snapshot": {"downloads": "no"}})])
def test_load_bad_file_raises_with_hint(tmp_path, text):
    bad = tmp_path / "bad.json"
    bad.write_text(text, encoding="utf-8")
    with pytest.raises(ArtifactError) as info:
        BackupStore(tmp_path).load(bad)
    assert info.value.hint


def test_load_missing_file_raises(tmp_path):
    with pytest.raises(ArtifactError):
        BackupStore(tmp_path).load(tmp_path / "gone.json")


def test_named_cache_clear_keeps_backups(tmp_path):
    store = BackupStore(tmp_path / "winidea_backups")
    path = store.save_if_new(WS, snap())
    store.record_written(WS, snap())
    NamedArtifactCache(tmp_path).clear()
    assert path.is_file()
    assert store.last_written(WS) == snap()
