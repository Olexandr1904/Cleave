"""Tests for orchestrator/setup/service.py: the service that moves a setup from the clone to the written config.
The clone, the draft session and the config check are fakes; the store, the env writer, the builders and the write
are real."""
from __future__ import annotations

import asyncio
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from dashboard.env_writer import read_existing_vars
from orchestrator.setup import service as service_module
from orchestrator.setup.clone import SetupCloneError, checkout_dir
from orchestrator.setup.record import CUT, SetupRecord, SetupStore
from orchestrator.setup.service import SetupRefused, SetupService
from orchestrator.skillflow.session import TurnOutcome

REPO_ROOT = Path(__file__).resolve().parents[2]
JIRA_SECRET, FORGE_SECRET, BOT_SECRET = "jira-secret-1", "forge-secret-2", "bot-secret-3"
SECRET_VARS = ["ACME_JIRA_TOKEN", "ACME_TELEGRAM_BOT_TOKEN", "ACME_GITHUB_TOKEN"]

PLUGINS = "Install the plugins the skills call for the host user (superpowers for Cleave's skills): once per host."
OWN_SKILL = "The repo's own skill reads its own environment file in the checkout, not the one Cleave's skills read."
REVIEWER = "Reviewer mode is off for this repo: Cleave answers no review comments on its PRs until it is set up by hand."
DEPLOY = 'See deploy/README.md, section "Skill flow: host prerequisites".'


def new_project_payload(**skills) -> dict:
    payload = {
        "mode": "new_project",
        "identity": {"project_id": "acme", "display_name": "Acme", "repo_id": "app", "repo_display_name": "App"},
        "tracker": {"provider": "jira", "jira": {
            "url": "https://tracker.example.com", "project_key": "ACME", "email": "bot@example.com",
            "token": JIRA_SECRET, "trigger_labels": ["ai-pipeline"], "ignore_labels": [],
            "statuses": {"todo": "To Do", "in_progress": "In Progress", "in_review": "In Review", "done": "Done"}}},
        "vcs": {"provider": "github", "github": {"owner": "acme", "repo": "app"}, "default_branch": "main",
                "tracker_label": "app", "token": FORGE_SECRET},
        "telegram": {"bot_token": BOT_SECRET, "chat_id": "-100", "language": "en"},
    }
    if skills:
        payload["skills"] = skills
    return payload


def draft_reply(test_all="make test") -> str:
    return json.dumps({"facts": {
        "test_all": {"value": test_all, "source": "Makefile"},
        "lint": {"value": "make lint", "source": ""},
        "build": {"value": "make build", "source": "Makefile"},
        "owns": {"value": "The app.", "source": "README.md"},
        "required_files": [{"path": "local.properties", "why": "the SDK's path", "source": "Makefile"}],
        "build_env": [{"name": "JAVA_HOME", "why": "the JDK", "source": "Makefile"},
                      {"name": "APP_KEY", "why": "a key", "source": ""}],
        "traps": [{"value": "The build needs a JDK.", "source": "README.md"}],
    }, "open": ["the commit convention"]})


class Fakes:
    """The clone, the draft session and the config check, recorded."""

    def __init__(self) -> None:
        self.clones: list[dict] = []
        self.drafts: list[dict] = []
        self.clone_result: object = True     # True, False or an exception
        self.outcomes: list = []             # what the next drafts give; past the end, an ok draft_reply()
        self.check_result = {"success": True}
        self.check_gate: asyncio.Event | None = None
        self.checks = 0
        self.draft_gate: asyncio.Event | None = None

    async def clone_checkout(self, path, *, url, auth_user, token, branch, timeout=3600.0):
        self.clones.append({"path": path, "url": url, "auth_user": auth_user, "token": token, "branch": branch})
        if not path.exists():
            path.mkdir(parents=True)
            subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
            (path / "Makefile").write_text("test:\n", encoding="utf-8")
            (path / "README.md").write_text("App\n", encoding="utf-8")
        if isinstance(self.clone_result, Exception):
            raise self.clone_result
        return self.clone_result

    async def run_draft(self, llm, *, clone_dir, session_dir, prompt, model, deny, environ):
        self.drafts.append({"clone_dir": clone_dir, "session_dir": session_dir, "prompt": prompt, "model": model,
                            "deny": list(deny)})
        if self.draft_gate is not None:
            await self.draft_gate.wait()
        outcome = self.outcomes.pop(0) if self.outcomes else TurnOutcome("ok", text=draft_reply(), cost_usd=0.5,
                                                                         turns=3)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def check_config(self, config_dir, env_path, *, repo_root):
        self.checks += 1
        if self.check_gate is not None:
            await self.check_gate.wait()
        return self.check_result


