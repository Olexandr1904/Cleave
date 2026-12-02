# tests/unit/test_skillflow_intake.py
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import shutil
import sqlite3
from types import SimpleNamespace

import pytest

from config.schemas import RepoConfig, RepoInfo, SkillFlowConfig, TelegramConfig
from integrations.base.tracker import TicketComment, TicketData
from orchestrator.reviewer.db import connect
from orchestrator.skillflow import intake as intake_module
from orchestrator.skillflow.compare_store import ComparisonStore
from orchestrator.skillflow.intake import SkillIntake, Taken, choose_skill
from orchestrator.pr_creation import PR_COMMENTS, tracker_writes_for_pr
from orchestrator.skillflow.store import SkillStore
from workspace.workspace import Stage

NOW = "2026-11-16T10:00:00+00:00"
T0 = datetime(2026, 11, 16, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def rig(tmp_path):
    meta = tmp_path / "ws" / "meta"
    (meta / "attachments").mkdir(parents=True)
    (meta / "ticket.md").write_text("# ACME-1")
    (meta / "attachments" / "a.png").write_bytes(b"png")
    ws = SimpleNamespace(meta_dir=meta, state=SimpleNamespace(
        ticket_id="ACME-1", repo_id="app", branch="feature/ACME-1-acme-1", model="claude-opus-5-5",
        current_state=Stage.ANALYSIS, workspace_root=str(tmp_path / "ws"), started_at="2026-11-16T09:59:00+00:00"))
    repo_cfg = RepoConfig(repo=RepoInfo(id="app"), ticket_flow="both",
                          telegram=TelegramConfig(default_chat_id="-100"),
                          skill_flow=SkillFlowConfig(bug_skill="fix-this", task_skill="implement-this"))
    conn = connect(tmp_path / "reviewer.db")
    r = SimpleNamespace(ws=ws, repo_cfg=repo_cfg, store=SkillStore(conn), comparisons=ComparisonStore(conn),
                        runs_dir=tmp_path / "runs", outside=tmp_path, woken=0)
    r.runs = r.store

    def wake():
        r.woken += 1

    r.intake = SkillIntake(r.store, r.runs_dir, lambda cfg: cfg.telegram.default_chat_id, wake, now=lambda: T0,
                           comparisons=r.comparisons)

    def ticket(**ticket_fields):
        return TicketData(id="ACME-1", url="https://acme.example/browse/ACME-1", summary="Login crashes",
                          description="", assignee="Ann", status="To Do", **ticket_fields)

    def create(**ticket_fields):
        return r.intake.create(ws, ticket(**ticket_fields), "acme", repo_cfg)

    r.ticket = ticket()
    r.create = create
    return r


def raising(error):
    def call(*args, **kwargs):
        raise error
    return call


def test_choose_skill():
    cfg = SkillFlowConfig(bug_skill="fix-this", task_skill="implement-this", bug_types=["Bug", "Defect"])
    assert [choose_skill(cfg, t) for t in ("Bug", "defect", "Story", "")] == ["fix-this", "fix-this", "implement-this", "implement-this"]

def test_both_creates_a_run_with_the_ticket_copy(rig):
    run = rig.create(issue_type="Bug")
    assert (run.state, run.skill, run.scope, run.ticket_id) == ("queued", "fix-this", "acme/app", "ACME-1")
    assert (run.model, run.summary, run.chat_id) == ("claude-opus-5-5", "Login crashes", "-100")
    assert run.facts == {"assignee": "Ann", "status": "To Do", "staged_branch": "feature/ACME-1-acme-1"}
    copy = rig.runs_dir / run.id / "ticket"
    assert (copy / "ticket.md").read_text() == "# ACME-1" and (copy / "attachments" / "a.png").exists()
    assert rig.woken == 1

def test_the_copy_is_a_snapshot(rig):
    run = rig.create()
    (rig.ws.meta_dir / "ba-analysis.md").write_text("staged agent output")
    assert not (rig.runs_dir / run.id / "ticket" / "ba-analysis.md").exists()

def test_staged_flow_creates_nothing(rig):
    rig.repo_cfg.ticket_flow = "staged"
    assert rig.create() is None and rig.store.runs_for_ticket("acme/app", "ACME-1") == []

def test_a_workspace_resumed_from_an_existing_pr_gets_no_run(rig):
    rig.ws.state.current_state = Stage.PR_REVIEW
    assert rig.create() is None

def test_a_repo_no_runner_serves_gets_no_run(rig):
    """A run no runner would ever take is never made: no row, no copy, no wake."""
    asked, woken = [], []
    intake = SkillIntake(rig.store, rig.runs_dir, lambda cfg: "-100", lambda: woken.append(1), now=lambda: T0,
                         serves=lambda scope: asked.append(scope) or False)
    ticket = TicketData(id="ACME-1", url="https://acme.example/browse/ACME-1", summary="Login crashes",
                        description="")
    assert intake.create(rig.ws, ticket, "acme", rig.repo_cfg) is None
    assert asked == ["acme/app"]
    assert rig.store.runs_for_ticket("acme/app", "ACME-1") == []
    assert not (rig.runs_dir.exists() and any(rig.runs_dir.iterdir())) and woken == []

@pytest.mark.parametrize("state, created", [("waiting", False), ("pr_open", False), ("no_change", False),
                                            ("dropped", True), ("failed", True)])
def test_one_live_run_per_ticket(rig, state, created):
    first = rig.create(); first.state = state; rig.store.save(first, NOW)
    assert (rig.create() is not None) is created

def test_the_copy_never_follows_a_symlink(rig):
    (rig.outside / "secret.txt").write_text("not a ticket file")
    (rig.outside / "secrets").mkdir()
    (rig.ws.meta_dir / "linked.md").symlink_to(rig.outside / "secret.txt")
    (rig.ws.meta_dir / "attachments" / "linked").symlink_to(rig.outside / "secrets")
    copy = rig.runs_dir / rig.create().id / "ticket"
    for name in ("linked.md", "attachments/linked"):
        assert not (copy / name).exists() and not (copy / name).is_symlink()
    assert (copy / "ticket.md").exists()

@pytest.mark.parametrize("failing", ["copy", "store"])
def test_a_failure_half_way_leaves_neither_a_run_nor_a_copy(rig, monkeypatch, failing):
    def boom(*_args, **_kwargs):
        raise OSError("disk full")
    if failing == "copy":
        monkeypatch.setattr(intake_module.shutil, "copytree", boom)
    else:
        monkeypatch.setattr(rig.store, "add_run", boom)
    with pytest.raises(OSError):
        rig.create()
    assert rig.store.runs_for_ticket("acme/app", "ACME-1") == []
    assert not (rig.runs_dir.exists() and any(rig.runs_dir.iterdir())) and rig.woken == 0

def test_a_copy_that_cannot_take_the_runs_name_ends_the_run(rig, monkeypatch):
    """The run is stored before its copy is renamed: a failed rename must not leave it queued without its files."""
    def boom(*_args, **_kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(intake_module.Path, "rename", boom)
    with pytest.raises(OSError, match="disk full"):
        rig.create()
    monkeypatch.undo()
    [run] = rig.store.runs_for_ticket("acme/app", "ACME-1")
    assert (run.state, run.reason) == ("failed", "ticket copy not stored: OSError")
    assert not any(rig.runs_dir.iterdir()) and rig.woken == 0
    assert rig.create() is not None                                     # an ended run lets the ticket in again

def test_a_run_gets_its_comparison(rig):
    run = rig.intake.create(rig.ws, rig.ticket, "acme", rig.repo_cfg)
    c = rig.comparisons.for_run(run.id)
    assert (c.scope, c.ticket_id, c.state, c.workspace_started_at) == ("acme/app", "ACME-1", "open", rig.ws.state.started_at)
    assert c.chat_id == run.chat_id and c.skill == run.skill
    assert (c.summary, c.workspace_root) == ("Login crashes", rig.ws.state.workspace_root)

def test_no_run_no_comparison(rig):
    rig.repo_cfg.ticket_flow = "staged"
    assert rig.intake.create(rig.ws, rig.ticket, "acme", rig.repo_cfg) is None
    assert rig.comparisons.newest_first() == []

def test_a_failed_comparison_add_fails_the_run(rig):
    rig.comparisons.add = raising(sqlite3.OperationalError("locked"))
    with pytest.raises(sqlite3.OperationalError):
        rig.intake.create(rig.ws, rig.ticket, "acme", rig.repo_cfg)
    (run,) = rig.runs.runs_for_ticket("acme/app", "ACME-1")
    assert run.state == "failed" and run.reason == "comparison not stored: OperationalError"
    assert rig.woken == 0


class FakeTracker:
    """Answers for the tickets it holds, none while `down`; records every call in order."""

    def __init__(self):
        self.tickets: dict[str, TicketData] = {}
        self.comments: dict[str, list[TicketComment]] = {}
        self.down = False
        self.calls: list[tuple] = []

    async def get_ticket(self, key):
        self.calls.append(("get_ticket", key))
        await asyncio.sleep(0)          # a real tracker answers over the network: another take runs meanwhile
        if self.down or key not in self.tickets:
            raise ConnectionError(key)
        return self.tickets[key]

    async def get_comments(self, key):
        self.calls.append(("get_comments", key))
        return self.comments.get(key, [])

    async def get_status_history(self, key):
        self.calls.append(("get_status_history", key))
        return []

    async def add_comment(self, key, text):
        self.calls.append(("add_comment", key, text))

    async def transition_ticket(self, key, status):
        self.calls.append(("transition_ticket", key, status))

    def calls_to(self, name):
        return [call[1:] for call in self.calls if call[0] == name]

    @property
    def transitions(self):
        return self.calls_to("transition_ticket")


@pytest.fixture
def standalone_rig(tmp_path):
    repo_cfg = RepoConfig(repo=RepoInfo(id="app"), ticket_flow="skill",
                          telegram=TelegramConfig(default_chat_id="-100"),
                          skill_flow=SkillFlowConfig(bug_skill="fix-this", task_skill="implement-this"))
    conn = connect(tmp_path / "reviewer.db")
    r = SimpleNamespace(repo_cfg=repo_cfg, conn=conn, store=SkillStore(conn), comparisons=ComparisonStore(conn),
                        runs_dir=tmp_path / "runs", tracker=FakeTracker(), woken=0, served=True, active=False,
                        asked=[], repos={"acme": ["app"]})

    def wake():
        r.woken += 1

    def staged_dir(project_id, repo_id, ticket_id):
        return tmp_path / "workspaces" / project_id / repo_id / "tickets" / ticket_id

    def staged_active(ticket_id):
        r.asked.append(ticket_id)
        return r.active

    r.staged_dir = staged_dir
    r.intake = SkillIntake(r.store, r.runs_dir, lambda cfg: cfg.telegram.default_chat_id, wake, now=lambda: T0,
                           serves=lambda scope: r.served, comparisons=r.comparisons,
                           default_model=lambda: "claude-haiku-5-5", staged_dir=staged_dir,
                           staged_active=staged_active, project_repos=lambda project_id: r.repos.get(project_id, []))

    async def take(*, explicit, repo_id="app", **ticket_fields):
        """A take of ACME-1, routed to `repo_id` of project acme."""
        ticket = TicketData(id="ACME-1", url="https://acme.example/browse/ACME-1", summary="Login crashes",
                            description="", assignee="Ann", status="To Do", **ticket_fields)
        r.tracker.tickets[ticket.id] = ticket
        return await r.intake.take(ticket, "acme", repo_id, repo_cfg, r.tracker, explicit=explicit)

    def add_run(state, scope="acme/app", now=NOW):
        run = r.store.add_run(scope, "ACME-1", now, skill="fix-this")
        run.state = state
        r.store.save(run, now)

    r.take = take
    r.add_run = add_run
    return r


def runs_of(rig):
    return rig.store.runs_for_ticket("acme/app", "ACME-1")


async def test_a_take_stores_a_standalone_run_with_the_tickets_files(standalone_rig):
    rig = standalone_rig
    rig.tracker.tickets["ACME-9"] = TicketData(id="ACME-9", url="https://acme.example/browse/ACME-9",
                                               summary="Sign-in", description="")
    taken = await rig.take(issue_type="Bug", linked_issues=[{"key": "ACME-9", "type": "Parent"}], explicit=False)
    run = taken.run
    assert taken.reason == ""
    assert (run.state, run.skill, run.standalone, run.scope) == ("queued", "fix-this", True, "acme/app")
    assert (run.summary, run.chat_id) == ("Login crashes", "-100")
    assert run.facts == {"assignee": "Ann", "status": "To Do"}          # no staged_branch
    assert [(stored.id, stored.standalone) for stored in runs_of(rig)] == [(run.id, True)]
    files = rig.runs_dir / run.id / "ticket"
    assert (files / "ticket.md").exists() and (files / "parent.md").exists()
    assert [path.name for path in rig.runs_dir.iterdir()] == [run.id]  # no staging directory left
    assert rig.comparisons.for_run(run.id) is None and rig.woken == 1

@pytest.mark.parametrize("provider, status", [("jira", "In Development"), ("trello", "in_progress")])
async def test_the_ticket_moves_to_in_progress_only_after_the_run_is_stored(standalone_rig, provider, status):
    rig = standalone_rig
    rig.repo_cfg.tracker.provider = provider
    rig.repo_cfg.tracker.jira.statuses.in_progress = "In Development"
    seen = []

    async def transition_ticket(key, to):
        seen.append((key, to, [(run.state, (rig.runs_dir / run.id / "ticket" / "ticket.md").exists())
                               for run in runs_of(rig)]))
    rig.tracker.transition_ticket = transition_ticket
    await rig.take(explicit=False)
    assert seen == [("ACME-1", status, [("queued", True)])]

async def test_a_move_that_fails_keeps_the_run(standalone_rig, caplog):
    rig = standalone_rig
    rig.tracker.transition_ticket = raising(ValueError("no transition to In Progress"))
    taken = await rig.take(explicit=False)
    [run] = runs_of(rig)
    assert (taken.run.id, run.state, rig.woken) == (run.id, "queued", 1)
    assert "Failed to transition ACME-1" in caplog.text

@pytest.mark.parametrize("failing", ["tracker", "disk"])
async def test_a_ticket_that_cannot_be_fetched_stores_nothing(standalone_rig, monkeypatch, failing):
    rig = standalone_rig
    if failing == "tracker":
        rig.tracker.down = True
    else:                               # the tracker answers, ticket.md cannot be written
        monkeypatch.setattr(intake_module.Path, "write_text", raising(OSError("disk full")))
    taken = await rig.take(explicit=False)
    monkeypatch.undo()
    assert taken == Taken(None, "ticket not fetched") and runs_of(rig) == []
    assert not any(rig.runs_dir.iterdir()) and rig.tracker.transitions == [] and rig.woken == 0

@pytest.mark.parametrize("labels, model, warning", [
    (["model-opus"], "claude-opus-5-5", None),
    ([], "claude-haiku-5-5", None),
    (["model-gpt"], "claude-haiku-5-5", "Unknown model label `model-gpt`"),
])
async def test_the_model_is_the_labels_else_the_default(standalone_rig, labels, model, warning):
    rig = standalone_rig
    taken = await rig.take(labels=labels, explicit=False)
    assert taken.run.model == model
    comments = rig.tracker.calls_to("add_comment")
    if warning is None:
        assert comments == []
    else:
        [(key, text)] = comments
        assert key == "ACME-1" and warning in text

async def test_a_model_warning_that_cannot_be_posted_is_only_logged(standalone_rig, caplog):
    rig = standalone_rig
    rig.tracker.add_comment = raising(ConnectionError("tracker down"))
    assert (await rig.take(labels=["model-gpt"], explicit=False)).run.model == "claude-haiku-5-5"
    assert "Failed to post model-label warning to ACME-1" in caplog.text

@pytest.mark.parametrize("state", ["queued", "pr_open", "dropped", "failed"])
async def test_the_scan_takes_a_ticket_once(standalone_rig, state):
    rig = standalone_rig
    rig.add_run(state)
    assert await rig.take(explicit=False) == Taken(None, f"already has a run ({state})")
    assert len(runs_of(rig)) == 1 and rig.tracker.calls == [] and rig.woken == 0

@pytest.mark.parametrize("state, taken", [("dropped", True), ("failed", True), ("pr_open", False), ("waiting", False)])
async def test_an_explicit_take_runs_an_ended_ticket_again(standalone_rig, state, taken):
    rig = standalone_rig
    rig.add_run(state)
    result = await rig.take(explicit=True)
    assert (result.run is not None, result.reason) == (taken, "" if taken else f"already has a run ({state})")
    assert len(runs_of(rig)) == (2 if taken else 1)

async def test_the_reason_names_the_newest_run_the_rule_looks_at(standalone_rig):
    rig = standalone_rig
    for state in ("pr_open", "waiting", "dropped"):
        rig.add_run(state)
    assert (await rig.take(explicit=False)).reason == "already has a run (dropped)"      # every run
    assert (await rig.take(explicit=True)).reason == "already has a run (waiting)"       # the runs not ended

async def test_a_ticket_the_staged_flow_worked_gets_a_skip_and_no_run(standalone_rig):
    rig = standalone_rig
    rig.staged_dir("acme", "app", "ACME-1").mkdir(parents=True)
    assert (await rig.take(explicit=False)) == Taken(None, "skipped: worked by the staged flow")
    assert rig.conn.execute("SELECT scope, ticket_id, reason, created_at FROM skill_skips").fetchall() == [
        ("acme/app", "ACME-1", "worked by the staged flow", NOW)]
    assert rig.tracker.calls == []
    shutil.rmtree(rig.staged_dir("acme", "app", "ACME-1"))
    assert (await rig.take(explicit=False)) == Taken(None, "skipped: worked by the staged flow")  # the skip holds
    assert (await rig.take(explicit=True)).run is not None              # an explicit take ignores it

async def test_a_skip_is_logged_when_it_is_recorded_only(standalone_rig, caplog):
    rig = standalone_rig
    rig.staged_dir("acme", "app", "ACME-1").mkdir(parents=True)
    with caplog.at_level(logging.INFO, logger="orchestrator.skillflow.intake"):
        await rig.take(explicit=False)
        await rig.take(explicit=False)                                  # the skip exists: nothing more
    assert [r.getMessage() for r in caplog.records if r.name == "orchestrator.skillflow.intake"] == [
        "Skill scan: ACME-1 skipped (acme/app): worked by the staged flow"]

async def test_a_host_without_the_staged_flow_looks_for_no_directory(standalone_rig):
    rig = standalone_rig
    rig.staged_dir("acme", "app", "ACME-1").mkdir(parents=True)
    rig.intake = SkillIntake(rig.store, rig.runs_dir, lambda cfg: "-100", lambda: None, now=lambda: T0)
    assert (await rig.take(explicit=False)).run is not None

async def test_an_explicit_take_is_refused_while_the_staged_workspace_works(standalone_rig):
    rig = standalone_rig
    rig.active = True
    assert await rig.take(explicit=True) == Taken(None, "already active")
    assert rig.asked == ["ACME-1"] and rig.tracker.calls == [] and runs_of(rig) == []

async def test_a_scan_take_is_refused_while_a_staged_workspace_with_no_directory_here_works(standalone_rig):
    """A working workspace of the ticket whose directory is under no repo of the project. No skip: the scan offers
    the ticket again."""
    rig = standalone_rig
    rig.active = True
    assert await rig.take(explicit=False) == Taken(None, "already active")
    assert rig.asked == ["ACME-1"] and rig.tracker.calls == [] and runs_of(rig) == []
    assert rig.conn.execute("SELECT COUNT(*) FROM skill_skips").fetchone() == (0,)

async def test_a_staged_workspace_still_working_gets_its_skip_at_the_first_scan(standalone_rig):
    """Its directory may be deleted before the workspace ends (a FAILED one, from the dashboard): the skip holds."""
    rig = standalone_rig
    rig.staged_dir("acme", "app", "ACME-1").mkdir(parents=True)
    rig.active = True
    assert await rig.take(explicit=False) == Taken(None, "skipped: worked by the staged flow")
    assert skips(rig) == [("acme/app", "ACME-1", "worked by the staged flow")]
    assert rig.tracker.calls == [] and runs_of(rig) == []
    shutil.rmtree(rig.staged_dir("acme", "app", "ACME-1"))
    rig.active = False
    assert await rig.take(explicit=False) == Taken(None, "skipped: worked by the staged flow")
    assert runs_of(rig) == []

async def test_two_takes_at_once_make_one_run(standalone_rig):
    rig = standalone_rig
    a, b = await asyncio.gather(rig.take(explicit=True), rig.take(explicit=True))
    assert sorted(t.run is not None for t in (a, b)) == [False, True]
    assert [t.reason for t in (a, b) if t.run is None] == ["already has a run (queued)"]
    assert len(runs_of(rig)) == 1

async def test_a_take_for_a_repo_no_runner_serves_gets_no_run(standalone_rig):
    rig = standalone_rig
    rig.served = False
    assert await rig.take(explicit=True) == Taken(None, "no skill runner serves acme/app")
    assert runs_of(rig) == [] and rig.tracker.calls == [] and rig.woken == 0
    assert not (rig.runs_dir.exists() and any(rig.runs_dir.iterdir()))

@pytest.mark.parametrize("failing", ["store", "rename"])
async def test_a_take_that_fails_half_way_leaves_no_queued_run_and_no_move(standalone_rig, monkeypatch, failing):
    rig = standalone_rig
    if failing == "store":
        monkeypatch.setattr(rig.store, "add_run", raising(OSError("disk full")))
    else:
        monkeypatch.setattr(intake_module.Path, "rename", raising(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        await rig.take(explicit=True)
    monkeypatch.undo()
    assert [(run.state, run.reason) for run in runs_of(rig)] == (
        [] if failing == "store" else [("failed", "ticket copy not stored: OSError")])
    assert not any(rig.runs_dir.iterdir()) and rig.tracker.transitions == [] and rig.woken == 0


# --- one ticket is worked once inside a project: android (label mobile) and backend (label api); ACME-1 carries both
# labels, so one take may route it to android and another to backend ---

def skips(rig):
    return rig.conn.execute("SELECT scope, ticket_id, reason FROM skill_skips").fetchall()

async def test_a_staged_workspace_under_another_repo_gets_a_skip_and_no_run(standalone_rig):
    """Scenario A: the staged flow worked ACME-1 under android; the scan routes it to backend, now on skill."""
    rig = standalone_rig
    rig.repos["acme"] = ["android", "backend"]
    rig.staged_dir("acme", "android", "ACME-1").mkdir(parents=True)
    assert await rig.take(explicit=False, repo_id="backend") == Taken(None, "skipped: worked by the staged flow")
    assert skips(rig) == [("acme/backend", "ACME-1", "worked by the staged flow")]
    assert rig.tracker.calls == [] and rig.woken == 0

async def test_a_skip_under_another_repo_holds(standalone_rig):
    rig = standalone_rig
    rig.repos["acme"] = ["android", "backend"]
    rig.store.add_skip("acme/android", "ACME-1", "worked by the staged flow", NOW)
    assert await rig.take(explicit=False, repo_id="backend") == Taken(None, "skipped: worked by the staged flow")
    assert skips(rig) == [("acme/android", "ACME-1", "worked by the staged flow")] and rig.tracker.calls == []

@pytest.mark.parametrize("state", ["queued", "failed"])
async def test_the_scan_leaves_a_ticket_with_a_run_under_another_repo(standalone_rig, state):
    rig = standalone_rig
    rig.repos["acme"] = ["android", "backend"]
    rig.add_run(state, scope="acme/android")
    assert await rig.take(explicit=False, repo_id="backend") == Taken(None, f"already has a run ({state})")
    assert rig.store.runs_for_ticket("acme/backend", "ACME-1") == [] and rig.tracker.calls == []

@pytest.mark.parametrize("state, taken", [("failed", True), ("waiting", False)])
async def test_an_explicit_take_looks_at_the_runs_under_every_repo(standalone_rig, state, taken):
    rig = standalone_rig
    rig.repos["acme"] = ["android", "backend"]
    rig.add_run(state, scope="acme/android")
    result = await rig.take(explicit=True, repo_id="backend")
    assert (result.run is not None, result.reason) == (taken, "" if taken else f"already has a run ({state})")

async def test_the_reason_names_the_newest_run_of_any_repo(standalone_rig):
    rig = standalone_rig
    rig.repos["acme"] = ["android", "backend"]
    rig.add_run("pr_open", scope="acme/backend", now="2026-11-16T09:00:00+00:00")
    rig.add_run("dropped", scope="acme/android", now="2026-11-16T09:30:00+00:00")
    assert (await rig.take(explicit=False, repo_id="backend")).reason == "already has a run (dropped)"

async def test_another_projects_run_skip_or_workspace_of_the_same_key_does_not_refuse(standalone_rig):
    rig = standalone_rig
    rig.repos.update({"acme": ["android", "backend"], "beta": ["android"]})
    rig.add_run("queued", scope="beta/android")
    rig.store.add_skip("beta/android", "ACME-1", "worked by the staged flow", NOW)
    rig.staged_dir("beta", "android", "ACME-1").mkdir(parents=True)
    taken = await rig.take(explicit=False, repo_id="backend")
    assert (taken.reason, taken.run.scope) == ("", "acme/backend")


# --- a ticket with Cleave's PR comment: the staged flow opened its PR, and its workspace may be gone ---

PR_7 = "https://github.com/acme/app/pull/7"


def comment(body, comment_id="10001", author="Cleave Bot"):
    return TicketComment(id=comment_id, author=author, created="2026-11-02", body=body)

@pytest.mark.parametrize("body", [f"PR opened: {PR_7}", f"Pipeline complete. PR ready for merge: {PR_7}"])
async def test_a_ticket_with_cleaves_pr_comment_is_skipped_by_the_scan(standalone_rig, body, caplog):
    rig = standalone_rig
    rig.tracker.comments["ACME-1"] = [comment("Can we also cover the tablet?", "10000", "Ann"), comment(body)]
    with caplog.at_level(logging.INFO, logger="orchestrator.skillflow.intake"):
        taken = await rig.take(labels=["model-gpt"], explicit=False)      # a label that would get a warning comment
    assert taken == Taken(None, "skipped: the ticket has Cleave's PR comment")
    assert runs_of(rig) == [] and skips(rig) == [("acme/app", "ACME-1", "the ticket has Cleave's PR comment")]
    assert rig.tracker.transitions == [] and rig.tracker.calls_to("add_comment") == [] and rig.woken == 0
    assert not any(rig.runs_dir.iterdir())                              # the fetched files are gone
    assert "Skill scan: ACME-1 skipped (acme/app): the ticket has Cleave's PR comment" in caplog.text
    assert (await rig.take(explicit=False)).reason == "skipped: worked by the staged flow"   # the skip holds

@pytest.mark.parametrize("body", [
    f"The bot wrote PR opened: {PR_7} but nothing came of it",
    f"Two things.\n\nPR opened: {PR_7} was closed by hand.",
    f"## Notes\n\nPR opened: {PR_7}",
    f"## Release notes (draft)\n\nPR opened: {PR_7}",
    f"Two things.\n\n## Release notes (draft)\n\nPR opened: {PR_7}",
])
async def test_a_human_comment_that_quotes_it_is_not_cleaves(standalone_rig, body):
    rig = standalone_rig
    rig.tracker.comments["ACME-1"] = [comment(body, author="Ann")]
    taken = await rig.take(explicit=False)
    assert taken.reason == "" and taken.run is not None and skips(rig) == []

async def test_an_explicit_take_of_a_ticket_with_cleaves_pr_comment_makes_a_run(standalone_rig):
    rig = standalone_rig
    rig.tracker.comments["ACME-1"] = [comment(f"PR opened: {PR_7}")]
    taken = await rig.take(explicit=True)
    assert taken.reason == "" and [run.id for run in runs_of(rig)] == [taken.run.id] and skips(rig) == []

async def test_the_texts_matched_are_the_ones_cleave_posts_once_a_pr_stands():
    from orchestrator.pipeline.actions.finalize import action_finalize

    tracker = FakeTracker()
    await tracker_writes_for_pr(tracker, RepoConfig(), "ACME-1", PR_7)
    await action_finalize(SimpleNamespace(state=SimpleNamespace(ticket_id="ACME-1", pr_url=PR_7)), None, "", tracker)
    posted = [text for _, text in tracker.calls_to("add_comment")]
    assert [next(p for p in PR_COMMENTS if text.startswith(p)) for text in posted] == list(PR_COMMENTS)
