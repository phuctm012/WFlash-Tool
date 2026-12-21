# Part rows, source per part, WFlash manages the winIDEA file lists — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the GitLab tab, Advanced Debug and the old mapping tables with one fixed row per part (FFI, CAL, BM, FBL, HPS, then local files), a Choose… popup per row (From checked-out commit / Manual / Local), and a writer that makes winIDEA's Winbond Download Files and App_M7 Symbol Files equal to the table (add, remove, overwrite by position), with Load to winIDEA, a JSON backup before every change, Tools → Restore, and no rollback.

**Architecture:** Core gains a pure row model (`file_list.py`: rows → target `FileList`, with every check of spec 4.1), a generic list API on the adapter (`read_list` / `add_item` / `remove_item` / `set_field`, built on what spikes 20 and 21 observed), a positional writer with read-back (`winidea_files.py`), a backup store (`backups.py`) and a workflow that writes, checks, then optionally programs with the unchanged `download()`. The GUI keeps one widget-free `PartController` per GitLab part, draws the two tables in a new `PartRowsMixin`, and edits a part's source in a new `SourceDialog`. The old non-builds flow (sources, mapping tables, Load from GitLab card and popup, `flash_plan`, path-only rollback) is removed.

**Tech Stack:** Python 3.11+, PySide6 (Designer `.ui` + `pyside6-uic`), requests, pydantic v2, keyring, pytest, pytest-qt.

**Spec:** `docs/superpowers/specs/2026-12-21-wflash-part-rows-design.md` (mockup artboards 19–20). API evidence: `docs/winidea_api_notes.md` Round 22 (spike 20) and Round 23 (spike 21).

## Global Constraints

- GUI text English; documentation (walkthrough, README, Windows guide, `spike/README.md`) Vietnamese.
- `.ui` first, regenerate with `~/.venvs/wflash/bin/pyside6-uic`; never hand-edit `ui_*.py`; meaningful widget names (grep `self.ui.<name>` before renaming).
- `wflash/core/**` imports no Qt; only `winidea_adapter.py` imports `isystem.connect`, lazily.
- Every business error inherits `WFlashError` and has a `hint` written as advice; binding text goes to `log.error` / `__cause__`, never into the message.
- Never call `umi.write/erase/flush`, `getOptionJSON`, `commitOptions`; never `removeDynamicOption` with a negative index; `begin_program()` stays the only program call and `download()` is not changed.
- Every new real-adapter call not observed in Round 22/23 carries `# UNVERIFIED:` and is reported as unverified until the Windows round.
- Threading rules of `CLAUDE.md`: workers via `WorkerRegistry`, slots are bound methods, generation bumped before cancel, helper QObjects built in `__init__` on the GUI thread, nothing waits on the GUI thread without a bound.
- No rollback (user decision 2026-12-21): a failure leaves winIDEA with what WFlash wrote; the message says so and names the recovery.
- Never auto-flash. Load to winIDEA never programs.
- Settings stay `dict[str, str]` / scalar fields; per-part keys `"<profile file>#<role>"`, roles `ffi`, `cal`, `bm`, `fbl`, `hps`.
- Commit trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` (second `-m`).
- Work on a branch `feat/part-rows`. Before pushing: full suite, `pytest -k thread`, `tools/stress_test.py`.

## File map

| File | Change |
|---|---|
| `wflash/core/profile.py`, `profiles/suz05.yaml`, `tests/fixtures/saf85xx_example.yaml` | `parts:` with HPS; old `programs`/`applications`/`sources`/`debug_sources` removed in Task 14 |
| `wflash/core/file_list.py` (new) | `Row`, `State`, `DownloadRow`, `SymbolFile`, `FileList`, `build_file_list`, `block_reason`, `find_cal_files`, `find_files` |
| `wflash/core/xjrf.py` (new) | field names of a symbol file, read from the workspace XML (spike 21 parser) |
| `wflash/core/winidea_adapter.py`, `wflash/core/fake_adapter.py`, `tests/fake_isystem.py` | list API; old path/row methods removed in Task 14 |
| `wflash/core/winidea_files.py` (new) | positional writer, read-back, snapshot, restore |
| `wflash/core/backups.py` (new) | `BackupStore` (20 newest, last written state) |
| `wflash/core/flash_workflow.py`, `wflash/core/debug_bundle.py`, `wflash/core/errors.py` | file-list flash and load, no rollback, `restore_file_list` |
| `wflash/core/gitlab_client.py`, `wflash/core/firmware_fetch.py` | `get_commit`, `commit_branches`, `resolve_commit` |
| `wflash/core/settings.py` | `part_local`, `part_offsets`, `part_ticks`, `local_files`; `#app` → `#ffi` |
| `wflash/gui/main_window.ui`, `wflash/gui/source_dialog.ui` (new), `wflash/resources/style*.qss` | tables full width, Load to winIDEA, table toolbars, Restore action; GitLab tab, summary, source card, warnings removed |
| `wflash/gui/part_controller.py` | widget-free, parts `ffi`/`bm`/`fbl`/`hps`, Manual = a chosen commit |
| `wflash/gui/part_rows.py` (new) | `PartRowsMixin`: both tables, ticks, offsets, ✗, local rows, CAL, first ticks from winIDEA |
| `wflash/gui/source_dialog.py` (new) | `SourceDialog` (Choose… popup) |
| `wflash/gui/flash_mixin.py`, `wflash/gui/menu_actions.py`, `wflash/gui/main_window.py` | Flash / Load to winIDEA / Restore |
| deleted | `wflash/gui/gitlab_tab.py`, `mapping_table.py`, `gitlab_dialog.py`, `gitlab_dialog.ui`, `ui_gitlab_dialog.py`, `wflash/core/flash_plan.py`, `tests/test_gui_gitlab_tab.py`, `test_gui_mapping_table.py`, `test_gui_gitlab_dialog.py`, `test_flash_plan.py` |
| `tools/stress_test.py`, docs | Task 15–16 |

---

## Phase A — core (headless; the full suite stays green after every task)

### Task 1: Profile parts, HPS

**Files:**
- Modify: `wflash/core/profile.py`, `profiles/suz05.yaml`
- Test: `tests/test_profile.py`

**Interfaces (produces):**
- `Role = Literal["ffi", "cal", "bm", "fbl", "hps"]` for parts (the old `Role` keeps `"elf"` until Task 14; name the new one `PartRole`).
- `SymbolSpec(_Strict)`: `pattern: str` (min 1), `job: str | None = None`, `job_from: Literal["ffi_job", "elf_job", "bm_job"] | None = None`, `label: str | None = None`. Neither job field → the symbol comes from the program's artifact.
- `PartSpec(_Strict)`: `role: PartRole`, `label: str | None = None` (default `role.upper()`), `project: str | None = None`, `job: str | None = None`, `job_from: Literal["ffi_job", "elf_job", "bm_job"] | None = None`, `program: str` (pattern, min 1), `offset: int = Field(0, ge=0)`, `symbol: SymbolSpec | None = None`.
  - `display_label -> str`; `symbol_label -> str` (`symbol.label` or `display_label`).
  - `program_job(build: BuildSpec | None) -> str` and `symbol_job(build) -> str | None` (`job` if set, else `getattr(build, job_from)`; symbol without job → `program_job`). A `job_from` with `build is None` raises `ProfileError("<label> needs a build variant", hint="Choose the build variant in the FFI Choose… popup.")`.
  - `artifacts(build) -> list[tuple[str, str]]`: `[("program", program_job)]` plus `("symbol", symbol_job)` when the symbol job differs.