class Rig:
    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        self.config = tmp_path / "config"
        self.config.mkdir()
        (self.config / "global.yaml").write_text('os: mac\ntelegram:\n  default_chat_id: "-100"\n', encoding="utf-8")
        self.env = tmp_path / ".env"
        self.env.write_text("export OTHER=1\n", encoding="utf-8")
        self.data = tmp_path / "data"
        self.skill_dir = self.data / "skill"
        self.environ = {"HOME": "/h", "JAVA_HOME": "/jdk"}
        self.secret_paths = [self.env, self.config]
        self.fakes = Fakes()
        monkeypatch.setattr(service_module, "clone_checkout", self.fakes.clone_checkout)
        monkeypatch.setattr(service_module, "run_draft", self.fakes.run_draft)
        monkeypatch.setattr(service_module, "check_config", self.fakes.check_config)

    def service(self) -> SetupService:
        return SetupService(store=SetupStore(self.data / "setup"), config_dir=self.config, env_path=self.env,
                            skill_dir=self.skill_dir, repo_root=REPO_ROOT, llm=object(),
                            read_model=lambda: "the-model", secret_paths=self.secret_paths, global_chat_id="-100",
                            environ=self.environ)

    @property
    def checkout(self) -> Path:
        return checkout_dir(self.skill_dir, "acme", "app")


@pytest.fixture
def rig(tmp_path, monkeypatch) -> Rig:
    return Rig(tmp_path, monkeypatch)


@pytest.fixture
async def svc(rig):
    service = rig.service()
    yield service
    await service.aclose()


async def in_review(svc, payload=None) -> dict:
    await svc.start(payload or new_project_payload())
    await svc.idle()
    view = svc.view()
    assert view["state"] == "review", view["error"]
    return view


def record_text(rig) -> str:
    return (rig.data / "setup" / "acme" / "app" / "record.json").read_text(encoding="utf-8")


# --- start and the background task ---

async def test_start_writes_the_tokens_and_ends_in_review(svc, rig):
    view = await svc.start(new_project_payload())
    assert view["state"] == "cloning"
    await svc.idle()
    assert svc.view()["state"] == "review" and "ACME_GITHUB_TOKEN" in read_existing_vars(rig.env)
    assert svc.view()["fields"]["test_all"] == "make test"
    assert all(rig.environ[name] for name in SECRET_VARS)
    clone = rig.fakes.clones[0]
    assert clone == {"path": rig.checkout, "url": "https://github.com/acme/app.git", "auth_user": "x-access-token",
                     "token": FORGE_SECRET, "branch": "main"}
    draft = rig.fakes.drafts[0]
    assert draft["model"] == "the-model" and draft["clone_dir"] == rig.checkout
    assert draft["session_dir"] == rig.data / "setup" / "acme" / "app" / "session"
    assert draft["deny"] == rig.secret_paths
    view = svc.view()
    assert view["env_added"] == SECRET_VARS and view["draft_cost_usd"] == 0.5 and view["draft_turns"] == 3
    assert view["open"] == ["the commit convention"] and view["both_own"] is False
    assert view["sources"] == {"test_all": "Makefile", "lint": "", "build": "Makefile", "owns": "README.md",
                               "required_files": {"local.properties": "Makefile"},
                               "build_env": {"JAVA_HOME": "Makefile", "APP_KEY": ""},
                               "traps": {"The build needs a JDK.": "README.md"}}
    assert view["checkout"] == str(rig.checkout) and view["files_written"] == []


async def test_the_record_and_the_view_hold_no_secret(svc, rig):
    await in_review(svc)
    for text in (record_text(rig), json.dumps(svc.view())):
        for secret in (JIRA_SECRET, FORGE_SECRET, BOT_SECRET):
            assert secret not in text
    assert svc.view()["answers"]["vcs"]["token"] == {"var": "ACME_GITHUB_TOKEN"}


