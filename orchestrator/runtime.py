"""Daemon runtime: the staged cycle, semaphores, the workspace lists.

Owns the long-running state of the staged flow — the active-workspace
list, completion ring buffer, agent semaphore — and joins the daemon's
loop (orchestrator.daemon_loop) with its start, cycle and drain. The
Orchestrator class wraps a Runtime instance.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable

from config.schemas import GlobalConfig
from orchestrator import build_env
from orchestrator.daemon_loop import DaemonLoop
from workspace.workspace import Stage, Workspace
from workspace.workspace_manager import WorkspaceManager

logger = logging.getLogger(__name__)

# Stages whose agent runs the build toolchain (gradle + Kotlin compiler daemon).
# These are throttled by the build semaphore on top of the general one.
_BUILD_STAGES = {Stage.DEV, Stage.QA}


def is_build_stage(state: Any) -> bool:
    """True if `state` is a build-heavy stage gated by the build semaphore."""
    return state in _BUILD_STAGES


class Runtime:
    """The staged flow's guest on the daemon's loop. Owns the semaphores and
    the workspace-list lifecycle (active + recent_completions).

    The Orchestrator class instantiates Runtime and delegates run() and
    poll_cycle() to it. Callbacks plumbed in for per-cycle work that lives
    on the Orchestrator (poll_callback, advance_callback).
    """

    def __init__(
        self,
        global_config: GlobalConfig,
        workspace_manager: WorkspaceManager,
        *,
        poll_callback: Callable,
        advance_callback: Callable,
        rescan_callback: Callable | None = None,
        cleanup_callback: Callable | None = None,
        sweep_quota_window_callback: Callable | None = None,
        get_trackers: Callable | None = None,
        get_mode_handler: Callable | None = None,
        ticket_gate: Callable[[str, str], bool] | None = None,
        event_bus: Any | None = None,
        dry_run: bool = False,
        loop: DaemonLoop | None = None,
        build_slot: asyncio.Semaphore | None = None,
    ) -> None:
        self._global_config = global_config
        self._workspace_manager = workspace_manager
        self._poll_callback = poll_callback
        self._advance_callback = advance_callback
        self._rescan_callback = rescan_callback
        self._cleanup_callback = cleanup_callback
        self._sweep_quota_window_callback = sweep_quota_window_callback
        self._get_trackers = get_trackers
        self._get_mode_handler = get_mode_handler
        self._ticket_gate = ticket_gate
        self._events = event_bus
        self._dry_run = dry_run

        self._active_workspaces: list[Workspace] = []
        # The task advancing each ticket, by ticket id, while its stage runs.
        self._advancing: dict[str, asyncio.Task] = {}
        # Tickets a cycle wanted to start while their stage still ran.
        self._found_busy: set[str] = set()
        self._recent_completions: deque[tuple[str, str, float]] = deque(maxlen=20)

        # A guest of the loop it is given; a loop of its own otherwise. The owner of a given loop registers the
        # rescan before the staged cycle; on its own loop the cycle is poll_cycle, looked up at each cycle (a
        # test replaces it on the instance).
        if loop is not None:
            self._loop = loop
            loop.add_cycle(self.staged_cycle)
        else:
            self._loop = DaemonLoop(global_config, dry_run=dry_run)
            self._loop.add_cycle(lambda: self.poll_cycle())
        self._loop.add_start(self.start)
        self._loop.add_drain(self.wait_for_advances)

        try:
            max_parallel = int(global_config.defaults.max_parallel_tickets)
        except (TypeError, ValueError, AttributeError):
            max_parallel = 3
        self._agent_semaphore = asyncio.Semaphore(max_parallel)

        # Build-heavy stages (dev, qa) run gradle + the Kotlin compiler daemon and
        # are gated by a stricter semaphore so concurrent builds don't OOM the
        # host. Light stages (BA, scope-guard) only take the general semaphore.
        self._build_semaphore = build_slot if build_slot is not None else build_env.build_slot(global_config)

    @property
    def active_workspaces(self) -> list[Workspace]:
        return self._active_workspaces

    @property
    def recent_completions(self) -> list[tuple[str, str, float]]:
        return list(self._recent_completions)

    @property
    def _wake_event(self) -> asyncio.Event:
        return self._loop.wake_event

    @_wake_event.setter
    def _wake_event(self, event: asyncio.Event) -> None:
        self._loop.wake_event = event

    @property
    def _shutdown_event(self) -> asyncio.Event:
        return self._loop.shutdown_event

    @_shutdown_event.setter
    def _shutdown_event(self, event: asyncio.Event) -> None:
        self._loop.shutdown_event = event

    def wake(self) -> None:
        self._loop.wake()

    def shutdown(self) -> None:
        self._loop.shutdown()

    def emit(self, event_type: str, message: str, **kwargs: Any) -> None:
        if self._events is not None:
            self._events.emit(event_type, message, **kwargs)

    def reconcile_disk_workspaces(self) -> None:
        """Sync in-memory workspace state with disk.

        - Re-adopt workspaces on disk that fell out of the active list
        - Refresh state for active workspaces (picks up dashboard retries,
          manual edits, TG replies that wrote to state.json)
        """
        disk_workspaces = {ws.state.ticket_id: ws for ws in self._workspace_manager.discover_workspaces()}
        active_ids = {ws.state.ticket_id for ws in self._active_workspaces}

        # Re-adopt orphans
        for tid, ws in disk_workspaces.items():
            if tid not in active_ids:
                self._active_workspaces.append(ws)
                logger.warning(
                    "Re-adopted orphaned workspace: %s (state=%s)",
                    tid, ws.state.current_state,
                )

        # Refresh state from disk for all active workspaces
        for i, ws in enumerate(self._active_workspaces):
            disk_ws = disk_workspaces.get(ws.state.ticket_id)
            if disk_ws and disk_ws.state.current_state != ws.state.current_state:
                logger.info(
                    "Refreshed %s state from disk: %s -> %s",
                    ws.state.ticket_id, ws.state.current_state, disk_ws.state.current_state,
                )
                self._active_workspaces[i] = disk_ws

    async def sweep_deferred(self) -> None:
        """Resume DEFERRED workspaces whose retry_at has passed.

        Called at the top of each poll cycle. Also clears the in-memory
        quota debounce window once its retry_at has passed.
        """
        now = datetime.now(timezone.utc)

        if self._sweep_quota_window_callback is not None:
            self._sweep_quota_window_callback(now)

        for ws in list(self._active_workspaces):
            if ws.state.current_state != Stage.DEFERRED:
                continue
            retry_at_str = ws.state.retry_at
            if not retry_at_str:
                continue
            try:
                retry_at = datetime.fromisoformat(retry_at_str)
            except ValueError:
                logger.warning(
                    "Workspace %s has malformed retry_at: %s",
                    ws.state.ticket_id, retry_at_str,
                )
                continue
            if retry_at <= now:
                target = ws.state.previous_state or Stage.ANALYSIS
                ws.transition(target)
                self.emit(
                    "deferred_resumed",
                    f"Resumed {ws.state.ticket_id} from DEFERRED to {target}",
                    project_id=ws.state.company_id,
                    ticket_id=ws.state.ticket_id,
                    data={"target_state": target},
                )

    async def _advance_one(self, ws: Workspace) -> None:
        """Advance a single workspace under the concurrency semaphores.

        All advances take the general semaphore; build-heavy stages (dev, qa)
        additionally take the stricter build semaphore so concurrent gradle /
        Kotlin-daemon builds don't exhaust host memory.
        """
        async with self._agent_semaphore:
            try:
                if is_build_stage(ws.state.current_state):
                    async with self._build_semaphore:
                        await self._advance_callback(ws)
                else:
                    await self._advance_callback(ws)
            except Exception as e:
                logger.error(
                    "Workspace %s error: %s",
                    ws.state.ticket_id, e, exc_info=True,
                )
                try:
                    ws.transition(Stage.FAILED)
                    ws.update_state(error=str(e))
                except Exception:
                    pass

    def _start_advancing(self, ws: Workspace) -> None:
        """Advance `ws` in a task of its own, unless a stage of it is still running."""
        key = ws.state.ticket_id
        if key in self._advancing:
            self._found_busy.add(key)
            return
        task = asyncio.create_task(self._advance_one(ws))
        self._advancing[key] = task

        def _ended(t: asyncio.Task) -> None:
            if self._advancing.get(key) is t:
                del self._advancing[key]
            # A cycle wanted it while it ran (a Retry pressed during the stage's last Telegram send, or its next
            # stage due): start that now, not after the poll interval. A stage no cycle found busy wakes nothing,
            # or waiting states, which end at once every cycle, would spin the loop.
            if key in self._found_busy:
                self._found_busy.discard(key)
                self.wake()

        task.add_done_callback(_ended)

    async def wait_for_advances(self) -> None:
        """Wait until every stage started so far has ended."""
        while self._advancing:
            await asyncio.gather(*self._advancing.values(), return_exceptions=True)

    async def poll_cycle(self) -> None:
        """The rescan, then the staged cycle."""
        # Pick up any projects added to config-live/ since last cycle (wizard or hand-edit).
        if self._rescan_callback is not None:
            await self._rescan_callback()
        await self.staged_cycle()

    async def staged_cycle(self) -> None:
        """Single poll + advance cycle. Starts the stages; does not wait for them."""
        self.emit("poll_cycle", "Poll cycle started")
        # 0. Re-adopt workspaces that exist on disk but fell out of the active list
        self.reconcile_disk_workspaces()
        # 0b. Resume any DEFERRED workspaces whose retry_at has passed
        await self.sweep_deferred()
        # 1. Poll for new tickets and create workspaces
        trackers = self._get_trackers() if self._get_trackers is not None else None
        if trackers:
            await self._poll_callback()

        # 2. Advance active workspaces in parallel (bounded by semaphores)
        # Skip workspaces in terminal or clearly waiting states
        _SKIP = {Stage.DONE, Stage.ARCHIVED, Stage.BLOCKED,
                 Stage.MANUAL_CONTROL, Stage.DEFERRED, Stage.FAILED, Stage.PAUSED}
        active = [ws for ws in self._active_workspaces if ws.state.current_state not in _SKIP]
        # Tickets paused for a repo: its workspaces wait (a running stage already finished).
        if self._ticket_gate is not None:
            active = [ws for ws in active
                      if self._ticket_gate(ws.state.company_id, ws.state.repo_id)]
        # Each in a task of its own that the cycle does not wait for: one ticket's stage can run for hours, and a
        # Retry, another ticket's next stage, new tickets and deferred ones waited with it.
        for ws in active:
            self._start_advancing(ws)

        # 3. Cleanup terminal workspaces from active list and record them for
        # /status to show recent completions even after they leave the list.
        terminal = {Stage.DONE, Stage.ARCHIVED}
        still_active: list[Workspace] = []
        now = time.time()
        for ws in self._active_workspaces:
            if ws.state.current_state in terminal:
                self._recent_completions.append(
                    (ws.state.ticket_id, ws.state.current_state, now),
                )
            else:
                still_active.append(ws)
        self._active_workspaces = still_active

        # 4. Workspace cleanup
        max_age = self._global_config.workspaces.max_age_days
        deleted = self._workspace_manager.cleanup_old_workspaces(max_age)
        if deleted:
            logger.info("Cleaned up %d old workspace(s)", len(deleted))

    async def start(self) -> None:
        """Before the first cycle: take up the workspaces on disk and say the daemon started."""
        self._active_workspaces = self._workspace_manager.discover_workspaces()
        if self._active_workspaces:
            logger.info(
                "Resumed %d active workspace(s) from disk",
                len(self._active_workspaces),
            )
        mode_handler = self._get_mode_handler() if self._get_mode_handler else None
        mode = mode_handler.get_mode() if mode_handler else "auto"
        self.emit(
            "daemon_started",
            f"Orchestrator started (mode={mode}, dry_run={self._dry_run})",
        )

    async def run(self) -> None:
        """Main async loop — poll and advance until shutdown."""
        await self._loop.run()
