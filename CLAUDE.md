# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

WFlash (v1.0) — a PySide6 desktop app that flashes **NXP SAF85xx** firmware into external QSPI NOR flash (Winbond) through **iSYSTEM winIDEA 9.21.x**, driven by the `isystem.connect` Python API. The Flash tab is a fixed list of parts (FFI, CAL, BM, FBL, HPS, then local files). Each part picks its own source (checked-out commit, a GitLab job chosen by hand, or a local file); WFlash writes the whole Winbond download list and the `App_M7` symbol list into the user's open winIDEA workspace to match the table, programs the flash, then resets and halts the target.

The approved design spec is `docs/superpowers/specs/2026-10-04-wflash-tool-design.md` and it is the authority for scope and decisions. Read it before planning anything. This file holds the standing engineering rules; where the two ever disagree, the spec wins on *what* is built and this file wins on *how* it is built — except for the amendments recorded in this file (GUI, program call, Cancel, part rows), which the user decided after the spec was written.

It is a sibling of a shipped project, **SFlash** (`.../01_STUDY/06_PYSIDE6`), which flashes the same class of ECU over CAN/UDS. The threading, Designer, testing and logging rules here are transferred from that project, where each of them exists because a specific crash or silent failure shipped first. They are facts about PySide6, not about CAN — keep them.

## Current state

The path-only flow (GitLab tab, Load from GitLab, mapping tables) passed on the user's Windows machine with a real ECU and real GitLab artifacts up to `docs/windows_test_guide.md` Vòng 23. The **part-rows design** (`docs/superpowers/specs/2026-12-21-wflash-part-rows-design.md`, walkthrough Phase 5.0) replaced it on branch `feat/part-rows`: it is implemented and tested on macOS against the fake adapter and `tests/fake_isystem.py` only. **Nothing of it has run on hardware**: the Windows round is Vòng 24, and until the user has run it, adding, removing and writing rows, `begin_program` of an added row and the `Data.UMI` root are unverified (listed in `docs/winidea_api_notes.md`, "Used by WFlash since 2026-12-21"). Also not done: `WFlash.exe` has not been built with the real adapter; development and testing use `python main.py`.

**macOS can only exercise the fake adapter and `tests/fake_isystem.py`.** Nothing about hardware can be verified here: a change to the real adapter is unverified until the user runs it on Windows, and must be reported that way.

## Rule zero: never write a winIDEA API call you have not verified

`isystem.connect` is a SWIG-generated binding shipped **with** winIDEA and versioned alongside it. Class names, method signatures and especially **option path strings** differ between releases. A guessed name fails only at runtime, only on the one Windows machine that has winIDEA and the probe — the most expensive place to find out.

So: every call in `wflash/core/winidea_adapter.py` must trace back to something the spike actually observed. Probe, then write:

```bash
python -c "import isystem.connect as ic; print(ic.getModuleVersion())"
python -c "import isystem.connect as ic; print([n for n in dir(ic) if n.startswith('C')])"
python -c "import isystem.connect as ic; help(ic.CLoaderController)"
```

Record every result in `docs/winidea_api_notes.md` — version, exact signature, what it returns, what it raises, the literal option paths. That file is the authority the adapter cites. Any real-adapter call not observed there carries a `# UNVERIFIED:` comment, and **nothing** new is claimed to work on hardware until the user has run it.

A new probe goes in `spike/NN_*.py`. It must be read-only unless it says otherwise in its docstring and asks for confirmation before writing to the flash. Testing a spike against a fake module proves only the script's own logic.

### Calls that are known to be dangerous or misleading

Each of these was learned on the real ECU. Read `docs/winidea_api_notes.md` before changing the flash path.

