import pytest
import requests
import responses
from responses import matchers

from wflash.core.cancel import CancelToken
from wflash.core.errors import ArtifactError, CancelledError, GitLabError
from wflash.core.gitlab_client import Commit, GitLabClient, Job, Pipeline, Ref
from wflash.core.logging_setup import clear_secrets, redact

BASE = "https://gitlab.example.com"
API = BASE + "/api/v4"
TOKEN = "glpat-secret-token"


@pytest.fixture
def client():
    yield GitLabClient(BASE + "/", TOKEN)
    clear_secrets()


@responses.activate
def test_project_id_lookup_encodes_path_and_sends_token(client):
    responses.get(f"{API}/projects/group%2Fsaf85xx-sw", json={"id": 42})
    assert client.get_project_id("group/saf85xx-sw") == 42
    assert responses.calls[0].request.headers["PRIVATE-TOKEN"] == TOKEN


def test_numeric_project_id_needs_no_request(client):
    assert client.get_project_id("42") == 42


@responses.activate
def test_list_refs(client):
    responses.get(f"{API}/projects/42/repository/branches", json=[{"name": "main"}, {"name": "dev"}])
    responses.get(f"{API}/projects/42/repository/tags", json=[{"name": "v1.0"}])
    assert client.list_refs(42) == [Ref("main", "branch"), Ref("dev", "branch"), Ref("v1.0", "tag")]


@responses.activate
def test_list_pipelines_passes_ref_and_order(client):
    responses.get(
        f"{API}/projects/42/pipelines",
        match=[matchers.query_param_matcher({"ref": "main", "per_page": "20", "order_by": "id", "sort": "desc"})],
        json=[{"id": 100, "ref": "main", "status": "success", "sha": "abcdef123456", "created_at": "2026-10-01T10:00:00Z"}],
    )
    assert client.list_pipelines(42, "main") == [
        Pipeline(100, "main", "success", "abcdef123456", "2026-10-01T10:00:00Z")
    ]


@responses.activate
def test_list_jobs_filters_by_glob_and_artifacts(client):
    archive = [{"file_type": "archive"}, {"file_type": "trace"}]
    responses.get(
        f"{API}/projects/42/pipelines/100/jobs",
        json=[
            {"id": 3, "name": "build_app", "stage": "build", "status": "success", "artifacts": archive},
            {"id": 4, "name": "build_docs", "stage": "build", "status": "success", "artifacts": [{"file_type": "trace"}]},
            {"id": 5, "name": "test_unit", "stage": "test", "status": "success", "artifacts": archive},
            {"id": 6, "name": "build_boot", "stage": "build", "status": "success", "artifacts_file": {"filename": "a.zip"}},
        ],
    )
    jobs = client.list_jobs(42, 100, "build_*")
    assert [j.name for j in jobs] == ["build_app", "build_boot"]
    assert jobs[0] == Job(3, "build_app", "build", "success", "")


@responses.activate
def test_download_artifacts_streams_to_file(client, tmp_path):
    body = b"PK" + b"x" * 5000
    responses.get(f"{API}/projects/42/jobs/7/artifacts", body=body, auto_calculate_content_length=True)
    seen = []
    path = client.download_artifacts(42, 7, tmp_path, progress_cb=lambda d, t: seen.append((d, t)))
    assert path == tmp_path / "artifacts_7.zip"
    assert path.read_bytes() == body
    assert seen[-1] == (len(body), len(body))


@responses.activate
def test_download_cancel_removes_partial_file(client, tmp_path):
    responses.get(f"{API}/projects/42/jobs/7/artifacts", body=b"x" * 10)
    token = CancelToken()
    token.cancel()
    with pytest.raises(CancelledError):
        client.download_artifacts(42, 7, tmp_path, cancel=token)
    assert list(tmp_path.iterdir()) == []


@responses.activate
def test_http_401_has_token_hint(client):
    responses.get(f"{API}/projects/42/repository/branches", status=401, json={"message": "401 Unauthorized"})
    with pytest.raises(GitLabError) as info:
        client.list_refs(42)
    assert "401" in str(info.value)
    assert "token" in info.value.hint.lower()


@responses.activate
def test_http_404_has_expired_hint(client, tmp_path):
    responses.get(f"{API}/projects/42/jobs/7/artifacts", status=404, json={"message": "404 Not Found"})
    with pytest.raises(GitLabError) as info:
        client.download_artifacts(42, 7, tmp_path / "unused")
    assert "expired" in info.value.hint


@responses.activate
def test_connection_error(client):
    responses.get(f"{API}/projects/42/repository/branches", body=requests.exceptions.ConnectionError("refused"))
    with pytest.raises(GitLabError, match="Cannot reach"):
        client.list_refs(42)


@responses.activate
def test_ssl_error_suggests_the_windows_certificate_store(client):
    responses.get(f"{API}/projects/42/repository/branches", body=requests.exceptions.SSLError("bad cert"))
    with pytest.raises(GitLabError) as info:
        client.list_refs(42)
    assert "Windows certificate store" in info.value.hint and "CA bundle" not in info.value.hint


def test_token_is_registered_for_redaction(client):
    assert redact(f"header {TOKEN}") == "header ***"


@responses.activate
def test_html_200_response_is_gitlab_error(client):
    responses.get(f"{API}/projects/42/repository/branches", body="<html>login</html>", content_type="text/html")
    with pytest.raises(GitLabError, match="Unexpected response") as info:
        client.list_refs(42)
    assert "proxy" in info.value.hint


@responses.activate
def test_json_missing_id_is_gitlab_error(client):
    responses.get(f"{API}/projects/group%2Fx", json={"name": "x"})
    with pytest.raises(GitLabError, match="Unexpected response"):
        client.get_project_id("group/x")


