# tests/unit/test_skillflow_manual.py
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from config.schemas import LoadedProject, ProjectConfig, ProjectInfo, RepoConfig, RepoInfo
from integrations.base.tracker import TicketData
from orchestrator.reviewer.db import connect
from orchestrator.skillflow.intake import Taken
from orchestrator.skillflow.manual import ManualTake
from orchestrator.skillflow.store import SkillStore
from orchestrator.switches import scope_of
from orchestrator.ticket_prioritizer import route_tickets

NOW = "2026-12-01T10:00:00+00:00"


class FakeTracker:
    """get_ticket answers with the ticket it knows under the key in any case, as Jira does, and raises for any other
    key; `asked` records every key."""

    def __init__(self, *tickets: TicketData):
        self.tickets = {t.id: t for t in tickets}
        self.asked: list[str] = []

    async def get_ticket(self, key):
        self.asked.append(key)
        if key.upper() not in self.tickets:
            raise LookupError(f"{key} does not exist")
        return self.tickets[key.upper()]


class FakeIntake:
    """The entrance: a ticket of a repo no runner serves (no skill_flow section) or with a run is refused, any other
    gets a queued run in the store, a ticket in `failing` raises. `calls` records every take."""

    def __init__(self, store: SkillStore):
        self.store = store
        self.calls: list[tuple] = []
        self.failing: dict[str, Exception] = {}

    async def take(self, ticket, project_id, repo_id, repo_cfg, tracker, *, explicit):
        self.calls.append((ticket.id, project_id, repo_id, repo_cfg, tracker, explicit))
        if ticket.id in self.failing:
            raise self.failing[ticket.id]
        scope = scope_of(project_id, repo_id)
        if not repo_cfg.skill_flow_set:
            return Taken(None, f"no skill runner serves {scope}")
        runs = self.store.runs_for_ticket(scope, ticket.id)
        if runs:
            return Taken(None, f"already has a run ({runs[-1].state})")
        return Taken(self.store.add_run(scope, ticket.id, NOW, skill="fix-this"))

    @property
    def offered(self) -> list[str]:
        return [key for key, *_ in self.calls]


def repo(repo_id: str, served: bool = True) -> RepoConfig:
    """A repo of the project; one not `served` has no skill_flow section, so no skill runner serves it."""
    return RepoConfig(repo=RepoInfo(id=repo_id), tracker_label=f"repo-{repo_id}", skill_flow_set=served)


def ticket(key: str, repo_id: str | None = "app") -> TicketData:
    labels = ["ai-pipeline"] + ([f"repo-{repo_id}"] if repo_id else [])
    return TicketData(id=key, url=f"https://acme.example/browse/{key}", summary=key, description="", labels=labels)


@pytest.fixture
def rig(tmp_path):
    """Project acme: app served, web and api not. Its tracker knows ACME-1, of app. The staged path
    answers every key it is given as queued, but those in `staged_refusing` with their reason."""
    store = SkillStore(connect(tmp_path / "reviewer.db"))
    tracker = FakeTracker(ticket("ACME-1"))
    r = SimpleNamespace(store=store, intake=FakeIntake(store), tracker=tracker, trackers={"acme": tracker},
                        paused=set(), globally=False, staged_calls=[], staged_refusing={})
    r.projects = {"acme": LoadedProject(config=ProjectConfig(project=ProjectInfo(id="acme")),
                                        repos={cfg.repo.id: cfg for cfg in (repo("app"), repo("web", served=False),
                                                                            repo("api", served=False))})}

    async def staged(ticket_ids):
        r.staged_calls.append(list(ticket_ids))
        return {"valid": [key for key in ticket_ids if key not in r.staged_refusing],
                "invalid": [f"{key}: {r.staged_refusing[key]}" for key in ticket_ids if key in r.staged_refusing]}

    async def take(ticket_ids):
        manual = ManualTake(r.projects, r.trackers, r.intake, staged=staged,
                            is_running=lambda project_id, repo_id: (not r.globally
                                                                    and scope_of(project_id, repo_id) not in r.paused),
                            paused_globally=lambda: r.globally)
        return await manual(ticket_ids)

    def run(scope, ticket_id, state):
        stored = r.store.add_run(scope, ticket_id, NOW, skill="fix-this")
        stored.state = state
        r.store.save(stored, NOW)
        return stored

    r.take, r.run = take, run
    return r


async def test_a_skill_repos_ticket_goes_to_the_entrance_as_explicit(rig):
    assert await rig.take(["ACME-1"]) == {"valid": ["ACME-1"], "invalid": []} and rig.staged_calls == []
    [(key, project_id, repo_id, repo_cfg, given, explicit)] = rig.intake.calls
    assert (key, project_id, repo_id, explicit) == ("ACME-1", "acme", "app", True)
    assert repo_cfg is rig.projects["acme"].repos["app"] and given is rig.tracker