async def test_an_invalid_payload_is_refused_with_its_fields(svc):
    payload = new_project_payload()
    del payload["vcs"]["token"]
    with pytest.raises(SetupRefused) as e:
        await svc.start(payload)
    assert e.value.code == "validation_failed" and e.value.detail["fields"] == {"vcs.token": "required"}
    assert svc.view() is None


async def test_a_second_start_is_refused_busy(svc):
    await svc.start(new_project_payload())
    with pytest.raises(SetupRefused) as e:
        await svc.start(new_project_payload())
    assert e.value.code == "busy"
    assert e.value.detail == {"project_id": "acme", "repo_id": "app", "state": "cloning"}


async def test_a_project_on_disk_is_refused(svc, rig):
    (rig.config / "projects" / "acme").mkdir(parents=True)
    env_before = rig.env.read_bytes()
    with pytest.raises(SetupRefused) as e:
        await svc.start(new_project_payload())
    assert e.value.code == "project_exists"
    assert rig.env.read_bytes() == env_before and svc.view() is None


async def test_an_env_collision_is_refused_and_nothing_is_kept(svc, rig):
    rig.env.write_text("export ACME_JIRA_TOKEN=old\n", encoding="utf-8")
    env_before = rig.env.read_bytes()
    with pytest.raises(SetupRefused) as e:
        await svc.start(new_project_payload())
    assert e.value.code == "env_var_conflict" and e.value.detail == {"vars": ["ACME_JIRA_TOKEN"]}
    assert rig.env.read_bytes() == env_before and svc.view() is None
    assert "ACME_GITHUB_TOKEN" not in rig.environ


async def test_a_secret_no_env_line_can_hold_is_refused_on_its_field(svc, rig):
    payload = new_project_payload()
    payload["tracker"]["jira"]["token"] = "it's"
    env_before = rig.env.read_bytes()
    with pytest.raises(SetupRefused) as e:
        await svc.start(payload)
    assert e.value.code == "validation_failed" and list(e.value.detail["fields"]) == ["tracker.jira.token"]
    assert rig.env.read_bytes() == env_before and svc.view() is None


async def test_a_failed_clone_then_try_again(svc, rig):
    rig.fakes.clone_result = SetupCloneError("the forge has no repo")
    await svc.start(new_project_payload())
    await svc.idle()
    view = svc.view()
    assert (view["state"], view["error"]) == ("clone_failed", "the forge has no repo")
    rig.fakes.clone_result = True
    assert (await svc.retry())["state"] == "cloning"
    await svc.idle()
    assert svc.view()["state"] == "review" and svc.view()["error"] == ""


async def test_a_token_missing_from_the_environment_fails_the_clone(svc, rig):
    await svc.start(new_project_payload())
    del rig.environ["ACME_GITHUB_TOKEN"]
    await svc.idle()
    view = svc.view()
    assert view["state"] == "clone_failed"
    assert view["error"] == "ACME_GITHUB_TOKEN is not set in the daemon's environment"
    assert rig.fakes.clones == []


@pytest.mark.parametrize("outcome, text", [
    (TurnOutcome("quota", retry_at=datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)),
     "the usage limit: it lifts at 2026-12-08T15:00:00+00:00"),
    (TurnOutcome("quota"), "the usage limit"),
    (TurnOutcome("login"), "the claude login on the host has failed: log in there"),
    (TurnOutcome("failed", error="boom"), "boom"),
    (TurnOutcome("ok", text="no object here"), "the session's reply was not a draft"),
])
async def test_each_end_of_the_draft_reaches_the_record(svc, rig, outcome, text):
    rig.fakes.outcomes = [outcome]
    await svc.start(new_project_payload())
    await svc.idle()
    view = svc.view()
    assert (view["state"], view["error"]) == ("draft_failed", text)


async def test_the_reply_is_kept_even_when_it_is_no_draft(svc, rig):
    rig.fakes.outcomes = [TurnOutcome("ok", text="no object here")]
    await svc.start(new_project_payload())
    await svc.idle()
    assert json.loads(record_text(rig))["draft_reply"] == "no object here"


async def test_an_exception_in_the_task_fails_the_step_and_never_leaves_it_running(svc, rig):
    rig.fakes.outcomes = [RuntimeError("boom")]
    await svc.start(new_project_payload())
    await svc.idle()
    view = svc.view()
    assert (view["state"], view["error"]) == ("draft_failed", "internal error (RuntimeError)")
    assert svc.busy() == []


