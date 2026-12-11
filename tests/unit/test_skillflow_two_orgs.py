"""Two organizations that read one Jira project (the same host and key), one of them label-free at least: a ticket gets
one run between them, whether it comes by To do's Take, Take again, `analyze` or the label scan. The real SkillIntake,
ManualTake, AssignedTake, AssignedStore, AssignedPoll and TicketScan over fake trackers of one Jira site. Two labelled
projects on one key behave as before: each takes the ticket by its own labels."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from config.schemas import (
    JiraConfig,
    LoadedProject,
    ProjectConfig,
    ProjectInfo,
    RepoConfig,
    RepoInfo,
    SkillFlowConfig,
    TelegramConfig,
    TrackerConfig,
)
from integrations.base.tracker import TicketData
from orchestrator.reviewer.db import connect
from orchestrator.skillflow.assigned import AssignedPoll, AssignedTake, TakeAnswer
from orchestrator.skillflow.assigned_store import AssignedStore
from orchestrator.skillflow.intake import SkillIntake
from orchestrator.skillflow.labelfree import co_readers
from orchestrator.skillflow.manual import ManualTake
from orchestrator.skillflow.scan import TicketScan
from orchestrator.skillflow.store import SkillStore
from orchestrator.switches import scope_of

INITECH_JIRA = "https://initech.atlassian.net"
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)


class FakeJira:
    """The Jira site as one organization's tracker sees it: `site` is every tracker's one dict of tickets, each assigned
    to Cleave's account and in To Do."""

    def __init__(self, site: dict[str, TicketData]):
        self.site = site

    async def get_ticket(self, key):
        if key.upper() not in self.site:
            raise LookupError(key)
        return self.site[key.upper()]

    async def get_comments(self, key):
        return []

    async def get_status_history(self, key):
        return []

    async def add_comment(self, key, text):
        pass

    async def transition_ticket(self, key, status):
        pass

    async def add_labels(self, key, labels):
        ticket = self.site[key]
        self.site[key] = replace(ticket, labels=[*ticket.labels, *labels])

    async def list_assigned_todo(self):
        return list(self.site.values())

    async def poll_tickets(self):
        return list(self.site.values())


def organization(project_id: str, name: str, trigger_labels: list[str]) -> LoadedProject:
    """An organization on the Initech Jira, project SHOP, with one repo `pos`; labelled ones route by `repo-<id>`."""
    jira = JiraConfig(url=INITECH_JIRA, project_key="SHOP", trigger_labels=trigger_labels)
    pos = RepoConfig(repo=RepoInfo(id="pos"), ticket_flow="skill", tracker_label=f"repo-{project_id}" if trigger_labels
                     else "", telegram=TelegramConfig(default_chat_id="-100"),
                     skill_flow=SkillFlowConfig(bug_skill="fix-this", task_skill="implement-this"))
    return LoadedProject(config=ProjectConfig(project=ProjectInfo(id=project_id, name=name),
                                              tracker=TrackerConfig(jira=jira)), repos={"pos": pos})


@pytest.fixture
def rig(tmp_path):
    conn = connect(tmp_path / "reviewer.db")
    site = {"SHOP-1": TicketData(id="SHOP-1", url=f"{INITECH_JIRA}/browse/SHOP-1", summary="Crash", description="",
                                status="To Do", issue_type="Bug")}
    r = SimpleNamespace(site=site, projects={}, trackers={}, runs=SkillStore(conn), todo=AssignedStore(conn))

    def add(project_id, name, trigger_labels=()):
        r.projects[project_id] = organization(project_id, name, list(trigger_labels))
        r.trackers[project_id] = FakeJira(site)

    def served():
        return frozenset(scope_of(p, repo) for p, project in r.projects.items() for repo in project.repos)

    # As main.py builds it: the co-readers named by their project.name, else their id.
    r.intake = SkillIntake(r.runs, tmp_path / "runs", lambda cfg: "-100", lambda: None, now=lambda: NOW,
                           serves=lambda scope: scope in served(),
                           project_repos=lambda project_id: r.projects[project_id].repos,
                           co_readers=lambda project_id: [(other, r.projects[other].config.project.name or other)
                                                          for other in co_readers(r.projects, project_id)])

    async def not_taken(keys):
        return {"valid": [], "invalid": [f"{key}: not found, or its repo is not on the skill flow" for key in keys]}

    def manual():
        return ManualTake(r.projects, r.trackers, r.intake, staged=not_taken, is_running=lambda p, repo: True,
                          paused_globally=lambda: False, runs=r.runs, served=served())

    async def todo_take(project_id, key="SHOP-1", repo_id="pos"):
        take = manual()
        return await AssignedTake(r.projects, r.trackers.get, r.todo, take, runs=r.runs, served=served(),
                                  take_into=take.take_into)(project_id, key, repo_id)

    async def poll():
        await AssignedPoll(r.projects, r.trackers.get, r.todo, r.runs, served(), now=lambda: NOW).cycle()

    async def scan():
        await TicketScan(r.projects, r.trackers.get, r.intake, r.runs, served(), is_running=lambda p, repo: True).cycle()

    def listed(project_id):
        return [ticket.key for ticket in r.todo.listed(project_id)]

    def runs(project_id):
        return [(run.state, run.scope) for run in r.runs.runs_for_ticket(f"{project_id}/pos", "SHOP-1")]

    def end(project_id, state="dropped"):
        [run] = r.runs.runs_for_ticket(f"{project_id}/pos", "SHOP-1")
        run.state = state
        r.runs.save(run, NOW.isoformat())

    def label_for(project_id):
        r.site["SHOP-1"] = replace(r.site["SHOP-1"], labels=["ai-pipeline", f"repo-{project_id}"])

    r.add, r.manual, r.todo_take, r.poll, r.scan, r.listed, r.runs_of, r.end, r.label_for = (
        add, manual, todo_take, poll, scan, listed, runs, end, label_for)
    return r


