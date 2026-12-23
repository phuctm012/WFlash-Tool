"""SourceDialog: the Choose… popup of one part (spec 2026-12-21, 3.2).

Ruling R7: the host is HostWindow + PartRowsMixin + SourceDialogMixin; MainWindow is composed in
Task 13. GitLab is the real GitLabClient over FakeGitLabSession.
"""
import json
import subprocess
import threading
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialogButtonBox

from tests.gui_stubs import (
    DEV_PIPELINE_ID,
    FAKE_COMMIT_SHA,
    FAKE_COMMIT_TITLE,
    GITLAB_URL,
    PROJECT,
    PROJECT_ID,
    FakeGitLabSession,
    HostWindow,
    SessionClientFactory,
)
from wflash.core.fake_adapter import INSTANCE_ID, FakeWinIDEAAdapter
from wflash.core.profile import load_profile
from wflash.gui import source_dialog
from wflash.gui.part_controller import COMMIT, LOCAL, MANUAL, NOT_SET
from wflash.gui.part_rows import SOURCE, PartRowsMixin
from wflash.gui.source_dialog import WORKER_PREFIX, SourceDialogMixin

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[1]
PROFILE_FILE = "suz05.yaml"
URL = f"{GITLAB_URL}/group"
CAL_NAME = "RAD_SUZ05_CAL_T008_X.sre"
FFI_JOB = "create_ffi_stingray_3p5mb_no_HTSM"


class RefSession(FakeGitLabSession):
    """The pipelines of a branch are the developer pipeline, whose jobs are the FFI job and `build`."""

    def get(self, url, params=None, timeout=None, verify=None, stream=False):
        if url.endswith(f"/projects/{PROJECT_ID}/pipelines") and "ref" in (params or {}):
            self.calls.append(f"/projects/{PROJECT_ID}/pipelines?ref")
            return self._response(200, [{"id": DEV_PIPELINE_ID, "ref": params["ref"], "status": "success",
                                         "sha": FAKE_COMMIT_SHA, "created_at": "2026-11-08T10:00:00Z"}])
        return super().get(url, params, timeout, verify, stream)


class DialogWindow(SourceDialogMixin, PartRowsMixin, HostWindow):
    def __init__(self, tmp, adapter, session):
        super().__init__(tmp, adapter=adapter, client_factory=SessionClientFactory(session))
        self._init_part_rows()
        self._init_source_dialog()


def git(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "src"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.email", "t@example.com")
    git(path, "config", "user.name", "T")
    (path / "a.c").write_text("1")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "first")
    return path


@pytest.fixture
def env(tmp_path):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    text = (ROOT / "profiles" / PROFILE_FILE).read_text(encoding="utf-8")
    (profiles / PROFILE_FILE).write_text(text.replace("SUZ05_APP_Application_Software-Impl", PROJECT), encoding="utf-8")
    workspace = tmp_path / "ws" / "SAF85xx.xjrf"
    workspace.parent.mkdir()
    workspace.write_text("<xml/>")
    (workspace.parent / CAL_NAME).write_text("S0")
    return {"tmp": tmp_path, "profiles": profiles, "workspace": workspace}


def open_window(qtbot, env, session=None):
    adapter = FakeWinIDEAAdapter(workspace=str(env["workspace"]))
    window = DialogWindow(env["tmp"], adapter, session or RefSession())
    qtbot.addWidget(window)
    window.settings.profiles_dir = str(env["profiles"])
    window.settings.last_profile = PROFILE_FILE
    window.settings.gitlab_urls = {PROFILE_FILE: URL}
    window.settings.part_ticks[f"{PROFILE_FILE}#{env['workspace']}"] = json.dumps({})
    window.ui.comboBox_instance.blockSignals(True)
    window.ui.comboBox_instance.addItem(env["workspace"].name, {
        "instance_id": INSTANCE_ID, "workspace": str(env["workspace"]), "tcp_port": 5313})
    window.ui.comboBox_instance.blockSignals(False)
    window.profile = load_profile(env["profiles"] / PROFILE_FILE)
    window.configure_part_rows()
    return window