async def test_an_exception_in_the_clone_fails_the_clone(svc, rig):
    rig.fakes.clone_result = OSError("disk")
    await svc.start(new_project_payload())
    await svc.idle()
    view = svc.view()
    assert (view["state"], view["error"]) == ("clone_failed", "internal error (OSError)")


async def test_retry_after_a_failed_draft_does_not_clone_again(svc, rig):
    rig.fakes.outcomes = [TurnOutcome("login")]
    await svc.start(new_project_payload())
    await svc.idle()
    assert (await svc.retry())["state"] == "drafting"
    await svc.idle()
    assert svc.view()["state"] == "review" and len(rig.fakes.clones) == 1 and len(rig.fakes.drafts) == 2


async def test_retry_in_review_is_refused(svc):
    await in_review(svc)
    with pytest.raises(SetupRefused) as e:
        await svc.retry()
    assert e.value.code == "state" and e.value.detail == {"state": "review"}


async def test_no_setup_is_refused(svc):
    with pytest.raises(SetupRefused) as e:
        await svc.retry()
    assert e.value.code == "no_setup"


async def test_redraft_replaces_the_fields(svc, rig):
    view = await in_review(svc)
    svc.save_fields({**view["fields"], "test_all": "edited"})
    assert svc.view()["fields"]["test_all"] == "edited"
    rig.fakes.outcomes = [TurnOutcome("ok", text=draft_reply("make check"), cost_usd=0.25, turns=2)]
    assert (await svc.redraft())["state"] == "drafting"
    await svc.idle()
    view = svc.view()
    assert view["state"] == "review" and view["fields"]["test_all"] == "make check"
    assert view["draft_cost_usd"] == 0.25 and len(rig.fakes.clones) == 1


async def test_save_fields_outside_review_is_refused(svc):
    await svc.start(new_project_payload())
    with pytest.raises(SetupRefused) as e:
        svc.save_fields({})
    assert e.value.code == "state" and e.value.detail == {"state": "cloning"}


# --- uploads ---

async def test_the_draft_is_denied_the_uploaded_files(svc, rig):
    await in_review(svc)
    await svc.upload("local.properties", b"sdk.dir=/sdk\n")
    await svc.redraft()
    await svc.idle()
    assert rig.fakes.drafts[1]["deny"] == [*rig.secret_paths, (rig.checkout / "local.properties").absolute()]


async def test_an_upload_must_be_a_listed_file(svc, rig):
    await in_review(svc)
    with pytest.raises(SetupRefused) as e:
        await svc.upload("other.txt", b"x")
    assert e.value.code == "upload" and e.value.detail == {"text": "not one of the listed files"}
    assert not (rig.checkout / "other.txt").exists()


async def test_an_upload_the_checkout_refuses_says_why(svc, rig):
    view = await in_review(svc)
    svc.save_fields({**view["fields"], "required_files": [{"path": "Makefile", "why": "x"}]})
    subprocess.run(["git", "-C", str(rig.checkout), "add", "Makefile"], check=True)
    with pytest.raises(SetupRefused) as e:
        await svc.upload("Makefile", b"x")
    assert e.value.code == "upload"
    assert e.value.detail == {"text": "git tracks this file: an upload never replaces a tracked file"}


async def test_the_view_says_which_files_are_missing_and_which_variables_are_set(svc, rig):
    view = await in_review(svc)
    assert view["files"] == [{"path": "local.properties", "why": "the SDK's path", "present": False,
                              "uploaded": None}]
    assert view["variables"] == [{"name": "JAVA_HOME", "set": True}, {"name": "APP_KEY", "set": False}]
    await svc.upload("local.properties", b"sdk.dir=/sdk\n")
    await svc.upload("local.properties", b"sdk.dir=/x\n")
    (file,) = svc.view()["files"]
    assert file["present"] is True and file["uploaded"]["size"] == len(b"sdk.dir=/x\n") and file["uploaded"]["at"]
    assert len(json.loads(record_text(rig))["uploads"]) == 1


# --- the write ---

async def test_preview_gives_the_environment_file_and_the_files(svc):
    await in_review(svc)
    preview = svc.preview()
    assert "make test" in preview["environment"]
    assert preview["files"] == ["projects/acme/project.yaml", "projects/acme/repos/app.environment.md",
                                "projects/acme/repos/app.yaml"]


