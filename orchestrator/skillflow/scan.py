"""The label scan: every interval, the labelled tickets of each project's repos on `skill` go to the skill flow's
entrance (SkillIntake.take), as the staged poll creates workspaces for the other repos. It runs in its own task beside
the runner."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from contextlib import suppress

from config.schemas import LoadedProject
from integrations.base.tracker import TrackerInterface
from orchestrator.reviewer.service import _where
from orchestrator.skillflow.intake import SkillIntake
from orchestrator.skillflow.labelfree import is_label_free
from orchestrator.skillflow.models import QUEUE_STATES
from orchestrator.skillflow.store import SkillStore
from orchestrator.switches import scope_of
from orchestrator.ticket_prioritizer import filter_tickets, prioritize_tickets, route_tickets

logger = logging.getLogger(__name__)


class TicketScan:
    """Polls each project with a served repo on `skill` and offers the entrance that repo's tickets, in priority
    order, while the project's runs in the queue are fewer than its max_concurrent_tickets."""

    def __init__(self, projects: Mapping[str, LoadedProject], tracker_for: Callable[[str], TrackerInterface | None],
                 intake: SkillIntake, store: SkillStore, served: frozenset[str], *,
                 is_running: Callable[[str, str], bool], on_polled: Callable[[], None] = lambda: None,
                 interval_seconds: float = 300.0):
        self._projects = projects
        self._tracker_for = tracker_for
        self._intake = intake
        self._store = store
        self._served = served                # the scopes a runner takes runs of
        self._is_running = is_running        # (project, repo) -> whether its tickets are not paused
        self._on_polled = on_polled          # the daemon's "tracker answered" listener
        self._interval = interval_seconds

    async def loop(self, stop: asyncio.Event) -> None:
        """cycle() until `stop`, waiting interval_seconds or `stop` between two. Never raises (cancellation aside)."""
        while not stop.is_set():
            try:
                await self.cycle()
            except Exception as e:
                logger.warning("Label scan failed: %s", _where(e))
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop.wait(), self._interval)

    async def cycle(self) -> None:
        """One pass over every project. A project that raises (its tracker, the store) holds back only itself."""
        # A copy: a hot reload may add a project while a take waits on the tracker.
        for project_id, project in list(self._projects.items()):
            try:
                await self._scan(project_id, project)
            except Exception as e:
                logger.warning("Label scan of %s failed: %s", project_id, _where(e))

    async def _scan(self, project_id: str, project: LoadedProject) -> None:
        if is_label_free(project):
            return                           # its tickets are taken from To do or by hand, never by label
        repos = [repo_id for repo_id, cfg in project.repos.items()
                 if scope_of(project_id, repo_id) in self._served]
        tracker = self._tracker_for(project_id)
        if tracker is None or not any(self._is_running(project_id, repo_id) for repo_id in repos):
            return
        tracker_cfg = project.config.tracker
        labels = tracker_cfg.jira if tracker_cfg.provider == "jira" else tracker_cfg.trello
        tickets = await tracker.poll_tickets()
        self._on_polled()
        routed = route_tickets(
            filter_tickets(tickets, trigger_labels=labels.trigger_labels, ignore_labels=labels.ignore_labels), project)
        taking = [pt for pt in prioritize_tickets(routed)
                  if pt.repo_id in repos and self._is_running(project_id, pt.repo_id)]
        # Every repo's runs count, whatever its flow; a run parked for the operator holds no place.
        scopes = {scope_of(project_id, repo_id) for repo_id in project.repos}
        limit = project.config.parallelism.max_concurrent_tickets
        in_queue = self._in_queue(scopes)
        for pt in taking:
            if in_queue >= limit:
                return
            # Asked again before each take: a "tickets pause" may have come while an earlier take waited on the tracker.
            if not self._is_running(project_id, pt.repo_id):
                continue
            scope = scope_of(project_id, pt.repo_id)
            try:
                taken = await self._intake.take(pt.ticket, project_id, pt.repo_id, project.repos[pt.repo_id], tracker,
                                                explicit=False)
            except Exception as e:
                logger.warning("Skill run not taken for %s (%s): %s", pt.ticket.id, scope, _where(e))
                continue
            if taken.run is not None:
                logger.info("Skill run queued for %s (%s)", pt.ticket.id, scope)
                # Counted again, not added to: the runner may have moved runs on during the take.
                in_queue = self._in_queue(scopes)

    def _in_queue(self, scopes: set[str]) -> int:
        return sum(1 for run in self._store.in_states(QUEUE_STATES) if run.scope in scopes)