- **Never call `CUMIController.write(index, mode)`, `erase` or `flush`.** With two enabled rows and "Mass erase before download" on, `write` ran an erase before each file. The user reported the chip erased and the ECU dead (recovered by flashing by hand). Its docstring, "writes pre-configured files", did not reveal this: a docstring is not evidence that a call matches a menu item.
- **The UMI cache path (`write(index, wProgCache)` then `flush(index)`) was tried and dropped** (spike 17, round 15). It erases once like the Program menu, but on the user's ECU flush failed often *after* `ERASING`: `Write error`, `External reset detected - possible watchdog activity`, `Monitor did not start`, leaving the flash erased. It also keeps old content in the cache between connections. `begin_program()` stays the only program call (user decision, 2026-11-11).
- **Program only with `CSessionCtrl.begin_program()`.** Its Output matches Debug → Download: every enabled row is loaded first, then one erase and one program pass.
- **`begin_program()` does not raise when programming fails.** On `Error loading monitor` it returns normally after about 5 s instead of about 100 s, and the failure only appears in winIDEA's Output view. `RealWinIDEAAdapter._read_back` reads the flash once afterwards for this reason; never remove that read, or WFlash reports `Done` for a failed flash. It happens when flashing by hand too. Such a quick failure (`begin_program` under `QUICK_FAIL_S`, read error `Error loading monitor`) has never erased anything, so `download()` tries again (reset, core check, `begin_program`), at most `MAX_PROGRAM_ATTEMPTS` (3) per press of Flash and within the shared `MAX_CORE_RESETS` budget (user decision). A slower failure, or any other error, is never retried: the flash may be erased.
- **Never call `getOptionJSON` on a list or tree.** It broke the connection (`ICONNECT_E_ROUTING`).
- **Never call `removeDynamicOption(url, -1)`, or with any index that was not checked against the list size.** Index `-1` removes **every** row of the list (Round 22: `Not a container` for a URL with `[i]`, so the `(url, index)` form is the only one). The adapter refuses an index outside `0..size-1` before it reaches winIDEA, and WFlash removes rows from the highest index down.
- **Never call `commitOptions`.** It is deprecated and "terminates debugging session in most cases" (Round 22). WFlash edits lists with `addDynamicOption`, `removeDynamicOption` and `setOption`, reads them back, and leaves saving the workspace to the user.
- **A row added with `addDynamicOption` is ticked by default** (`Enabled 'true'`, `Load 'true'`), so WFlash sets the tick **before** the path; a new row with an empty path would otherwise be programmed.
- `umi.read` needs a presized vector (`ic.ByteVector(n)`), costs about 4.4 s per call whatever the size, and loads a monitor into the target, so it is not a passive read. Compare samples, never a whole image.
- After reset, check `isStopped()`, not `isHalted()`, which stays 0.
- **`isStopped()` of the default core cannot see the failing state.** Programming fails silently whenever a core in the Session Explorer is `NOT ACCESSIBLE` (A53, BBE32EP seen), while M7_0 still reports stopped. `_prepare_cores` reads `CSessionCtrl.get_status()` **first** and programs at once when no core is in that state; otherwise it resets and reads again, at most `MAX_CORE_RESETS` (10) resets in all per press of Flash, then refuses to program (spike 16, user decisions). A retry after a quick failure, and unreadable states, start with a reset. RUN, STOP and IDLE are fine. **Exception, right after power on** (round 16, user decision 2026-11-12): M7_0 and M7_RFE STOP with A53, SPT and BBE32EP NOT ACCESSIBLE (every core STOP or NOT ACCESSIBLE, none RUN) is programmed at once, without a reset. Debug → Download by hand always works there, while WFlash's `debug.reset()` started the firmware (M7_RFE, A53, BBE32EP RUN), `begin_program` failed with `Error loading monitor`, and no further reset cleared it (`just_powered_on`). Round 17: three flashes after a power cycle, all on the first try. **M7_0 and M7_RFE both STOP** (user decision 2026-12-23) is also programmed at once, whatever the other cores show, without a power cycle or a reset (`ready_to_program`; round 9's passing flash had that state, every failing one M7_RFE RUN). Not yet observed on the ECU through WFlash. A retry after a quick failure still power-cycles or resets first.

Two specific hazards in the environment diagnostics:
- **`isystem.connect`'s version may differ from winIDEA's.** The user's working setup is 9.26.11 against winIDEA 9.21.408. Decision: log a warning, do not block. winIDEA's own Python has 9.21.408.1, and no wheel to install.
- **Interpreter bitness must match winIDEA's.** In SFlash the single most expensive field failure was a native library that would not load, and the framework's own error message hid the reason (a 32-bit DLL under a 64-bit host). Expect the same shape of failure here and report the *root* cause, keeping the original exception as `__cause__`.

## Commands

The plan's Global Constraints fix these; don't improvise alternatives.

```bash
# macOS dev environment — the venv lives OUTSIDE OneDrive on purpose, so OneDrive
# does not try to sync thousands of site-packages files.
# On Windows the user works in a conda (Miniforge) env; see docs/windows_test_guide.md.
/Users/tranminhphuc/miniforge3/bin/python3.13 -m venv ~/.venvs/wflash
~/.venvs/wflash/bin/pip install -e ".[dev]"
# Deps: PySide6, requests, pydantic v2, PyYAML, keyring, truststore,
#       pytest, pytest-qt, responses, PyInstaller.
# isystem.connect does NOT come from PyPI — on Windows install it from the
# winIDEA 9.21 installation directory so its version matches winIDEA's.

# Run the app (run every command from the repo root)
~/.venvs/wflash/bin/python main.py --adapter fake   # same as: python -m wflash --adapter fake
python main.py                                      # Windows with winIDEA: real adapter is the default

# Tests
~/.venvs/wflash/bin/pytest -q
~/.venvs/wflash/bin/pytest tests/test_flash_workflow.py -v
~/.venvs/wflash/bin/pytest -k thread -v        # worker lifecycle — never skip
~/.venvs/wflash/bin/pytest -k "not gui" -q     # core only

# Headless end-to-end stress test (see .claude/skills/stress-test)
~/.venvs/wflash/bin/python tools/stress_test.py

# Spikes — Windows only, need winIDEA and the workspace open; run from spike/, see spike/README.md
python 01_connect.py
```

