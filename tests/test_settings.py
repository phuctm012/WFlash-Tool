import json
import keyring
import pytest

from wflash.core import settings as st
from wflash.core.errors import GitLabError
from wflash.core.settings import AppSettings


def test_round_trip(tmp_path):
    path = tmp_path / "s.json"
    AppSettings(gitlab_url="https://gl", max_cached_jobs=3, verbose=True).save(path)
    loaded = AppSettings.load(path)
    assert loaded.gitlab_url == "https://gl"
    assert loaded.max_cached_jobs == 3
    assert loaded.verbose is True


def test_missing_file_gives_defaults(tmp_path):
    assert AppSettings.load(tmp_path / "missing.json") == AppSettings()


def test_corrupt_file_gives_defaults(tmp_path):
    path = tmp_path / "s.json"
    path.write_text("{not json", encoding="utf-8")
    assert AppSettings.load(path) == AppSettings()


def test_unknown_keys_ignored(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"gitlab_url": "https://gl", "old_option": 1}), encoding="utf-8")
    assert AppSettings.load(path).gitlab_url == "https://gl"


def test_resolved_dirs(tmp_path):
    assert AppSettings(cache_dir=str(tmp_path)).resolved_cache_dir() == tmp_path
    assert AppSettings().resolved_cache_dir() == st.default_cache_dir()
    bundled = AppSettings().resolved_profiles_dir()
    assert bundled == st.bundled_profiles_dir()
    assert (bundled / "suz05.yaml").is_file()


def test_token_roundtrip_via_keyring(monkeypatch):
    store = {}
    monkeypatch.setattr(keyring, "set_password", lambda s, u, p: store.__setitem__((s, u), p))
    monkeypatch.setattr(keyring, "get_password", lambda s, u: store.get((s, u)))
    st.set_token("https://gl", "glpat-1")
    assert st.get_token("https://gl") == "glpat-1"
    assert store == {(st.KEYRING_SERVICE, "https://gl"): "glpat-1"}
    assert st.get_token("") is None


def test_get_token_keyring_error_returns_none(monkeypatch):
    def boom(service, user):
        raise keyring.errors.KeyringError("locked")

    monkeypatch.setattr(keyring, "get_password", boom)
    assert st.get_token("https://gl") is None


def test_wrong_typed_values_fall_back_to_defaults(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(
        json.dumps({"max_cached_jobs": "abc", "cache_dir": 5, "verbose": 1, "gitlab_url": None, "last_profile": "p"}),
        encoding="utf-8",
    )
    loaded = AppSettings.load(path)
    assert loaded.max_cached_jobs == 10
    assert loaded.cache_dir == ""
    assert loaded.verbose is False
    assert loaded.gitlab_url == ""
    assert loaded.last_profile == "p"


def test_bool_not_accepted_as_int(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"max_cached_jobs": True}), encoding="utf-8")
    assert AppSettings.load(path).max_cached_jobs == 10


def test_set_token_keyring_error_raises_gitlab_error(monkeypatch):
    def boom(service, user, pw):
        raise keyring.errors.KeyringError("locked")

    monkeypatch.setattr(keyring, "set_password", boom)
    with pytest.raises(GitLabError) as info:
        st.set_token("https://gl", "t")
    assert "keyring" in info.value.hint


def test_overrides_default_is_not_shared_between_instances():
    a, b = AppSettings(), AppSettings()
    a.ci_project_overrides["x.yaml"] = "g/p"
    assert b.ci_project_overrides == {}


@pytest.mark.parametrize(
    "bad",
    [["saf.yaml", "group/x"], "group/x", {"saf.yaml": 5}, {"saf.yaml": None}],
)
def test_wrong_typed_overrides_fall_back_to_default(tmp_path, caplog, bad):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"ci_project_overrides": bad, "dark_mode": True}), encoding="utf-8")
    with caplog.at_level("WARNING", logger="wflash.settings"):
        loaded = AppSettings.load(path)
    assert loaded.ci_project_overrides == {}
    assert loaded.dark_mode is True
    assert "ci_project_overrides" in caplog.text and "dict[str, str]" in caplog.text


def test_wrong_typed_bool_flags_fall_back(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"verify_tls": "no", "dark_mode": 1}), encoding="utf-8")
    loaded = AppSettings.load(path)
    assert loaded.verify_tls is True and loaded.dark_mode is False


def test_new_fields_default_values():
    s = AppSettings()
    assert s.verify_tls is True and s.dark_mode is False
    assert s.ci_project_overrides == {}
    assert s.ci_job_name == ""


def test_new_fields_round_trip(tmp_path):
    path = tmp_path / "s.json"
    AppSettings(
        verify_tls=False,
        dark_mode=True,
        ci_project_overrides={"saf.yaml": "group/other"},
        ci_job_name="build_app",
    ).save(path)
    loaded = AppSettings.load(path)
    assert loaded.verify_tls is False and loaded.dark_mode is True
    assert loaded.ci_project_overrides == {"saf.yaml": "group/other"}
    assert loaded.ci_job_name == "build_app"


def test_settings_saved_by_an_older_version_with_package_fields_still_load(tmp_path):
    path = tmp_path / "s.json"
    path.write_text('{"gitlab_url": "https://gl", "package_project": "g/p", "package_name": "fw"}', encoding="utf-8")
    assert AppSettings.load(path).gitlab_url == "https://gl"