async def test_write_moves_to_written(svc, rig):
    await in_review(svc)
    view = await svc.write({"APP_KEY": "k1"})
    assert view["state"] == "written"
    assert view["files_written"] == svc.preview()["files"]
    assert (rig.config / "projects" / "acme" / "repos" / "app.yaml").is_file()
    assert view["env_added"] == [*SECRET_VARS, "APP_KEY"] and rig.environ["APP_KEY"] == "k1"
    assert "k1" not in record_text(rig) and "k1" not in json.dumps(view)


async def test_a_failed_write_stays_in_review_with_the_error(svc, rig):
    await in_review(svc)
    rig.fakes.check_result = {"success": False, "error": "the config does not load", "file": "f", "field": "x"}
    with pytest.raises(SetupRefused) as e:
        await svc.write({"APP_KEY": "k1"})
    assert e.value.code == "write"
    assert e.value.detail == {"text": "the config does not load", "fields": {}, "file": "f", "field": "x"}
    view = svc.view()
    assert (view["state"], view["error"]) == ("review", "the config does not load")
    assert "APP_KEY" not in read_existing_vars(rig.env) and "APP_KEY" not in rig.environ
    assert not (rig.config / "projects").exists()


async def test_a_field_problem_comes_back_by_field(svc):
    view = await in_review(svc)
    svc.save_fields({**view["fields"], "owns": ""})
    with pytest.raises(SetupRefused) as e:
        await svc.write({})
    assert e.value.code == "write" and e.value.detail["fields"] == {"owns": "required"}


async def test_a_drafted_command_with_a_hidden_variable_reference_is_never_written(svc, rig):
    hidden = "make test\n" + " " * 80 + "${ACME_GITLAB_TOKEN}"
    rig.fakes.outcomes = [TurnOutcome("ok", text=draft_reply(test_all=hidden), cost_usd=0.5, turns=3)]
    view = await in_review(svc)
    assert view["fields"]["test_all"] == "make test ${ACME_GITLAB_TOKEN}"
    with pytest.raises(SetupRefused) as e:
        await svc.write({})
    assert e.value.code == "write" and e.value.detail["fields"] == {
        "test_all": "the config replaces ${NAME} with the variable's value: write $NAME"}
    assert sorted(p.name for p in rig.config.iterdir()) == ["global.yaml"] and rig.fakes.checks == 0


async def test_a_write_never_names_a_variable_the_daemon_has_as_one_it_adds(svc, rig, monkeypatch):
    await in_review(svc)
    named: list[list[str]] = []

    async def cut(record, **kwargs):          # the restart comes while the write runs
        named.append(svc.store.get("acme", "app").build_env_added)
        raise asyncio.CancelledError

    monkeypatch.setattr(service_module, "write_config", cut)
    with pytest.raises(asyncio.CancelledError):
        await svc.write({"JAVA_HOME": "/other", "APP_KEY": "k1"})
    assert named == [["APP_KEY"]]


async def test_two_writes_at_once_the_second_is_refused(svc, rig):
    await in_review(svc)
    rig.fakes.check_gate = asyncio.Event()
    first = asyncio.create_task(svc.write({}))
    while rig.fakes.checks == 0:
        await asyncio.sleep(0.01)
    assert svc.busy() == ["the setup of acme/app (writing its config)"]
    with pytest.raises(SetupRefused) as e:
        await svc.write({})
    assert e.value.code == "state"
    for refused in (svc.redraft(), svc.discard()):
        with pytest.raises(SetupRefused):
            await refused
    with pytest.raises(SetupRefused):
        svc.save_fields({})
    rig.fakes.check_gate.set()
    assert (await first)["state"] == "written"
    assert rig.fakes.checks == 1 and svc.busy() == []


async def test_an_upload_after_the_write_is_taken(svc, rig):
    await in_review(svc)
    await svc.write({})
    await svc.upload("local.properties", b"x")
    assert svc.view()["files"][0]["present"] is True


# --- discard, close, recover ---

async def test_discard_removes_the_variables_the_clone_it_made_and_the_record(svc, rig):
    await in_review(svc)
    await svc.discard()
    assert svc.view() is None and not (rig.data / "setup" / "acme" / "app").exists()
    assert not rig.checkout.exists()
    assert read_existing_vars(rig.env) == {"OTHER"}
    assert not any(name in rig.environ for name in SECRET_VARS)