async def test_two_label_free_organizations_take_a_ticket_once(rig):
    rig.add("a", "Shop A", [])
    rig.add("b", "Shop B", [])
    await rig.poll()
    assert rig.listed("a") == rig.listed("b") == ["SHOP-1"]
    assert await rig.todo_take("a") == TakeAnswer("done", "Taken.")
    assert await rig.todo_take("b") == TakeAnswer("refused", "Not taken: Shop A already has a run for it.")
    assert rig.runs_of("a") == [("queued", "a/pos")] and rig.runs_of("b") == []
    assert rig.listed("b") == []                       # the refused card does not come back
    await rig.poll()
    assert rig.listed("a") == rig.listed("b") == []    # nor at the next read
    # Take again in B (its run's scope) and the take field are refused the same way.
    assert await rig.manual()(["SHOP-1"], scope="b/pos") == {
        "valid": [], "invalid": ["SHOP-1: Shop A already has a run for it"]}
    assert rig.runs_of("b") == []


async def test_an_ended_run_in_the_other_organization_does_not_block(rig):
    rig.add("a", "Shop A", [])
    rig.add("b", "Shop B", [])
    await rig.poll()
    await rig.todo_take("a")
    rig.end("a")
    await rig.poll()
    assert rig.listed("b") == ["SHOP-1"]
    assert await rig.todo_take("b") == TakeAnswer("done", "Taken.")
    assert rig.runs_of("b") == [("queued", "b/pos")]


async def test_a_label_free_take_is_refused_while_a_labelled_organization_runs_the_ticket(rig):
    rig.add("p", "Payments", ["ai-pipeline"])
    rig.add("l", "Shop", [])
    await rig.poll()
    assert rig.listed("l") == ["SHOP-1"]
    rig.label_for("p")
    assert await rig.manual()(["SHOP-1"]) == {"valid": ["SHOP-1"], "invalid": []}   # analyze: routed to p by its label
    assert await rig.todo_take("l") == TakeAnswer("refused", "Not taken: Payments already has a run for it.")
    assert rig.runs_of("l") == [] and rig.listed("l") == []
    await rig.poll()
    assert rig.listed("l") == []


async def test_a_labelled_scan_does_not_take_a_ticket_a_label_free_organization_runs(rig):
    """The rule's other side: the scope rule counts a labelled project and a label-free one as co-readers both ways,
    so the labelled project's label scan leaves the ticket alone (and To do lists it nowhere) while the label-free
    organization's run has not ended; once it ends, the scan takes it."""
    rig.add("p", "Payments", ["ai-pipeline"])
    rig.add("l", "Shop", [])
    await rig.poll()
    assert await rig.todo_take("l") == TakeAnswer("done", "Taken.")
    rig.label_for("p")
    await rig.scan()
    assert rig.runs_of("p") == []
    await rig.poll()
    assert rig.listed("p") == rig.listed("l") == []
    rig.end("l")
    await rig.scan()
    assert rig.runs_of("p") == [("queued", "p/pos")]


async def test_two_labelled_projects_on_one_key_behave_as_before(rig):
    """Neither is label-free: each takes the ticket by its own labels, as on master, a run in the other or not."""
    rig.add("p", "Payments", ["ai-pipeline"])
    rig.add("q", "Kiosk", ["ai-pipeline"])
    assert co_readers(rig.projects, "p") == co_readers(rig.projects, "q") == []
    rig.label_for("p")
    assert await rig.manual()(["SHOP-1"]) == {"valid": ["SHOP-1"], "invalid": []}
    rig.label_for("q")
    await rig.scan()
    assert rig.runs_of("p") == [("queued", "p/pos")] and rig.runs_of("q") == [("queued", "q/pos")]