- `Profile.parts: list[PartSpec] = []`, `Profile.symbol_app: str = "App_M7"`, `Profile.part(role) -> PartSpec | None`.
- Validator `_consistent_parts`: roles unique; exactly one `cal` when `parts` is not empty; `cal` has no `project`/`job`/`job_from`/`symbol`; every other part has `project` and exactly one of `job`/`job_from`; any `job_from` needs `builds`.
- Keep `programs` etc. for now but make `programs` default `[]` (`min_length` dropped); `_consistent_builds` only checks when `programs` is not empty.
- `profiles/suz05.yaml`: add (keep the old blocks until Task 14):

```yaml
symbol_app: App_M7
parts:  # table order (spec 2026-12-21): FFI, CAL, BM, FBL, HPS
  - {role: ffi, project: SUZ05_APP_Application_Software-Impl, job_from: ffi_job, program: "**/RAD_SUZ05_FFI.s3", offset: 0x0,
     symbol: {label: App, job_from: elf_job, pattern: "**/Radar_SUZ05_Gen7.elf"}}
  - {role: cal, program: "*_CAL_T008_*.sre", offset: 0x0}
  - {role: bm,  project: SUZ05_BM_Boot_Manager-Impl, job_from: bm_job, program: "out/bin/FBL_M7_LIP_RfeClock_Image.bin", offset: 0x0,
     symbol: {pattern: "out/bin/Radar_SUZ05_Gen7_BM.elf"}}
  - {role: fbl, project: SUZ05_FBL_Flash_Boot_Loader-Impl, job: build, program: "out/bin/Radar_SUZ05_Gen7_FBL.bin", offset: 0xF1000,
     symbol: {pattern: "out/bin/Radar_SUZ05_Gen7_FBL.elf"}}
  - {role: hps, project: SUZ05_HPS_Production_Security-Impl, job: build_release,
     program: "out/bin/Radar_Platform_Gen7_Hps_SUZ05.cara", offset: 0x682000,
     symbol: {pattern: "out/bin/Radar_Platform_Gen7_Hps.elf"}}
```

- [ ] Tests: suz05 parts in order `ffi, cal, bm, fbl, hps`; HPS offset `0x682000`, job `build_release` for every build; FFI `artifacts(stingray_uds27_bypass)` = program `create_ffi_stingray_uds27_bypass`, symbol `build_STINGRAY_3P5MB_UDS27_BYPASS`; BM `artifacts` = one `("program", "build")`; FFI label `FFI`, symbol label `App`; rejects duplicate role, two cal, cal with project, part with both `job` and `job_from`, `job_from` without builds.
- [ ] Run (`~/.venvs/wflash/bin/pytest tests/test_profile.py -q`), see them fail; implement; green; full suite green.
- [ ] Commit `feat(core): profile parts with HPS`.

### Task 2: Row model and the checks of spec 4.1

**Files:**
- Create: `wflash/core/file_list.py`
- Modify: `wflash/core/file_matcher.py` (add `find_files`), `wflash/core/flash_plan.py` (`find_cal_files` re-exported from `file_list` until Task 14)
- Test: `tests/test_file_list.py`

**Interfaces (produces):**

```python
class State(str, Enum):
    READY = "ready"; LOADING = "loading"; WAITING = "waiting"; FAILED = "failed"; MISSING = "missing"; NOT_SET = "not_set"

@dataclass
class Row:
    key: str                     # "ffi" | "cal" | ... | "sym:ffi" | "local:<n>" | "symlocal:<n>"
    label: str                   # "FFI", "App", "Local"
    path: Path | None            # None: nothing to write for this row
    ticked: bool
    state: State
    offset: int | None = None    # program rows; None = empty cell
    default_offset: int | None = None
    commit: str = ""             # short commit for the Build column
    problem: str = ""            # tooltip / block reason when not READY

    @property
    def offset_changed(self) -> bool: ...   # default_offset is not None and offset != default_offset
    @property
    def tickable(self) -> bool: ...         # state is not NOT_SET

@dataclass(frozen=True)
class DownloadRow: path: str; enabled: bool; offset: int
@dataclass(frozen=True)
class SymbolFile: path: str; load: bool
@dataclass(frozen=True)
class FileList:
    downloads: tuple[DownloadRow, ...]
    symbols: tuple[SymbolFile, ...]

def mark_missing(rows: list[Row]) -> None    # a row with a path that is not a file -> MISSING, problem "File not found: <path>"
def block_reason(programs: list[Row], symbols: list[Row]) -> str   # "" when Load/Flash may run
def build_file_list(programs: list[Row], symbols: list[Row]) -> FileList   # MappingError(block_reason) when it is not ""
def find_cal_files(workspace_dir: Path, pattern: str) -> list[Path]          # moved from flash_plan
# file_matcher:
def find_files(root: Path, pattern: str) -> list[Path]   # match_pattern over files under root, the cache marker excluded
```

- `block_reason` order (first hit wins, text is the hint shown under Flash): no ticked program row → `"Tick at least one program file."`; a ticked row not READY → `f"{row.label}: {row.problem or 'not ready'}"`; a ticked `.bin` program with `offset is None` → `f"{row.label}: a .bin file needs an offset."`.
- `build_file_list` writes every row with a path, in table order; unticked rows keep their path with `enabled=False`/`load=False`; `offset None` → `0`.

- [ ] Tests: order kept; unticked written disabled; row without path skipped; each block reason; MISSING after the file is deleted; `offset_changed` for 0x1000 vs 0x0 and for `None` default; `find_files` ignores `.complete`.
- [ ] Fail, implement, green, commit `feat(core): part rows and the file list WFlash writes`.

### Task 3: Adapter list API (fake isystem first, then the real adapter)

**Files:**
- Modify: `tests/fake_isystem.py`, `wflash/core/winidea_adapter.py`
- Create: `wflash/core/xjrf.py`
- Test: `tests/test_real_adapter.py`, `tests/test_xjrf.py`

**Interfaces (produces):**
- In `winidea_adapter.py`: `DOWNLOADS = "downloads"`, `def symbols_of(app: str) -> str: return f"symbols:{app}"`, `DOWNLOAD_FIELDS = ("Path", "Enabled", "Offset", "OffsetSub", "Partition", "Type")` (Round 23), `TICK_FIELD = {"downloads": "Enabled", "symbols": "Load"}` and `tick_field(which) -> str`.
- Protocol additions (fake in Task 4):