def open_dialog(qtbot, window, role):
    window.open_source_dialog(role, False)  # the Choose… button passes clicked's `checked`
    dialog = window._source_dialog
    qtbot.waitExposed(dialog)
    return dialog


def ok_button(dialog):
    return dialog.ui.buttonBox_source.button(QDialogButtonBox.StandardButton.Ok)


def source_cell(window, row):
    return window.ui.tableWidget_programFiles.item(row, SOURCE).text()


def find_commit(qtbot, dialog, text):
    dialog.ui.pushButton_choiceManual.click()
    dialog.ui.radioButton_findCommit.click()
    dialog.ui.lineEdit_commitHash.setText(text)
    dialog.ui.pushButton_findCommit.click()

    def settled():
        """The commit search itself ended: a result line or an error, not just a gap between workers.

        Clicking Manual starts a branch search that the commit search supersedes, so "no source-
        worker running" alone is briefly true between the two (flaky, final review 2026-12-21).
        """
        if dialog.busy():
            return False
        text = dialog.ui.label_findResult.text()
        found = bool(text) and not text.endswith("\u2026")  # not "Looking for …" / "Reading …"
        return found or not dialog.ui.label_sourceError.isHidden()

    qtbot.waitUntil(settled, timeout=5000)


def test_gui_source_three_choices_have_equal_width(qtbot, env):
    window = open_window(qtbot, env)
    dialog = open_dialog(qtbot, window, "ffi")
    assert dialog.windowTitle() == "Choose FFI"
    buttons = [dialog.ui.pushButton_choiceCommit, dialog.ui.pushButton_choiceManual, dialog.ui.pushButton_choiceLocal]
    assert all(b.isVisible() for b in buttons)
    widths = [b.width() for b in buttons]
    assert max(widths) - min(widths) <= 1  # equal stretch; Qt gives a leftover pixel to one of them
    assert all(b.width() >= b.sizeHint().width() for b in buttons)  # the text is never cut
    assert dialog.ui.pushButton_choiceCommit.text() == "From checked-out commit"
    assert dialog.ui.stackedWidget_source.currentWidget() is dialog.ui.page_commit  # not set: commit first


def test_gui_source_cal_shows_two_choices(qtbot, env, tmp_path):
    window = open_window(qtbot, env)
    dialog = open_dialog(qtbot, window, "cal")
    assert dialog.windowTitle() == "Choose CAL"
    assert dialog.ui.pushButton_choiceCommit.text() == "Workspace"
    assert not dialog.ui.pushButton_choiceManual.isVisible()
    assert dialog.ui.pushButton_choiceLocal.isVisible()
    assert not dialog.ui.widget_build.isVisible()
    assert dialog.ui.stackedWidget_source.currentWidget() is dialog.ui.page_workspace
    assert CAL_NAME in dialog.ui.label_workspaceFile.text()
    assert dialog.ui.pushButton_choiceCommit.width() == dialog.ui.pushButton_choiceLocal.width()

    local = tmp_path / "my_cal.sre"
    local.write_text("S0")
    dialog.ui.pushButton_choiceLocal.click()
    dialog.ui.lineEdit_localFile.setText(str(local))
    ok_button(dialog).click()
    assert not dialog.isVisible()
    assert window.settings.part_modes[f"{PROFILE_FILE}#cal"] == "local"
    assert window.settings.part_local[f"{PROFILE_FILE}#cal"] == str(local)
    assert source_cell(window, 1) == "Local"

    dialog = open_dialog(qtbot, window, "cal")  # back to the workspace file
    assert dialog.ui.stackedWidget_source.currentWidget() is dialog.ui.page_local
    dialog.ui.pushButton_choiceCommit.click()
    ok_button(dialog).click()
    assert window.settings.part_modes[f"{PROFILE_FILE}#cal"] == "workspace"
    assert source_cell(window, 1) == "Workspace"