`tests/conftest.py` sets `QT_QPA_PLATFORM=offscreen`, so GUI tests need no display. No linter/formatter is configured — don't invent lint commands.

## Conventions fixed by the plan

- **Python >= 3.11.** macOS dev interpreter: `/Users/tranminhphuc/miniforge3/bin/python3.13`. The system `python3` on this machine is an Xcode licence stub and errors out — never use it.
- **GUI text is English; documentation** (README, `spike/README.md`, `docs/walkthrough.md`) **is Vietnamese.**
- **Logging** goes through `get_logger("<module>")` -> `logging.getLogger("wflash.<module>")`. Every handler uses `RedactingFormatter`; a GitLab token is never written unmasked anywhere.
- **Every business error inherits `WFlashError` and carries a `hint`** attribute — that hint is what the GUI shows the user, so write it as advice, not as a restatement of the error.
- **`wflash/core/**` must not import PySide6.** Only the real adapter (Plan 2) and `spike/` may import `isystem.connect`.
- **Commits in this repo end with the trailer** `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` (passed as a second `-m`).
- Don't commit a mode change on the pre-existing `README.md` unless the task is about the README.


## Rules

- **GUI changes go in the `.ui` file first (`main_window.ui`, `source_dialog.ui`), `.py` code second.** If a change can be expressed as a widget/layout/property in the `.ui` XML, make it there and regenerate with `pyside6-uic` — never hand-build the equivalent widget in Python, and never hand-edit `ui_*.py`. Fall back to Python-side construction only for what Designer genuinely can't express (logic-driven content, e.g. the part rows of the two tables and the job table of the Choose… popup).
- **Name every widget and layout in the `.ui` meaningfully — never Designer's auto-numbered defaults** (`verticalLayout_2`, `label_5`). Use names that say what the thing is or where it lives: `verticalLayout_gitlabBrowser`, `tableWidget_mapping`, `horizontalLayout_flashButtons`. Before renaming an existing one, grep `wflash/gui/*.py` for `self.ui.<name>` — some layouts get widgets added at runtime.
- **Before ending a session that touched the app, run the full test suite and confirm the app still launches** (`~/.venvs/wflash/bin/python main.py --adapter fake`). If anything worker- or thread-related changed, run `pytest -k thread` explicitly. A green run is not optional polish: SFlash shipped a real `QThread: Destroyed while thread is still running` crash precisely because that path was only exercised by hand.
- **Before pushing a whole session's changes, stress test first.** Run (1) the full suite, (2) the threading tests explicitly even if untouched, (3) `python tools/stress_test.py`. It drives the real app headlessly against the fake adapter through many chained actions in one process and fails on Qt threading warnings as well as its own checkpoints. If it all passes, push without asking again. If anything fails, **stop and report — do not push on your own judgment.**
- **Before asking the user to run anything that writes to the flash,** say so plainly, say what evidence supports it and what happens if it goes wrong, and give the way to recover (Debug → Download by hand). Never call a step "read only" without checking that it does not touch the target.
- **Before implementing a newly requested feature, briefly check that it fits** this app's purpose and the spec's explicit non-goals (spec §1: no flash-loader configuration, no launching winIDEA, no winIDEA other than 9.21.x; the "no local file selection" non-goal was lifted on 2026-12-21). The user decided mass erase stays a workspace setting, with no checkbox in WFlash, and removed Package Registry: firmware comes from CI artifacts or local files. WFlash never touches a flash-device option other than the file lists. If it clearly fits, implement it in the same turn. If the fit is questionable — or it is something the spec deliberately excluded — lay out the concern and wait for a decision.
- **Keep `docs/walkthrough.md` up to date as you go** — a new `## Phase X.Y` entry for every notable change, in Vietnamese, following that file's existing format (intro paragraph, `### Thay đổi` with bolded file names, `### Đã kiểm tra` with what was actually verified). Not just at the end, not skipped. Backfilling from git history loses the reasoning, which is the only part worth keeping.

## Architecture

### Layering and the one import rule that matters

Package layout: `wflash/core/` (no Qt at all), `wflash/gui/`, `profiles/`, `spike/`, `tests/`, plus `pyproject.toml`, `wflash.spec` and `scripts/build_windows.bat`. The entry points are `wflash/main.py` and `wflash/__main__.py` (`python -m wflash`).

