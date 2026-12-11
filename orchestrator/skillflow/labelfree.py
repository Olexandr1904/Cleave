"""A label-free organization: a project on Jira whose trigger labels are empty after loading (only an explicit
`trigger_labels: []` gives that). Cleave writes no label to its tickets and never runs the label scan on it: its
tickets are taken from To do or by hand. This module is the only place that reads the signal."""
from __future__ import annotations

from collections.abc import Collection, Mapping

from config.schemas import LoadedProject
from config.url_host import url_host
from orchestrator.switches import scope_of


def is_label_free(project: LoadedProject) -> bool:
    tracker = project.config.tracker
    return tracker.provider == "jira" and not tracker.jira.trigger_labels


def key_prefix(key: str) -> str:
    """The Jira project key of a ticket's key: SHOP-12 -> SHOP."""
    return key.rpartition("-")[0].upper()


def _jira_project(project: LoadedProject) -> tuple[str, str] | None:
    """(host, KEY) of the Jira project a project reads: url_host of its Jira URL and its project_key upper-cased; None
    off Jira, or when either is missing (a key with no value loads as None) or cannot be read."""
    tracker = project.config.tracker
    if tracker.provider != "jira":
        return None
    host, key = url_host(tracker.jira.url), (tracker.jira.project_key or "").upper()
    return (host, key) if host and key else None


def owners(projects: Mapping[str, LoadedProject], key: str, host: str) -> list[str]:
    """The label-free projects, in `projects` order, on the Jira at `host` (url_host's) whose project key is the key's
    prefix. An empty host, one that is not there or cannot be read, owns nothing; nor does a project whose Jira URL or
    project key is missing."""
    return [project_id for project_id, project in projects.items()
            if host and is_label_free(project) and _jira_project(project) == (host, key_prefix(key))]


def co_readers(projects: Mapping[str, LoadedProject], project_id: str) -> list[str]:
    """The other projects, in `projects` order, that read the same Jira project as `project_id` (the same host and
    project key) when one of the two is label-free: a ticket of one is a ticket of the other, and it gets one run
    between them. Two labelled projects are not co-readers: each takes a ticket by its own labels, as before."""
    project = projects.get(project_id)
    mine = _jira_project(project) if project is not None else None
    if mine is None:
        return []
    return [other_id for other_id, other in projects.items()
            if other_id != project_id and _jira_project(other) == mine
            and (is_label_free(project) or is_label_free(other))]


def served_repo_ids(project: LoadedProject, project_id: str, served: Collection[str]) -> list[str]:
    """The project's repos, in its order, whose scope is in `served`."""
    return [repo_id for repo_id in project.repos if scope_of(project_id, repo_id) in served]