def test_gui_source_other_roles_restore_the_commit_choice(qtbot, env):
    window = open_window(qtbot, env)
    dialog = open_dialog(qtbot, window, "cal")
    dialog.reject()
    dialog = open_dialog(qtbot, window, "bm")
    assert dialog.windowTitle() == "Choose BM"
    assert dialog.ui.pushButton_choiceCommit.text() == "From checked-out commit"
    assert dialog.ui.pushButton_choiceManual.isVisible()
    assert not dialog.ui.widget_build.isVisible()  # only FFI chooses the build variant


def test_gui_source_ffi_shows_the_build_variant(qtbot, env, monkeypatch):
    window = open_window(qtbot, env)
    changed = []
    monkeypatch.setattr(window.parts["bm"], "on_build_changed", lambda: changed.append("bm"))
    dialog = open_dialog(qtbot, window, "ffi")
    assert dialog.ui.widget_build.isVisible()
    combo = dialog.ui.comboBox_build
    assert [combo.itemText(i) for i in range(combo.count())] == [b.name for b in window.profile.builds]
    assert combo.currentText() == "stingray_3p5mb_no_HTSM"
    combo.setCurrentIndex(1)
    assert dialog.ui.label_pipeline.text() == "job create_ffi_stingray_3p5mb, build"
    dialog.ui.lineEdit_repo.setText(str(env["tmp"]))  # From checked-out commit: the variant applies
    ok_button(dialog).click()
    assert window.settings.last_build[PROFILE_FILE] == "stingray_3p5mb"
    assert window.current_build().name == "stingray_3p5mb"
    assert changed == ["bm"]  # every part follows the build


def test_gui_source_cancel_changes_nothing(qtbot, env, tmp_path):
    window = open_window(qtbot, env)
    dialog = open_dialog(qtbot, window, "ffi")
    dialog.ui.comboBox_build.setCurrentIndex(1)
    dialog.ui.pushButton_choiceLocal.click()
    dialog.ui.lineEdit_localFile.setText(str(env["workspace"]))
    dialog.ui.buttonBox_source.button(QDialogButtonBox.StandardButton.Cancel).click()
    assert window.parts["ffi"].source == NOT_SET
    assert PROFILE_FILE not in window.settings.last_build
    assert f"{PROFILE_FILE}#ffi" not in window.settings.part_modes


def test_gui_source_manual_by_short_commit_fills_the_jobs_and_sets_the_part(qtbot, env):
    window = open_window(qtbot, env)
    dialog = open_dialog(qtbot, window, "ffi")
    find_commit(qtbot, dialog, FAKE_COMMIT_SHA[:8])
    assert dialog.ui.label_findResult.text() == f"{FAKE_COMMIT_SHA[:8]} \u00b7 {FAKE_COMMIT_TITLE} \u00b7 main, development"
    table = dialog.ui.tableWidget_jobs
    assert [table.item(r, 0).text() for r in range(table.rowCount())] == [FFI_JOB, "build"]
    assert table.item(0, 1).text() == FAKE_COMMIT_SHA[:8]
    assert ok_button(dialog).isEnabled()
    ok_button(dialog).click()
    part = window.parts["ffi"]
    assert part.source == MANUAL and part.target_commit() == FAKE_COMMIT_SHA
    assert source_cell(window, 0) == "Manual"

    dialog = open_dialog(qtbot, window, "ffi")  # opens on Manual, with the chosen commit
    assert dialog.ui.stackedWidget_source.currentWidget() is dialog.ui.page_manual
    assert dialog.ui.radioButton_findCommit.isChecked()
    assert dialog.ui.lineEdit_commitHash.text() == FAKE_COMMIT_SHA
    assert ok_button(dialog).isEnabled()  # keeping the current commit is allowed
    dialog.reject()


