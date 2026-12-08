from pathlib import Path

import pytest
import yaml
from starlette.applications import Starlette
from starlette.testclient import TestClient

from dashboard.event_store import EventStore
from dashboard.events import EventBus
from dashboard.setup_api import build_setup_routes
from dashboard.web import create_app
from orchestrator.setup.service import SetupRefused
from orchestrator.setup.uploads import MAX_UPLOAD

VIEW = {"project_id": "acme", "repo_id": "app", "state": "review"}


class FakeService:
    """Records each call; raises `refuse` (a SetupRefused) on the next call when it is set."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.refuse: SetupRefused | None = None
        self.current: dict | None = VIEW

    def _call(self, *call):
        self.calls.append(call)
        if self.refuse is not None:
            raise self.refuse

    def view(self):
        return self.current

    async def start(self, payload):
        self._call("start", payload)
        return VIEW

    async def retry(self):
        self._call("retry")
        return VIEW

    async def redraft(self):
        self._call("redraft")
        return VIEW

    def save_fields(self, fields):
        self._call("save_fields", fields)
        return VIEW

    async def upload(self, rel, body):
        self._call("upload", rel, body)
        return VIEW

    def preview(self):
        self._call("preview")
        return {"environment": "# env", "files": ["projects/acme/repos/app.yaml"]}

    async def write(self, build_values):
        self._call("write", build_values)
        return VIEW

    async def discard(self):
        self._call("discard")

    def close(self):
        self._call("close")


def write_project(config_dir: Path) -> None:
    pdir = config_dir / "projects" / "acme"
    (pdir / "repos").mkdir(parents=True)
    (pdir / "project.yaml").write_text(yaml.safe_dump({
        "project": {"id": "acme", "name": "Acme"},
        "tracker": {"provider": "jira", "jira": {"trigger_labels": ["ai-pipeline"]}},
    }))
    (pdir / "repos" / "app.yaml").write_text(yaml.safe_dump({
        "repo": {"id": "app", "name": "app"}, "tracker_label": "app",
        "vcs": {"provider": "github", "github": {"token": "${ACME_GITHUB_TOKEN}"}},
    }))


@pytest.fixture
def service():
    return FakeService()


@pytest.fixture
def client(service, tmp_path):
    write_project(tmp_path)
    routes = build_setup_routes(service, config_dir=tmp_path, global_chat_id="-100")
    return TestClient(Starlette(routes=routes))


def test_get_gives_the_setup_and_the_projects(client, service):
    r = client.get("/api/projects/setup")
    assert r.status_code == 200
    body = r.json()
    assert body["setup"] == VIEW
    assert [p["id"] for p in body["projects"]] == ["acme"]
    assert body["projects"][0]["has_chat"] is True
    assert body["projects"][0]["repos"][0]["token_var"] == "ACME_GITHUB_TOKEN"


def test_get_gives_null_without_a_setup(client, service):
    service.current = None
    assert client.get("/api/projects/setup").json()["setup"] is None


def test_post_starts_and_answers_202(client, service):
    payload = {"mode": "new_project", "identity": {"project_id": "acme"}}
    r = client.post("/api/projects/setup", json=payload)
    assert r.status_code == 202
    assert r.json() == {"setup": VIEW}
    assert service.calls == [("start", payload)]


@pytest.mark.parametrize("path, call", [("/api/projects/setup/retry", "retry"),
                                        ("/api/projects/setup/redraft", "redraft")])
def test_retry_and_redraft_answer_202(client, service, path, call):
    r = client.post(path)
    assert r.status_code == 202
    assert r.json() == {"setup": VIEW}
    assert service.calls == [(call,)]


@pytest.mark.parametrize("path, call", [("/api/projects/setup/discard", "discard"),
                                        ("/api/projects/setup/close", "close")])
def test_discard_and_close_answer_a_null_setup(client, service, path, call):
    r = client.post(path)
    assert r.status_code == 200
    assert r.json() == {"setup": None}
    assert service.calls == [(call,)]


def test_preview_gives_the_environment_and_the_files(client, service):
    r = client.get("/api/projects/setup/preview")
    assert r.status_code == 200
    assert r.json() == {"environment": "# env", "files": ["projects/acme/repos/app.yaml"]}


@pytest.mark.parametrize("code, status", [("validation_failed", 400), ("busy", 409), ("project_exists", 409),
    ("repo_exists", 409), ("env_var_conflict", 409), ("state", 409), ("no_setup", 404), ("upload", 400),
    ("write", 400)])
def test_each_refusal_has_its_status_and_its_detail(client, service, code, status):
    service.refuse = SetupRefused(code, text="why", state="review")
    r = client.post("/api/projects/setup/retry")
    assert r.status_code == status
    assert r.json() == {"error": code, "text": "why", "state": "review"}


@pytest.mark.parametrize("method, path", [("POST", "/api/projects/setup"), ("PUT", "/api/projects/setup/fields"),
                                          ("POST", "/api/projects/setup/write")])
def test_a_body_that_is_not_json_is_400(client, service, method, path):
    r = client.request(method, path, content=b"{not json", headers={"content-type": "application/json"})
    assert r.status_code == 400
    assert r.json() == {"error": "invalid_json"}
    r = client.request(method, path, json=["a list"])
    assert r.status_code == 400
    assert r.json() == {"error": "invalid_json"}
    assert service.calls == []


def test_an_upload_passes_the_path_and_the_bytes(client, service):
    r = client.put("/api/projects/setup/upload", params={"path": "app/local.properties"}, content=b"sdk.dir=/x")
    assert r.status_code == 200
    assert r.json() == {"setup": VIEW}
    assert service.calls == [("upload", "app/local.properties", b"sdk.dir=/x")]


def test_an_upload_over_the_limit_is_413_and_never_reaches_the_service(client, service):
    r = client.put("/api/projects/setup/upload", params={"path": "big.bin"}, content=b"x" * (MAX_UPLOAD + 1))
    assert r.status_code == 413
    assert r.json() == {"error": "upload", "text": "larger than 10 MB"}

    def chunks():   # no Content-Length: the stream itself goes over the limit
        for _ in range(11):
            yield b"x" * (1024 * 1024)

    r = client.put("/api/projects/setup/upload", params={"path": "big.bin"}, content=chunks())
    assert r.status_code == 413
    assert r.json() == {"error": "upload", "text": "larger than 10 MB"}
    assert service.calls == []


def test_an_upload_of_exactly_the_limit_passes(client, service):
    r = client.put("/api/projects/setup/upload", params={"path": "big.bin"}, content=b"x" * MAX_UPLOAD)
    assert r.status_code == 200
    assert len(service.calls[0][2]) == MAX_UPLOAD


def test_write_passes_the_build_values(client, service):
    r = client.post("/api/projects/setup/write", json={"build_values": {"JAVA_HOME": "/opt/jdk 17"}})
    assert r.status_code == 200
    assert r.json() == {"setup": VIEW}
    assert service.calls == [("write", {"JAVA_HOME": "/opt/jdk 17"})]


def test_write_without_build_values_passes_none(client, service):
    assert client.post("/api/projects/setup/write", json={}).status_code == 200
    assert service.calls == [("write", {})]


@pytest.mark.parametrize("build_values", [["JAVA_HOME"], {"JAVA_HOME": 17}, "x"])
def test_write_refuses_build_values_of_another_shape(client, service, build_values):
    r = client.post("/api/projects/setup/write", json={"build_values": build_values})
    assert r.status_code == 400
    assert r.json()["error"] == "validation_failed"
    assert set(r.json()["fields"]) == {"build_values"}
    assert service.calls == []


# --- PUT fields: the shape is checked before the service stores it ---

GOOD_FIELDS = {
    "bug_types": ["Bug"], "test_all": "make test", "test_one": "", "lint": "make lint", "build": "make",
    "notes": "", "required_files": [{"path": "local.properties", "why": "the SDK path"}], "build_env": ["JAVA_HOME"],
    "bug_branch": "b", "task_branch": "t", "run_app": "", "plans": "p", "commit": "", "owns": "all",
    "base_layer": "None.", "traps": ["a trap"],
}


def test_fields_pass_as_given(client, service):
    r = client.put("/api/projects/setup/fields", json={"fields": GOOD_FIELDS})
    assert r.status_code == 200
    assert r.json() == {"setup": VIEW}
    assert service.calls == [("save_fields", GOOD_FIELDS)]


def test_fields_lose_keys_outside_the_shape_and_a_missing_why_becomes_empty(client, service):
    fields = {"test_all": "make test", "required_files": [{"path": "a"}], "secret": "x"}
    assert client.put("/api/projects/setup/fields", json={"fields": fields}).status_code == 200
    assert service.calls == [("save_fields", {"test_all": "make test", "required_files": [{"path": "a", "why": ""}]})]


@pytest.mark.parametrize("fields", [
    None, ["a"], "text",
    {"test_all": 1}, {"owns": None}, {"notes": ["a"]},
    {"bug_types": "Bug"}, {"bug_types": ["Bug", 1]},
    {"build_env": [None]}, {"traps": {"a": 1}},
    {"required_files": "a"}, {"required_files": ["a"]}, {"required_files": [{"why": "x"}]},
    {"required_files": [{"path": 1, "why": "x"}]}, {"required_files": [{"path": "a", "why": 2}]},
])
def test_fields_of_another_shape_are_refused(client, service, fields):
    r = client.put("/api/projects/setup/fields", json={"fields": fields})
    assert r.status_code == 400
    body = r.json()
    assert body["error"] == "validation_failed"
    assert list(body["fields"]) == ["fields"] and body["fields"]["fields"]
    assert service.calls == []


def test_a_fields_body_without_fields_is_refused(client, service):
    r = client.put("/api/projects/setup/fields", json={})
    assert r.status_code == 400
    assert r.json()["error"] == "validation_failed"
    assert service.calls == []


# --- create_app ---

@pytest.fixture
async def store(tmp_path):
    s = EventStore(str(tmp_path / "test.db"))
    await s.initialize()
    yield s
    await s.close()


def test_the_routes_are_added_only_with_a_service(store, tmp_path):
    write_project(tmp_path)
    without = TestClient(create_app(EventBus(), store, config_dir=str(tmp_path)))
    assert without.get("/api/projects/setup").status_code == 404
    with_service = TestClient(create_app(EventBus(), store, config_dir=str(tmp_path), setup=FakeService()))
    r = with_service.get("/api/projects/setup")
    assert r.status_code == 200
    assert r.json()["setup"] == VIEW
    assert [p["id"] for p in r.json()["projects"]] == ["acme"]
