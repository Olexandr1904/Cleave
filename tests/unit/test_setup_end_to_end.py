"""The wizard's setup from end to end: the real routes of dashboard/setup_api.py, a real SetupService with its real
store, its real write and the real `check-config` subprocess; only the clone and the draft session are fakes. From
`POST /api/projects/setup` to the files in the config directory, and load_config on them."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from config.config_loader import load_config
from dashboard.setup_api import build_setup_routes
from integrations.config.setup_cli import read_env_values
from orchestrator.setup import service as service_module
from orchestrator.setup.record import SetupStore
from orchestrator.setup.service import SetupService
from orchestrator.skillflow.session import TurnOutcome

REPO_ROOT = Path(__file__).resolve().parents[2]
# The secrets the page sends; none may be found in the record, the YAML or an answer.
SECRETS = ("trello-key-e2e-1", "trello-token-e2e-2", "gitlab-token-e2e-3", "github-token-e2e-4")
REPLY = json.dumps({"facts": {"test_all": {"value": "make test", "source": "Makefile"},
                              "owns": {"value": "The app.", "source": ""}}, "open": []})


def trello_project(vcs: dict) -> dict:
    return {
        "mode": "new_project",
        "identity": {"project_id": "acme", "display_name": "Acme", "repo_id": "app", "repo_display_name": "App"},
        "tracker": {"provider": "trello", "trello": {
            "api_key": SECRETS[0], "token": SECRETS[1], "board_id": "board-1", "trigger_labels": ["ai-pipeline"],
            "ignore_labels": [], "lists": {"todo": "L1", "in_progress": "L2", "in_review": "L3", "done": "L4"}}},
        "vcs": {**vcs, "default_branch": "main", "tracker_label": "app"},
        "skills": {"bug_skill": "cleave:fix-this", "task_skill": "cleave:implement-this"},
        "telegram": {"chat_id": "-200", "language": "en"},
    }


GITLAB = {"provider": "gitlab", "gitlab": {"url": "https://gitlab.example.com", "project_path": "acme/app"},
          "token": SECRETS[2]}
GITHUB = {"provider": "github", "github": {"owner": "acme", "repo": "app"}, "token": SECRETS[3]}
ADD_WEB = {
    "mode": "add_repo",
    "identity": {"project_id": "acme", "repo_id": "web", "repo_display_name": "Web"},
    "vcs": {"provider": "github", "github": {"owner": "acme", "repo": "web"}, "default_branch": "main",
            "tracker_label": "web"},
    "skills": {"bug_skill": "fix-it", "task_skill": "cleave:implement-this"},
}


async def fake_clone(path, *, url, auth_user, token, branch, timeout=3600.0):
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    (path / "Makefile").write_text("test:\n", encoding="utf-8")
    return True


async def fake_draft(llm, **kwargs):
    return TurnOutcome("ok", text=REPLY, cost_usd=0.1, turns=1)


class Host:
    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(service_module, "clone_checkout", fake_clone)
        monkeypatch.setattr(service_module, "run_draft", fake_draft)
        self.tmp = tmp_path
        self.config = tmp_path / "config"
        self.config.mkdir()
        (self.config / "global.yaml").write_text('os: mac\ntelegram:\n  default_chat_id: "-100"\n',
                                                 encoding="utf-8")
        self.env = tmp_path / ".env"
        self.env.write_text("", encoding="utf-8")
        self.environ: dict[str, str] = {}
        self.service = SetupService(
            store=SetupStore(tmp_path / "data" / "setup"), config_dir=self.config, env_path=self.env,
            skill_dir=tmp_path / "data" / "skill", repo_root=REPO_ROOT, llm=object(), read_model=lambda: "m",
            secret_paths=[self.env, self.config], global_chat_id="-100", environ=self.environ)
        self.app = Starlette(routes=build_setup_routes(self.service, config_dir=self.config,
                                                       global_chat_id="-100"))
        self.answers: list[str] = []

    def call(self, client: TestClient, method: str, path: str, status: int, **kwargs) -> dict:
        r = client.request(method, path, **kwargs)
        assert r.status_code == status, r.text
        self.answers.append(r.text)
        return r.json()

    def setup(self, client: TestClient, payload: dict) -> list[str]:
        """The wizard's presses from Clone and draft to Done; the files written."""
        assert self.call(client, "POST", "/api/projects/setup", 202, json=payload)["setup"]["state"] == "cloning"
        for _ in range(500):
            view = self.call(client, "GET", "/api/projects/setup", 200)["setup"]
            if view["state"] not in ("cloning", "drafting"):
                break
            time.sleep(0.01)
        assert view["state"] == "review", view["error"]
        files = self.call(client, "GET", "/api/projects/setup/preview", 200)["files"]
        written = self.call(client, "POST", "/api/projects/setup/write", 200, json={"build_values": {}})["setup"]
        assert (written["state"], written["files_written"]) == ("written", files)
        assert self.call(client, "POST", "/api/projects/setup/close", 200) == {"setup": None}
        return files

    def loaded(self, monkeypatch):
        """load_config on the config directory, with the variables the wizard wrote to .env."""
        for name, value in read_env_values(self.env).items():
            monkeypatch.setenv(name, value)
        return load_config(str(self.config))[1]

    def assert_no_secret(self) -> None:
        stored = [p.read_text(encoding="utf-8") for p in (self.tmp / "data" / "setup").rglob("record.json")]
        written = [p.read_text(encoding="utf-8") for p in self.config.rglob("*") if p.is_file()]
        for secret in SECRETS:
            assert not any(secret in text for text in (*stored, *written, *self.answers)), secret