- **`wflash/core/` must never import from `wflash/gui/`, and must never import Qt.** This is what makes the whole workflow testable headlessly with `FakeWinIDEAAdapter` and no display. The GUI observes the workflow through the callbacks and `CancelToken` that `gui/workers.py` turns into Qt signals — the direction of dependency never reverses.
- **Only `wflash/core/winidea_adapter.py` imports `isystem.connect`**, and it imports it **lazily, inside the adapter's methods** — never at module scope. That is what lets the app, the tests and the stress test run on macOS where the module does not exist. (SFlash's `vector_can.py` does the same with `python-can`.)
- The GUI never calls GitLab or winIDEA directly; every such call goes through `core/` on a worker thread.

### The adapter boundary is the load-bearing decision — build the fake first

`WinIDEAAdapter` is a `Protocol` (spec §4) with two implementations: `RealWinIDEAAdapter` and `FakeWinIDEAAdapter`. A new adapter method goes in the Protocol and the **fake** first, then the real one. `tests/fake_isystem.py` stands in for `isystem.connect` so the real adapter's logic can be tested on macOS; it is built from observed behaviour, and it raises if `umi.write`, `erase`, `flush` or `getOptionJSON` is called. When hardware behaves differently, change it to match the observation first. Its limits are real: spike 09's empty vector passed on a stand-in and failed on the ECU, and no stand-in predicted the silent `begin_program` failure.

The fake is not a stub that returns success. Every failure the real probe can produce must be reachable in simulation, because that is the only place the error handling gets tested: no instance found, a missing flash device or application, a list write failing half way (`write_list`), `add_item` or `remove_item` refused, a read-back that differs (`readback`), download failing at N%, a download that never finishes (timeout), a cancel mid-download, a connection dropped, reset failing. Target state is that `flash_workflow`'s every branch — including the "winIDEA keeps what was written" paths — is covered against the fake.

### Part rows: WFlash writes the whole file lists, keeps a backup, never rolls back

User decision of 2026-12-21 (spec `docs/superpowers/specs/2026-12-21-wflash-part-rows-design.md`), which **replaces the old Approach A** (change only paths, never create entries, always roll back). The workspace is still the user's, so the design stays careful, but the rules changed:

| Old rule | Now |
|---|---|
| Only change paths; never create or delete an entry | WFlash creates, removes and orders the rows of the Winbond **Download Files** list and the **`App_M7` Symbol Files** list, to match the table. Nothing else in the workspace is touched (device, verify, mass erase and every other option; `App_BBE` and `App_A53` symbols stay as they are) |
| Match entries by name (`winidea_entry`, `winidea_app`) | Gone. The profile has an ordered `parts` list; rows are written **by position** |
| Roll back on any failure | **No rollback.** A failure leaves winIDEA with what WFlash wrote; `KEPT_HINT` says so and names the recovery (fix and Flash again, Debug → Download by hand, or Tools → Restore winIDEA files…) |
| No local files | A part can use a **Local** file, and the user can add local program and symbol rows |
| Tab GitLab, Advanced Debug, Load from GitLab | Gone. The source of each part is chosen in the Choose… popup; the tick of a row replaces Advanced Debug |

How it is written (`core/winidea_files.py`, `core/flash_workflow.py`; every call is in the fake first):

1. `core/file_list.py` builds the target list from the table and checks it before anything is written: at least one ticked program row, every ticked row has an existing file, every ticked `.bin` has an offset, no part still loading or failed. Wrong means an error and nothing written.
2. The current lists are read (6 fields per Winbond row, 69 per `App_M7` symbol file) and **backed up** (`core/backups.py`: JSON under `<download folder>/winidea_backups`, only when the list differs from what WFlash last wrote, 20 newest kept).
3. Written **by position**: rows `i < min(n, m)` are overwritten field by field (only the fields that differ), extra rows are added at the end (**tick first, then path**), surplus rows are removed from the highest index down. An added symbol row copies the other 67 fields from the first `App_M7` file of the backup.
4. The whole list is read back and compared with the target. A difference is an error and the flash does not start.
5. Then `download()`, unchanged.

Flash = write + `download()`. **Load to winIDEA** = write only; it never programs. Tools → Restore winIDEA files… writes a backup list back, programs nothing, and refuses a backup without a workspace or when winIDEA reports none; a restore that fails half way warns (`MIXED_HINT`) that winIDEA may hold a mix. `connect` still refuses when winIDEA is attached to another workspace than the selected one, since `cmgr.connect()` picks the most recent winIDEA. A failure in the optional sampled verify is also a failure with the list kept.

The device root is the first of `DEVICE_ROOTS` that resolves: `/iOPEN/UMIConfig.Devices.Devices` on workspace R_04_01_01 / winIDEA 9.21.408, `/iOPEN/Data.UMI.Devices.Devices` on DD_05_02_01 / 9.21.324 (spike 19). Writing through the `Data.UMI` root, and `begin_program` of an added row, are not observed yet.

