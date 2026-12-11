# tests/unit/test_skillflow_scan.py
from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest

from config.schemas import LoadedProject, ParallelismConfig, ProjectConfig, ProjectInfo, RepoConfig, RepoInfo
from integrations.base.tracker import TicketData
from orchestrator.reviewer.db import connect
from orchestrator.skillflow.intake import Taken
from orchestrator.skillflow.scan import TicketScan
from orchestrator.skillflow.store import SkillStore
from orchestrator.switches import scope_of

NOW = "2026-12-01T10:00:00+00:00"


class FakeTracker:
    """poll_tickets answers with `tickets`, or raises `error` while it is set; `polls` counts the calls."""

    def __init__(self):
        self.tickets: list[TicketData] = []
        self.error: Exception | None = None
        self.polls = 0

    async def poll_tickets(self):
        self.polls += 1
        if self.error is not None:
            raise self.error
        return self.tickets


class FakeIntake:
    """The entrance as the scan sees it: a ticket with a run is left, any other gets a queued run in the store, a
    ticket in `failing` raises. `calls` records every take."""

    def __init__(self, store: SkillStore):
        self.store = store
        self.calls: list[tuple] = []
        self.failing: dict[str, Exception] = {}

    async def take(self, ticket, project_id, repo_id, repo_cfg, tracker, *, explicit):
        self.calls.append((ticket.id, project_id, repo_id, repo_cfg, tracker, explicit))
        if ticket.id in self.failing:
            raise self.failing[ticket.id]
        scope = scope_of(project_id, repo_id)
        runs = self.store.runs_for_ticket(scope, ticket.id)
        if runs:
            return Taken(None, f"already has a run ({runs[-1].state})")
        return Taken(self.store.add_run(scope, ticket.id, NOW, skill="fix-this"))

    @property
    def offered(self) -> list[tuple[str, str]]:
        return [(key, scope_of(project_id, repo_id)) for key, project_id, repo_id, *_ in self.calls]


def repo(repo_id: str, served: bool = True) -> RepoConfig:
    """A repo of the project; one not `served` has no skill_flow section, so no skill runner serves it."""
    return RepoConfig(repo=RepoInfo(id=repo_id), tracker_label=f"repo-{repo_id}", skill_flow_set=served)


def ticket(key: str, repo_id: str = "app", labels=("ai-pipeline",), **fields) -> TicketData:
    return TicketData(id=key, url=f"https://acme.example/browse/{key}", summary=key, description="",
                      labels=[*labels, f"repo-{repo_id}"], **fields)


@pytest.fixture
def rig(tmp_path):
    store = SkillStore(connect(tmp_path / "reviewer.db"))
    r = SimpleNamespace(store=store, intake=FakeIntake(store), projects={}, trackers={}, served=set(), paused=set(),
                        polled=0)

    def add(project_id, *repos, provider="jira", max_tickets=7, tracker=True):
        """The project, each repo of it with a section served; its tracker, None without one."""
        config = ProjectConfig(project=ProjectInfo(id=project_id),
                               parallelism=ParallelismConfig(max_concurrent_tickets=max_tickets))
        config.tracker.provider = provider
        r.projects[project_id] = LoadedProject(config=config, repos={cfg.repo.id: cfg for cfg in repos})
        r.served |= {scope_of(project_id, cfg.repo.id) for cfg in repos if cfg.skill_flow_set}
        if tracker:
            r.trackers[project_id] = FakeTracker()
        return r.trackers.get(project_id)

    def heard():
        r.polled += 1

    def new_scan(**kwargs):
        return TicketScan(r.projects, r.trackers.get, r.intake, r.store, frozenset(r.served),
                          is_running=lambda project_id, repo_id: scope_of(project_id, repo_id) not in r.paused,
                          on_polled=heard, **kwargs)

    async def cycle():
        await new_scan().cycle()

    def run(scope, ticket_id, state):
        stored = r.store.add_run(scope, ticket_id, NOW, skill="fix-this")
        stored.state = state
        r.store.save(stored, NOW)
        return stored

    def queued():
        return sorted((stored.scope, stored.ticket_id) for stored in r.store.in_states(("queued",)))

    r.add, r.new_scan, r.cycle, r.run, r.queued = add, new_scan, cycle, run, queued
    return r


def scan_records(caplog):
    return [record.getMessage() for record in caplog.records if record.name == "orchestrator.skillflow.scan"]


