from pathlib import Path

import pytest

from wflash.core.errors import ProfileError
from wflash.core.profile import list_profiles, load_profile

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "tests" / "fixtures" / "saf85xx_example.yaml"

MINIMAL = """
name: P
gitlab: {project: g/p}
parts:
  - {role: cal, program: "*.sre"}
"""


def write(tmp_path, text, name="p.yaml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_example_profile_loads():
    profile = load_profile(EXAMPLE)
    assert profile.name == "SAF85xx_Radar"
    assert profile.gitlab.project == "group/saf85xx-sw"
    assert [p.role for p in profile.parts] == ["ffi", "cal"]
    assert profile.post_flash.reset is True and profile.post_flash.run is False
    assert profile.timeouts.download_s == 600


def test_defaults_applied(tmp_path):
    profile = load_profile(write(tmp_path, MINIMAL))
    assert profile.builds == []
    assert profile.symbol_app == "App_M7"
    assert profile.post_flash.reset is True
    assert profile.timeouts.download_s == 600


def test_missing_parts_rejected(tmp_path):
    with pytest.raises(ProfileError, match="parts"):
        load_profile(write(tmp_path, "name: P\ngitlab: {project: g/p}\n"))


@pytest.mark.parametrize("old_key", ["targets", "sources", "programs", "applications", "winidea_entry"])
def test_keys_of_the_path_only_flow_are_rejected_with_a_hint(tmp_path, old_key):
    with pytest.raises(ProfileError) as info:
        load_profile(write(tmp_path, MINIMAL + f"{old_key}: []\n"))
    assert str(info.value) == "This profile uses the format from before 2026-12-21."
    assert info.value.hint == "Rewrite it with a parts: block; see profiles/suz05.yaml."


def test_an_old_profile_without_parts_gets_the_same_hint(tmp_path):
    old = "name: P\ngitlab: {project: g/p}\nprograms:\n  - {winidea_entry: App.s3, file_pattern: '*.s3'}\n"
    with pytest.raises(ProfileError) as info:
        load_profile(write(tmp_path, old))
    assert str(info.value) == "This profile uses the format from before 2026-12-21."
    assert "parts:" in info.value.hint


def test_unknown_key_rejected(tmp_path):
    with pytest.raises(ProfileError, match="typo_key"):
        load_profile(write(tmp_path, MINIMAL + "typo_key: 1\n"))


def test_invalid_yaml_rejected(tmp_path):
    with pytest.raises(ProfileError, match="Invalid YAML"):
        load_profile(write(tmp_path, "name: [unclosed"))


def test_non_mapping_rejected(tmp_path):
    with pytest.raises(ProfileError, match="mapping"):
        load_profile(write(tmp_path, "- a\n- b\n"))


def test_missing_file_rejected(tmp_path):
    with pytest.raises(ProfileError, match="Cannot read"):
        load_profile(tmp_path / "nope.yaml")


def test_non_utf8_file_rejected(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(ProfileError, match="Cannot read"):
        load_profile(path)


def test_list_profiles_sorted(tmp_path):
    write(tmp_path, MINIMAL, "b.yaml")
    write(tmp_path, MINIMAL, "a.yml")
    (tmp_path / "notes.txt").write_text("x")
    assert [p.name for p in list_profiles(tmp_path)] == ["a.yml", "b.yaml"]


def test_list_profiles_missing_dir(tmp_path):
    assert list_profiles(tmp_path / "missing") == []


def test_suz05_profile_declares_builds():
    profile = load_profile(ROOT / "profiles" / "suz05.yaml")
    assert {b.bm_job for b in profile.builds} == {"build"}  # one BM job for every variant (user, 2026-12-21)
    assert "strx_3p5mb_no_HTSM" not in [b.name for b in profile.builds]
    assert profile.build("stingray_uds27_bypass").elf_job == "build_STINGRAY_3P5MB_UDS27_BYPASS"
    assert profile.part("fbl").job == "build"
    assert profile.part("fbl").offset == 0xF1000
    assert len(profile.builds) == 3


def test_unknown_build_is_a_profile_error(tmp_path):
    with pytest.raises(ProfileError):
        load_profile(write(tmp_path, MINIMAL)).build("nope")


def test_suz05_profile_has_the_gitlab_url_with_its_group_and_short_project_names():
    profile = load_profile(ROOT / "profiles" / "suz05.yaml")
    assert profile.name == "SUZ05"
    assert profile.gitlab.url == "https://gitlab.hella.com/alm/projects_group/e-ad_group/e-ad_radar_cust_suz05_group"
    assert profile.gitlab.project == "SUZ05_APP_Application_Software-Impl"
    assert profile.part("bm").project == "SUZ05_BM_Boot_Manager-Impl"


def test_suz05_default_build_is_stingray_3p5mb_no_htsm():
    """The first build is selected when none was saved (user decision, 2026-11-10)."""
    profile = load_profile(Path(__file__).resolve().parents[1] / "profiles" / "suz05.yaml")
    assert profile.builds[0].name == "stingray_3p5mb_no_HTSM"


# ---- parts (spec 2026-12-21) ----

PARTS_HEAD = """
name: p
gitlab: {project: g/a}
builds:
  - {name: one, ffi_job: f, elf_job: e, bm_job: m}
parts:
"""
CAL = "  - {role: cal, program: '*.sre'}\n"
FFI = "  - {role: ffi, project: g/ffi, job_from: ffi_job, program: '**/a.s3'}\n"


def test_suz05_parts_in_table_order_with_hps():
    profile = load_profile(ROOT / "profiles" / "suz05.yaml")
    assert [p.role for p in profile.parts] == ["ffi", "cal", "bm", "fbl", "hps"]
    hps = profile.part("hps")
    assert hps.offset == 0x682000 and hps.job == "build_release"
    for build in profile.builds:
        assert hps.artifacts(build)[0] == ("program", "build_release")
    assert profile.symbol_app == "App_M7"
    assert profile.part("nope") is None


def test_suz05_ffi_and_bm_artifacts():
    profile = load_profile(ROOT / "profiles" / "suz05.yaml")
    ffi = profile.part("ffi")
    build = profile.build("stingray_uds27_bypass")
    assert ffi.artifacts(build) == [
        ("program", "create_ffi_stingray_uds27_bypass"),
        ("symbol", "build_STINGRAY_3P5MB_UDS27_BYPASS"),
    ]
    assert profile.part("bm").artifacts(build) == [("program", "build")]
    assert ffi.display_label == "FFI" and ffi.symbol_label == "App"
    assert profile.part("fbl").symbol_label == "FBL"


def test_part_job_from_needs_a_build():
    profile = load_profile(ROOT / "profiles" / "suz05.yaml")
    with pytest.raises(ProfileError, match="needs a build variant") as info:
        profile.part("ffi").program_job(None)
    assert info.value.hint == "Choose the build variant in the FFI Choose… popup."


@pytest.mark.parametrize(
    "body, message",
    [
        (CAL + CAL, "Duplicate part role"),
        (FFI + FFI + CAL, "Duplicate part role"),
        (FFI, "exactly one cal"),
        ("  - {role: cal, project: g/x, program: '*.sre'}\n", "cal"),
        (CAL + "  - {role: ffi, project: g/f, job: j, job_from: ffi_job, program: x}\n", "exactly one of"),
        (CAL + "  - {role: ffi, project: g/f, program: x}\n", "exactly one of"),
        (CAL + "  - {role: ffi, job: j, program: x}\n", "project"),
    ],
)
def test_parts_validation(tmp_path, body, message):
    with pytest.raises(ProfileError, match=message):
        load_profile(write(tmp_path, PARTS_HEAD + body))


def test_part_job_from_without_builds_rejected(tmp_path):
    text = "name: p\ngitlab: {project: g/a}\nparts:\n" + CAL + FFI
    with pytest.raises(ProfileError, match="builds"):
        load_profile(write(tmp_path, text))