The debug bundle dumps the download/symbol lists **before and after** the write (spec §7), and `ctx.source` lists every row with its file, tick and offset, because the first question on a user's machine is still "what did the tool change?".

### GUI: Designer-first, mixin composition (supersedes spec §4 and the plan's File Structure)

The spec's §4 and the plan's File Structure both list plain hand-written `gui/*.py` modules. The user has since chosen SFlash's UI architecture instead, so this is the decision of record:

- **`wflash/gui/main_window.ui` is the source of truth.** It has a menu bar (File, View, Tools, Help; `action_*`) and its work area is `tabWidget_main` with two tabs: **Flash** (the bench strip, the **Program Files** table and the **Symbol Files (App_M7)** table, with **+ Add local file…** and **Remove** under each) and **Setting** (profile and folders, GitLab connection, winIDEA and after-flash options, bench; every field saves at once). The Flash header (Flash, **Load to winIDEA**, progress, Step line) and the Information log stay outside the tabs. There is no GitLab tab, no Advanced Debug and no Preferences dialog. `wflash/gui/ui_main_window.py` is generated by `pyside6-uic` and never hand-edited. A change that can be expressed as a widget, layout or property belongs in the XML.
- **`MainWindow` is composed by multiple inheritance from focused mixins**, all sharing one `self.ui` and free to call each other's methods directly:

```
wflash/gui/main_window.ui        Designer, source of truth (also source_dialog.ui)
wflash/gui/ui_*.py               generated by pyside6-uic, never edited
wflash/gui/main_window.py        MainWindow(PartRowsMixin, SourceDialogMixin, FlashMixin, LogPanelMixin, MenuActionsMixin, BenchStripMixin); Setting tab
wflash/gui/part_rows.py          PartRowsMixin: Program Files and Symbol Files tables (one row per part, then local rows), ticks, offsets, Not set / orange offset / not found, the "not loaded into winIDEA yet" note
wflash/gui/part_controller.py    PartController(QObject), one per part (ffi, bm, fbl, hps; CAL has none): repo, checkout, From commit / Manual / Local, pipeline wait, program and symbol artifact
wflash/gui/source_dialog.py      SourceDialogMixin + the modal Choose… popup (source_dialog.ui): From checked-out commit / Manual (by branch or tag, or by commit hash) / Local; CAL: Workspace / Local. The three choices are in their own QButtonGroup (buttonGroup_sourceChoice). Build variant is hidden on Local. The popup takes the height of the page shown
wflash/gui/checkout_panel.py     CheckoutPanel(QObject): the checkout list inside the From checked-out commit page (branch, Fetch, commits, Checkout / Pull changes); worker prefix "checkout-". There is no Checkout popup since 2026-12-23
wflash/gui/log_panel.py          mixin + QtLogHandler; shows INFO and above, no level filter (the log file keeps DEBUG)
wflash/gui/flash_mixin.py        mixin: Flash / Load to winIDEA / Cancel, step state, post-flash, Cancel lock, side progress, flash history row
wflash/gui/menu_actions.py       mixin: menu bar actions, Tools workers ("tools-", including Restore), notifications (tray + taskbar)
wflash/gui/bench_strip.py        mixin: bench strip on the Flash tab (two toggle buttons, Power and JTAG: green on, red off, grey unknown; USB relay read-back)
wflash/gui/workers.py            Worker / WorkerRegistry on QThreadPool
wflash/gui/theme.py, style.py    Teal light/dark tokens; resources/style*.qss must use the same colours

wflash/core/file_list.py         Row / State / target list and the checks of spec 4.1 (no Qt, no winIDEA)
wflash/core/winidea_files.py     write_file_list / check_written / symbol_template / snapshot: the positional write and the read-back
wflash/core/backups.py           BackupStore: winidea_backups JSON, 20 newest, last-written record per workspace
wflash/core/xjrf.py              reads the workspace .xjrf (the symbol fields to copy, the .sre next to it)
```

Dynamic content stays in Python — the part rows, log lines, the job table of the popup. That is the legitimate exception, not a loophole for building static layout in code.

The redesign spec is `docs/superpowers/specs/2026-10-04-wflash-ui-redesign-design.md`; the Setting tab and menu bar come from `docs/superpowers/specs/2026-11-09-wflash-gitlab-tab-design.md` (its GitLab tab is gone); the Flash tab, the Choose… popup and the file lists come from `docs/superpowers/specs/2026-12-21-wflash-part-rows-design.md`. Spec §4 of the original design still shows the old list.

### Part flow: parts, sources, source repo and checkout

