from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from config.schemas import LoadedProject, ProjectConfig, ProjectInfo, RepoConfig, RepoInfo
from dashboard.event_store import EventStore
from dashboard.events import EventBus
from dashboard.tree_api import build_tree
from dashboard.web import create_app


def org(name: str = "", *, labels=("ai-pipeline",), repos=()) -> LoadedProject:
    """A project on Jira named `name`, with `labels` as its trigger labels and `repos` as (id, name) pairs."""
    config = ProjectConfig(project=ProjectInfo(name=name))
    config.tracker.jira.trigger_labels = list(labels)
    return LoadedProject(config=config,
                         repos={repo_id: RepoConfig(repo=RepoInfo(id=repo_id, name=repo_name))
                                for repo_id, repo_name in repos})


def test_the_tree_lists_orgs_and_repos_with_their_flags():
    projects = {
        "nayax": org(labels=(), repos=[("pos", "android-pos-app")]),
        "acme": org("Acme", repos=[("web", ""), ("app", "acme-app")]),
    }
    tree = build_tree(projects, served={"nayax/pos", "acme/app"}, reviewed={"acme/web", "acme/app"})
    assert tree == {"orgs": [
        {"id": "nayax", "name": "nayax", "label_free": True, "repos": [
            {"id": "pos", "name": "android-pos-app", "tickets": True, "reviews": False},
        ]},
        {"id": "acme", "name": "Acme", "label_free": False, "repos": [
            {"id": "web", "name": "web", "tickets": False, "reviews": True},
            {"id": "app", "name": "acme-app", "tickets": True, "reviews": True},
        ]},
    ]}


def test_a_hot_added_org_appears_with_repos_not_served():
    """Hot reload adds a project to the live dict; the runner serves its repos only after a restart."""
    projects = {"acme": org("Acme", repos=[("app", "")])}
    tree = lambda: build_tree(projects, frozenset({"acme/app"}), frozenset())
    assert [o["id"] for o in tree()["orgs"]] == ["acme"]

    projects["beta"] = org("Beta", repos=[("api", "")])
    assert tree()["orgs"][1] == {"id": "beta", "name": "Beta", "label_free": False, "repos": [
        {"id": "api", "name": "api", "tickets": False, "reviews": False},
    ]}


def test_an_org_without_repos_has_an_empty_list():
    assert build_tree({"acme": org("Acme")}, (), ()) == {
        "orgs": [{"id": "acme", "name": "Acme", "label_free": False, "repos": []}]}


@pytest.fixture
async def store(tmp_path):
    s = EventStore(str(tmp_path / "e.db"))
    await s.initialize()
    yield s
    await s.close()


def test_the_route_answers_json(store):
    projects = {"acme": org("Acme", repos=[("app", "")])}
    client = TestClient(create_app(EventBus(), store,
                                   tree=lambda: build_tree(projects, {"acme/app"}, ())))
    response = client.get("/api/tree")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"orgs": [{"id": "acme", "name": "Acme", "label_free": False, "repos": [
        {"id": "app", "name": "app", "tickets": True, "reviews": False},
    ]}]}


def test_the_route_is_behind_the_guard(store):
    """A client outside allowed_networks gets no tree: the route sits behind the dashboard's guard like every route."""
    projects = {"acme": org("Acme", repos=[("app", "")])}
    app = create_app(EventBus(), store, allowed_networks=["127.0.0.0/8"],
                     tree=lambda: build_tree(projects, {"acme/app"}, ()))
    outside = TestClient(app, client=("192.168.31.20", 5000), base_url="http://localhost")
    assert outside.get("/api/tree").status_code == 403
    inside = TestClient(app, client=("127.0.0.1", 5000), base_url="http://localhost")
    assert inside.get("/api/tree").status_code == 200