def test_gui_source_late_branch_list_keeps_the_commit_result(qtbot, env):
    """Manual starts the branch list; By commit then finds the commit first. The branch list
    arriving afterwards must not clear the commit's result (the flake of the final review)."""
    release = threading.Event()

    class SlowRefs(RefSession):
        def get(self, url, params=None, timeout=None, verify=None, stream=False):
            if url.endswith("/repository/branches"):
                release.wait(5)
            return super().get(url, params, timeout, verify, stream)

    window = open_window(qtbot, env, SlowRefs())
    dialog = open_dialog(qtbot, window, "ffi")
    dialog.ui.pushButton_choiceManual.click()  # starts the branch list, held by the session
    dialog.ui.radioButton_findCommit.click()
    dialog.ui.lineEdit_commitHash.setText(FAKE_COMMIT_SHA[:8])
    dialog.ui.pushButton_findCommit.click()
    expected = f"{FAKE_COMMIT_SHA[:8]} \u00b7 {FAKE_COMMIT_TITLE} \u00b7 main, development"
    qtbot.waitUntil(lambda: dialog.ui.label_findResult.text() == expected, timeout=5000)
    release.set()
    qtbot.waitUntil(lambda: not dialog.busy(), timeout=5000)
    qtbot.wait(50)
    assert dialog.ui.label_findResult.text() == expected
    assert dialog.ui.tableWidget_jobs.rowCount() == 2
    assert dialog.ui.label_sourceError.isHidden()
    assert ok_button(dialog).isEnabled()
    dialog.ui.radioButton_findRef.click()  # back to Branch / tag: the list is read again
    qtbot.waitUntil(lambda: dialog.ui.comboBox_ref.count() > 0 and not dialog.busy(), timeout=5000)
    dialog.reject()


def test_gui_source_unknown_commit_shows_the_hint_and_keeps_the_source(qtbot, env, tmp_path):
    window = open_window(qtbot, env)
    part = window.parts["ffi"]
    local = tmp_path / "ffi.s3"
    local.write_text("S0")
    part.set_local_source(str(local))
    dialog = open_dialog(qtbot, window, "ffi")
    assert dialog.ui.stackedWidget_source.currentWidget() is dialog.ui.page_local
    find_commit(qtbot, dialog, "deadbeef")
    error = dialog.ui.label_sourceError
    assert not error.isHidden()
    assert "No commit deadbeef" in error.text() and "Check the hash" in error.text()
    assert dialog.ui.tableWidget_jobs.rowCount() == 0
    assert not ok_button(dialog).isEnabled()
    dialog.reject()
    assert part.source == LOCAL and part.local_path == str(local)


def test_gui_source_commit_without_a_pipeline_is_an_error(qtbot, env):
    session = RefSession()
    session.commit_has_pipeline = False
    window = open_window(qtbot, env, session)
    dialog = open_dialog(qtbot, window, "ffi")
    find_commit(qtbot, dialog, FAKE_COMMIT_SHA[:8])
    assert "No pipeline for" in dialog.ui.label_sourceError.text()
    assert not ok_button(dialog).isEnabled()


def test_gui_source_commit_with_a_running_job_waits(qtbot, env):
    session = RefSession()
    session.job_status["build"] = "running"
    window = open_window(qtbot, env, session)
    dialog = open_dialog(qtbot, window, "ffi")
    find_commit(qtbot, dialog, FAKE_COMMIT_SHA)
    text = dialog.ui.label_findResult.text()
    assert text.startswith(f"{FAKE_COMMIT_SHA[:8]} \u00b7 {FAKE_COMMIT_TITLE}")
    assert "\u23f3" not in text and "build is running" in text  # words, no icon
    assert dialog.ui.label_sourceError.isHidden()
    assert ok_button(dialog).isEnabled()  # the part then waits for the pipeline
    ok_button(dialog).click()
    assert window.parts["ffi"].target_commit() == FAKE_COMMIT_SHA


