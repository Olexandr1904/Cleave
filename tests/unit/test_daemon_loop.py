"""The daemon's loop: starts once, cycles until shutdown, a wake ends the wait, drains once at the end."""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import time
from types import SimpleNamespace

import pytest

from orchestrator.daemon_loop import DaemonLoop

pytestmark = pytest.mark.asyncio


def cfg(interval):
    return SimpleNamespace(defaults=SimpleNamespace(poll_interval_seconds=interval))


async def test_a_wake_during_a_cycle_starts_the_next_cycle_at_once():
    loop, seen = DaemonLoop(cfg(60)), []

    async def work():
        seen.append(len(seen))
        if len(seen) == 1:
            loop.wake()            # arrives while this cycle runs
        else:
            loop.shutdown()

    loop.add_cycle(work)
    await asyncio.wait_for(loop.run(), timeout=5)   # the interval is 60 s
    assert seen == [0, 1]


async def test_a_wake_between_cycles_ends_the_wait():
    loop, seen = DaemonLoop(cfg(60)), []

    async def work():
        seen.append(len(seen))
        if len(seen) == 1:
            # Fires after this cycle has ended, while the loop waits out the interval.
            asyncio.get_running_loop().call_later(0.05, loop.wake)
        else:
            loop.shutdown()

    loop.add_cycle(work)
    started = time.monotonic()
    await asyncio.wait_for(loop.run(), timeout=5)   # the interval is 60 s
    assert seen == [0, 1]
    assert time.monotonic() - started < 2


async def test_cycle_functions_run_in_the_order_added_every_cycle():
    loop, order = DaemonLoop(cfg(60)), []

    async def a():
        order.append("a")

    async def b():
        order.append("b")
        if order.count("b") == 2:
            loop.shutdown()
        else:
            loop.wake()

    loop.add_cycle(a)
    loop.add_cycle(b)
    await asyncio.wait_for(loop.run(), timeout=5)
    assert order == ["a", "b", "a", "b"]


async def test_a_failing_cycle_function_is_logged_skips_the_rest_of_that_cycle_and_the_loop_goes_on(caplog):
    loop, cycles, b_ran_in = DaemonLoop(cfg(60)), [], []

    async def a():
        cycles.append(len(cycles) + 1)
        if len(cycles) == 1:
            loop.wake()
            raise RuntimeError("boom")

    async def b():
        b_ran_in.append(len(cycles))
        loop.shutdown()

    loop.add_cycle(a)
    loop.add_cycle(b)
    with caplog.at_level(logging.ERROR, logger="orchestrator.daemon_loop"):
        await asyncio.wait_for(loop.run(), timeout=5)

    assert cycles == [1, 2]
    assert b_ran_in == [2]
    errors = [r for r in caplog.records if r.getMessage() == "Poll cycle error: boom"]
    assert len(errors) == 1
    assert errors[0].levelno == logging.ERROR
    assert errors[0].exc_info is not None and errors[0].exc_info[0] is RuntimeError


async def test_the_starts_run_once_inside_run_before_the_first_cycle():
    loop, order = DaemonLoop(cfg(60)), []

    async def start():
        order.append("start")

    async def work():
        order.append("cycle")
        if order.count("cycle") == 2:
            loop.shutdown()
        else:
            loop.wake()

    loop.add_start(start)
    loop.add_cycle(work)
    assert order == []             # neither construction nor add_start runs a start
    await asyncio.wait_for(loop.run(), timeout=5)
    assert order == ["start", "cycle", "cycle"]


async def test_the_starts_run_before_the_started_line(caplog):
    # The staged flow's daemon_started event, emitted by a start, comes before this line.
    loop, logged_before_start = DaemonLoop(cfg(60)), []

    def started_logged() -> bool:
        return any(r.getMessage().startswith("Orchestrator started") for r in caplog.records)

    async def start():
        logged_before_start.append(started_logged())

    async def work():
        loop.shutdown()

    loop.add_start(start)
    loop.add_cycle(work)
    with caplog.at_level(logging.INFO, logger="orchestrator.daemon_loop"):
        await asyncio.wait_for(loop.run(), timeout=5)
    assert logged_before_start == [False]
    assert started_logged()


async def test_the_drains_are_awaited_after_the_last_cycle():
    loop, order = DaemonLoop(cfg(60)), []

    async def work():
        order.append("cycle")
        if order.count("cycle") == 2:
            loop.shutdown()
        else:
            loop.wake()

    async def drain():
        await asyncio.sleep(0.01)  # a drain that yields still ends before run() returns
        order.append("drain")

    loop.add_cycle(work)
    loop.add_drain(drain)
    await asyncio.wait_for(loop.run(), timeout=5)
    assert order == ["cycle", "cycle", "drain"]


async def test_sigterm_lets_the_running_cycle_end_and_starts_no_other(caplog):
    # A real SIGTERM to the test process. Safe only because run() installs its handlers before the first cycle;
    # they live on this test's event loop and go when that loop closes.
    loop, recorded = DaemonLoop(cfg(60)), []

    async def work():
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.sleep(0.05)
        recorded.append("end")

    async def drain():
        recorded.append("drain")

    loop.add_cycle(work)
    loop.add_drain(drain)
    with caplog.at_level(logging.INFO, logger="orchestrator.daemon_loop"):
        await asyncio.wait_for(loop.run(), timeout=5)

    assert recorded == ["end", "drain"]
    assert "Shutdown signal received" in [r.getMessage() for r in caplog.records]


async def test_a_shutdown_before_run_runs_no_cycle_but_the_starts_and_the_drains():
    loop, cycles, starts, drains = DaemonLoop(cfg(60)), [], [], []

    async def start():
        starts.append(1)

    async def work():
        cycles.append(1)

    async def drain():
        drains.append(1)

    loop.add_start(start)
    loop.add_cycle(work)
    loop.add_drain(drain)
    loop.shutdown()
    await asyncio.wait_for(loop.run(), timeout=5)
    assert cycles == []
    assert len(starts) == 1
    assert len(drains) == 1


async def test_the_interval_is_read_when_the_loop_runs(caplog):
    config = cfg(300)
    loop = DaemonLoop(config)
    config.defaults.poll_interval_seconds = 7
    loop.shutdown()
    with caplog.at_level(logging.INFO, logger="orchestrator.daemon_loop"):
        await asyncio.wait_for(loop.run(), timeout=5)
    assert "Orchestrator started (poll_interval=7s, dry_run=False)" in [r.getMessage() for r in caplog.records]