@pytest.fixture
def host(tmp_path, monkeypatch) -> Host:
    return Host(tmp_path, monkeypatch)


def test_a_new_project_with_trello_and_gitlab(host, monkeypatch):
    with TestClient(host.app) as client:
        files = host.setup(client, trello_project(GITLAB))
    assert files == ["projects/acme/project.yaml", "projects/acme/repos/app.environment.md",
                     "projects/acme/repos/app.yaml"]
    assert all((host.config / f).is_file() for f in files)
    project = host.loaded(monkeypatch)["acme"]
    assert project.config.tracker.provider == "trello"
    repo = project.repos["app"]
    assert (repo.ticket_flow, repo.vcs.provider, repo.vcs.gitlab.token) == ("skill", "gitlab", SECRETS[2])
    assert repo.skill_flow.gates["test"] == "make test"
    host.assert_no_secret()


def test_a_repo_added_to_the_organization_takes_its_shared_github_token(host, monkeypatch):
    with TestClient(host.app) as client:
        host.setup(client, trello_project(GITHUB))
        projects = host.call(client, "GET", "/api/projects/setup", 200)["projects"]
        assert [(p["id"], p["forge"], [r["token_var"] for r in p["repos"]]) for p in projects] == [
            ("acme", {"provider": "github", "url": "", "token_var": "ACME_GITHUB_TOKEN"}, [""])]
        files = host.setup(client, ADD_WEB)
    assert files == ["projects/acme/repos/web.environment.md", "projects/acme/repos/web.yaml"]
    repos = host.loaded(monkeypatch)["acme"].repos
    assert sorted(repos) == ["app", "web"]
    assert repos["web"].vcs.github.token == SECRETS[3] and repos["web"].skill_flow.bug_skill == "fix-it"
    assert "token" not in (host.config / "projects" / "acme" / "repos" / "web.yaml").read_text()
    assert "${ACME_GITHUB_TOKEN}" in (host.config / "projects" / "acme" / "project.yaml").read_text()
    host.assert_no_secret()


def add_gitlab(repo_id: str, **token) -> dict:
    """A GitLab repo added to acme, whose shared forge is GitHub's: it brings its own token, or borrows one."""
    return {
        "mode": "add_repo",
        "identity": {"project_id": "acme", "repo_id": repo_id, "repo_display_name": repo_id.title()},
        "vcs": {"provider": "gitlab", "gitlab": {"url": "https://gitlab.example.com", "project_path": f"acme/{repo_id}"},
                "default_branch": "main", "tracker_label": repo_id, **token},
        "skills": {"bug_skill": "cleave:fix-this", "task_skill": "cleave:implement-this"},
    }


def test_a_repo_added_with_a_token_borrowed_from_another_repo(host, monkeypatch):
    """The organization's forge is GitHub's; `api` is on GitLab with a token of its own, and `web` borrows it."""
    with TestClient(host.app) as client:
        host.setup(client, trello_project(GITHUB))
        host.setup(client, add_gitlab("api", token=SECRETS[2]))
        projects = host.call(client, "GET", "/api/projects/setup", 200)["projects"]
        assert [(r["id"], r["token_var"]) for r in projects[0]["repos"]] == [
            ("api", "ACME_API_GITLAB_TOKEN"), ("app", "")]
        files = host.setup(client, add_gitlab("web", token_from_repo="api"))
    assert files == ["projects/acme/repos/web.environment.md", "projects/acme/repos/web.yaml"]
    web_yaml = (host.config / "projects" / "acme" / "repos" / "web.yaml").read_text()
    assert 'token: "${ACME_API_GITLAB_TOKEN}"' in web_yaml and 'url: "https://gitlab.example.com"' in web_yaml
    repos = host.loaded(monkeypatch)["acme"].repos
    assert sorted(repos) == ["api", "app", "web"]
    for repo_id in ("api", "web"):
        gitlab = repos[repo_id].vcs.gitlab
        assert (repos[repo_id].vcs.provider, gitlab.token, gitlab.url) == (
            "gitlab", SECRETS[2], "https://gitlab.example.com")
    assert repos["app"].vcs.github.token == SECRETS[3]
    host.assert_no_secret()