def test_token_is_stored_under_the_host_and_found_for_any_group(monkeypatch):
    store = {}
    monkeypatch.setattr(keyring, "set_password", lambda s, u, p: store.__setitem__((s, u), p))
    monkeypatch.setattr(keyring, "get_password", lambda s, u: store.get((s, u)))
    st.set_token("https://gl.example.com/a/b/group", "glpat-2")
    assert store == {(st.KEYRING_SERVICE, "https://gl.example.com"): "glpat-2"}
    assert st.get_token("https://gl.example.com/other/group") == "glpat-2"


def test_token_saved_by_an_older_version_under_the_full_url_is_still_found(monkeypatch):
    store = {(st.KEYRING_SERVICE, "https://gl.example.com/"): "old"}
    monkeypatch.setattr(keyring, "get_password", lambda s, u: store.get((s, u)))
    assert st.get_token("https://gl.example.com/") == "old"


def test_migrate_moves_the_old_suz05_profile_keys_once(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({
        "last_profile": "suz05.yaml",
        "source_repos": {"suz05.yaml": "C:/src/app"},
        "last_build": {"suz05.yaml": "stingray"},
        "ci_project_overrides": {"suz05.yaml": "g/p", "suz05.yaml": "kept"},
    }), encoding="utf-8")
    s = AppSettings.load(path)
    assert s.last_profile == "suz05.yaml"
    assert s.source_repos["suz05.yaml"] == "C:/src/app"
    assert s.last_build["suz05.yaml"] == "stingray"
    assert s.ci_project_overrides["suz05.yaml"] == "kept"  # never overwritten
    assert s.part_repos["suz05.yaml#app"] == "C:/src/app"


def test_gitlab_url_for_prefers_the_typed_url_then_the_profile_then_the_old_setting():
    s = AppSettings(gitlab_url="https://old")
    assert s.gitlab_url_for("p.yaml", "https://profile/g") == "https://profile/g"
    assert s.gitlab_url_for("p.yaml", None) == "https://old"
    s.gitlab_urls["p.yaml"] = "https://typed/g"
    assert s.gitlab_url_for("p.yaml", "https://profile/g") == "https://typed/g"


def test_new_fields_round_trip(tmp_path):
    path = tmp_path / "s.json"
    AppSettings(part_modes={"suz05.yaml#bm": "manual"}, advanced_debug=True, last_tab=2, verify_samples=True).save(path)
    s = AppSettings.load(path)
    assert s.part_modes == {"suz05.yaml#bm": "manual"} and s.advanced_debug and s.last_tab == 2 and s.verify_samples


def test_a_saved_profiles_folder_is_ignored_and_never_written(tmp_path):
    """The Profiles folder left the Setting tab (user decision, 2026-11-10): the bundled profiles
    are always used, so a folder saved by an older version must not bring back an old copy."""
    import json
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"profiles_dir": str(tmp_path), "last_profile": "suz05.yaml"}), encoding="utf-8")
    loaded = AppSettings.load(path)
    assert loaded.profiles_dir == "" and loaded.last_profile == "suz05.yaml"
    assert loaded.resolved_profiles_dir() == st.bundled_profiles_dir()
    AppSettings(profiles_dir=str(tmp_path)).save(path)
    assert "profiles_dir" not in json.loads(path.read_text(encoding="utf-8"))


def test_part_row_fields_round_trip(tmp_path):
    path = tmp_path / "s.json"
    AppSettings(
        part_local={"p.yaml#ffi": "C:/f.s3"}, part_offsets={"p.yaml#cal": "0x1000"},
        part_ticks={"p.yaml#X.s3": '{"ffi": true}'}, local_files={"p.yaml": '{"programs": [], "symbols": []}'},
        part_modes={"p.yaml#ffi": "local"},
    ).save(path)
    s = AppSettings.load(path)
    assert s.part_local == {"p.yaml#ffi": "C:/f.s3"} and s.part_offsets == {"p.yaml#cal": "0x1000"}
    assert s.part_ticks == {"p.yaml#X.s3": '{"ffi": true}'} and s.local_files == {"p.yaml": '{"programs": [], "symbols": []}'}
    assert s.part_modes == {"p.yaml#ffi": "local"}


def test_part_row_fields_are_type_checked(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"part_local": ["x"], "part_ticks": {"a": 1}, "last_profile": "p.yaml"}), encoding="utf-8")
    s = AppSettings.load(path)
    assert s.part_local == {} and s.part_ticks == {} and s.last_profile == "p.yaml"


def test_app_keys_move_to_ffi_without_overwriting():
    s = AppSettings(
        part_repos={"p.yaml#app": "C:/a", "q.yaml#app": "C:/old", "q.yaml#ffi": "C:/new"},
        part_projects={"p.yaml#app": "g/p"}, part_modes={"p.yaml#app": "manual"},
        part_manual={"p.yaml#app": '{"x": 1}'},
    )
    s.migrate()
    assert s.part_repos["p.yaml#ffi"] == "C:/a" and s.part_repos["q.yaml#ffi"] == "C:/new"
    assert s.part_projects["p.yaml#ffi"] == "g/p" and s.part_modes["p.yaml#ffi"] == "manual"
    assert s.part_manual["p.yaml#ffi"] == '{"x": 1}'


def test_unknown_keys_in_an_old_file_are_ignored(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"some_removed_setting": 1, "last_profile": "p.yaml"}), encoding="utf-8")
    assert AppSettings.load(path).last_profile == "p.yaml"
