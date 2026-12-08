"""The daemon's own dashboard routes: the Auto/Manual mode and the sidebar's status, counted on the skill runs."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from dashboard.daemon_api import build_daemon_routes


class Mode:
    def __init__(self):
        self.mode = "auto"

    def get_mode(self):
        return self.mode

    def set_mode(self, mode):
        if mode not in ("auto", "manual"):
            raise ValueError(f"Invalid mode: {mode}")
        self.mode = mode


class Bus:
    def __init__(self):
        self.emitted = []

    def emit(self, kind, text, data=None):
        self.emitted.append((kind, data))


def run(state):
    return SimpleNamespace(state=state)


@pytest.fixture
def rig():
    r = SimpleNamespace(mode=Mode(), bus=Bus(), runs=[])
    r.client = TestClient(Starlette(routes=build_daemon_routes(r.mode, lambda: list(r.runs), r.bus)))
    return r


def test_status_counts_the_runs_that_work_and_those_that_wait(rig):
    rig.runs = [run("queued"), run("queued"), run("running"), run("gates"), run("deferred"),
                run("waiting"), run("stopped"), run("interrupted"), run("pr_open"), run("no_change")]
    assert rig.client.get("/api/daemon/status").json() == {"mode": "auto", "active": 5, "blocked": 3}


def test_status_with_no_run(rig):
    assert rig.client.get("/api/daemon/status").json() == {"mode": "auto", "active": 0, "blocked": 0}


def test_the_mode_is_set_and_said(rig):
    r = rig.client.post("/api/daemon/mode", json={"mode": "manual"})
    assert r.json() == {"status": "ok", "mode": "manual"} and rig.mode.mode == "manual"
    assert rig.bus.emitted == [("mode_changed", {"mode": "manual"})]
    assert rig.client.get("/api/daemon/status").json()["mode"] == "manual"


@pytest.mark.parametrize("body", ['{"mode": "fast"}', "not json"])
def test_a_bad_mode_is_refused(rig, body):
    r = rig.client.post("/api/daemon/mode", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 400 and rig.mode.mode == "auto" and rig.bus.emitted == []