@responses.activate
def test_download_write_error_raises_artifact_error_and_cleans_part(client, tmp_path, monkeypatch):
    responses.get(f"{API}/projects/42/jobs/7/artifacts", body=b"x" * 10)

    def boom(self, *a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(type(tmp_path), "open", boom)
    with pytest.raises(ArtifactError) as info:
        client.download_artifacts(42, 7, tmp_path)
    assert "disk space" in info.value.hint
    assert list(tmp_path.iterdir()) == []


@responses.activate
def test_download_mkdir_error_raises_artifact_error(client, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    responses.get(f"{API}/projects/42/jobs/7/artifacts", body=b"x")
    with pytest.raises(ArtifactError):
        client.download_artifacts(42, 7, blocker / "sub")


@responses.activate
def test_list_refs_follows_pagination(client):
    def page(p, nxt):
        return dict(
            match=[matchers.query_param_matcher({"per_page": "100", "page": p})],
            headers={"X-Next-Page": nxt},
        )

    responses.get(f"{API}/projects/42/repository/branches", json=[{"name": "a"}], **page("1", "2"))
    responses.get(f"{API}/projects/42/repository/branches", json=[{"name": "b"}], **page("2", ""))
    responses.get(f"{API}/projects/42/repository/tags", json=[{"name": "t"}], **page("1", ""))
    assert client.list_refs(42) == [Ref("a", "branch"), Ref("b", "branch"), Ref("t", "tag")]


@responses.activate
def test_list_pipelines_clamps_limit(client):
    responses.get(
        f"{API}/projects/42/pipelines",
        match=[matchers.query_param_matcher({"ref": "main", "per_page": "100", "order_by": "id", "sort": "desc"})],
        json=[],
    )
    assert client.list_pipelines(42, "main", limit=500) == []


@responses.activate
def test_download_malformed_content_length_is_treated_as_unknown(client, tmp_path):
    body = b"PK" + b"x" * 100
    responses.get(f"{API}/projects/42/jobs/8/artifacts", body=body, headers={"Content-Length": "abc"})
    seen = []
    path = client.download_artifacts(42, 8, tmp_path, progress_cb=lambda d, t: seen.append((d, t)))
    assert path.read_bytes() == body
    assert seen and seen[-1][1] == 0


# -- TLS verification ------------------------------------------------------------------


def test_verify_defaults_to_true_or_ca_bundle():
    assert GitLabClient(BASE, TOKEN).verify is True
    assert GitLabClient(BASE, TOKEN, ca_bundle="/ca.pem").verify == "/ca.pem"
    clear_secrets()


@responses.activate
def test_verify_false_is_passed_to_requests():
    client = GitLabClient(BASE, TOKEN, ca_bundle="/ca.pem", verify=False)
    assert client.verify is False
    responses.get(f"{API}/projects/42/repository/branches", json=[])
    responses.get(f"{API}/projects/42/repository/tags", json=[])
    assert client.list_refs(42) == []
    assert all(call.request.req_kwargs["verify"] is False for call in responses.calls)
    clear_secrets()


@responses.activate
def test_list_pipelines_for_commit_asks_by_sha(client):
    responses.get(
        f"{API}/projects/42/pipelines",
        match=[matchers.query_param_matcher({"sha": "abc123", "per_page": "10", "order_by": "id", "sort": "desc"})],
        json=[{"id": 100, "ref": "main", "status": "success", "sha": "abc123", "created_at": "2026-10-01T10:00:00Z"}],
    )
    assert client.list_pipelines_for_commit(42, "abc123")[0].id == 100


@responses.activate
def test_list_jobs_can_keep_jobs_without_an_archive(client):
    responses.get(
        f"{API}/projects/42/pipelines/100/jobs",
        json=[{"id": 3, "name": "manual_job", "stage": "build", "status": "manual", "artifacts": []}],
    )
    assert [j.status for j in client.list_jobs(42, 100, archived_only=False)] == ["manual"]


FULL = "0123456789abcdef0123456789abcdef01234567"


@responses.activate
def test_get_commit_by_short_hash(client):
    responses.get(f"{API}/projects/42/repository/commits/0123456",
                  json={"id": FULL, "short_id": FULL[:8], "title": "Fix it"})
    assert client.get_commit(42, "0123456") == Commit(FULL, FULL[:8], "Fix it")


@responses.activate
def test_get_commit_404_is_commit_specific(client):
    responses.get(f"{API}/projects/42/repository/commits/deadbee", status=404, json={"message": "404 Commit Not Found"})
    with pytest.raises(GitLabError) as ei:
        client.get_commit(42, "deadbee")
    assert "No commit deadbee" in str(ei.value)
    assert "short hash must match exactly one commit" in ei.value.hint


@responses.activate
def test_get_commit_other_errors_keep_their_classification(client):
    responses.get(f"{API}/projects/42/repository/commits/deadbee", status=401, json={})
    with pytest.raises(GitLabError) as ei:
        client.get_commit(42, "deadbee")
    assert "401" in str(ei.value) and "Personal Access Token" in ei.value.hint


@responses.activate
def test_other_calls_keep_the_generic_404(client):
    responses.get(f"{API}/projects/42/pipelines", status=404, json={})
    with pytest.raises(GitLabError) as ei:
        client.list_pipelines(42, "main")
    assert "HTTP 404" in str(ei.value)


@responses.activate
def test_commit_branches_names_only(client):
    responses.get(f"{API}/projects/42/repository/commits/{FULL}/refs",
                  json=[{"type": "branch", "name": "main"}, {"type": "branch", "name": "dev"}],
                  match=[matchers.query_param_matcher({"type": "branch", "per_page": "100", "page": "1"})])
    assert client.commit_branches(42, FULL) == ["main", "dev"]
