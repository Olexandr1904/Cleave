# tests/unit/test_skillflow_labelfree.py
from __future__ import annotations

import pytest

from config.config_loader import load_config
from config.schemas import LoadedProject, ProjectConfig, ProjectInfo, RepoConfig, RepoInfo
from orchestrator.skillflow.labelfree import (
    co_readers,
    is_label_free,
    key_prefix,
    owners,
    served_repo_ids,
)


def project(project_id: str = "acme", *, provider: str = "jira", labels=("ai-pipeline",), url: str = "",
            key: str = "", repos=()) -> LoadedProject:
    """A project on `provider` whose trigger labels are `labels`, on the Jira at `url` with the key `key`."""
    config = ProjectConfig(project=ProjectInfo(id=project_id))
    config.tracker.provider = provider
    getattr(config.tracker, provider).trigger_labels = list(labels)
    config.tracker.jira.url, config.tracker.jira.project_key = url, key
    return LoadedProject(config=config, repos={repo_id: RepoConfig(repo=RepoInfo(id=repo_id)) for repo_id in repos})


@pytest.mark.parametrize(("provider", "labels", "free"), [
    ("jira", [], True),
    ("jira", ["ai-pipeline"], False),
    ("trello", [], False),
])
def test_label_free_is_jira_with_no_trigger_label(provider, labels, free):
    tested = project(provider=provider, labels=labels)
    tested.config.tracker.jira.trigger_labels = list(labels)    # both lists alike: only the provider tells them apart
    assert is_label_free(tested) is free


@pytest.mark.parametrize(("tracker", "free"), [
    ("tracker:\n  provider: jira\n  jira:\n    project_key: SHOP\n", False),
    ("tracker:\n  provider: jira\n  jira:\n    project_key: SHOP\n    trigger_labels: []\n", True),
])
def test_only_an_explicit_empty_list_is_label_free(tmp_path, tracker, free):
    (tmp_path / "global.yaml").write_text("os: mac\n")
    pdir = tmp_path / "projects" / "initech"
    pdir.mkdir(parents=True)
    (pdir / "project.yaml").write_text("project:\n  id: initech\n" + tracker)
    _, projects = load_config(str(tmp_path))
    assert is_label_free(projects["initech"]) is free


def test_key_prefix():
    assert key_prefix("shop-12") == "SHOP"


def test_owners_are_the_label_free_projects_of_the_host_and_key():
    projects = {
        "pos": project("pos", labels=[], url="https://initech.atlassian.net", key="POS"),
        "initech": project("initech", labels=[], url="https://Initech.atlassian.net/", key="SHOP"),
        "labelled": project("labelled", url="https://initech.atlassian.net", key="SHOP"),
    }
    assert owners(projects, "SHOP-1", "initech.atlassian.net") == ["initech"]
    assert owners(projects, "SHOP-1", "acme.atlassian.net") == []
    projects["second"] = project("second", labels=[], url="https://initech.atlassian.net", key="shop")
    assert owners(projects, "shop-1", "initech.atlassian.net") == ["initech", "second"]


def test_a_tracker_with_no_host_owns_nothing():
    """A host that is not there is no host: not the empty Jira URL of a project, nor one that cannot be read."""
    projects = {
        "blank": project("blank", labels=[], url="", key="SHOP"),
        "bad": project("bad", labels=[], url="https://[bad", key="SHOP"),
        "initech": project("initech", labels=[], url="https://initech.atlassian.net", key="SHOP"),
    }
    assert owners(projects, "SHOP-1", "") == []
    assert owners(projects, "SHOP-1", "initech.atlassian.net") == ["initech"]


def test_a_jira_url_or_key_with_no_value_owns_nothing():
    """`url:` or `project_key:` left with no value loads as None."""
    projects = {
        "no-url": project("no-url", labels=[], url="", key="SHOP"),
        "no-key": project("no-key", labels=[], url="https://initech.atlassian.net", key="SHOP"),
    }
    projects["no-url"].config.tracker.jira.url = None
    projects["no-key"].config.tracker.jira.project_key = None
    assert owners(projects, "SHOP-1", "initech.atlassian.net") == []
    assert co_readers(projects, "no-url") == co_readers(projects, "no-key") == []


INITECH = "https://initech.atlassian.net"


def test_co_readers_read_the_same_jira_project_one_of_them_label_free():
    projects = {
        "a": project("a", labels=[], url=INITECH, key="SHOP"),
        "b": project("b", labels=[], url="https://Initech.atlassian.net/", key="shop"),
        "p": project("p", url=INITECH, key="SHOP"),                       # labelled
        "q": project("q", url=INITECH, key="SHOP"),                       # labelled
        "pos": project("pos", labels=[], url=INITECH, key="POS"),        # another Jira project
        "other": project("other", labels=[], url="https://other.atlassian.net", key="SHOP"),
        "trello": project("trello", provider="trello", labels=[]),
    }
    assert co_readers(projects, "a") == ["b", "p", "q"]
    assert co_readers(projects, "p") == ["a", "b"]          # two labelled projects are not co-readers
    assert co_readers(projects, "q") == ["a", "b"]
    assert co_readers(projects, "pos") == co_readers(projects, "other") == co_readers(projects, "trello") == []
    assert co_readers(projects, "gone") == []


def test_served_repo_ids_keep_the_projects_order():
    acme = project(repos=("web", "app", "api"))
    assert served_repo_ids(acme, "acme", {"acme/api", "acme/web", "beta/app"}) == ["web", "api"]