def test_gui_source_branch_lists_only_the_part_job(qtbot, env):
    session = RefSession()
    window = open_window(qtbot, env, session)
    dialog = open_dialog(qtbot, window, "ffi")
    dialog.ui.pushButton_choiceManual.click()
    assert dialog.ui.radioButton_findRef.isChecked()
    combo = dialog.ui.comboBox_ref
    qtbot.waitUntil(lambda: combo.count() == 2 and not dialog.busy(), timeout=5000)
    assert [combo.itemText(i) for i in range(combo.count())] == ["main", "v1.0"]
    combo.setCurrentIndex(0)
    table = dialog.ui.tableWidget_jobs
    qtbot.waitUntil(lambda: table.rowCount() > 0 and not dialog.busy(), timeout=5000)
    assert [table.item(r, 0).text() for r in range(table.rowCount())] == [FFI_JOB]  # not `build`
    assert not ok_button(dialog).isEnabled()  # a job must be chosen
    table.selectRow(0)
    assert ok_button(dialog).isEnabled()
    ok_button(dialog).click()
    part = window.parts["ffi"]
    assert part.source == MANUAL and part.target_commit() == FAKE_COMMIT_SHA
    assert part.manual["ref"] == "main"


def test_gui_source_local_refuses_a_missing_file(qtbot, env, tmp_path, monkeypatch):
    window = open_window(qtbot, env)
    dialog = open_dialog(qtbot, window, "hps")
    dialog.ui.pushButton_choiceLocal.click()
    dialog.ui.lineEdit_localFile.setText(str(tmp_path / "gone.cara"))
    assert not ok_button(dialog).isEnabled()
    assert "File not found" in dialog.ui.label_sourceError.text()
    present = tmp_path / "hps.cara"
    present.write_text("H")
    monkeypatch.setattr(source_dialog.QFileDialog, "getOpenFileName", lambda *a, **k: (str(present), ""))
    dialog.ui.pushButton_browseLocal.click()
    assert dialog.ui.lineEdit_localFile.text() == str(present)
    assert ok_button(dialog).isEnabled() and dialog.ui.label_sourceError.isHidden()
    ok_button(dialog).click()
    part = window.parts["hps"]
    assert part.source == LOCAL and part.local_path == str(present)


def test_gui_source_commit_page_shows_the_part_and_checks_out_inline(qtbot, env, repo, monkeypatch):
    window = open_window(qtbot, env)
    dialog = open_dialog(qtbot, window, "ffi")
    monkeypatch.setattr(source_dialog.QFileDialog, "getExistingDirectory", lambda *a, **k: str(repo))
    dialog.ui.pushButton_browseRepo.click()
    assert dialog.ui.lineEdit_repo.text() == str(repo)
    # Browse reads the repository on the page itself: no Checkout popup any more.
    qtbot.waitUntil(lambda: not dialog.busy() and dialog.ui.tableWidget_commits.rowCount() > 0, timeout=5000)
    assert "main" in dialog.ui.label_checkoutState.text()
    ok_button(dialog).click()
    part = window.parts["ffi"]
    assert part.source == COMMIT and part.repo == str(repo)
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                         capture_output=True, text=True).stdout.strip()

    dialog = open_dialog(qtbot, window, "ffi")
    qtbot.waitUntil(lambda: dialog.ui.label_pipeline.text().startswith("\u2713 success"), timeout=5000)
    assert dialog.ui.label_pipeline.text() == f"\u2713 success \u00b7 job {FFI_JOB}, build"
    assert dialog.ui.label_pipeline.toolTip()  # the full status
    qtbot.waitUntil(lambda: not dialog.busy() and dialog.ui.tableWidget_commits.rowCount() > 0, timeout=5000)
    assert dialog.ui.label_checkoutState.text().startswith(f"main \u00b7 {sha[:8]}")
    refreshed = []
    monkeypatch.setattr(part, "refresh_repo", lambda *a: refreshed.append(1))
    dialog.ui.tableWidget_commits.selectRow(0)  # runs at once, the popup stays
    with qtbot.waitSignal(dialog.checkout.checkedOut, timeout=5000):
        dialog.ui.pushButton_checkout.click()
    assert refreshed == [1]  # the part follows its repository's new commit
    assert dialog.isVisible()
    qtbot.waitUntil(lambda: not dialog.busy(), timeout=5000)
    dialog.reject()