The profile (`profiles/suz05.yaml`) lists the parts in table order: **FFI, CAL, BM, FBL, HPS**, then the user's local rows. No reordering. Each part but CAL (it has no project) has its own GitLab project and repository and picks its source in the **Choose…** popup: **From checked-out commit** loads by itself (on repo change, Reload, window activation, startup) and waits for a running pipeline (`PipelineNotReady`, poll `POLL_S`=30 s, limit 60 min), never while a flash runs; **Manual** takes a successful job either by branch or tag, or by commit hash (a short hash is resolved with `GitLabClient.get_commit`; the job list is that exact commit's pipeline, as in `firmware_fetch.find_build_jobs`) and keeps it across restarts; **Local** is a file on the PC. CAL offers **Workspace** (the `.sre` beside the `.xjrf`) or Local. Only FFI has a Build variant (its job and the App ELF follow it; BM uses one `build` job). A failed load is not retried automatically until the commit, the connection or Reload changes it. The Symbol Files row of a part follows its program row (same commit or job); a Local part has none unless the user adds an ELF. Ticks decide what is flashed (first ticks of a workspace come from winIDEA, then the saved ones); a part without a source is "Not set" and cannot be ticked; a ticked row whose file is gone shows "not found" and blocks Load and Flash. The File cell is coloured by state (tokens `file_ok`, `file_wait`, `file_none`, `file_bad`; a loading row shows its download text and percent; only ✓ and ✗ are icons, every other state is a word). The offset is editable on every row, orange when it differs from the profile (double-click or right-click to reset). Settings are scalars or `dict[str, str]` keyed `"<profile file>#<role>"` (roles `ffi`, `cal`, `bm`, `fbl`, `hps`). Flash history goes to `flash_history.csv` (`WFLASH_HISTORY_FILE` overrides it; tests and the stress test set it).

`wflash/core/bench_switch.py` drives the user's Switch Debugger box over TCP (Tools → Power-cycle ECU / Connect JTAG / Disconnect JTAG, off unless turned on in Setting). Relay **Off = power on**. The bench is chosen in Setting (`BENCHES`, user 2026-11-12): Bench 2 has ECU 0 = CH-C + relay 1, ECU 1 = CH-D + relay 2; Bench 3 and Bench 5 have CH-A / CH-B. Benches 1 and 4 power the ECU through a USB HID relay board (`wflash/core/usb_relay.py`, package `hidapi`, imported lazily; relay **ON = power on**; every switch is read back; never all on/off), JTAG still through Switch Debugger (spike 18). Address `127.11.0.1:1101`, power off 1 s and boot wait 1 s are fixed, not in the GUI. Setting holds only on/off, Bench, ECU and a Wiring line; the controls are the bench strip on the Flash tab (`frame_bench`, mockup artboards 15-16) and Tools. The strip has two toggle buttons, Power and JTAG (user 2026-12-23): green ON, red OFF, grey unknown; a press from unknown turns it on, OFF asks no confirmation, Power-cycle is only in Tools, both are off while a flash or a tools job runs. For Switch Debugger the colour is the last command sent (the box cannot report state); for the USB relay it is a real read. A change of bench or ECU forgets them. It only switches the chosen ECU's port and relay, never `Off_All` for the relays (Disconnect JTAG sends `Off_All;Sensor;_`: the box ignores `Off` of one port and connects one port at a time), never while a flash runs, and a power cycle always turns the power back on. With it on, Flash power-cycles the ECU **instead of a reset** (B1, user decision 2026-11-12): `FlashRequest.power_cycle` reaches `download(..., power_cycle=)`, which programs at once in the just-powered-on state, else power-cycles, waits up to `POWER_ON_WAIT_S` for that state, and power-cycles again before a retry; it never resets. After a power cycle, M7_0 `NOT ACCESSIBLE` stops the flash with `RECOVER_HINT` (End Session, Disconnect JTAG, power cycle, Connect JTAG, attach, check cores, flash: user decision); any other wrong state gets another power cycle, at most `MAX_POWER_CYCLES` (3) per press of Flash. Round 19 passed on the ECU, including Cancel during a power cycle and the M7_0 stop. Never during `begin_program`; a failed power cycle writes nothing. Off, the flash path is exactly as before (walkthrough Phase 4.4).

`wflash/core/source_repo.py` drives the developer's git repo through the `git` command line (`GIT_TERMINAL_PROMPT=0`, no console window on Windows). It refuses a checkout while the repo has local changes, and it **never** stashes, resets, cleans or forces: the working tree is the developer's. The one way it moves a branch: checking out `origin/<name>` when a local `<name>` exists fast-forwards it (`merge --ff-only`), and refuses before moving anything when the two have diverged (user asked to pull the newest commit). Firmware of a part in From checked-out commit mode comes from the pipeline of the repo's exact commit (`firmware_fetch.find_build_jobs`), never from another commit; local changes only warn.

