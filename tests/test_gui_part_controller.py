"""PartController: one firmware part (FFI, BM, FBL, HPS) without widgets (spec 2026-12-21)."""
import json
import subprocess
from pathlib import Path

import pytest

from tests.gui_stubs import (
    BM_BIN,
    FAKE_COMMIT_SHA,
    GITLAB_URL,
    HPS_BIN,
    HPS_ELF,
    PROJECT,
    FakeGitLabSession,
    HostWindow,
    SessionClientFactory,
)
from wflash.core.artifact_cache import MARKER
from wflash.core.file_list import State
from wflash.core.firmware_source import FirmwareSource
from wflash.core.profile import load_profile
from wflash.gui import part_controller
from wflash.gui.part_controller import COMMIT, LOCAL, MANUAL, NOT_SET, PartController

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[1]
PROFILE_FILE = "suz05.yaml"
URL = f"{GITLAB_URL}/group"  # with a group: short project names are joined to it
FFI_JOB = "create_ffi_stingray_3p5mb_no_HTSM"


def git(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


def make_repo(path: Path) -> Path:
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.email", "t@example.com")
    git(path, "config", "user.name", "T")
    (path / "a.c").write_text("1")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "first")
    return path


def head(repo: Path) -> str:
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path / "src")


@pytest.fixture
def host(qtbot, tmp_path):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    text = (ROOT / "profiles" / PROFILE_FILE).read_text(encoding="utf-8")
    # The fake session knows the App project under its own path.
    text = text.replace("SUZ05_APP_Application_Software-Impl", PROJECT)
    (profiles / PROFILE_FILE).write_text(text, encoding="utf-8")
    session = FakeGitLabSession()
    window = HostWindow(tmp_path, client_factory=SessionClientFactory(session))
    window.settings.profiles_dir = str(profiles)
    window.settings.last_profile = PROFILE_FILE
    window.settings.gitlab_urls = {PROFILE_FILE: URL}
    window.profile = load_profile(profiles / PROFILE_FILE)
    window.session = session
    qtbot.addWidget(window)
    return window


def make_part(host, role: str) -> PartController:
    part = PartController(host, host.profile.part(role))
    part.configure(host.profile, PROFILE_FILE)
    return part


def wait_state(qtbot, part, state: State, timeout=8000):
    qtbot.waitUntil(lambda: part.program_row(True, 0).state is state and not part.busy(), timeout=timeout)


def cache_folder(root: Path, files: dict[str, bytes]) -> Path:
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    (root / MARKER).write_text("done")
    return root


def test_gui_part_without_a_source_is_not_set(host):
    part = make_part(host, "ffi")
    assert part.source == NOT_SET
    assert part.label == "FFI"
    program, symbol = part.program_row(True, 0), part.symbol_row(True)
    assert program.state is State.NOT_SET and program.path is None and not program.tickable
    assert symbol.state is State.NOT_SET and symbol.label == "App"
    assert symbol.problem == "\u2014" and not symbol.tickable  # ruling R6
    assert part.target_commit() is None


def test_gui_part_cal_has_no_controller(host):
    with pytest.raises(ValueError):
        PartController(host, host.profile.part("cal"))


def test_gui_part_commit_loads_ffi_and_elf_of_one_commit(qtbot, host, repo):
    part = make_part(host, "ffi")
    part.set_commit_source(str(repo), "")
    wait_state(qtbot, part, State.READY)
    sha = head(repo)
    assert part.source == COMMIT and part.target_commit() == sha
    program, symbol = part.program_row(True, 0), part.symbol_row(False)
    assert program.path.name == "RAD_SUZ05_FFI.s3" and program.commit == sha[:8]
    assert symbol.state is State.READY and symbol.path.name == "Radar_SUZ05_Gen7.elf" and symbol.commit == sha[:8]
    assert set(part.loaded) == {"program", "symbol"}
    assert {src.commit for _p, src in part.loaded.values()} == {sha}
    assert program.default_offset == 0 and program.key == "ffi" and symbol.key == "sym:ffi"
    assert "/FFI" in program.path.as_posix() and "/ELF" in symbol.path.as_posix()
    assert host.settings.part_modes[f"{PROFILE_FILE}#ffi"] == COMMIT
    assert host.settings.part_repos[f"{PROFILE_FILE}#ffi"] == str(repo)
    assert part.stale_reason() == ""


def test_gui_part_bm_program_and_symbol_from_one_artifact(qtbot, host, repo):
    part = make_part(host, "bm")
    part.set_commit_source(str(repo), "")
    wait_state(qtbot, part, State.READY)
    assert part.jobs() == ["build"]
    assert set(part.loaded) == {"program"}
    program, symbol = part.program_row(True, 0), part.symbol_row(True)
    assert program.path.name == BM_BIN and symbol.path.name == "Radar_SUZ05_Gen7_BM.elf"
    assert program.path.parent == symbol.path.parent
    assert part.full_project() == "group/SUZ05_BM_Boot_Manager-Impl"