async def test_the_scan_takes_the_tickets_of_skill_repos_only(rig, caplog):
    tracker = rig.add("acme", repo("app"), repo("web", served=False), repo("api", served=False))
    tracker.tickets = [ticket("ACME-1", "app"), ticket("ACME-2", "web"), ticket("ACME-3", "api")]
    with caplog.at_level(logging.INFO):
        await rig.cycle()
    [(key, project_id, repo_id, repo_cfg, given, explicit)] = rig.intake.calls
    assert (key, project_id, repo_id, explicit) == ("ACME-1", "acme", "app", False)
    assert repo_cfg is rig.projects["acme"].repos["app"] and given is tracker
    assert rig.queued() == [("acme/app", "ACME-1")]
    assert scan_records(caplog) == ["Skill run queued for ACME-1 (acme/app)"]
    caplog.clear()
    with caplog.at_level(logging.INFO):
        await rig.cycle()                                       # offered again: the entrance leaves it, unlogged
    assert rig.intake.offered == [("ACME-1", "acme/app")] * 2
    assert rig.queued() == [("acme/app", "ACME-1")] and scan_records(caplog) == []

@pytest.mark.parametrize("provider", ["jira", "trello"])
async def test_the_labels_are_read_from_the_projects_provider(rig, provider):
    tracker = rig.add("acme", repo("app"), provider=provider)
    other = "trello" if provider == "jira" else "jira"
    tracker_cfg = rig.projects["acme"].config.tracker
    for name in ("jira", "trello"):
        getattr(tracker_cfg, name).trigger_labels = [f"{name}-go"]
        getattr(tracker_cfg, name).ignore_labels = [f"{name}-hold"]
    tracker.tickets = [ticket("ACME-1", labels=[f"{provider}-go"]),
                       ticket("ACME-2", labels=[f"{provider}-go", f"{provider}-hold"]),
                       ticket("ACME-3", labels=[f"{other}-go"]),
                       ticket("ACME-4", labels=[f"{provider}-go", f"{other}-hold"])]
    await rig.cycle()
    assert [key for key, _ in rig.intake.offered] == ["ACME-1", "ACME-4"]

async def test_a_project_with_every_skill_repo_paused_is_not_polled(rig):
    tracker = rig.add("acme", repo("app"), repo("api"), repo("web", served=False))
    tracker.tickets = [ticket("ACME-1", "app"), ticket("ACME-2", "web")]
    rig.paused |= {"acme/app", "acme/api"}                      # the staged repo still runs
    await rig.cycle()
    assert (tracker.polls, rig.polled, rig.intake.calls) == (0, 0, [])

async def test_a_label_free_project_is_not_polled(rig):
    free = rig.add("initech", repo("app"))
    free.tickets = [ticket("SHOP-1", labels=())]
    rig.projects["initech"].config.tracker.jira.trigger_labels = []
    labelled = rig.add("acme", repo("app"))
    labelled.tickets = [ticket("ACME-1")]
    await rig.cycle()
    assert (free.polls, labelled.polls, rig.polled) == (0, 1, 1)
    assert rig.intake.offered == [("ACME-1", "acme/app")]

async def test_a_paused_repo_is_left_while_its_neighbour_is_taken(rig):
    tracker = rig.add("acme", repo("app"), repo("api"))
    tracker.tickets = [ticket("ACME-1", "app"), ticket("ACME-2", "api")]
    rig.paused.add("acme/app")
    await rig.cycle()
    assert rig.intake.offered == [("ACME-2", "acme/api")]

async def test_a_pause_sent_during_a_take_stops_the_takes_after_it(rig):
    tracker = rig.add("acme", repo("app"), repo("api"))
    tracker.tickets = [ticket("ACME-1", priority="High"), ticket("ACME-2", priority="Low"),
                       ticket("ACME-3", "api", priority="Lowest")]
    take = rig.intake.take

    async def pausing(*args, **kwargs):
        rig.paused.add("acme/app")          # "tickets pause acme/app" arrives while the tracker answers
        return await take(*args, **kwargs)

    rig.intake.take = pausing
    await rig.cycle()
    assert rig.intake.offered == [("ACME-1", "acme/app"), ("ACME-3", "acme/api")]   # the neighbour still runs

async def test_tickets_are_taken_in_priority_order(rig):
    tracker = rig.add("acme", repo("app"))
    tracker.tickets = [ticket("ACME-1", priority="Low", created="2026-11-01"),
                       ticket("ACME-2", priority="High", created="2026-11-03"),
                       ticket("ACME-3", priority="High", created="2026-11-02"),
                       ticket("ACME-4", priority="Low", created="2026-11-04", sprint="Sprint 9")]
    await rig.cycle()
    assert [key for key, _ in rig.intake.offered] == ["ACME-4", "ACME-3", "ACME-2", "ACME-1"]