def test_gui_source_checkout_of_another_repository_does_not_change_the_part(qtbot, env, repo, monkeypatch):
    window = open_window(qtbot, env)
    dialog = open_dialog(qtbot, window, "bm")
    dialog.ui.lineEdit_repo.setText(str(repo))
    dialog.ui.lineEdit_repo.editingFinished.emit()
    qtbot.waitUntil(lambda: not dialog.busy() and dialog.ui.tableWidget_commits.rowCount() > 0, timeout=5000)
    part = window.parts["bm"]
    dialog.ui.tableWidget_commits.selectRow(0)
    with qtbot.waitSignal(dialog.checkout.checkedOut, timeout=5000):
        dialog.ui.pushButton_checkout.click()
    assert part.source != COMMIT  # the source changes only with OK
    qtbot.waitUntil(lambda: not dialog.busy(), timeout=5000)
    dialog.reject()


def test_gui_thread_source_closing_mid_request_leaves_no_worker(qtbot, env):
    session = RefSession(delay_s=0.4)
    window = open_window(qtbot, env, session)
    dialog = open_dialog(qtbot, window, "ffi")
    dialog.ui.pushButton_choiceManual.click()
    dialog.ui.radioButton_findCommit.click()
    dialog.ui.lineEdit_commitHash.setText(FAKE_COMMIT_SHA[:8])
    dialog.ui.pushButton_findCommit.click()
    assert window._workers.has_running(WORKER_PREFIX)
    dialog.reject()  # cancels, then waits with a bound while pumping events
    assert not dialog.isVisible()
    assert not window._workers.has_running(WORKER_PREFIX)
    qtbot.wait(100)  # a queued result, if any, is dropped as stale
    assert dialog.ui.tableWidget_jobs.rowCount() == 0
    assert window.parts["ffi"].source == NOT_SET


def start_slow_find(qtbot, env):
    session = RefSession(delay_s=0.2)
    window = open_window(qtbot, env, session)
    dialog = open_dialog(qtbot, window, "ffi")
    dialog.ui.pushButton_choiceManual.click()
    qtbot.waitUntil(lambda: not dialog.busy(), timeout=5000)  # the branch list of Branch / tag
    dialog.ui.radioButton_findCommit.click()
    dialog.ui.lineEdit_commitHash.setText(FAKE_COMMIT_SHA[:8])
    dialog.ui.pushButton_findCommit.click()
    assert window._workers.has_running(WORKER_PREFIX + "commit")
    return window, dialog


def test_gui_thread_source_editing_the_hash_drops_the_running_search(qtbot, env):
    window, dialog = start_slow_find(qtbot, env)
    qtbot.keyClick(dialog.ui.lineEdit_commitHash, "f")  # now another hash
    qtbot.waitUntil(lambda: not window._workers.has_running(WORKER_PREFIX), timeout=10000)
    qtbot.wait(50)
    assert dialog.ui.tableWidget_jobs.rowCount() == 0
    assert dialog.ui.label_findResult.text() == ""
    assert not ok_button(dialog).isEnabled()
    dialog.reject()


def test_gui_thread_source_switching_find_mode_drops_the_running_search(qtbot, env):
    window, dialog = start_slow_find(qtbot, env)
    dialog.ui.radioButton_findRef.click()
    qtbot.waitUntil(lambda: not window._workers.has_running(WORKER_PREFIX), timeout=10000)
    qtbot.wait(50)
    assert dialog.ui.tableWidget_jobs.rowCount() == 0
    assert not ok_button(dialog).isEnabled()  # no job row chosen on Branch / tag
    dialog.reject()