def test_gui_part_hps_manual_by_commit_loads_build_release(qtbot, host):
    part = make_part(host, "hps")
    part.set_manual_source("", FAKE_COMMIT_SHA, "main")
    wait_state(qtbot, part, State.READY)
    assert part.source == MANUAL and part.target_commit() == FAKE_COMMIT_SHA
    assert part.jobs() == ["build_release"]
    program, symbol = part.program_row(True, 0x682000), part.symbol_row(True)
    assert program.path.name == HPS_BIN and program.default_offset == 0x682000 and not program.offset_changed
    assert symbol.path.name == HPS_ELF and symbol.commit == FAKE_COMMIT_SHA[:8]
    stored = json.loads(host.settings.part_manual[f"{PROFILE_FILE}#hps"])
    assert stored["commit"] == FAKE_COMMIT_SHA and stored["ref"] == "main"
    assert Path(stored["files"]["program"]["path"]) == part.loaded["program"][0]


def test_gui_part_manual_keeps_its_commit_when_the_repository_moves(qtbot, host, repo):
    part = make_part(host, "ffi")
    part.set_commit_source(str(repo), "")
    part.set_manual_source("", FAKE_COMMIT_SHA, "main")
    wait_state(qtbot, part, State.READY)
    (repo / "a.c").write_text("2")
    git(repo, "commit", "-q", "-am", "second")
    moved = head(repo)
    part.refresh_repo()
    qtbot.waitUntil(lambda: part.repo_state is not None and part.repo_state.commit == moved and not part.busy(),
                    timeout=5000)
    assert part.target_commit() == FAKE_COMMIT_SHA
    assert part.program_row(True, 0).state is State.READY
    assert part.program_row(True, 0).commit == FAKE_COMMIT_SHA[:8]
    assert {src.commit for _p, src in part.loaded.values()} == {FAKE_COMMIT_SHA}


def test_gui_part_manual_restores_from_the_cache_without_gitlab(qtbot, host):
    first = make_part(host, "hps")
    first.set_manual_source("", FAKE_COMMIT_SHA, "main")
    wait_state(qtbot, first, State.READY)
    first.abort()
    host.session.calls.clear()
    second = make_part(host, "hps")  # the next start-up
    assert second.source == MANUAL
    assert second.program_row(True, 0).state is State.READY  # at once: no worker
    assert second.program_row(True, 0).path == first.program_row(True, 0).path
    qtbot.wait(100)
    assert host.session.calls == []


def test_gui_part_old_manual_shape_is_restored(qtbot, host, tmp_path):
    folder = cache_folder(tmp_path / "old_bm", {f"out/bin/{BM_BIN}": b"B", "out/bin/Radar_SUZ05_Gen7_BM.elf": b"E"})
    source = FirmwareSource(kind="ci", project="group/SUZ05_BM_Boot_Manager-Impl", title="CI artifact · job #41 build",
                            detail="group/SUZ05_BM_Boot_Manager-Impl · development · pipeline #430",
                            cache_note="Downloaded · 2 files", commit=FAKE_COMMIT_SHA, job_name="build")
    host.settings.part_modes[f"{PROFILE_FILE}#bm"] = MANUAL
    host.settings.part_manual[f"{PROFILE_FILE}#bm"] = json.dumps(
        {"bm": {"path": str(folder), "source": source.to_dict()}})
    part = make_part(host, "bm")
    assert part.target_commit() == FAKE_COMMIT_SHA
    assert part.program_row(True, 0).state is State.READY
    assert part.program_row(True, 0).path == folder / "out" / "bin" / BM_BIN
    assert part.symbol_row(True).path.name == "Radar_SUZ05_Gen7_BM.elf"
    qtbot.wait(100)
    assert host.session.calls == []


def test_gui_part_several_matching_files_fail_the_row(host, tmp_path):
    folder = cache_folder(tmp_path / "ffi", {"a/RAD_SUZ05_FFI.s3": b"1", "b/RAD_SUZ05_FFI.s3": b"2"})
    elf = cache_folder(tmp_path / "elf", {"out/bin/Radar_SUZ05_Gen7.elf": b"E"})
    source = FirmwareSource(kind="ci", project=PROJECT, title="CI artifact · job #31 x", detail="",
                            cache_note="", commit=FAKE_COMMIT_SHA, job_name=FFI_JOB)
    elf_source = FirmwareSource(kind="ci", project=PROJECT, title="CI artifact · job #32 build", detail="",
                                cache_note="", commit=FAKE_COMMIT_SHA, job_name="build")
    host.settings.part_modes[f"{PROFILE_FILE}#ffi"] = MANUAL
    host.settings.part_manual[f"{PROFILE_FILE}#ffi"] = json.dumps({
        "commit": FAKE_COMMIT_SHA, "ref": "main",
        "files": {"program": {"path": str(folder), "source": source.to_dict()},
                  "symbol": {"path": str(elf), "source": elf_source.to_dict()}}})
    part = make_part(host, "ffi")
    assert not part.busy()  # both files from the cache
    assert part.symbol_row(True).state is State.READY
    row = part.program_row(True, 0)
    assert row.state is State.FAILED
    assert row.problem == "2 files match **/RAD_SUZ05_FFI.s3 in the artifact; choose Local."


