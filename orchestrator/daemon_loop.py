"""The daemon's loop: signals, the poll loop, wake and shutdown.

Knows no ticket flow. A flow joins it with hooks: start functions run once before the first cycle, cycle
functions run every cycle in the order added, drain functions run once after the last cycle.
"""
from __future__ import annotations

import asyncio
import logging
import signal
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)


class DaemonLoop:
    def __init__(self, global_config: Any, *, dry_run: bool = False) -> None:
        self._global_config = global_config
        self._dry_run = dry_run
        self.shutdown_event = asyncio.Event()
        self.wake_event = asyncio.Event()
        self._starts: list[Callable[[], Awaitable[None]]] = []
        self._cycles: list[Callable[[], Awaitable[None]]] = []
        self._drains: list[Callable[[], Awaitable[None]]] = []

    def add_start(self, fn: Callable[[], Awaitable[None]]) -> None:
        self._starts.append(fn)

    def add_cycle(self, fn: Callable[[], Awaitable[None]]) -> None:
        self._cycles.append(fn)

    def add_drain(self, fn: Callable[[], Awaitable[None]]) -> None:
        self._drains.append(fn)

    def wake(self) -> None:
        self.wake_event.set()

    def shutdown(self) -> None:
        self.shutdown_event.set()

    def _handle_shutdown(self) -> None:
        logger.info("Shutdown signal received")
        self.shutdown()

    async def cycle(self) -> None:
        for fn in self._cycles:
            await fn()

    async def run(self) -> None:
        """Main async loop — cycle until shutdown."""
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, self._handle_shutdown)

        for fn in self._starts:
            await fn()

        poll_interval = self._global_config.defaults.poll_interval_seconds
        logger.info(
            "Orchestrator started (poll_interval=%ds, dry_run=%s)",
            poll_interval, self._dry_run,
        )

        while not self.shutdown_event.is_set():
            # Cleared before the cycle, not after it: a wake that arrives while
            # the cycle runs (an operator's reply about another ticket) must
            # start the next cycle, not wait out the poll interval.
            self.wake_event.clear()
            try:
                await self.cycle()
            except Exception as e:
                logger.error("Poll cycle error: %s", e, exc_info=True)

            try:
                done, pending = await asyncio.wait(
                    [
                        asyncio.create_task(self.shutdown_event.wait()),
                        asyncio.create_task(self.wake_event.wait()),
                    ],
                    timeout=poll_interval,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                # Cancel and reap the loser(s) so they don't leak across cycles.
                for t in pending:
                    t.cancel()
                for t in pending:
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass
                for t in done:
                    t.result()  # suppress unhandled-task warnings
            except asyncio.TimeoutError:
                pass

        # A shutdown lets the work that is running end: the drains are awaited before run() returns.
        for fn in self._drains:
            await fn()
        logger.info("Orchestrator shutting down gracefully")
