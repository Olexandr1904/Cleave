from __future__ import annotations

import re

import pytest
from starlette.testclient import TestClient

from dashboard.event_store import EventStore
from dashboard.events import Event, EventBus
from dashboard.web import create_app


@pytest.fixture
async def store(tmp_path):
    db_path = str(tmp_path / "test.db")
    s = EventStore(db_path)
    await s.initialize()
    yield s
    await s.close()


@pytest.fixture
def bus():
    return EventBus()


@pytest.fixture
def client(bus, store):
    app = create_app(bus, store)
    return TestClient(app)


class TestHealthEndpoint:
    def test_health(self, client):
        resp = client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"


class TestEventsEndpoint:
    async def test_get_events_empty(self, client, store):
        resp = client.get("/api/events")
        assert resp.status_code == 200
        assert resp.json()["events"] == []

    async def test_get_events_with_data(self, client, store):
        await store.insert(Event(event_type="test", message="hello"))
        resp = client.get("/api/events")
        data = resp.json()
        assert len(data["events"]) == 1
        assert data["events"][0]["message"] == "hello"

    async def test_get_events_with_limit(self, client, store):
        for i in range(10):
            await store.insert(Event(event_type="test", message=f"e{i}"))
        resp = client.get("/api/events?limit=3")
        assert len(resp.json()["events"]) == 3

    async def test_get_events_filtered_by_project(self, client, store):
        await store.insert(Event(event_type="a", message="p1", project_id="proj1"))
        await store.insert(Event(event_type="b", message="p2", project_id="proj2"))
        resp = client.get("/api/events?project_id=proj1")
        events = resp.json()["events"]
        assert len(events) == 1
        assert events[0]["project_id"] == "proj1"

    async def test_get_events_filtered_by_ticket(self, client, store):
        await store.insert(Event(event_type="a", message="t1", ticket_id="T-1"))
        await store.insert(Event(event_type="b", message="t2", ticket_id="T-2"))
        resp = client.get("/api/events?ticket_id=T-1")
        events = resp.json()["events"]
        assert len(events) == 1


class TestProjectsEndpoint:
    async def test_get_projects(self, client, store):
        await store.insert(Event(event_type="a", message="x", project_id="p1"))
        await store.insert(Event(event_type="b", message="y", project_id="p2"))
        resp = client.get("/api/projects")
        assert resp.status_code == 200
        projects = resp.json()["projects"]
        assert "p1" in projects
        assert "p2" in projects


class TestTicketsEndpoint:
    async def test_get_tickets_for_project(self, client, store):
        await store.insert(Event(
            event_type="a", message="x", project_id="p1", ticket_id="T-1",
        ))
        await store.insert(Event(
            event_type="b", message="y", project_id="p1", ticket_id="T-2",
        ))
        resp = client.get("/api/projects/p1/tickets")
        assert resp.status_code == 200
        tickets = resp.json()["tickets"]
        assert set(tickets) == {"T-1", "T-2"}


class TestTicketEventsEndpoint:
    async def test_get_ticket_events(self, client, store):
        await store.insert(Event(
            event_type="stage_transition",
            message="NEW -> ANALYSIS",
            ticket_id="T-1",
        ))
        await store.insert(Event(
            event_type="agent_completed",
            message="BA done",
            ticket_id="T-1",
            agent_id="ba-agent",
        ))
        resp = client.get("/api/tickets/T-1/events")
        assert resp.status_code == 200
        events = resp.json()["events"]
        assert len(events) == 2


class TestDashboardPage:
    def test_index_returns_html(self, client):
        resp = client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]


def test_static_files_are_revalidated(client):
    """A deploy changes the ES modules together: a browser must not link a cached old module to a new one (a
    missing export blanks the whole app until a hard reload), so every static file is revalidated."""
    r = client.get("/static/js/app.js")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-cache"


def test_auto_refresh_label_names_its_interval(client):
    """The toolbar's checkbox names the period app.js refreshes at; the two drifted once (label 5 s, timer 30 s)."""
    label = re.search(r"Auto \((\d+)s\)", client.get("/").text)
    timer = re.search(r"function scheduleAutoRefresh\(\).*?\},\s*(\d+)\);", client.get("/static/js/app.js").text, re.S)
    assert label and timer
    assert int(label.group(1)) * 1000 == int(timer.group(1))


def test_no_workspace_route_is_left(client):
    assert client.get("/api/workspaces").status_code == 404
    assert client.get("/api/workspaces/ACME-1/report/x.md").status_code == 404


def test_the_daemon_routes_come_with_a_mode_handler(bus, store):
    from types import SimpleNamespace

    class Mode:
        def get_mode(self):
            return "manual"

    runs = [SimpleNamespace(state="running"), SimpleNamespace(state="waiting")]
    c = TestClient(create_app(bus, store, mode_handler=Mode(), open_runs=lambda: runs))
    assert c.get("/api/daemon/status").json() == {"mode": "manual", "active": 1, "blocked": 1}
    assert TestClient(create_app(bus, store)).get("/api/daemon/status").status_code == 404