def test_gui_part_running_pipeline_waits_then_loads(qtbot, host, repo, monkeypatch):
    monkeypatch.setattr(part_controller, "POLL_S", 0.05)
    host.session.job_status[FFI_JOB] = "running"
    part = make_part(host, "ffi")
    part.set_commit_source(str(repo), "")
    qtbot.waitUntil(lambda: part.program_row(True, 0).state is State.WAITING, timeout=5000)
    assert part.waiting()
    host.session.job_status.clear()
    wait_state(qtbot, part, State.READY)
    assert not part.waiting()
    assert host.notified and host.notified[-1].startswith("Firmware ready: FFI")


def test_gui_part_build_change_reloads_ffi_only(qtbot, host, repo):
    ffi, bm = make_part(host, "ffi"), make_part(host, "bm")
    ffi.set_commit_source(str(repo), "")
    bm.set_commit_source(str(repo), "")
    wait_state(qtbot, ffi, State.READY)
    wait_state(qtbot, bm, State.READY)
    ffi_before, bm_before = host.session.count("/projects/42/pipelines"), host.session.count("/projects/43/pipelines")
    host.settings.last_build[PROFILE_FILE] = "stingray_3p5mb"
    ffi.on_build_changed()
    bm.on_build_changed()
    qtbot.waitUntil(lambda: not ffi.busy() and not bm.busy(), timeout=5000)
    assert ffi.jobs() == ["create_ffi_stingray_3p5mb", "build"]
    assert host.session.count("/projects/42/pipelines") > ffi_before
    assert host.session.count("/projects/43/pipelines") == bm_before
    assert bm.program_row(True, 0).state is State.READY
    assert ffi.program_row(True, 0).state is State.FAILED  # that job is manual on the fake pipeline


def test_gui_part_local_row_goes_missing_when_the_file_is_deleted(host, tmp_path):
    local = tmp_path / "mine.bin"
    local.write_bytes(b"x")
    part = make_part(host, "fbl")
    part.set_local_source(str(local))
    assert part.source == LOCAL and host.settings.part_local[f"{PROFILE_FILE}#fbl"] == str(local)
    row = part.program_row(True, 0xF1000)
    assert row.state is State.READY and row.path == local
    symbol = part.symbol_row(True)  # ruling R6: nothing follows a Local part
    assert symbol.state is State.NOT_SET and symbol.path is None and symbol.problem == "\u2014"
    local.unlink()
    assert part.program_row(True, 0xF1000).state is State.MISSING


def test_gui_part_no_load_while_flashing_then_deferred(qtbot, host, repo):
    host.flashing = True
    part = make_part(host, "ffi")
    part.set_commit_source(str(repo), "")
    qtbot.waitUntil(lambda: part.repo_state is not None and not part.busy(), timeout=5000)
    qtbot.wait(100)
    assert not part.loading() and part.loaded == {}
    assert host.session.count("/pipelines") == 0
    host.flashing = False
    part.set_flashing(False)
    wait_state(qtbot, part, State.READY)


def test_gui_part_thread_abort_while_loading_drops_the_result(qtbot, host, repo):
    host.session.delay_s = 0.2
    part = make_part(host, "ffi")
    part.set_commit_source(str(repo), "")
    qtbot.waitUntil(part.loading, timeout=5000)
    part.abort()
    qtbot.waitUntil(lambda: not part.busy(), timeout=10000)
    qtbot.wait(100)
    assert part.loaded == {}
    assert part.program_row(True, 0).state is not State.READY


def test_gui_part_clear_source_saves_not_set(qtbot, host, repo):
    part = make_part(host, "ffi")
    part.set_commit_source(str(repo), "")
    wait_state(qtbot, part, State.READY)
    part.clear_source()
    assert part.source == NOT_SET and part.loaded == {}
    assert host.settings.part_modes[f"{PROFILE_FILE}#ffi"] == NOT_SET
    assert part.program_row(True, 0).state is State.NOT_SET


def test_gui_part_load_never_prunes_another_parts_loaded_artifact(qtbot, host):
    """The download folder keeps one entry here: a load of FFI must not delete HPS's loaded files."""
    host.settings.max_cached_jobs = 1
    hps = make_part(host, "hps")
    host.parts = {"hps": hps}
    hps.set_manual_source("", FAKE_COMMIT_SHA, "main")
    wait_state(qtbot, hps, State.READY)
    hps_folder = hps.loaded["program"][0]
    ffi = make_part(host, "ffi")
    host.parts["ffi"] = ffi
    ffi.set_manual_source("", FAKE_COMMIT_SHA, "main")
    wait_state(qtbot, ffi, State.READY)
    assert (hps_folder / MARKER).is_file()
    assert hps.program_row(True, 0).path.is_file()
    assert all((path / MARKER).is_file() for path, _src in ffi.loaded.values())
