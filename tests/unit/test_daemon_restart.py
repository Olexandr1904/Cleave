"""The dashboard's restart of the daemon: refused while the config would not load, while anything is live or while
nothing would start the daemon again; otherwise the daemon is asked to shut down."""
from __future__ import annotations

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from dashboard.daemon_restart import build_restart_routes, supervised
from dashboard.event_store import EventStore
from dashboard.events import EventBus
from dashboard.web import create_app

STARTED = "2026-12-08T10:00:00+00:00"
SERVED = {"acme/app": {"served": True, "bugs": "cleave:fix-this (Cleave's)", "tasks": "cleave:implement-this (Cleave's)"}}


class Daemon:
    """What the routes are handed, each call recorded in `calls`."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.check_result: dict = {"success": True}
        self.live_lines: list[str] = []
        self.is_supervised = True

    def live(self) -> list[str]:
        self.calls.append("live")
        return list(self.live_lines)

    async def check(self) -> dict:
        self.calls.append("check")
        return self.check_result

    def supervised(self) -> bool:
        self.calls.append("supervised")
        return self.is_supervised

    def shutdown(self) -> None:
        self.calls.append("shutdown")

    def routes(self):
        return build_restart_routes(live=self.live, check=self.check, supervised=self.supervised,
                                    shutdown=self.shutdown, started_at=STARTED, served=lambda: dict(SERVED))


@pytest.fixture
def daemon():
    return Daemon()


@pytest.fixture
def client(daemon):
    return TestClient(Starlette(routes=daemon.routes()))


def test_a_failed_config_check_is_refused_with_its_error(client, daemon):
    daemon.check_result = {"success": False, "error": "projects/acme/repos/app.yaml: bad", "file": "app.yaml",
                           "field": "vcs"}
    r = client.post("/api/daemon/restart")
    assert r.status_code == 409
    assert r.json() == {"error": "config", "text": "projects/acme/repos/app.yaml: bad", "file": "app.yaml",
                        "field": "vcs"}
    assert daemon.calls == ["check"]


def test_live_work_is_refused_and_named(client, daemon):
    daemon.live_lines = ["skill run acme/app ACME-1 (running)"]
    r = client.post("/api/daemon/restart")
    assert r.status_code == 409
    assert r.json() == {"error": "live", "live": ["skill run acme/app ACME-1 (running)"]}
    assert "shutdown" not in daemon.calls


def test_an_unsupervised_daemon_is_refused(client, daemon):
    daemon.is_supervised = False
    r = client.post("/api/daemon/restart")
    assert r.status_code == 409
    assert r.json() == {"error": "unsupervised", "text": "Nothing would start the daemon again: it is not run by "
                                                         "launchd or systemd. Restart it by hand."}
    assert "shutdown" not in daemon.calls


def test_the_shutdown_is_asked_for_only_when_nothing_is_live(client, daemon):
    r = client.post("/api/daemon/restart")
    assert r.status_code == 202
    assert r.json() == {"restarting": True, "started_at": STARTED}
    assert daemon.calls.count("shutdown") == 1


def test_the_live_check_runs_after_the_config_check(client, daemon):
    client.post("/api/daemon/restart")
    assert daemon.calls == ["check", "live", "supervised", "shutdown"]


def test_a_second_press_is_answered_like_the_first(client, daemon):
    first, second = client.post("/api/daemon/restart"), client.post("/api/daemon/restart")
    assert (first.status_code, second.status_code) == (202, 202)
    assert first.json() == second.json() == {"restarting": True, "started_at": STARTED}


def test_started_gives_the_start_time_and_what_is_served(client):
    r = client.get("/api/daemon/started")
    assert r.status_code == 200
    assert r.json() == {"started_at": STARTED, "served": SERVED}


@pytest.mark.parametrize("environ, expected", [
    ({"XPC_SERVICE_NAME": "com.cleave.daemon"}, True),
    ({"XPC_SERVICE_NAME": "application.com.apple.Terminal.1"}, False),
    ({"XPC_SERVICE_NAME": "0"}, False),
    ({"INVOCATION_ID": "abc"}, True),
    ({}, False),
])
def test_supervised(environ, expected):
    assert supervised(environ) is expected


@pytest.fixture
async def store(tmp_path):
    s = EventStore(str(tmp_path / "test.db"))
    await s.initialize()
    yield s
    await s.close()


def test_create_app_serves_the_restart_routes_it_is_given(store, daemon):
    assert TestClient(create_app(EventBus(), store)).get("/api/daemon/started").status_code == 404
    with_routes = TestClient(create_app(EventBus(), store, restart_routes=daemon.routes()))
    assert with_routes.get("/api/daemon/started").json()["started_at"] == STARTED
