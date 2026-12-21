"""Test doubles shared by the GUI tests and tools/stress_test.py.

`FakeGitLabSession` replaces `requests.Session` *under* the real `GitLabClient`, so the
client's own pagination, error classification (401/403/404, connection errors) and
streaming download run unchanged — only the network is fake.
"""
from __future__ import annotations

import dataclasses
import io
import json
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QMainWindow
from requests.structures import CaseInsensitiveDict

from wflash.core.debug_bundle import DebugContext
from wflash.core.firmware_source import FirmwareSource
from wflash.core.gitlab_client import GitLabClient
from wflash.core.settings import AppSettings
from wflash.gui.ui_main_window import Ui_MainWindow
from wflash.gui.workers import WorkerRegistry

REPO = Path(__file__).resolve().parents[1]
EXAMPLE_PROFILE = REPO / "tests" / "fixtures" / "saf85xx_example.yaml"
GITLAB_URL = "https://gitlab.example.com"
# Realistic PAT shape (glpat- + 20 chars) so the redaction is tested on the real thing.
# Built by concatenation so push-protection secret scanners do not flag a fake token.
TOKEN = "glpat-" + "Zx9Qw3Er5Ty7Ui1Op2As"
PROJECT = "group/saf85xx-sw"
PROJECT_ID = 42
PIPELINE_ID = 100
JOB_ID = 7
OLD_APP = r"C:\fake\old\App.s3"
OLD_CM7_0 = r"C:\fake\old\cm7_0.elf"
OLD_CM7_1 = r"C:\fake\old\cm7_1.elf"
ARTIFACT_FILES = {"out/App.s3": b"S0", "out/x_cm7_0.elf": b"E0", "out/x_cm7_1.elf": b"E1"}


# What a CI download of JOB_ID reports; tests that load a local tree use it as the source.
SOURCE = FirmwareSource(
    kind="ci",
    project=PROJECT,
    title=f"CI artifact \u00b7 job #{JOB_ID} build_app",
    detail=f"{PROJECT} \u00b7 main \u00b7 pipeline #{PIPELINE_ID}",
    cache_note="Downloaded \u00b7 3 files",
)


def patch_keyring(monkeypatch, store: dict | None = None) -> dict:
    """Keep the GUI away from the real system keyring; returns the fake store (keyed by URL).

    The token is read by the client factory and the Setting tab of the main window, and
    written by the Setting tab.
    """
    from wflash.gui import main_window

    store = {} if store is None else store

    def get(url):
        return store.get(url) or store.get(url.rstrip("/"))

    monkeypatch.setattr(main_window, "get_token", get)
    monkeypatch.setattr(main_window, "set_token", lambda url, token: store.__setitem__(url, token))
    return store