def test_gui_source_prepare_does_not_search_for_the_previous_page(qtbot, env):
    session = RefSession()
    window = open_window(qtbot, env, session)
    dialog = open_dialog(qtbot, window, "ffi")
    dialog.ui.pushButton_choiceManual.click()
    dialog.ui.radioButton_findCommit.click()  # Manual by commit: no branch list
    dialog.reject()
    before = session.count("/repository/branches")
    dialog = open_dialog(qtbot, window, "bm")  # opens on the Commit page, find mode Branch / tag
    assert dialog.ui.stackedWidget_source.currentWidget() is dialog.ui.page_commit
    assert dialog.ui.radioButton_findRef.isChecked()
    assert not dialog.busy() and session.count("/repository/branches") == before
    assert dialog.ui.label_sourceError.isHidden()
    dialog.reject()


def test_gui_source_clicking_the_current_choice_keeps_it(qtbot, env):
    """The choices are one exclusive group of their own: clicking the checked one keeps it, and
    neither the choices nor the find-mode radios uncheck each other (stress test, 2026-12-21)."""
    window = open_window(qtbot, env)
    dialog = open_dialog(qtbot, window, "ffi")
    find_commit(qtbot, dialog, FAKE_COMMIT_SHA[:8])
    ok_button(dialog).click()
    dialog = open_dialog(qtbot, window, "ffi")  # Manual, find mode By commit
    assert dialog.ui.pushButton_choiceManual.isChecked() and dialog.ui.radioButton_findCommit.isChecked()
    dialog.ui.pushButton_choiceManual.click()
    assert dialog.ui.pushButton_choiceManual.isChecked()
    assert dialog.ui.stackedWidget_source.currentWidget() is dialog.ui.page_manual
    assert dialog.ui.radioButton_findCommit.isChecked()
    dialog.reject()
    dialog = open_dialog(qtbot, window, "bm")  # not set: Commit, find mode Branch / tag
    assert dialog.ui.pushButton_choiceCommit.isChecked() and not dialog.ui.pushButton_choiceManual.isChecked()
    assert dialog.ui.radioButton_findRef.isChecked()
    dialog.ui.pushButton_choiceCommit.click()
    assert dialog.ui.pushButton_choiceCommit.isChecked()
    dialog.reject()


def test_gui_source_local_page_has_no_build_variant(qtbot, env, tmp_path):
    window = open_window(qtbot, env)
    dialog = open_dialog(qtbot, window, "ffi")
    assert dialog.ui.widget_build.isVisible()  # From checked-out commit
    dialog.ui.pushButton_choiceManual.click()
    assert dialog.ui.widget_build.isVisible()
    dialog.ui.pushButton_choiceLocal.click()
    assert not dialog.ui.widget_build.isVisible()  # the file is chosen by hand
    before = window.settings.last_build.get(PROFILE_FILE)
    local = tmp_path / "ffi.s3"
    local.write_text("S0")
    dialog.ui.lineEdit_localFile.setText(str(local))
    ok_button(dialog).click()
    assert window.settings.last_build.get(PROFILE_FILE) == before  # the saved variant is kept
    dialog = open_dialog(qtbot, window, "ffi")
    assert not dialog.ui.widget_build.isVisible()  # opens on Local
    dialog.ui.pushButton_choiceCommit.click()
    assert dialog.ui.widget_build.isVisible()


def test_gui_source_popup_is_as_tall_as_the_page_shown(qtbot, env):
    window = open_window(qtbot, env)
    dialog = open_dialog(qtbot, window, "ffi")
    tall = dialog.height()  # From checked-out commit: the checkout list
    dialog.ui.pushButton_choiceLocal.click()
    short = dialog.height()
    assert short < tall - 100  # no empty space under the file field
    dialog.ui.pushButton_choiceCommit.click()
    assert dialog.height() >= tall - 5