async def test_discard_keeps_a_clone_the_setup_did_not_make(svc, rig):
    rig.fakes.clone_result = False
    await in_review(svc)
    await svc.discard()
    assert svc.view() is None and rig.checkout.is_dir()


async def test_discard_after_a_missing_branch_removes_the_clone_the_setup_made(svc, rig):
    rig.fakes.clone_result = SetupCloneError("the forge has no branch 'main'", made=True)
    await svc.start(new_project_payload())
    await svc.idle()
    assert svc.view()["state"] == "clone_failed"
    part = rig.checkout.with_name("app.setup-clone")
    part.mkdir()
    await svc.discard()
    assert not rig.checkout.exists() and not part.exists()


async def test_discard_while_cloning_cancels_the_task(svc, rig, monkeypatch):
    gate = asyncio.Event()
    real = rig.fakes.clone_checkout

    async def slow(path, **kwargs):
        await gate.wait()
        return await real(path, **kwargs)

    monkeypatch.setattr(service_module, "clone_checkout", slow)
    await svc.start(new_project_payload())
    await asyncio.sleep(0.01)
    await svc.discard()
    assert svc.view() is None and read_existing_vars(rig.env) == {"OTHER"}


async def test_discard_during_the_clone_removes_the_partial_clone(svc, rig, monkeypatch):
    gate = asyncio.Event()
    part = rig.checkout.with_name("app.setup-clone")

    async def cloning(path, **kwargs):
        (part / ".git").mkdir(parents=True)          # git clone has begun
        (part / "big.bin").write_bytes(b"x")
        await gate.wait()

    monkeypatch.setattr(service_module, "clone_checkout", cloning)
    await svc.start(new_project_payload())
    await until(lambda: part.exists())
    await svc.discard()
    assert svc.view() is None and not part.exists()


async def test_discard_leaves_a_directory_at_the_partial_clones_name_that_is_not_one(svc, rig):
    rig.fakes.clone_result = False
    await in_review(svc)
    part = rig.checkout.with_name("app.setup-clone")
    part.mkdir()
    (part / "notes.txt").write_text("mine")
    await svc.discard()
    assert svc.view() is None and (part / "notes.txt").is_file()


async def test_discard_after_written_is_refused(svc):
    await in_review(svc)
    await svc.write({})
    with pytest.raises(SetupRefused) as e:
        await svc.discard()
    assert e.value.code == "state" and e.value.detail == {"state": "written"}


async def test_close_ends_the_setup(svc):
    await in_review(svc)
    await svc.write({})
    svc.close()
    assert svc.view() is None


async def test_recover_then_retry_continues_a_cut_setup(tmp_path, monkeypatch):
    rig = Rig(tmp_path, monkeypatch)
    first = rig.service()
    await first.start(new_project_payload())
    await first.aclose()                                  # the daemon stops in the middle of the clone
    assert json.loads(record_text(rig))["state"] == "cloning"
    svc = rig.service()
    svc.recover()
    view = svc.view()
    assert (view["state"], view["error"]) == ("clone_failed", CUT)
    await svc.retry()
    await svc.idle()
    assert svc.view()["state"] == "review"
    await svc.aclose()


async def _killed_after_the_renames(rig, svc) -> None:
    """A write whose files are live, then the record as it was before its save of `written`."""
    await in_review(svc)
    await svc.write({"APP_KEY": "k1"})
    record = svc.store.get("acme", "app")
    record.state, record.files_written = "review", []
    svc.store.save(record)


async def test_recover_takes_a_review_whose_files_are_live_as_written(svc, rig):
    await _killed_after_the_renames(rig, svc)
    files = svc.preview()["files"]
    again = rig.service()
    again.recover()
    view = again.view()
    assert (view["state"], view["error"], view["files_written"]) == ("written", "", files)
    assert view["env_added"] == [*SECRET_VARS, "APP_KEY"]
    assert "APP_KEY" in read_existing_vars(rig.env) and rig.environ["APP_KEY"] == "k1"