async def test_a_routed_ticket_goes_to_the_entrance_and_any_other_to_the_staged_path(rig):
    for known in (ticket("ACME-2", "web"), ticket("ACME-3", "app"), ticket("ACME-4", "api"), ticket("ACME-5", None),
                  ticket("ACME-6", "app")):
        rig.tracker.tickets[known.id] = known
    rig.run("acme/app", "ACME-6", "queued")
    rig.staged_refusing["ACME-5"] = "no matching repo label in any project"
    answer = await rig.take(["ACME-2", "ACME-3", "ACME-4", "ACME-5", "ACME-6"])
    assert rig.staged_calls == [["ACME-5"]]                                    # routed to no repo
    assert rig.intake.offered == ["ACME-2", "ACME-3", "ACME-4", "ACME-6"]
    assert answer == {"valid": ["ACME-3"],
                      "invalid": ["ACME-2: no skill runner serves acme/web", "ACME-4: no skill runner serves acme/api",
                                  "ACME-6: already has a run (queued)",
                                  "ACME-5: no matching repo label in any project"]}

async def test_the_entrances_reason_is_the_answers(rig):
    rig.run("acme/app", "ACME-1", "pr_open")
    assert (await rig.take(["ACME-1"]))["invalid"] == ["ACME-1: already has a run (pr_open)"]

@pytest.mark.parametrize("globally", [True, False])
async def test_a_pause_refuses_the_take(rig, globally):
    if globally:
        rig.globally = True
        reason = 'tickets are paused globally — send "tickets start"'
    else:
        rig.paused.add("acme/app")
        reason = 'tickets are paused for acme/app — send "tickets start acme/app"'
    assert await rig.take(["ACME-1"]) == {"valid": [], "invalid": [f"ACME-1: {reason}"]}
    assert rig.intake.calls == [] and rig.staged_calls == []

async def test_a_ticket_no_tracker_knows_goes_to_the_staged_path(rig):
    rig.staged_refusing["ACME-9"] = "not found in any tracker"
    assert await rig.take(["ACME-9"]) == {"valid": [], "invalid": ["ACME-9: not found in any tracker"]}
    assert rig.staged_calls == [["ACME-9"]] and rig.intake.calls == []

async def test_the_first_tracker_that_knows_the_key_finds_it(rig):
    """A tracker that raises does not know the key; the next one is asked, and the ticket goes to the entrance with
    the tracker that answered. The answer names the ticket as that tracker does."""
    later = FakeTracker(ticket("ACME-1"))
    rig.trackers = {"beta": FakeTracker(), "acme": rig.tracker, "gamma": later}
    assert await rig.take(["acme-1", "acme-1"]) == {"valid": ["ACME-1"],
                                                    "invalid": ["ACME-1: already has a run (queued)"]}
    assert rig.trackers["beta"].asked == ["acme-1"] * 2 and later.asked == []
    assert [given for *_, given, _ in rig.intake.calls] == [rig.tracker] * 2

async def test_a_take_that_raises_holds_back_only_its_ticket(rig, caplog):
    rig.tracker.tickets["ACME-2"] = ticket("ACME-2")
    rig.intake.failing["ACME-1"] = OSError("no space at a private path")
    with caplog.at_level(logging.WARNING):
        answer = await rig.take(["ACME-1", "ACME-2"])
    assert answer == {"valid": ["ACME-2"], "invalid": ["ACME-1: internal error (OSError)"]}
    [record] = [r for r in caplog.records if r.name == "orchestrator.skillflow.manual"]
    assert "OSError at " in record.getMessage() and "private path" not in caplog.text

@pytest.mark.parametrize("android, backend", [(False, True), (True, False)])
async def test_a_ticket_with_two_repo_labels_goes_where_the_scan_sends_it(rig, android, backend):
    """android (label mobile) comes first in the config, backend (label api) second; ACME-5 carries api before mobile.
    The scan routes it by the first of its labels that names a repo (route_tickets): to backend, as "analyze" does."""
    project = LoadedProject(config=ProjectConfig(project=ProjectInfo(id="acme")), repos={
        "android": RepoConfig(repo=RepoInfo(id="android"), tracker_label="mobile", skill_flow_set=android),
        "backend": RepoConfig(repo=RepoInfo(id="backend"), tracker_label="api", skill_flow_set=backend)})
    rig.projects = {"acme": project}
    acme_5 = TicketData(id="ACME-5", url="https://acme.example/browse/ACME-5", summary="ACME-5", description="",
                        labels=["ai-pipeline", "api", "mobile"])
    rig.tracker.tickets["ACME-5"] = acme_5
    assert [pt.repo_id for pt in route_tickets([acme_5], project)] == ["backend"]
    await rig.take(["ACME-5"])
    # Served or not, backend's: the entrance refuses a repo no runner serves.
    assert [repo_id for _, _, repo_id, *_ in rig.intake.calls] == ["backend"] and rig.staged_calls == []
