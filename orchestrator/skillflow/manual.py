"""The explicit take: the tickets an operator names ("analyze KEY") that are routed to a repo go to the skill flow's
entrance (SkillIntake.take) as explicit takes, which refuses a repo no runner serves; every other key (one no tracker
knows, or routed to no repo) goes to the staged path unchanged. The lookup and
routing live here, not in orchestrator/ingest.py, so the staged path can be deleted without touching them."""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping

from config.schemas import LoadedProject, RepoConfig
from integrations.base.tracker import TicketData, TrackerInterface
from orchestrator.reviewer.service import _where
from orchestrator.skillflow.intake import SkillIntake
from orchestrator.switches import scope_of

logger = logging.getLogger(__name__)


class ManualTake:
    """The daemon's analyze callback. Answers {"valid": [taken keys], "invalid": ["KEY: reason", ...]}, the skill
    flow's answers before the staged path's."""

    def __init__(self, projects: Mapping[str, LoadedProject], trackers: Mapping[str, TrackerInterface],
                 intake: SkillIntake, *, staged: Callable[[list[str]], Awaitable[dict[str, list[str]]]],
                 is_running: Callable[[str, str], bool], paused_globally: Callable[[], bool]):
        self._projects = projects
        self._trackers = trackers
        self._intake = intake
        self._staged = staged                    # the staged path's analyze callback
        self._is_running = is_running            # (project, repo) -> whether its tickets are not paused
        self._paused_globally = paused_globally  # whether the global tickets switch is paused

    async def __call__(self, ticket_ids: list[str]) -> dict[str, list[str]]:
        valid: list[str] = []
        invalid: list[str] = []
        rest: list[str] = []    # the staged path's: unknown to every tracker, or routed to no repo
        for key in ticket_ids:
            found = await self._find(key)
            routed = self._route(found[0]) if found else None
            if routed is None:
                rest.append(key)
                continue
            ticket, tracker = found
            project_id, repo_id, repo_cfg = routed
            reason = await self._take(ticket, project_id, repo_id, repo_cfg, tracker)
            if reason:
                invalid.append(f"{ticket.id}: {reason}")
            else:
                valid.append(ticket.id)
        if rest:
            staged = await self._staged(rest)
            valid += staged["valid"]
            invalid += staged["invalid"]
        return {"valid": valid, "invalid": invalid}

    async def _find(self, key: str) -> tuple[TicketData, TrackerInterface] | None:
        """The ticket from the first tracker that returns it, and that tracker."""
        for tracker in self._trackers.values():
            try:
                return await tracker.get_ticket(key), tracker
            except Exception:
                continue    # not this tracker's key
        return None

    def _route(self, ticket: TicketData) -> tuple[str, str, RepoConfig] | None:
        """The first project with a repo the ticket's labels name, and in it the repo the first such label names: the
        rule of route_tickets, by which the label scan routes the ticket, so a ticket with two repo labels goes to one
        repo either way. Written out rather than called: route_tickets warns for every project the ticket has no
        label of."""
        for project_id, project in self._projects.items():
            labels = {cfg.tracker_label: repo_id for repo_id, cfg in project.repos.items() if cfg.tracker_label}
            for label in ticket.labels:
                if label in labels:
                    return project_id, labels[label], project.repos[labels[label]]
        return None

    async def _take(self, ticket: TicketData, project_id: str, repo_id: str, repo_cfg: RepoConfig,
                    tracker: TrackerInterface) -> str:
        """Why no run was made; "" when one was. The pauses refuse in the staged path's own words."""
        if not self._is_running(project_id, repo_id):
            if self._paused_globally():
                return 'tickets are paused globally — send "tickets start"'
            return f'tickets are paused for {project_id}/{repo_id} — send "tickets start {project_id}/{repo_id}"'
        scope = scope_of(project_id, repo_id)
        try:
            taken = await self._intake.take(ticket, project_id, repo_id, repo_cfg, tracker, explicit=True)
        except Exception as e:
            # Its class only: the text may carry a path or the tracker's words, and the answer goes to the chat.
            logger.warning("Skill run not taken for %s (%s): %s", ticket.id, scope, _where(e))
            return f"internal error ({type(e).__name__})"
        if taken.run is None:
            return taken.reason
        logger.info("Skill run queued for %s (%s)", ticket.id, scope)
        return ""