async def test_discard_of_a_review_whose_files_are_live_is_refused(svc, rig):
    await _killed_after_the_renames(rig, svc)
    before = rig.env.read_bytes()
    with pytest.raises(SetupRefused) as e:
        await svc.discard()
    assert e.value.code == "state" and e.value.detail == {"state": "review"}
    assert rig.env.read_bytes() == before and svc.view() is not None


# --- busy and left on the host ---

async def test_busy_names_a_clone_a_draft_or_a_write_under_way(svc, rig):
    assert svc.busy() == []
    record = SetupRecord(project_id="acme", repo_id="app", mode="new_project", state="cloning", answers={},
                         token_var="ACME_GITHUB_TOKEN")
    svc.store.save(record)
    assert svc.busy() == ["the setup of acme/app (cloning)"]
    record.state = "drafting"
    svc.store.save(record)
    assert svc.busy() == ["the setup of acme/app (drafting)"]
    record.state = "review"
    svc.store.save(record)
    assert svc.busy() == []


async def test_left_on_host_lines(svc, rig):
    # No workspace-trust line: a skill session runs in a checkout nobody trusted as in a trusted one.
    view = await in_review(svc)
    assert view["left_on_host"] == [PLUGINS, REVIEWER, DEPLOY]
    await svc.discard()
    view = await in_review(svc, new_project_payload(bug_skill="fix-it", task_skill="do-it"))
    assert view["both_own"] is True
    assert view["left_on_host"] == [OWN_SKILL, REVIEWER, DEPLOY]
    await svc.discard()
    view = await in_review(svc, new_project_payload(bug_skill="fix-it"))
    assert view["left_on_host"][:2] == [PLUGINS, OWN_SKILL]


# --- fix round 1: uploads, redrafts, discards and writes never run across one another ---

async def until(condition) -> None:
    for _ in range(500):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the condition never held")


async def test_an_upload_under_way_refuses_a_redraft_a_discard_and_a_write(svc, rig, monkeypatch):
    await in_review(svc)
    gate, entered = asyncio.Event(), []
    real = service_module.place_upload

    async def held(clone_dir, rel, body):
        entered.append(rel)
        await gate.wait()
        return await real(clone_dir, rel, body)

    monkeypatch.setattr(service_module, "place_upload", held)
    upload = asyncio.create_task(svc.upload("local.properties", b"sdk.dir=/sdk\n"))
    await until(lambda: entered)
    for refused in (svc.redraft(), svc.discard(), svc.write({})):
        with pytest.raises(SetupRefused) as e:
            await refused
        assert e.value.code == "state"
    gate.set()
    await upload
    assert len(rig.fakes.drafts) == 1 and svc.view()["state"] == "review"
    assert svc.view()["files"][0]["uploaded"] is not None


async def test_an_upload_is_refused_while_the_task_runs(svc, rig):
    rig.fakes.draft_gate = asyncio.Event()
    await svc.start(new_project_payload())
    await until(lambda: rig.fakes.drafts)
    with pytest.raises(SetupRefused) as e:
        await svc.upload("local.properties", b"x")
    assert e.value.code == "state"
    rig.fakes.draft_gate.set()
    await svc.idle()


async def test_the_draft_step_keeps_an_upload_saved_while_it_ran(svc, rig):
    await in_review(svc)
    rig.fakes.draft_gate = asyncio.Event()
    await svc.redraft()
    await until(lambda: len(rig.fakes.drafts) == 2)
    record = svc.store.get("acme", "app")
    record.uploads.append({"path": "local.properties", "size": 3, "at": "2026-12-08T10:00:00+00:00"})
    svc.store.save(record)
    (rig.checkout / "local.properties").write_text("x\n", encoding="utf-8")
    rig.fakes.draft_gate.set()
    await svc.idle()
    assert svc.view()["state"] == "review"
    assert [u["path"] for u in svc.store.get("acme", "app").uploads] == ["local.properties"]
    rig.fakes.draft_gate = None
    await svc.redraft()
    await svc.idle()
    assert (rig.checkout / "local.properties").absolute() in rig.fakes.drafts[2]["deny"]


# --- fix round 1: the fields' shape ---