async def test_the_scan_stops_at_the_projects_capacity(rig):
    tracker = rig.add("acme", repo("app"), repo("web", served=False), max_tickets=2)
    tracker.tickets = [ticket("ACME-1"), ticket("ACME-2")]
    rig.run("acme/app", "ACME-8", "queued")
    other = rig.run("acme/web", "ACME-9", "running")            # every repo of the project counts
    rig.run("beta/app", "BETA-1", "running")                    # another project's run holds no place here
    await rig.cycle()
    assert rig.intake.offered == []
    other.state = "waiting"                                     # parked for the operator: out of the queue
    rig.store.save(other, NOW)
    await rig.cycle()
    assert rig.intake.offered == [("ACME-1", "acme/app")]      # its run takes the place ACME-2 would need

async def test_a_tracker_that_raises_costs_that_project_one_cycle(rig, caplog):
    down = rig.add("acme", repo("app"))
    down.tickets = [ticket("ACME-1", "app")]
    rig.add("beta", repo("web")).tickets = [ticket("BETA-1", "web")]
    down.error = ConnectionError("tracker says go away")
    with caplog.at_level(logging.WARNING):
        await rig.cycle()
    assert rig.intake.offered == [("BETA-1", "beta/web")]
    assert "ConnectionError" in caplog.text and "go away" not in caplog.text
    down.error = None
    await rig.cycle()
    assert rig.queued() == [("acme/app", "ACME-1"), ("beta/web", "BETA-1")]

async def test_a_take_that_raises_holds_back_only_its_ticket(rig, caplog):
    tracker = rig.add("acme", repo("app"))
    tracker.tickets = [ticket("ACME-1", priority="High"), ticket("ACME-2", priority="Low")]
    rig.intake.failing["ACME-1"] = OSError("no space at a private path")
    with caplog.at_level(logging.WARNING):
        await rig.cycle()
    assert rig.intake.offered == [("ACME-1", "acme/app"), ("ACME-2", "acme/app")]
    assert rig.queued() == [("acme/app", "ACME-2")]
    assert "OSError" in caplog.text and "private path" not in caplog.text
    del rig.intake.failing["ACME-1"]
    await rig.cycle()
    assert rig.queued() == [("acme/app", "ACME-1"), ("acme/app", "ACME-2")]

async def test_a_project_added_during_a_cycle_does_not_end_it(rig):
    rig.add("acme", repo("app")).tickets = [ticket("ACME-1")]
    rig.add("beta", repo("web")).tickets = [ticket("BETA-1", "web")]
    take = rig.intake.take

    async def reloading(*args, **kwargs):
        if "gamma" not in rig.projects:
            rig.add("gamma", repo("web"))      # a hot reload adds a project while the tracker answers
        return await take(*args, **kwargs)

    rig.intake.take = reloading
    await rig.cycle()
    assert rig.intake.offered == [("ACME-1", "acme/app"), ("BETA-1", "beta/web")]

async def test_the_poll_listener_hears_each_answer(rig):
    rig.add("acme", repo("app"))                                # answers with no ticket
    rig.add("beta", repo("web")).tickets = [ticket("BETA-1", "web")]
    rig.add("gamma", repo("web")).error = ConnectionError()     # no answer
    staged = rig.add("delta", repo("web", served=False))            # not polled
    rig.add("omega", repo("web"), tracker=False)
    await rig.cycle()
    assert rig.polled == 2 and staged.polls == 0
    await rig.cycle()
    assert rig.polled == 4

async def test_a_repo_no_runner_serves_is_left(rig):
    tracker = rig.add("acme", repo("app"), repo("api"))
    tracker.tickets = [ticket("ACME-1", "app"), ticket("ACME-2", "api")]
    alone = rig.add("beta", repo("web"))
    rig.served -= {"acme/app", "beta/web"}
    await rig.cycle()
    assert rig.intake.offered == [("ACME-2", "acme/api")]
    assert alone.polls == 0                                     # its only skill repo unserved: not polled

async def test_the_loop_survives_a_failing_cycle_and_stops(rig):
    calls = []

    async def cycle():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        stop.set()

    stop = asyncio.Event()
    scan = rig.new_scan(interval_seconds=0.01)
    scan.cycle = cycle
    await asyncio.wait_for(scan.loop(stop), timeout=2)
    assert len(calls) == 2
