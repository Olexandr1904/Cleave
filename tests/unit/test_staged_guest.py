"""The staged flow as a guest of the daemon's loop and registry: given them it registers with them, given none it
builds its own, as it always did."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from orchestrator.daemon_loop import DaemonLoop
from orchestrator.orchestrator import Orchestrator
from orchestrator.projects import Projects
from orchestrator.runtime import Runtime


def _cfg(max_parallel_builds=2):
    return SimpleNamespace(
        defaults=SimpleNamespace(
            max_parallel_tickets=3, max_parallel_builds=max_parallel_builds, poll_interval_seconds=60),
        workspaces=SimpleNamespace(max_age_days=7),
    )


def _wm():
    wm = MagicMock()
    wm.discover_workspaces.return_value = []
    wm.cleanup_old_workspaces.return_value = []
    return wm


def _runtime(calls=None, **kwargs):
    async def rescan():
        if calls is not None:
            calls.append("rescan")
    return Runtime(
        _cfg(), _wm(), poll_callback=AsyncMock(), advance_callback=AsyncMock(), rescan_callback=rescan, **kwargs,
    )


def _make_orch(projects=None, **kwargs):
    return Orchestrator(
        global_config=MagicMock(defaults=MagicMock(poll_interval_seconds=1)),
        projects=projects if projects is not None else {},
        registry=MagicMock(),
        workflow=MagicMock(),
        workspace_manager=MagicMock(discover_workspaces=lambda: []),
        agent_runtime=MagicMock(),
        default_model_provider=lambda: "claude-sonnet-4-6",
        **kwargs,
    )


def test_a_runtime_given_a_loop_registers_its_start_its_cycle_without_the_rescan_and_its_drain():
    loop = DaemonLoop(_cfg())
    rt = _runtime(loop=loop)
    assert loop._starts == [rt.start] and loop._cycles == [rt.staged_cycle] and loop._drains == [rt.wait_for_advances]


async def test_a_runtime_with_its_own_loop_still_rescans_first_each_cycle():
    calls: list[str] = []
    rt = _runtime(calls)
    staged_cycle = rt.staged_cycle

    async def staged():
        calls.append("poll")
        await staged_cycle()
        rt.shutdown()

    rt.staged_cycle = staged
    await asyncio.wait_for(rt.run(), timeout=5)
    assert calls == ["rescan", "poll"]


async def test_staged_cycle_does_not_rescan_and_poll_cycle_does():
    calls: list[str] = []
    rt = _runtime(calls)
    await rt.staged_cycle()
    assert calls == []
    await rt.poll_cycle()
    assert calls == ["rescan"]


def test_the_runtimes_wake_and_shutdown_are_the_loops():
    loop = DaemonLoop(_cfg())
    rt = _runtime(loop=loop)
    assert rt._wake_event is loop.wake_event and rt._shutdown_event is loop.shutdown_event
    rt.wake()
    assert loop.wake_event.is_set()
    rt.shutdown()
    assert loop.shutdown_event.is_set()


def test_the_runtime_takes_the_slot_it_is_given_and_makes_one_otherwise():
    slot = asyncio.Semaphore(4)
    assert _runtime(build_slot=slot)._build_semaphore is slot
    assert _runtime()._build_semaphore._value == 2


def test_an_orchestrator_given_the_registry_holds_its_dicts():
    project = MagicMock()
    served = Projects({"acme": project}, trackers={})
    orch = _make_orch(projects=served.projects, serving=served)
    assert orch._projects is served.projects and orch._trackers is served.trackers
    assert orch._repo_vcs is served.repo_vcs
    orch.register_tracker("acme", t := MagicMock())
    assert served.tracker_for("acme") is t
    vcs, repo_cfg = MagicMock(), MagicMock()
    served.register_repo_vcs("app", vcs, repo_cfg)
    assert orch._repo_vcs["app"] == (vcs, repo_cfg)


def test_an_orchestrator_given_a_loop_and_a_slot_hands_them_to_its_runtime():
    loop, slot = DaemonLoop(_cfg()), asyncio.Semaphore(2)
    orch = _make_orch(loop=loop, build_slot=slot)
    assert orch.build_slot is slot and orch._runtime._build_semaphore is slot
    assert orch._runtime._loop is loop
    orch.shutdown()
    assert loop.shutdown_event.is_set()


async def test_the_orchestrators_rescan_is_the_registrys():
    served = Projects({}, trackers={})
    served.rescan = AsyncMock(return_value=["demo"])
    orch = _make_orch(projects=served.projects, serving=served)
    assert await orch._rescan_projects_from_disk() == ["demo"]
    served.rescan.assert_awaited_once()


async def test_the_registry_an_orchestrator_builds_wakes_its_runtime(monkeypatch):
    monkeypatch.setattr("orchestrator.projects.load_config", lambda path, **kw: (MagicMock(), {"demo": MagicMock()}))
    orch = _make_orch(config_dir="cfg-dir")
    assert await orch._rescan_projects_from_disk() == ["demo"]
    assert orch._runtime._wake_event.is_set()


async def test_poll_added_polls_only_when_a_tracker_is_registered():
    orch = _make_orch()
    orch._poll_and_create_workspaces = AsyncMock()
    await orch.poll_added()
    orch._poll_and_create_workspaces.assert_not_awaited()
    orch.register_tracker("acme", MagicMock())
    await orch.poll_added()
    orch._poll_and_create_workspaces.assert_awaited_once()


async def test_rescan_projects_polls_for_what_it_added_and_not_otherwise():
    orch = _make_orch()
    orch.poll_added = AsyncMock()
    orch._rescan_projects_from_disk = AsyncMock(return_value=[])
    assert await orch.rescan_projects() == []
    orch.poll_added.assert_not_awaited()
    orch._rescan_projects_from_disk = AsyncMock(return_value=["demo"])
    assert await orch.rescan_projects() == ["demo"]
    orch.poll_added.assert_awaited_once()