@pytest.mark.parametrize("fields", [
    ["not", "an", "object"],
    {"test_all": 3},
    {"bug_types": "Bug"},
    {"build_env": ["JAVA_HOME", 1]},
    {"traps": [None]},
    {"required_files": [{"why": "no path"}]},
    {"required_files": ["local.properties"]},
    {"required_files": [{"path": "a", "why": 2}]},
])
async def test_fields_of_the_wrong_shape_are_refused(svc, fields):
    await in_review(svc)
    before = svc.view()["fields"]
    with pytest.raises(SetupRefused) as e:
        svc.save_fields(fields)
    assert e.value.code == "validation_failed" and list(e.value.detail["fields"]) == ["fields"]
    assert svc.view()["fields"] == before


async def test_save_fields_drops_unknown_keys_and_fills_a_missing_why(svc):
    await in_review(svc)
    view = svc.save_fields({"test_all": "make t", "extra": "x", "required_files": [{"path": "a"}]})
    assert view["fields"] == {"test_all": "make t", "required_files": [{"path": "a", "why": ""}]}


async def test_a_record_with_damaged_fields_still_gives_a_view_a_preview_and_an_upload(svc, rig):
    await in_review(svc)
    record = svc.store.get("acme", "app")
    record.fields = {**record.fields, "required_files": [{"why": "x"}, "y", {"path": "local.properties"}],
                     "build_env": ["JAVA_HOME", 5], "traps": "z", "owns": 7}
    svc.store.save(record)
    view = svc.view()
    assert [f["path"] for f in view["files"]] == ["local.properties"]
    assert view["variables"] == [{"name": "JAVA_HOME", "set": True}]
    assert svc.preview()["files"]
    await svc.upload("local.properties", b"x")
    record.fields = ["not an object"]
    svc.store.save(record)
    assert svc.view()["files"] == [] and svc.view()["fields"] == {}


# --- fix round 1: one discard at a time ---

async def test_two_discards_at_once_the_second_is_refused(svc, rig, monkeypatch):
    gate, entered, removed = asyncio.Event(), [], []

    async def stubborn(path, **kwargs):
        entered.append(path)
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await gate.wait()       # the git process takes its time to die
            raise

    real_remove = svc.store.remove
    monkeypatch.setattr(service_module, "clone_checkout", stubborn)
    monkeypatch.setattr(svc.store, "remove", lambda record: (removed.append(record.repo_id), real_remove(record)))
    await svc.start(new_project_payload())
    await until(lambda: entered)
    first = asyncio.create_task(svc.discard())
    await asyncio.sleep(0.05)
    for refused in (svc.discard(), svc.start(new_project_payload()), svc.retry()):
        with pytest.raises(SetupRefused) as e:
            await refused
        assert e.value.code == "state"
    gate.set()
    await first
    assert removed == ["app"] and svc.view() is None and read_existing_vars(rig.env) == {"OTHER"}


# --- fix round 1: a write cut by a restart ---

async def test_a_write_cut_by_a_restart_is_taken_back(svc, rig):
    await in_review(svc)
    record = svc.store.get("acme", "app")
    record.build_env_added = ["APP_KEY"]
    svc.store.save(record)
    with rig.env.open("a", encoding="utf-8") as f:
        f.write("export APP_KEY=k1\n")
    rig.environ["APP_KEY"] = "k1"
    svc.recover()
    view = svc.view()
    assert "APP_KEY" not in read_existing_vars(rig.env) and "APP_KEY" not in rig.environ
    assert svc.store.get("acme", "app").build_env_added == []
    assert view["error"] == "the write was cut by a restart: press Write config again"
    assert (await svc.write({"APP_KEY": "k2"}))["state"] == "written"


async def test_the_record_names_only_the_variables_the_write_adds(svc, rig, monkeypatch):
    view = await in_review(svc)
    svc.save_fields({**view["fields"], "build_env": ["APP_KEY", "OTHER"]})
    seen = []

    async def cut(record, **kwargs):
        seen.append(json.loads(record_text(rig))["build_env_added"])
        raise service_module.WriteFailed("cut")

    monkeypatch.setattr(service_module, "write_config", cut)
    with pytest.raises(SetupRefused):
        await svc.write({"APP_KEY": "k", "OTHER": "y"})
    assert seen == [["APP_KEY"]]
    assert svc.store.get("acme", "app").build_env_added == []
    # The record as the cut left it: recover takes back APP_KEY only, never OTHER, which was there before.
    record = svc.store.get("acme", "app")
    record.build_env_added = seen[0]
    svc.store.save(record)
    svc.recover()
    assert read_existing_vars(rig.env) >= {"OTHER"}