### Threading model — read before touching `wflash/gui/workers.py`

Artifact download and the flash workflow both run off the GUI thread, as a `Worker` (a `QRunnable` with `autoDelete=False`) on a `QThreadPool`. Progress leaves the worker two different ways, and the distinction is the whole design: `WorkerContext` hands `core/` **plain callbacks** plus a `CancelToken`, while `WorkerSignals(QObject)` is what turns those into Qt signals for the GUI. The plan fixes that choice; this section is the part it does not specify. Every item below is a failure that actually shipped in the sibling project SFlash — the mechanisms are PySide6's, so they apply here in their `QThreadPool` form.

1. **The signal-carrying QObject must outlive the runnable, and must be owned by the main thread.** A `QRunnable` is not a `QObject`, so progress signals come from a helper (`WorkerSignals`). If the only Python reference to that helper is dropped while the worker still runs — the window closed, a panel rebuilt, a local gone out of scope — the next `emit` hits a deleted object and raises `RuntimeError: Signal source has been deleted` on a pool thread, where nothing catches it. Hold an explicit reference for the worker's whole life and clear it only from a slot that runs *after* the worker is known to be done.
2. **`setAutoDelete` and Python ownership.** `QRunnable` defaults to auto-delete: the pool destroys the C++ object as soon as `run()` returns, while Python may still hold the wrapper. The plan already chose `autoDelete=False` (Task 13), which means **Python owns the worker and the main thread disposes of it** — keep a reference until `finished` has been handled, and never touch it from a pool thread. Write that reason next to the flag. Mixing the two is how a use-after-free turns into a random segfault.
3. **Never call `QThreadPool.waitForDone()` on the GUI thread while anything still needs that event loop.** Queued signals from pool threads are delivered only when the GUI loop runs, so blocking that loop to wait for workers which are themselves emitting queued signals is the same deadlock SFlash hit with `thread.wait()` inside `closeEvent()`. Cancel first (the `CancelToken`), then wait with a bounded timeout, pumping events between attempts — and make `closeEvent()` prove it, because that path is where deadlocks live.
4. **Cancelling does not stop a signal already in flight.** A completion signal emitted before the cancel was observed is already queued and will be delivered when the loop next runs. If its slot starts further work — advancing to the next workflow step, loading an artifact, enabling Flash — that work begins *after* the user cancelled. Fix: a guard flag set **before** cancelling and checked at the top of every completion slot, which settles into the cancelled state instead of continuing. The `CancelToken` alone is not enough.
5. **Every exit path out of `run()` must undo what `run()` started** — the winIDEA session, any poller, temp directories, and above all a **half-written file list**: nothing is rolled back any more (user decision 2026-12-21), so the failure path must still disconnect, end the session, and report `KEPT_HINT` with the backup in place. Early returns are where this gets missed. In SFlash a single early return that skipped cleanup left a background thread calling into an object nothing referenced any more, surfacing minutes later as an intermittent crash in an unrelated test. It failed no assertion, which is exactly why the whole suite is always run.
6. **Worker-side code must not call `connect()`/`disconnect()`/`moveToThread()`, and must never `deleteLater()` the object it reports through.** PySide releases the GIL inside `exec()`/`processEvents()`; when Qt destroys a Python-created QObject that has connections, `~QObject` holds one of Qt's pooled signal/slot mutexes and blocks for the GIL in `disconnectNotify`, while another thread holding the GIL takes the same pooled mutex in `connect()`. That lock-order inversion showed up in SFlash as a random (~1 in 6) deadlock or SIGSEGV. Build and wire every helper QObject on the main thread, in `__init__`.
7. **Cancel and timeout must be honoured inside a blocking call wherever that is safe.** A token checked only *between* workflow steps does nothing during a step that takes time. Check it on every progress callback and let it fail through the normal error path, so the failure path still runs. **The exception is the real adapter's programming step** (user decision): `begin_program()` blocks for about 100 s and stopping mid-erase could leave an empty ECU, so `download_cancellable` is False and the GUI locks Cancel while it runs: the adapter calls `on_program(True)` right before `begin_program` (workflow `Step.PROGRAM`) and `on_program(False)` when it decides a retry (back to `Step.DOWNLOAD`). Before programming and between tries (resets, power cycles, core checks) the adapter checks the token and Cancel works (user decision 2026-11-12); a power cycle already started runs to its end, so the power always comes back on. Otherwise a timeout only logs a warning, and closing the window asks before abandoning the worker. `WorkerContext.progress` raises `CancelledError` once the token is set; the adapter swallows it there. The fake stays cancellable by default so the cancel path stays tested (`cancellable=False` or `WFLASH_FAKE_FAIL=no_cancel` matches the real one).
8. **Never connect a lambda to a signal emitted from a pool thread.** A lambda has no `QObject` thread affinity, so PySide6 cannot tell the call needs queuing and it silently runs on the worker thread. Touching a widget from there is undefined behaviour that usually looks like a cosmetic glitch — until it doesn't.