```python
def list_fields(self, which: str) -> tuple[str, ...]: ...
def read_list(self, which: str) -> list[dict[str, str]]: ...
def add_item(self, which: str) -> int: ...
def remove_item(self, which: str, index: int) -> None: ...
def set_field(self, which: str, index: int, field: str, value: str) -> None: ...
```

- `xjrf.symbol_fields(workspace_file: Path, app_index: int) -> tuple[str, ...]`: parse with `xml.etree.ElementTree` exactly like spike 21 (`LIST_ITEM`, `leaves`, `items`, `ancestry`), find the `SymbolFiles/File` list whose ancestry matches `Applications.__.<app_index>`, return the union of leaf keys over its items in first-seen order, without keys containing `[` (nested lists, empty in Round 23). No file for that application → `()`. Raises `OSError` / `ET.ParseError` to the caller.
- `tests/fake_isystem.py` (`IDE` class), from Round 22:

```python
def addDynamicOption(self, url, index=-1):
    self._check()
    world.calls.append(f"addDynamicOption {url} {index}")
    if url.endswith("]"):
        raise ValueError(RMS + f"    __StringOut__: Not a container: {url}")
    assert index == -1, "WFlash only appends"
    new = _size_of(world, url)
    defaults = DOWNLOAD_DEFAULTS if url.endswith("DownloadFiles") else SYMBOL_DEFAULTS
    for field, value in defaults.items():
        world.options[f"{url}[{new}].{field}"] = value
    return new

def removeDynamicOption(self, url, index):
    self._check()
    world.calls.append(f"removeDynamicOption {url} {index}")
    if url.endswith("]"):
        raise ValueError(RMS + f"    __StringOut__: Not a container: {url}")
    assert index >= 0, "index -1 removes every item: WFlash must never pass it"
    size = _size_of(world, url)
    rows = [{k[len(f"{url}[{i}]."):]: v for k, v in world.options.items() if k.startswith(f"{url}[{i}].")} for i in range(size)]
    for k in [k for k in world.options if k.startswith(f"{url}[")]:
        del world.options[k]
    del rows[index]
    for i, row in enumerate(rows):
        for field, value in row.items():
            world.options[f"{url}[{i}].{field}"] = value
```

  with `DOWNLOAD_DEFAULTS = {"Path": "", "Enabled": "true", "Offset": "0x0", "OffsetSub": "0x0", "Partition": "0", "Type": "Auto"}` and `SYMBOL_DEFAULTS = {"Path": "", "Load": "true", "Options.Offset": "0x0", "Options.LoadSymbols": "false", "Options.LoadCode": "false", "Options.Elf.LoadCodeFrom": "Program Headers - Physical"}` (the last value is not observed for a new row: it is set so the copy of App_M7's `Virtual` is exercised). Give `default_options()` the six fields on every download row and `Load`, `Options.Elf.LoadCodeFrom` (`'Program Headers - Virtual'`) on the App_M7 file. `World.add_error` / `remove_error` inject an exception.
- Real adapter (cite the round next to each call):

```python
def _list_url(self, which: str) -> str:
    if which == DOWNLOADS:
        self._check_device()
        return self._download_files()
    app = which.split(":", 1)[1]
    return f"{APPLICATIONS}[{self._app_index(app)}].SymbolFiles.File"

def _app_index(self, app: str) -> int:      # Name until out of range, as read_symbol_rows does today
    ...raise WinIDEAError(f"The workspace has no application {app}.",
                          hint="Check Debug > Configure Session in winIDEA: the profile's symbol_app must exist.")

def list_fields(self, which):
    if which == DOWNLOADS:
        return DOWNLOAD_FIELDS                       # Round 23: exactly six fields
    workspace = Path(self._session()[2].getPath(ic.CIDEController.WORKSPACE_FILE_NAME))
    try:
        fields = xjrf.symbol_fields(workspace, self._app_index(which.split(":", 1)[1]))
    except (OSError, ET.ParseError) as exc:
        log.warning("Cannot read the symbol file fields from %s: %s", workspace, exc)
        fields = ()
    return tuple(dict.fromkeys(("Path", "Load", *fields)))

def read_list(self, which):      # getDynamicOptionSize(url) (Round 22), getOptionStr per field (Round 23);
    ...                           # a field that does not resolve on one row is left out of that row's dict

def add_item(self, which):
    url = self._list_url(which)
    size = ide.getDynamicOptionSize(url)
    index = ide.addDynamicOption(url)                # Round 22: appends, returns the new index
    if index != size: raise WinIDEAError(...)        # message names both numbers; hint: Tools > Restore winIDEA files…
    return index

def remove_item(self, which, index):
    if index < 0 or index >= size: raise WinIDEAError(f"Row {index} does not exist.")   # never -1 (removes all)
    ide.removeDynamicOption(url, index)             # Round 22: (url, index) form

def set_field(self, which, index, field, value):
    # Path/Enabled/Load: spike 14 and Round 22. Any other field: UNVERIFIED until Vòng 24.
    self._write_option(f"{self._list_url(which)}[{index}].{field}", value, f"{field} of row {index}")
```

  Every call goes through `calls_log.debug` like the existing ones; exceptions go through `self._fail(action, exc)`.
- [ ] Tests (`tests/test_real_adapter.py`, through `fake_isystem`): `read_list(DOWNLOADS)` returns six fields per row; `add_item` returns the old size and the row has the defaults; `remove_item(…, 1)` shifts rows 2.. down; `remove_item(…, -1)` raises `WinIDEAError` and `removeDynamicOption` is not called; `set_field` that stores something else raises; `symbols_of("App_M7")` resolves application 0; unknown application raises with the hint; `list_fields` with an `.xjrf` written to `tmp_path` (`world.workspace`) returns its fields, and with a missing file returns `("Path", "Load")` and logs a warning; on the `Data.UMI` root (`use_data_umi_root`) the same calls work. `tests/test_xjrf.py`: a small XML with two applications, nested list keys skipped, union order.
- [ ] Fail, implement, green, commit `feat(adapter): add, remove and write rows of the winIDEA file lists`.

### Task 4: Fake adapter list API

**Files:**
- Modify: `wflash/core/fake_adapter.py`
- Test: `tests/test_fake_adapter.py`

**Interfaces (produces):**
- `FakeWinIDEAAdapter(lists: dict[str, list[dict[str, str]]] | None = None, ...)`; default lists: downloads = one row per `self.programs` entry (`Enabled true`, `Offset 0x0`, other four defaults), `symbols:App_M7` = one row per application path with `Load true` and `Options.Elf.LoadCodeFrom 'Program Headers - Virtual'`. `self.lists` is public (tests and the stress test read it).
- `list_fields`, `read_list` (deep copies), `add_item` (defaults of `fake_isystem`, `Options.Elf.LoadCodeFrom 'Program Headers - Physical'` for symbols), `remove_item` (negative index → `AssertionError`), `set_field` with `_require_connected()` and `_call("write_list", ...)`.
- New `fail_on` names (docstring updated): `write_list` (`set_field` raises `WinIDEAError` on the third call, so a partial write is reachable), `readback` (`set_field` of `Path` stores `value + ".bad"` silently), `add_item`, `remove_item`.
- [ ] Tests: each injection; add then remove leaves the list unchanged; read_list is a copy.
- [ ] Fail, implement, green, commit `feat(fake): file lists in the fake adapter`.

### Task 5: Positional writer, read-back, snapshot, restore; backup store

**Files:**
- Create: `wflash/core/winidea_files.py`, `wflash/core/backups.py`
- Test: `tests/test_winidea_files.py`, `tests/test_backups.py`

**Interfaces (produces):**

```python
# winidea_files.py
def download_items(rows: tuple[DownloadRow, ...]) -> list[dict[str, str]]:
    return [{"Enabled": _flag(r.enabled), "Offset": f"0x{r.offset:X}", "OffsetSub": "0x0",
             "Partition": "0", "Type": "Auto", "Path": r.path} for r in rows]

def symbol_items(files: tuple[SymbolFile, ...]) -> list[dict[str, str]]:
    return [{"Load": _flag(f.load), "Path": f.path} for f in files]

def _ordered(item: dict[str, str], tick: str) -> list[str]:
    """The tick first (a new row is ticked by default, Round 22), the path last."""
    middle = [f for f in item if f not in (tick, "Path")]
    return [f for f in (tick, *middle, "Path") if f in item]

def write_items(adapter, which: str, wanted: list[dict[str, str]], template: dict[str, str] | None = None) -> None:
    current = adapter.read_list(which)
    tick = tick_field(which)
    for i in range(min(len(wanted), len(current))):
        for field in _ordered(wanted[i], tick):
            if current[i].get(field) != wanted[i][field]:
                adapter.set_field(which, i, field, wanted[i][field])
    for i in range(len(current), len(wanted)):
        index = adapter.add_item(which)
        if index != i:
            raise WinIDEAError(f"winIDEA added row {index}, WFlash expected {i}.",
                               hint="Check the list in winIDEA, or use Tools > Restore winIDEA files….")
        item = {**(template or {}), **wanted[i]}
        fresh = adapter.read_list(which)[index]
        for field in _ordered(item, tick):
            if fresh.get(field) != item[field]:
                adapter.set_field(which, index, field, item[field])
    for i in range(len(current) - 1, len(wanted) - 1, -1):   # highest index first (Round 22)
        adapter.remove_item(which, i)

def snapshot(adapter, symbol_app: str) -> dict:   # {"symbol_app", "downloads": read_list, "symbols": read_list}
def file_list_of(snap: dict) -> FileList          # parses Enabled/Load == "true", int(Offset, 16)
def symbol_template(snap: dict) -> dict[str, str] | None   # first symbol file minus Path/Load; None (and log.warning) when there is none
def write_file_list(adapter, files: FileList, symbol_app: str, template: dict[str, str] | None) -> dict
    # write downloads, then symbols; returns snapshot(adapter) read afterwards
def check_written(files: FileList, after: dict) -> None
    # WinIDEAError("winIDEA holds a different file list than WFlash wrote (download row 3: …).",
    #              hint="Nothing was programmed. Check the list in winIDEA, then Load again or use Tools > Restore winIDEA files….")
def restore_snapshot(adapter, snap: dict) -> None
    # write_items with every field of the backup for both lists, then compare read_list with snap
```

```python
# backups.py
KEEP = 20
@dataclass(frozen=True)
class Backup: path: Path; workspace: str; saved_at: str; downloads: int; symbols: int

class BackupStore:
    def __init__(self, root: Path, keep: int = KEEP) -> None          # root = <download dir>/winidea_backups
    def save_if_new(self, workspace: str, snap: dict) -> Path | None    # skipped when snap == last_written(workspace)
    def record_written(self, workspace: str, snap: dict) -> None        # <root>/last_written/<sha1(workspace.casefold())[:12]>.json
    def last_written(self, workspace: str) -> dict | None
    def list(self) -> list[Backup]                                      # newest first, unreadable files skipped with a warning
    def load(self, path: Path) -> tuple[str, dict]                      # (workspace, snapshot); ArtifactError with hint on a bad file
```

  File name `<YYYYmmdd_HHMMSS_ffffff>_<safe_segment(workspace stem)>.json`, content `{"workspace", "saved_at", "snapshot"}`, UTF-8, `indent=2`; prune to `keep` newest by name. No token or user path beyond the workspace is written.
- [ ] Tests with `FakeWinIDEAAdapter`: n < m (rows removed from the top index down: assert the order of `remove_item` calls), n = m (only differing fields written: count `write_list` calls), n > m (new rows: tick before path, template copied, `LoadCodeFrom` becomes `Virtual`); `readback` injection → `check_written` raises; partial write (`write_list`) leaves the first rows written (no rollback); restore puts every field back; `save_if_new` skips an unchanged list after `record_written`; prune keeps 20; `NamedArtifactCache(root).clear()` keeps `winidea_backups/`.
- [ ] Fail, implement, green, commit `feat(core): write the winIDEA file lists by position, back them up, restore`.

### Task 6: Workflow: Load to winIDEA, Flash without rollback, Restore

**Files:**
- Modify: `wflash/core/flash_workflow.py`, `wflash/core/debug_bundle.py`
- Test: `tests/test_flash_workflow.py`

**Interfaces (produces):**
- `Step` gains `BACKUP = "Saving the winIDEA file list"`, `WRITE = "Writing the file list to winIDEA"`, `CHECK = "Reading the file list back"`; `VALIDATE`, `SET_PATHS`, `ROLLBACK` stay until Task 14.
- `FlashRequest` gains `files: FileList | None = None`, `symbol_app: str = "App_M7"`, `program: bool = True`, `backups: BackupStore | None = None`. With `files` set, `run()` takes the new path; without, the old one (removed in Task 14).
- New path inside the connection:

```
BACKUP:  before = snapshot(adapter, app); ctx.snapshots["before"] = before
         if backups: backups.save_if_new(workspace, before)        # workspace from get_info()
         cancel.raise_if_cancelled()
WRITE:   self._written = True
         after = write_file_list(adapter, files, app, symbol_template(before))
CHECK:   ctx.snapshots["after_set"] = after; check_written(files, after)
         if backups: backups.record_written(workspace, after)
         if not req.program: return                               # Load to winIDEA ends here
         cancel.raise_if_cancelled()
DOWNLOAD/PROGRAM/VERIFY/RESET: unchanged (_download, _finish)
```

- `KEPT_HINT = "winIDEA keeps the file list WFlash wrote. Fix the cause and press Flash again, flash by hand with Debug > Download, or use Tools > Restore winIDEA files…. "` is put in front of the hint of any error raised after `self._written` became True (once). No rollback, no `Step.ROLLBACK` on this path.
- `restore_file_list(adapter, instance_id: str, workspace: str, snap: dict, on_step=None) -> None`: connect, compare `get_info()["workspace"]` with the backup's (`_same_workspace` rule of the adapter: casefold, `/` vs `\`) → `WinIDEAError("This backup belongs to <name>.", hint="Open that workspace in winIDEA, or choose another backup.")`, `restore_snapshot`, disconnect in `finally`.
- `DebugContext.snapshot_lists(label, snap)` stores the snapshot as is (the bundle dumps before and after, spec §7).
- [ ] Tests: Load writes and never calls `download`; Flash writes then downloads; download failure → hint starts with `KEPT_HINT`, `lists` still hold the new rows, no `ROLLBACK` step; failure before WRITE (connect, cancel after BACKUP) → no `KEPT_HINT`; read-back mismatch → no download; backup saved once for two Loads of the same table; restore refuses another workspace; cancel during download still runs the cancellable fake's normal error path; snapshots `before`/`after_set` in the bundle.
- [ ] Fail, implement, green (`pytest -k "not gui" -q`), commit `feat(core): load the file list into winIDEA and flash without rollback`.

### Task 7: Commit lookup for Manual → Commit

**Files:**
- Modify: `wflash/core/gitlab_client.py`, `wflash/core/firmware_fetch.py`, `tests/gui_stubs.py` (`FakeGitLabSession` answers the two new paths)
- Test: `tests/test_gitlab_client.py`, `tests/test_firmware_fetch.py`

**Interfaces (produces):**
- `Commit(id: str, short_id: str, title: str)`; `GitLabClient.get_commit(project_id, sha) -> Commit` (`GET /projects/:id/repository/commits/:sha`); `commit_branches(project_id, sha) -> list[str]` (`GET …/commits/:sha/refs?type=branch`, names only).
- `firmware_fetch.resolve_commit(client, project_id, text: str) -> tuple[Commit, list[str]]`: strips, requires 7–40 hex characters (`GitLabError("<text> is not a commit hash.", hint="Type at least 7 characters of the hash.")`); 404 → `GitLabError(f"No commit {text} in {project}.", hint="Check the hash and the project; a short hash must match exactly one commit.")`. The existing 401/403/SSL classification applies unchanged.
- [ ] Tests (`responses` / fake session): full and short hash; 404; non-hex; branches listed.
- [ ] Fail, implement, green, commit `feat(core): find a commit by hash for Manual`.

### Task 8: Settings for the part rows

**Files:**
- Modify: `wflash/core/settings.py`
- Test: `tests/test_settings.py`

**Interfaces (produces):**
- New `dict[str, str]` fields: `part_local` (`"<profile>#<role>"` → file path), `part_offsets` (`"<profile>#<role>"` → `"0x1000"`, only when it differs from the profile), `part_ticks` (`"<profile>#<workspace file>"` → JSON `{"ffi": true, "sym:ffi": true, …}`), `local_files` (`"<profile>"` → JSON `{"programs": [{"path", "ticked", "offset"}], "symbols": [{"path", "ticked"}]}`).
- `part_modes` values: `"commit" | "manual" | "local" | "workspace" | ""`.
- `part_manual` value: JSON `{"commit": sha, "ref": text, "files": {"program": {"path", "source"}, "symbol": {...}}}`; an old value without `"commit"` (shape `{role: {path, source}}`) is read by `PartController` (Task 10), not migrated here.
- `migrate()`: copy `#app` keys of `part_repos`, `part_projects`, `part_modes`, `part_manual` to `#ffi` when missing.
- Remove `advanced_debug`, `ci_project_overrides`, `ci_job_name` (an old file with them still loads: unknown keys are ignored; add that test). `source_repos` stays for `migrate()`.
- [ ] Tests, fail, implement, green, commit `feat(settings): sources, ticks, offsets and local files per part`.

---

## Phase B — GUI switch-over (Tasks 9–13 change the window together)

Tasks 9–12 each keep their own new tests and `pytest -k "not gui"` green; old GUI tests that depend on the GitLab tab or the mapping tables may fail until Task 13 deletes or rewrites them. From Task 13 on the full suite is green again. Mock up any visual change that goes beyond artboards 19–20 on the canvas first (memory: HTML mockup before GUI changes).

### Task 9: `.ui` files

**Files:**
- Modify: `wflash/gui/main_window.ui` (→ `ui_main_window.py`), `wflash/resources/style.qss`, `wflash/resources/style_dark.qss`
- Create: `wflash/gui/source_dialog.ui` (→ `ui_source_dialog.py`)
- Test: `tests/test_gui_ui_files.py`, `tests/test_gui_window_min_size.py`

**Interfaces (produces) — widget names:**
- Removed: `tab_gitlab` and everything in it (`groupBox_app/bm/fbl`, `checkBox_advancedDebug`, `widget_debugParts`, …), `frame_flashPanel` with `frame_firmwareSummary`, `frame_gitlabSource`, `label_summary*`, `pushButton_loadFromGitlab`, `frame_sourceCard`, `verticalLayout_sourceSlots`; `label_rollbackWarning`, `label_commitWarning`, `label_mappingHint`; `action_tabGitlab` (Ctrl+2 moves to `action_tabSetting`). QSS selectors of removed labels removed.
- Header: `pushButton_loadWinidea` ("Load to winIDEA") right of `pushButton_flash` in `horizontalLayout_flashHeader`.
- Flash tab (`verticalLayout_mapping` fills the tab): `horizontalLayout_programFilesHeader` = `label_programFiles`, `horizontalSpacer_programFiles`, `pushButton_addLocalProgram` ("+ Add local file…"), `pushButton_removeProgram` ("Remove"); `tableWidget_programFiles` with 7 columns `"", Part, Source, File, Build, Offset, ""`, `editTriggers` `SelectedClicked|EditKeyPressed|AnyKeyPressed`, `contextMenuPolicy` `CustomContextMenu`, single row selection; `horizontalLayout_symbolFilesHeader` = `label_symbolFiles` ("Symbol Files (App_M7)", text set in code from `symbol_app`), spacer, `pushButton_addLocalSymbol`, `pushButton_removeSymbol`; `tableWidget_symbolFiles` with 5 columns `"", Part, Follows, File, Build`, no edit triggers.
- Tools menu: `action_restoreFiles` ("Restore winIDEA files…") after `action_checkCores`.
- `source_dialog.ui` (`QDialog` `SourceDialog`, `minimumWidth` 640): `horizontalLayout_sourceChoice` with `pushButton_choiceCommit` ("From checked-out commit"), `pushButton_choiceManual` ("Manual"), `pushButton_choiceLocal` ("Local") — checkable, `autoExclusive`, horizontal policy `Expanding`, layout stretch `1,1,1`; `widget_build` (`label_buildCaption` "Build variant", `comboBox_build`); `stackedWidget_source` with `page_commit` (`lineEdit_repo`, `pushButton_browseRepo`, `label_branch`, `pushButton_checkout` "Checkout…", `label_commit`, `label_pipeline`, `label_job`), `page_manual` (`lineEdit_project`, `radioButton_findRef` "Branch / tag", `radioButton_findCommit` "Commit", `stackedWidget_find` with `page_findRef` (`comboBox_ref` editable, `pushButton_refreshRefs`) and `page_findCommit` (`lineEdit_commitHash`, `pushButton_findCommit` "Find"), `label_findResult`, `tableWidget_jobs` columns `Job, Commit, Finished`, single row selection), `page_local` (`lineEdit_localFile`, `pushButton_browseLocal`), `page_workspace` (`label_workspaceFile`); `label_sourceError` (wordWrap, hidden); `buttonBox_source` (Ok | Cancel). No note labels (user, 2026-12-21).
- [ ] Edit the XML with a scripted ElementTree change (as in the GitLab-tab plan), regenerate both `ui_*.py` with `~/.venvs/wflash/bin/pyside6-uic`, update `test_gui_ui_files.py` (names exist, no auto-numbered names, removed names absent) and the minimum-size test.
- [ ] Commit `feat(ui): part rows on the Flash tab, Choose… popup, Restore action`.

### Task 10: `PartController` without widgets; parts FFI, BM, FBL, HPS; Manual is a chosen commit

**Files:**
- Modify: `wflash/gui/part_controller.py`
- Test: `tests/test_gui_part_controller.py` (new; uses `HostWindow` from `tests/gui_stubs.py`, extended with `current_build()`, `gitlab_url()`, `gitlab_settings()`, `notify()`, `open_checkout_for()`)

**Interfaces (produces):**
- Constants: `COMMIT, MANUAL, LOCAL, NOT_SET = "commit", "manual", "local", ""`; `POLL_S = 30`, `WAIT_LIMIT_S = 3600`, `SHORT = 8` unchanged.
- `PartController(QObject)(host, spec: PartSpec)`: `role`, `label` (`spec.display_label`), signals `firmwareChanged`, `busyChanged`, `progress(object, str)`.
- State (no widgets): `source: str`, `repo: str`, `project: str` (shown; `full_project()` joins it to the GitLab group as today), `manual: dict` (`commit`, `ref`, `files`), `local_path: str`, `status: str`, `repo_state`, `loaded: dict[str, tuple[Path, FirmwareSource]]` keyed `"program"`/`"symbol"`.
- Actions (each saves its settings): `configure(profile, profile_file)`, `set_commit_source(repo: str, project: str)`, `set_manual_source(project: str, commit: str, ref: str)`, `set_local_source(path: str)`, `clear_source()`; `refresh_repo()`, `reload()`, `retry()`, `on_window_activated()`, `on_build_changed()`, `set_flashing(bool)`, `abort()`; queries `loading()`, `waiting()`, `busy()`, `stale_reason()`, `target_commit() -> str | None` (`repo_state.commit` for COMMIT, `manual["commit"]` for MANUAL).
- `jobs()` = `[job for _key, job in spec.artifacts(host.current_build())]`; `commit_key()` = `(target_commit, tuple(jobs), full_project())`; the load worker (`_load_commit`, unchanged apart from keys) runs for COMMIT and MANUAL; cache folders: FFI `build_cache_path(ref, sha, build.name, "FFI" | "ELF")`, others `debug_cache_path(role, ref, sha, job)`; ref = branch (COMMIT) or `manual["ref"] or "manual"`.
- MANUAL at start-up: files in `manual["files"]` whose folder still has the cache marker and whose source commit equals `manual["commit"]` are taken without a network call; otherwise it loads like COMMIT (and waits with ⏳ for a running pipeline). An old `part_manual` value `{role: {path, source}}` is read as `files` with `commit` from the source.
- Rows: `program_row(ticked: bool, offset: int | None) -> Row` and `symbol_row(ticked: bool) -> Row | None` (None when `spec.symbol` is None). File = the single `find_files(loaded[key], pattern)` match (zero or several → FAILED, problem `"<n> files match <pattern> in the artifact; choose Local."`). State: NOT_SET → `NOT_SET`; LOCAL → READY/MISSING (symbol row: path None, problem "—", READY but nothing written); `loading()` → LOADING; `waiting()` → WAITING; failed or `stale_reason()` → FAILED with that text; loaded → READY with `commit`.
- Threading unchanged: generation bumped before every cancel; completion slots check `_stale(key)`; loads deferred while flashing.
- [ ] Tests (fake git repo + `FakeGitLabSession`): COMMIT loads FFI program + ELF symbol from one commit; BM program and symbol from one artifact; HPS manual by commit loads `build_release`; MANUAL keeps its commit when the repository moves; MANUAL restores from cache without GitLab calls (`session.calls` empty); old `part_manual` shape restored; running pipeline → WAITING then READY; build change reloads FFI only; LOCAL row MISSING after the file is deleted; no load while flashing, deferred after; close while loading (`abort`) drops the result.
- [ ] Fail, implement, green, commit `refactor(gui): parts without widgets; manual by commit; HPS`.

### Task 11: `PartRowsMixin` — the two tables

**Files:**
- Create: `wflash/gui/part_rows.py`
- Test: `tests/test_gui_part_rows.py`

**Interfaces (produces):**
- `PartRowsMixin._init_part_rows()`: builds `self.parts = {spec.role: PartController(self, spec)}` on profile selection (old controllers `abort()`ed and kept parented to the window until it closes — never deleted while a worker may report), connects buttons, `itemChanged`, `cellDoubleClicked`, `customContextMenuRequested`.
- `rebuild_part_rows()`: redraws both tables from `program_rows()` / `symbol_rows()`; called on every part signal, tick/offset edit, add/remove, instance change, window activation (after `mark_missing`).
- `program_rows() -> list[Row]` in profile order (CAL built here: WORKSPACE → `find_cal_files(Path(instance["workspace"]).parent, pattern)`, exactly one → READY, none → FAILED "No CAL file next to the workspace.", several → FAILED "<n> CAL files next to the workspace; choose Local."; LOCAL → `part_local`), then local program rows; `symbol_rows()` = part symbol rows then local symbol rows.
- Cells: tick item (checkable, disabled when `not row.tickable`), Part, Source text (`From checked-out commit`, `Manual`, `Local`, `Next to workspace`, `Not set`), File = `path.name` with the full path as tooltip, Build = `"<commit8> ✓"` / `"⏳"` / `"⬇"` / `"✗ …"` / `"—"` / `"✗ not found"` with `problem` as tooltip, Offset (`0x…` or empty; orange background `current_theme()["log_warn"]` at low alpha and tooltip `"Profile default 0x0 · double-click to reset"` when `offset_changed`), `Choose…` button (`setCellWidget`, `partial(self.open_source_dialog, key)`, local rows open a file dialog instead).
- Offset edit: parsed with `int(text, 16)` (`0x` optional); invalid → previous value back and a warning in the log; saved in `part_offsets` (local rows in `local_files`). Double-click on a changed offset or context menu *Reset to default* → profile default.
- Ticks saved in `part_ticks["<profile>#<workspace>"]`. With no saved ticks for that workspace: defaults FFI and CAL on, the rest off, then a `tools-ticks` worker (connect, `read_list` of both lists, disconnect) ticks each row whose profile pattern's last segment matches (`fnmatch`, casefold) the file name of an enabled download row / loaded symbol file, and saves (spec 3.1). Any failure leaves the defaults and logs a warning.
- Local rows: `+ Add local file…` (`QFileDialog.getOpenFileName`, filters `*.s3 *.srec *.s19 *.sre *.mot *.bin *.cara *.hex` / `*.elf`), appended in the order added; `Remove` only for a selected local row; stored in `local_files`.
- `file_list() -> FileList` (`build_file_list`), `rows_block_reason() -> str` (`block_reason`) shown in `label_flashBlocked`; Step line gets `" · not loaded into winIDEA yet"` when `file_list()` differs from `file_list_of(BackupStore.last_written(workspace))`.
- [ ] Tests (window with the fake adapter, profile copy of `suz05.yaml`, parts given files via `take_firmwares`-style helpers or a fake session): rows FFI, CAL, BM, FBL, HPS order; Not set → tick disabled; offset edit turns orange, double-click and context menu reset; `.bin` with empty offset blocks Flash; local add/remove keeps order and survives a restart; deleted local file → `✗ not found` and Flash blocked, after window activation; CAL none/one/several; first ticks taken from the fake winIDEA lists; ticks per workspace survive a restart.
- [ ] Fail, implement, green, commit `feat(gui): Program Files and Symbol Files rows per part`.

### Task 12: `SourceDialog` — the Choose… popup

**Files:**
- Create: `wflash/gui/source_dialog.py`
- Test: `tests/test_gui_source_dialog.py`

**Interfaces (produces):**
- Built once in `MainWindow.__init__` (rule 6). `prepare(role: str)` before `open()`; title `"Choose <label>"`.
- Choices: FFI/BM/FBL/HPS → Commit / Manual / Local pages; CAL → `pushButton_choiceCommit` text `"Next to workspace"` (`page_workspace`), Manual hidden. `widget_build` visible only for FFI (`profile.builds`, saved to `settings.last_build` on OK, then `part.on_build_changed()`).
- Commit page: repository from the part; Browse… sets the field; Checkout… → `host.open_checkout_for(part, Path(repo))` (only for the repository the part already has; a new one is applied first); Branch / Commit / Pipeline / Job show the part's live state (`firmwareChanged`), Pipeline short (`"✓ success"`, `"⏳ Running"`, `"✗ <status>"`) with the full status as tooltip.
- Manual page: project (part default); Branch / tag → `list_refs` worker into `comboBox_ref`, choosing a ref → `browse_jobs(..., job_name=part.jobs()[0])` worker into `tableWidget_jobs`; Commit → `resolve_commit` then `find_commit_jobs(part.jobs())` worker; `label_findResult` = `"<short> · <title> · <branches>"`, or the not-ready text with ⏳ (OK stays allowed: the part then waits), or the error with hint (OK disabled, the part's current source unchanged). Workers named `"source-…"`, generation guard, `done()` cancels and waits bounded like `CheckoutDialog`.
- Local page: file field + Browse…; OK only when the file exists.
- OK → `set_commit_source` / `set_manual_source(project, commit, ref)` / `set_local_source` (CAL: `part_modes[...#cal]` = `workspace`/`local`, `part_local`); Cancel changes nothing. Offset is never shown here.
- [ ] Tests: three equal-width choices (same `width()` after `show()`, text not elided); CAL shows two; FFI shows Build variant; Manual by commit with a short hash fills the job table and OK sets the part (`target_commit()` full sha); unknown hash shows the hint and keeps the source; Branch / tag lists jobs of the part's job only; Local refuses a missing file; closing the dialog mid-request leaves no running `source-` worker.
- [ ] Fail, implement, green, commit `feat(gui): Choose… popup per part`.

### Task 13: Wire Flash, Load to winIDEA and Restore; remove the old window code

**Files:**
- Modify: `wflash/gui/main_window.py` (mixins `PartRowsMixin, FlashMixin, LogPanelMixin, MenuActionsMixin, BenchStripMixin`; `current_build()`, `gitlab_url()` move here from `gitlab_tab.py`; checkout dialog owned here), `wflash/gui/flash_mixin.py`, `wflash/gui/menu_actions.py`, `tests/gui_stubs.py`, `tests/fixtures/saf85xx_example.yaml` (becomes a parts profile: FFI + CAL, no builds), every GUI test listed below
- Delete: `wflash/gui/gitlab_tab.py`, `wflash/gui/mapping_table.py`, `wflash/gui/gitlab_dialog.py`, `wflash/gui/gitlab_dialog.ui`, `wflash/gui/ui_gitlab_dialog.py`, `tests/test_gui_gitlab_tab.py`, `tests/test_gui_mapping_table.py`, `tests/test_gui_gitlab_dialog.py`
- Test: `tests/test_gui_flash.py`, `tests/test_gui_main_window.py`, `tests/test_gui_close_window.py`, `tests/test_gui_restore.py` (new)

**Interfaces (produces):**
- `FlashMixin._start_write(program: bool)`: `FlashRequest(instance_id, files=self.file_list(), symbol_app=profile.symbol_app, program=program, backups=BackupStore(settings.resolved_cache_dir() / "winidea_backups"), reset/run/verify/timeout/power_cycle as today)`; `start_flash()` = `_start_write(True)`; `load_to_winidea()` = `_start_write(False)` under worker key `"flash"` (so every existing lock — Tools, bench, close — applies), with Cancel locked only during PROGRAM as today. Both buttons disabled while either runs, while any part is busy, while `rows_block_reason()` is not empty, while a `tools-` worker runs.
- Failure dialog: message + hint (the `KEPT_HINT` text when present); `label_rollbackWarning` and every `rollback_failed` branch removed from the GUI; `closeEvent` no longer special-cases rollback.
- Flash history row: per part `"<label>: <source> <commit8|file name>"` (columns unchanged; `app` column holds FFI, `app_mode` the FFI source).
- `MenuActionsMixin.restore_winidea_files()`: refuses while a flash or tool runs; lists `BackupStore.list()` in a `QInputDialog.getItem` (`"<saved_at> · <workspace name> · <n> download rows"`); a confirm `QMessageBox.question` ("Write this list into winIDEA? Nothing is programmed."); worker `"tools-restore"` → `restore_file_list`; success → log + status; failure → `show_error`.
- `changeEvent` activation: `mark_missing` + `part.on_window_activated()` for each part; never during a flash.
- Old GUI tests: `test_gui_flash.py`, `test_gui_main_window.py`, `test_gui_close_window.py`, `test_gui_window_min_size.py`, `test_gui_stubs.py` move to the parts fixture; every test of the Load from GitLab card, the source slots, the mapping combo, Advanced Debug or rollback warning is deleted, and its behaviour, where it still exists, is covered by Tasks 10–12 tests.
- [ ] Tests: Flash with FFI + CAL ticked → fake `lists` equal the table, Done; Load to winIDEA → no `download` call, Step line loses "not loaded…"; download failure → dialog hint has `KEPT_HINT`, lists keep the new rows; Restore round-trip on the fake adapter; Restore refused while flashing; close during Load waits like a flash; Cancel during write raises through the normal error path.
- [ ] Full suite green, `pytest -k thread -v` green, `python main.py --adapter fake` launches; commit `feat(gui): Flash and Load to winIDEA from the part rows; Tools > Restore`.

---

## Phase C — remove the old core flow, stress test, docs

### Task 14: Remove the old core flow

**Files:**
- Modify: `wflash/core/profile.py` (drop `SourceSpec`, `DebugSourceSpec`, `ProgramSpec`, `ApplicationSpec`, `sources`, `debug_sources`, `programs`, `applications`, `gitlab.job_filter`, `job_filter_for`, old validators; `parts` required with at least one part), `profiles/suz05.yaml` (drop the old blocks and their comments; Vietnamese comment explains `parts`), `wflash/core/flash_workflow.py` (only the file-list path; `FlashRequest.files` required; drop `mapping`, `profile`, `advanced`, `cal_file`, `_rollback*`, `Step.VALIDATE/SET_PATHS/ROLLBACK`, `ROLLBACK_FAILED_HINT`), `wflash/core/errors.py` (drop `rollback_failed`), `wflash/core/file_matcher.py` (keep `match_pattern`, `find_files`), `wflash/core/winidea_adapter.py` + `fake_adapter.py` (drop `read_programs`, `read_applications`, `set_program_path`, `set_symbol_path`, `read_program_rows`, `read_symbol_rows`, `set_program_row`, `set_symbol_row`, `FileEntry`, `ProgramRow`/`SymbolRow` imports), `wflash/core/debug_bundle.py` (drop `snapshot`, `snapshot_rows`, `mapping` → `rows`)
- Delete: `wflash/core/flash_plan.py`, `tests/test_flash_plan.py`
- Test: `tests/test_profile.py`, `tests/test_flash_workflow.py`, `tests/test_real_adapter.py`, `tests/test_fake_adapter.py`, `tests/test_file_matcher.py`, `tests/test_debug_bundle.py`

- [ ] `grep -rn "flash_plan\|MappingRow\|set_program_path\|read_programs\|rollback_failed\|debug_sources\|winidea_entry" wflash tests tools` returns nothing outside history docs.
- [ ] Real-adapter tests of the removed methods deleted; `download`, reset, cores, power-cycle, verify tests untouched and green.
- [ ] Full suite, `-k thread`; commit `refactor(core): remove the path-only flow and rollback`.

### Task 15: Stress test

**Files:** `tools/stress_test.py`, `.claude/skills/stress-test` is not edited.

- [ ] Replace sections `flash`, `rollback`, `gitlab` with: `rows` (parts by commit/manual/local through `SourceDialog`, ticks, offsets, local add/remove, Load to winIDEA then Flash, fake `lists` compared with the table every time), `failures` (every `fail_on` of Tasks 4–6: winIDEA keeps the written list, `KEPT_HINT` shown, Restore brings the backup back), `dialog` (Manual by branch and by commit, 401/403/404/connection, close mid-request). Keep `races` (cancel at 0..400 ms during Load and Flash, close mid-write, close mid-part-load), `theme`, `menu` (+ Restore), `fuzz` (random row actions, popup open/close, Load, Flash, profile/theme switches), `secrets`.
- [ ] `~/.venvs/wflash/bin/python tools/stress_test.py` PASS; commit `test(stress): part rows, Load to winIDEA, Restore`.

### Task 16: Docs and the Windows round

**Files:** `CLAUDE.md`, `README.md`, `docs/walkthrough.md`, `docs/windows_test_guide.md`, `docs/winidea_api_notes.md`, `wflash/resources/help/user_guide.html`, `docs/superpowers/specs/2026-12-21-wflash-part-rows-design.md` (status line)

- [ ] `CLAUDE.md`: Approach A section rewritten as the spec's change table (WFlash manages the Winbond and `symbol_app` lists; backup and Restore instead of rollback; local files allowed); GUI section (tabs Flash | Setting, `PartRowsMixin`, `SourceDialog`, file list); "Several sources" and the GitLab-tab paragraphs replaced by the part flow; dangerous-calls list gains `removeDynamicOption(-1)` and `commitOptions`.
- [ ] `docs/winidea_api_notes.md`: "Used by WFlash since 2026-12-21" list of the new calls, with the UNVERIFIED ones (`set_field` of symbol fields other than Path/Load, programming added rows, rows kept after save and reopen, `Data.UMI` root).
- [ ] `docs/windows_test_guide.md` Vòng 24 (Vietnamese), from spec §7: (1) on a **copy of the workspace**: Load to winIDEA, check *Hardware → Winbond* and Symbol Files, save, reopen, Tools → Restore; (2) Flash with an added row and a moved row — **writes the flash**: evidence `begin_program` programs every enabled row (Round 12–13); risk an added row not programmed or at a wrong offset; recovery Debug → Download by hand, or Restore then Flash; (3) Bench 1 (`Data.UMI`).
- [ ] User guide (English): Choose… popup, sources, ticks, offsets, local files, Load to winIDEA, Restore, no rollback.
- [ ] `docs/walkthrough.md`: `## Phase 5.0` (Vietnamese: intro, `### Thay đổi` with bold file names, `### Đã kiểm tra` with what was actually run — macOS only, hardware pending Vòng 24).
- [ ] Full suite, `-k thread`, stress test, app launches; push only when all pass (CLAUDE.md); otherwise stop and report.
- [ ] Commit `docs: part rows, Load to winIDEA, Restore; Windows round 24`.

---

## Self-review against the spec

| Spec | Task |
|---|---|
| 1.1–1.3 fixed part order, source per part, ticks, no GitLab tab / Advanced Debug | 1, 10, 11, 13 |
| 1.4 Load to winIDEA | 6, 13 |
| 1.5 overwrite the whole Winbond list | 3, 5 |
| 1.6 HPS | 1, 10 |
| 2 decisions (no reordering, Choose…, symbol follows its part, file name only, compact Build) | 11, 12 |
| 3.1 Not set, offset orange + reset, ✗ not found, first ticks from winIDEA, "not loaded yet" | 11 |
| 3.2 popup: equal choices, no notes, FFI build variant, Manual by branch/tag and by commit, Local without offset, CAL two choices | 7, 12 |
| 3.3 Setting unchanged, repo per part in the popup | 9, 12 |
| 3.4 Tools → Restore | 5, 6, 13 |
| 4.1 target list and checks | 2 |
| 4.2 positional write, tick before path, highest index first, template of 67 fields, read back | 3, 5 |
| 4.3 backup, 20 newest, only when changed | 5 |
| 4.4 Flash = write + download, no rollback, message with recovery | 6, 13 |
| 5 profile `parts` | 1, 14 |
| 6 errors, read-back mandatory, roots, UNVERIFIED | 3, 5, 16 |
| 7 tests, stress, Windows round | every task, 15, 16 |
| 8 HPS ELF in App_M7, old flow removed, Restore kept | 1, 13, 14 |
