"""The To do column: the operator's assigned tickets that Cleave does not take, read by a poll beside the label scan
and stored for the Tickets view; its Take labels one and hands it to the board's take."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime

from config.schemas import LoadedProject
from integrations.base.tracker import TicketData, TrackerInterface
from orchestrator.reviewer.service import _where, utcnow
from orchestrator.skillflow.assigned_store import AssignedStore, AssignedTicket
from orchestrator.skillflow.models import ENDED_STATES
from orchestrator.skillflow.store import SkillStore
from orchestrator.switches import scope_of

logger = logging.getLogger(__name__)

TODO_LIMIT = 100


def eligible_repos(project: LoadedProject, project_id: str, served: frozenset[str]) -> dict[str, str]:
    """tracker_label -> repo id, for the project's repos a ticket can be taken into: on skill, served, labelled."""
    return {cfg.tracker_label: repo_id for repo_id, cfg in project.repos.items()
            if cfg.tracker_label and cfg.ticket_flow == "skill" and scope_of(project_id, repo_id) in served}


def _labels(project: LoadedProject):
    tracker = project.config.tracker
    return tracker.jira if tracker.provider == "jira" else tracker.trello


def ticket_of(ticket: TicketData, project: LoadedProject, project_id: str,
              served: frozenset[str]) -> AssignedTicket | None:
    """The stored ticket, or None when the label scan takes it as it is, or an ignore label keeps it out."""
    rules = _labels(project)
    if any(label in rules.ignore_labels for label in ticket.labels):
        return None
    eligible = eligible_repos(project, project_id, served)
    repo_labels = {cfg.tracker_label: repo_id for repo_id, cfg in project.repos.items() if cfg.tracker_label}
    # The first repo label in the ticket's order routes it, as route_tickets does.
    routed = next((repo_labels[label] for label in ticket.labels if label in repo_labels), None)
    offers: tuple[str, ...] = ()
    blocked = ""
    if routed is None:
        offers = tuple(eligible.values())
    elif routed in eligible.values():
        if all(label in ticket.labels for label in rules.trigger_labels):
            return None
        offers = (routed,)
    else:
        blocked = routed
    return AssignedTicket(key=ticket.id, summary=ticket.summary, status=ticket.status, priority=ticket.priority,
                          issue_type=ticket.issue_type, url=ticket.url, labels=tuple(ticket.labels), offers=offers,
                          blocked=blocked)


def _said(e: BaseException) -> str:
    """An error as the column shows it: its class, and a forge's HTTP status; never its message (not our text)."""
    response = getattr(e, "response", None)
    status = getattr(response, "status_code", None)
    return f"{type(e).__name__} {status}" if isinstance(status, int) else type(e).__name__


class AssignedPoll:
    """Reads each project's assigned To Do tickets every interval_seconds and stores those of the To do column."""

    def __init__(self, projects: Mapping[str, LoadedProject], tracker_for: Callable[[str], TrackerInterface | None],
                 store: AssignedStore, runs: SkillStore, served: frozenset[str], *,
                 interval_seconds: float = 300.0, now: Callable[[], datetime] = utcnow):
        self._projects = projects
        self._tracker_for = tracker_for
        self._store = store
        self._runs = runs
        self._served = served
        self._interval = interval_seconds
        self._now = now

    async def loop(self, stop: asyncio.Event) -> None:
        """cycle() until `stop`, waiting interval_seconds or `stop` between two. Never raises (cancellation aside)."""
        while not stop.is_set():
            try:
                await self.cycle()
            except Exception as e:
                logger.warning("Assigned poll failed: %s", _where(e))
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop.wait(), self._interval)

    async def cycle(self) -> None:
        for project_id, project in list(self._projects.items()):
            try:
                await self._poll(project_id, project)
            except Exception as e:
                logger.warning("Assigned poll of %s failed: %s", project_id, _said(e))
                self._store.failed(project_id, _said(e)[:300], self._now().isoformat())

    async def _poll(self, project_id: str, project: LoadedProject) -> None:
        tracker = self._tracker_for(project_id)
        if tracker is None or not eligible_repos(project, project_id, self._served):
            return
        tickets = await tracker.list_assigned_todo()
        if tickets is None:
            return
        scopes = [scope_of(project_id, repo_id) for repo_id in project.repos]
        kept = []
        for ticket in tickets:
            stored = ticket_of(ticket, project, project_id, self._served)
            if stored is None or any(run.state not in ENDED_STATES for scope in scopes
                                     for run in self._runs.runs_for_ticket(scope, ticket.id)):
                continue
            kept.append(stored)
        self._store.replace(project_id, kept[:TODO_LIMIT], self._now().isoformat())


@dataclass(frozen=True)
class TakeAnswer:
    state: str   # "done" | "refused"
    text: str


class AssignedTake:
    """Take on a To do card: label the stored ticket for the repo its card offered, then the board's take."""

    def __init__(self, projects: Mapping[str, LoadedProject], tracker_for: Callable[[str], TrackerInterface | None],
                 store: AssignedStore, take: Callable[[list[str]], Awaitable[dict[str, list[str]]]]):
        self._projects = projects
        self._tracker_for = tracker_for
        self._store = store
        self._take = take

    async def __call__(self, project_id: str, key: str, repo_id: str) -> TakeAnswer | None:
        """None: the key is not in the project's list, or the repo is not one its card offers."""
        project = self._projects.get(project_id)
        tracker = self._tracker_for(project_id)
        if project is None or tracker is None:
            return None
        # Claimed before the write: of two presses only one labels.
        ticket = self._store.claim(project_id, key)
        if ticket is None:
            return None
        if repo_id not in ticket.offers:
            self._store.restore(project_id, ticket)
            return None
        wanted = [*_labels(project).trigger_labels, project.repos[repo_id].tracker_label]
        missing = [label for label in dict.fromkeys(wanted) if label not in ticket.labels]
        if missing:
            try:
                await tracker.add_labels(key, missing)
            except Exception as e:
                self._store.restore(project_id, ticket)
                return TakeAnswer("refused", f"Not labelled: {_said(e)}. Nothing was taken.")
        answer = await self._take([key])
        if answer["valid"]:
            return TakeAnswer("done", "Labelled and taken.")
        refusal = answer["invalid"][0] if answer["invalid"] else "no answer"
        refusal = refusal.removeprefix(f"{key}: ")
        return TakeAnswer("refused", f"Labelled; not taken: {refusal}. The label scan takes it when it can.")