def artifact_zip_bytes(files: dict[str, bytes] = ARTIFACT_FILES, padding: int = 64 * 1024) -> bytes:
    """Zip of the artifact. `padding` bytes of stored data make the stream span many chunks."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
        if padding:
            zf.writestr("out/padding.bin", b"\0" * padding)
    return buf.getvalue()


def make_artifact_tree(root: Path, files: dict[str, bytes] = ARTIFACT_FILES) -> Path:
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


PROFILE_FILE = "saf.yaml"  # what write_profiles names the example profile
FFI_FILE = "RAD_SUZ05_FFI.s3"
CAL_FILE = "RAD_SUZ05_CAL_T008_X.sre"
PARTS_TICKS = {"ffi": True, "sym:ffi": True, "cal": True}


def write_profiles(folder: Path, download_s: int | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    text = EXAMPLE_PROFILE.read_text(encoding="utf-8")
    if download_s is not None:
        text = text.replace("download_s: 600", f"download_s: {download_s}")
    (folder / "saf.yaml").write_text(text, encoding="utf-8")
    return folder


def parts_workspace(tmp: Path) -> Path:
    """A winIDEA workspace file with the CAL file next to it (the CAL part's default source)."""
    workspace = tmp / "ws" / "SAF85xx.xjrf"
    workspace.parent.mkdir(parents=True, exist_ok=True)
    workspace.write_text("<xml/>", encoding="utf-8")
    (workspace.parent / CAL_FILE).write_bytes(b"S0CAL")
    return workspace


def parts_settings(tmp: Path, workspace: Path, download_s: int | None = None) -> AppSettings:
    """Settings of the example profile: FFI from a local file, CAL next to the workspace, both
    ticked for that workspace (so no first-ticks read of winIDEA runs)."""
    profiles = write_profiles(tmp / "profiles", download_s)
    ffi = tmp / "local" / FFI_FILE
    ffi.parent.mkdir(parents=True, exist_ok=True)
    ffi.write_bytes(b"S0FFI")
    settings = AppSettings(gitlab_url=GITLAB_URL, profiles_dir=str(profiles), cache_dir=str(tmp / "cache"))
    settings.last_profile = PROFILE_FILE
    settings.part_modes[f"{PROFILE_FILE}#ffi"] = "local"
    settings.part_local[f"{PROFILE_FILE}#ffi"] = str(ffi)
    settings.part_ticks[f"{PROFILE_FILE}#{workspace}"] = json.dumps(PARTS_TICKS)
    return settings


def winidea_file_list(adapter, symbol_app: str = "App_M7"):
    """The FileList the fake winIDEA holds now (to compare with MainWindow.file_list())."""
    from wflash.core.winidea_adapter import DOWNLOADS, symbols_of
    from wflash.core.winidea_files import file_list_of

    return file_list_of({"downloads": adapter.lists[DOWNLOADS], "symbols": adapter.lists[symbols_of(symbol_app)],
                         "symbol_app": symbol_app})


class _SlowRaw(io.BytesIO):
    """Response body that hands out small chunks with a delay, like a slow network."""

    def __init__(self, data: bytes, chunk: int, delay_s: float) -> None:
        super().__init__(data)
        self._chunk = chunk
        self._delay_s = delay_s

    def read(self, size: int | None = -1) -> bytes:
        if self._delay_s:
            time.sleep(self._delay_s)
        limit = self._chunk if size is None or size < 0 else min(size, self._chunk)
        return super().read(limit)


DEV_PIPELINE_ID = 300
DEV_FFI_JOB, DEV_ELF_JOB = 31, 32
# Boot Manager and Flash Bootloader projects of the SUZ05 profile (short names joined to a group).
BM_PROJECT_ID, FBL_PROJECT_ID = 43, 44
BM_JOB, FBL_JOB = 41, 42
BM_BIN, FBL_BIN = "FBL_M7_LIP_RfeClock_Image.bin", "Radar_SUZ05_Gen7_FBL.bin"
# HPS part (spec 2026-12-21): its own project, job build_release for every build variant.
HPS_PROJECT_ID, HPS_JOB = 45, 46
HPS_BIN, HPS_ELF = "Radar_Platform_Gen7_Hps_SUZ05.cara", "Radar_Platform_Gen7_Hps.elf"


def zip_of(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


FAKE_COMMIT_SHA = "0123456789abcdef0123456789abcdef01234567"  # the one commit the fake session knows
FAKE_COMMIT_TITLE = "Fix the watchdog"


class FakeGitLabSession:
    """Answers the GitLab REST v4 calls GitLabClient makes. Thread-safe."""

    def __init__(
        self,
        delay_s: float = 0.0,
        fail_status: int | None = None,
        connection_error: bool = False,
        chunk_delay_s: float = 0.0,
    ) -> None:
        self.headers = CaseInsensitiveDict()
        self.delay_s = delay_s
        self.fail_status = fail_status
        self.connection_error = connection_error
        self.chunk_delay_s = chunk_delay_s
        self.zip_bytes = artifact_zip_bytes()
        self.commit_has_pipeline = True  # developer flow: pipelines?sha= finds one
        self.job_status: dict[str, str] = {}  # developer flow: override a job's status, e.g. "running"
        self.calls: list[str] = []
        self._lock = threading.Lock()

    def count(self, suffix: str) -> int:
        with self._lock:
            return sum(1 for path in self.calls if path.endswith(suffix))

    def get(self, url, params=None, timeout=None, verify=None, stream=False):
        path = unquote(urlparse(url).path).removeprefix("/api/v4")
        with self._lock:
            self.calls.append(path)
        if self.delay_s:
            time.sleep(self.delay_s)  # like a real request: not interruptible by cancel
        if self.connection_error:
            raise requests.exceptions.ConnectionError(f"Failed to establish a new connection to {url}")
        if self.fail_status is not None:
            return self._response(self.fail_status, {"message": f"{self.fail_status} error"})
        if path == f"/projects/{PROJECT}":
            return self._response(200, {"id": PROJECT_ID})
        if path.startswith("/projects/") and path.endswith("/SUZ05_BM_Boot_Manager-Impl"):
            return self._response(200, {"id": BM_PROJECT_ID})
        if path.startswith("/projects/") and path.endswith("/SUZ05_FBL_Flash_Boot_Loader-Impl"):
            return self._response(200, {"id": FBL_PROJECT_ID})
        if path.startswith("/projects/") and path.endswith("/SUZ05_HPS_Production_Security-Impl"):
            return self._response(200, {"id": HPS_PROJECT_ID})
        for pid, job_id, name, files in (
            (BM_PROJECT_ID, BM_JOB, "build",
             {f"out/bin/{BM_BIN}": b"B", "out/bin/Radar_SUZ05_Gen7_BM.elf": b"E"}),
            (FBL_PROJECT_ID, FBL_JOB, "build", {f"out/bin/{FBL_BIN}": b"F", "out/bin/Radar_SUZ05_Gen7_FBL.elf": b"E"}),
            (HPS_PROJECT_ID, HPS_JOB, "build_release", {f"out/bin/{HPS_BIN}": b"H", f"out/bin/{HPS_ELF}": b"E"}),
        ):
            if path == f"/projects/{pid}/pipelines" and "sha" in (params or {}):
                return self._response(200, [{"id": pid * 10, "ref": "development", "status": "success",
                                             "sha": params["sha"], "created_at": "2026-11-09T10:00:00Z"}])
            if path == f"/projects/{pid}/pipelines/{pid * 10}/jobs":
                return self._response(200, [{"id": job_id, "name": name, "stage": "build",
                                             "status": self.job_status.get(name, "success"),
                                             "finished_at": "2026-11-09T10:05:00Z", "artifacts": [{"file_type": "archive"}]}])
            if path == f"/projects/{pid}/jobs/{job_id}/artifacts":
                return self._stream(url, zip_of(files))
        full = FAKE_COMMIT_SHA
        if path == f"/projects/{PROJECT_ID}/repository/commits/{full}/refs" or (
            path.startswith(f"/projects/{PROJECT_ID}/repository/commits/") and path.endswith("/refs")
            and full.startswith(path.split("/")[-2])
        ):
            return self._response(200, [{"type": "branch", "name": "main"}, {"type": "branch", "name": "development"}])
        prefix = f"/projects/{PROJECT_ID}/repository/commits/"
        if path.startswith(prefix) and "/" not in path[len(prefix):] and len(path) - len(prefix) >= 7 \
                and full.startswith(path[len(prefix):]):
            return self._response(200, {"id": full, "short_id": full[:8], "title": FAKE_COMMIT_TITLE})
        if path == f"/projects/{PROJECT_ID}/repository/branches":
            return self._response(200, [{"name": "main"}])
        if path == f"/projects/{PROJECT_ID}/repository/tags":
            return self._response(200, [{"name": "v1.0"}])
        if path == f"/projects/{PROJECT_ID}/pipelines" and "sha" in (params or {}):
            found = [{"id": DEV_PIPELINE_ID, "ref": "main", "status": "manual", "sha": params["sha"],
                      "created_at": "2026-11-08T10:00:00Z"}]
            return self._response(200, found if self.commit_has_pipeline else [])
        if path == f"/projects/{PROJECT_ID}/pipelines/{DEV_PIPELINE_ID}/jobs":
            archive = [{"file_type": "archive"}]
            return self._response(200, [
                {"id": DEV_FFI_JOB, "name": "create_ffi_stingray_3p5mb_no_HTSM", "stage": "release",
                 "status": self.job_status.get("create_ffi_stingray_3p5mb_no_HTSM", "success"),
                 "finished_at": "2026-11-08T10:05:00Z", "artifacts": archive},
                {"id": DEV_ELF_JOB, "name": "build", "stage": "build", "status": self.job_status.get("build", "success"),
                 "finished_at": "2026-11-08T10:04:00Z", "artifacts": archive},
                {"id": 33, "name": "create_ffi_strx_3p5mb_no_HTSM", "stage": "release", "status": "skipped",
                 "artifacts": []},
                {"id": 34, "name": "create_ffi_stingray_3p5mb", "stage": "release", "status": "manual",
                 "artifacts": []},  # as on the real pipeline: only some builds run by themselves
            ])
        if path == f"/projects/{PROJECT_ID}/jobs/{DEV_FFI_JOB}/artifacts":
            return self._stream(url, zip_of({"out/FFI/RAD_SUZ05_FFI.s3": b"S0"}))
        if path == f"/projects/{PROJECT_ID}/jobs/{DEV_ELF_JOB}/artifacts":
            return self._stream(url, zip_of({"out/bin/Radar_SUZ05_Gen7.elf": b"ELF"}))
        if path == f"/projects/{PROJECT_ID}/pipelines":
            ref = (params or {}).get("ref", "main")
            return self._response(
                200,
                [{"id": PIPELINE_ID, "ref": ref, "status": "success", "sha": "abcdef1234567",
                  "created_at": "2026-10-01T10:00:00Z"}],
            )
        if path == f"/projects/{PROJECT_ID}/pipelines/{PIPELINE_ID}/jobs":
            return self._response(
                200,
                [{"id": JOB_ID, "name": "build_app", "stage": "build", "status": "success",
                  "finished_at": "2026-10-01T10:05:00Z", "artifacts": [{"file_type": "archive"}]},
                 {"id": 8, "name": "lint", "stage": "test", "status": "success", "artifacts": []}],
            )
        if path == f"/projects/{PROJECT_ID}/jobs/{JOB_ID}/artifacts":
            return self._stream(url, self.zip_bytes)
        return self._response(404, {"message": "404 Not Found"})

    def _stream(self, url: str, data: bytes) -> requests.Response:
        resp = requests.Response()
        resp.status_code = 200
        resp.url = url
        resp.headers = CaseInsensitiveDict({"Content-Length": str(len(data))})
        resp.raw = _SlowRaw(data, 4096, self.chunk_delay_s)
        return resp

    @staticmethod
    def _response(status: int, payload) -> requests.Response:
        resp = requests.Response()
        resp.status_code = status
        resp._content = json.dumps(payload).encode()
        resp.headers = CaseInsensitiveDict({"Content-Type": "application/json"})
        return resp


class SessionClientFactory:
    """`client_factory` for MainWindow: a real GitLabClient over a FakeGitLabSession."""

    def __init__(self, session: FakeGitLabSession) -> None:
        self.session = session

    def __call__(self, settings: AppSettings) -> GitLabClient:
        return GitLabClient(GITLAB_URL, TOKEN, session=self.session)


class HostWindow(QMainWindow):
    """Minimal stand-in for MainWindow's shared state, to test one mixin at a time.

    Provides exactly the host contract the mixins and the popups document: ui, settings,
    adapter, ctx, profile, log_file, _workers, _closing, _client_factory, show_error(),
    _save_settings(), plus no-op versions of the cross-mixin hooks a part under test may call.
    """

    def __init__(self, tmp: Path, adapter=None, client_factory=None) -> None:
        super().__init__()
        self.ui = Ui_MainWindow()
        self.ui.setupUi(self)
        self.settings = AppSettings(
            gitlab_url=GITLAB_URL, cache_dir=str(tmp / "cache"), profiles_dir=str(tmp / "profiles")
        )
        self.adapter = adapter
        self.ctx = DebugContext()
        self.profile = None
        self.log_file = None
        self._closing = False
        self._client_factory = client_factory
        self._pool = QThreadPool(self)
        self._workers = WorkerRegistry(self._pool, self)
        self.errors_shown: list[BaseException] = []
        self.flash_control_updates = 0
        self.settings_saved = 0
        self.flashing = False  # what flash_active() answers
        self.notified: list[str] = []
        self.checkouts: list[tuple[object, Path]] = []

    def show_error(self, exc: BaseException) -> None:
        self.errors_shown.append(exc)

    def _save_settings(self) -> None:
        self.settings_saved += 1

    # Cross-mixin hooks; the real mixin wins over these when it is in the MRO first.
    def _update_flash_controls(self) -> None:
        self.flash_control_updates += 1

    def flash_active(self) -> bool:
        return self.flashing

    # Host of PartController (MainWindow provides the same from Task 13 on).
    def loaded_artifact_folders(self) -> list[Path]:
        return [folder for part in getattr(self, "parts", {}).values() for folder in part.loaded_folders()]

    def current_build(self):
        profile = self.profile
        if profile is None or not profile.builds:
            return None
        name = self.settings.last_build.get(self.settings.last_profile, "")
        return profile.build(name) if name else profile.builds[0]

    def gitlab_url(self) -> str:
        profile_url = self.profile.gitlab.url if self.profile is not None else None
        return self.settings.gitlab_url_for(self.settings.last_profile, profile_url)

    def gitlab_settings(self) -> AppSettings:
        return dataclasses.replace(self.settings, gitlab_url=self.gitlab_url())

    def notify(self, text: str) -> None:
        self.notified.append(text)

    def open_checkout_for(self, part, path: Path) -> None:
        self.checkouts.append((part, path))

    # FlashMixin provides the same in MainWindow: the instance combo's currentData().
    def selected_instance(self) -> dict | None:
        data = self.ui.comboBox_instance.currentData()
        return data if isinstance(data, dict) else None

    def closeEvent(self, event) -> None:
        self._closing = True
        self._workers.cancel_all()
        if not self._workers.wait_idle(10.0):
            self._workers.abandon_running()
        if hasattr(self, "log_handler"):
            self._detach_log_panel()
        super().closeEvent(event)