If this ever moves from `QThreadPool` to a `moveToThread()` QThread, two more rules apply: a slot connected to a worker's completion signal must never drop the last reference to the still-running `QThread` (that is the literal `QThread: Destroyed while thread is still running` crash), and the thread is stopped with a **direct** `thread.quit()` before `thread.wait()` — never via `worker.finished.connect(thread.quit)`, a queued connection whose `quit` can only be delivered by the very loop `wait()` is blocking.

**Headless code is a different problem with a different answer.** With no event loop, a Qt signal emitted from a thread the QObject does not live on is **queued and then never delivered** — a probe of exactly that pattern in SFlash received 0 of 3 emissions, silently, with no error. This is why `core/` reports progress through plain callbacks plus a `CancelToken` rather than Qt signals: a callback is always a direct, in-thread call, and behaves identically under `pytest`, the stress test and the GUI.



### GitLab, secrets, and what must never reach a log

- The Personal Access Token lives in `keyring` (Windows Credential Manager), never in a file in the repo, never in a profile YAML, never in a test fixture, never in a commit.
- The logging filter that replaces the PAT and the `PRIVATE-TOKEN` header with `***` (spec §7) applies to **every** sink: the log panel, the log file, and the debug bundle. Every `isystem.connect` call is logged with its arguments (always on since the GitLab-tab redesign) — that path needs the same filter.
- A test must prove the filter works on a realistic token, because the failure mode is a user cheerfully emailing a debug bundle that contains their credentials.
- Known GitLab failures get specific, actionable messages (spec §8): 401 token wrong/expired, 403 missing scope, 404 artifact expired, SSL failure → install the internal certificate in the Windows certificate store (`truststore`; no CA bundle file since 2026-11-09). "Request failed" is not an acceptable message for any of them.

### Mapping: zero or many matches is a user decision, never a guess

A part's artifact is searched with `file_matcher.find_files` and the part's pattern; the row must resolve to **exactly one** file. Zero or more than one is not an error to work around by picking the first: the row shows the problem (`✗`), cannot be ticked or blocks Load and Flash if it is, and the user chooses a Local file or another job. Manual lists only successful jobs, because a failed job can still have artifacts. Silently picking a file here means flashing the wrong binary, which is the single worst thing this tool could do.

### Instances and probes are enumerated, never hardcoded

The winIDEA instance list comes from `list_instances()`, wrapped so that any failure returns `[]` — no winIDEA, no running instance, no probe are all normal states to report, not exceptions to propagate. `getInstanceId()` returned `''` on the real machine, so the real id is the TCP port. The fake adapter always offers one synthetic instance. Read the user's selection from the combo's `currentData()` (a dict), never by parsing the display text.

### Errors are typed by layer

`GitLabError`, `ArtifactError`, `MappingError`, `WinIDEAError`, `FlashError` (spec §4/§8). The GUI shows a short message plus a hint and keeps the detail in the log. The user asked for this explicitly: binding text such as `fpcErrCode=0x39` goes to `log.error` and `__cause__`, never into the message of an exception the popup will show. `sys.excepthook` and `threading.excepthook` are installed so nothing crashes silently. Classify at the point that already knows what went wrong — never by matching on message text later.

## Reference docs

- `docs/winidea_api_notes.md` — what the `isystem.connect` probes actually returned. The authority for every real adapter call; read it first.
- `docs/windows_test_guide.md` — what the user runs on Windows, round by round (Vietnamese).
- `docs/superpowers/specs/2026-10-04-wflash-tool-design.md` — the approved design spec; the authority on scope, with the amendments in this file. It still says `python-gitlab` and `ProgramEntry`/`AppEntry`; the code uses `requests` and one `FileEntry(name, path)`.
- `docs/superpowers/specs/2026-12-21-wflash-part-rows-design.md` — the part rows, Choose… popup, Load to winIDEA, file-list writing, backup and Restore. Authority for the Flash tab; it replaces Approach A and the GitLab tab.
- `docs/superpowers/specs/2026-10-04-wflash-ui-redesign-design.md` — the GUI redesign. Its Package Registry parts were removed later at the user's request.
- `docs/superpowers/plans/` — Plan 1 (`2026-10-04-wflash-tool.md`, `-gui.md`), the redesign plan, and Plan 2 (`2026-11-07-wflash-real-adapter.md`). History of how it was built; the code is the authority now.
- `docs/walkthrough.md` — phase-by-phase development log (Vietnamese). Read it before assuming something is unimplemented.
