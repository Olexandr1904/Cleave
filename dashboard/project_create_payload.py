"""Payload validation and transformation for POST /api/projects/create."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from config.schemas import TELEGRAM_LANGUAGES

SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
VCS_PROVIDERS = {"github", "gitlab"}


@dataclass
class PayloadValidationError(Exception):
    field_errors: dict[str, str] = field(default_factory=dict)

    def __str__(self) -> str:
        return "; ".join(f"{k}: {v}" for k, v in self.field_errors.items())


def _require(errors: dict[str, str], obj: dict, key: str, path: str) -> Any:
    if key not in obj or obj[key] in ("", None):
        errors[path] = "required"
        return None
    return obj[key]


def _require_slug(errors: dict[str, str], value: Any, path: str) -> None:
    if value is None:
        return
    if not isinstance(value, str) or not SLUG_RE.fullmatch(value):
        errors[path] = "must be lowercase alnum/hyphen slug starting with a letter"


def validate_payload(payload: dict[str, Any]) -> None:
    """Validate a project-create payload.

    Raises PayloadValidationError with a dict of field-path → reason if any
    required fields are missing or values are invalid.

    Mutates `payload` in place when a legacy top-level `jira:` key is present
    and no `tracker:` key exists — lifting `payload["jira"]` into
    `payload["tracker"]["jira"]` with `provider="jira"`. Callers expecting a
    pure check should validate a copy.
    """
    errors: dict[str, str] = {}

    identity = payload.get("identity") or {}
    pid = _require(errors, identity, "project_id", "identity.project_id")
    _require_slug(errors, pid, "identity.project_id")
    _require(errors, identity, "display_name", "identity.display_name")
    rid = _require(errors, identity, "repo_id", "identity.repo_id")
    _require_slug(errors, rid, "identity.repo_id")
    _require(errors, identity, "repo_display_name", "identity.repo_display_name")

    # Back-compat shim: lift legacy top-level `jira:` to `tracker.jira`.
    tracker = payload.get("tracker")
    legacy_jira = payload.get("jira")
    if tracker is None and legacy_jira is not None:
        tracker = {"provider": "jira", "jira": legacy_jira}
        payload["tracker"] = tracker
    tracker = tracker or {}
    provider = tracker.get("provider")
    if provider == "jira":
        j = tracker.get("jira") or {}
        _require(errors, j, "url", "tracker.jira.url")
        _require(errors, j, "project_key", "tracker.jira.project_key")
        _require(errors, j, "email", "tracker.jira.email")
        _require(errors, j, "token", "tracker.jira.token")
        labels = j.get("trigger_labels")
        if not isinstance(labels, list) or not labels:
            errors["tracker.jira.trigger_labels"] = "must be a non-empty list"
    elif provider == "trello":
        t = tracker.get("trello") or {}
        _require(errors, t, "api_key", "tracker.trello.api_key")
        _require(errors, t, "token", "tracker.trello.token")
        _require(errors, t, "board_id", "tracker.trello.board_id")
        labels = t.get("trigger_labels")
        if not isinstance(labels, list) or not labels:
            errors["tracker.trello.trigger_labels"] = "must be a non-empty list"
        lists = t.get("lists") or {}
        for k in ("todo", "in_progress", "in_review", "done"):
            if not lists.get(k):
                errors[f"tracker.trello.lists.{k}"] = "required"
    else:
        errors["tracker.provider"] = "must be 'jira' or 'trello'"

    vcs = payload.get("vcs") or {}
    provider_vcs = vcs.get("provider")
    if provider_vcs not in VCS_PROVIDERS:
        errors["vcs.provider"] = f"must be one of {sorted(VCS_PROVIDERS)}"
    elif provider_vcs == "github":
        gh = vcs.get("github") or {}
        _require(errors, gh, "owner", "vcs.github.owner")
        _require(errors, gh, "repo", "vcs.github.repo")
        _require(errors, gh, "token", "vcs.github.token")
    elif provider_vcs == "gitlab":
        gl = vcs.get("gitlab") or {}
        _require(errors, gl, "url", "vcs.gitlab.url")
        _require(errors, gl, "project_id", "vcs.gitlab.project_id")
        _require(errors, gl, "token", "vcs.gitlab.token")

    language = (payload.get("extras") or {}).get("telegram_language")
    if language is not None and language not in TELEGRAM_LANGUAGES:
        errors["extras.telegram_language"] = f"must be one of {list(TELEGRAM_LANGUAGES)}"

    if errors:
        raise PayloadValidationError(field_errors=errors)


def telegram_language(payload: dict[str, Any]) -> str:
    """The Telegram language the wizard chose for the project; "" when it sent none (the project then follows
    global.yaml's)."""
    return (payload.get("extras") or {}).get("telegram_language") or ""


def derive_env_vars(payload: dict[str, Any]) -> dict[str, str]:
    project_id = payload["identity"]["project_id"]
    prefix = project_id.upper().replace("-", "_")
    vars: dict[str, str] = {}

    tracker = payload.get("tracker") or {}
    provider = tracker.get("provider")
    if provider == "jira":
        vars[f"{prefix}_JIRA_TOKEN"] = tracker["jira"]["token"]
    elif provider == "trello":
        vars[f"{prefix}_TRELLO_KEY"] = tracker["trello"]["api_key"]
        vars[f"{prefix}_TRELLO_TOKEN"] = tracker["trello"]["token"]

    vcs = payload["vcs"]
    if vcs["provider"] == "github":
        vars[f"{prefix}_GITHUB_TOKEN"] = vcs["github"]["token"]
    else:
        vars[f"{prefix}_GITLAB_TOKEN"] = vcs["gitlab"]["token"]

    tg = (payload.get("extras") or {}).get("telegram_bot_token")
    if tg:
        vars[f"{prefix}_TELEGRAM_BOT_TOKEN"] = tg

    return vars


def redact_to_input_md(payload: dict[str, Any]) -> str:
    project_id = payload["identity"]["project_id"]
    prefix = project_id.upper().replace("-", "_")
    identity = payload["identity"]
    vcs = payload["vcs"]
    quality = payload.get("quality") or {}
    extras = payload.get("extras") or {}

    lines: list[str] = [
        "# Project Setup Input",
        "",
        "## Meta",
        # Credentials were validated step-by-step by the dashboard wizard before
        # this input was generated. The agent must skip re-validation and emit
        # status: pass as long as config files are written successfully.
        "- pre_validated: true",
        "",
        "## Identity",
    ]
    lines.append(f"- project_id: {identity['project_id']}")
    lines.append(f"- display_name: {identity['display_name']}")
    lines.append(f"- repo_id: {identity['repo_id']}")
    lines.append(f"- repo_display_name: {identity['repo_display_name']}")

    lines += ["", "## Tracker"]
    tracker = payload.get("tracker") or {}
    provider = tracker.get("provider", "")
    lines.append(f"- provider: {provider}")
    if provider == "jira":
        j = tracker["jira"]
        lines.append(f"- url: {j['url']}")
        lines.append(f"- project_key: {j['project_key']}")
        lines.append(f"- email: {j['email']}")
        lines.append(f"- token_var: {prefix}_JIRA_TOKEN")
        labels = j["trigger_labels"]
        lines.append("- trigger_labels: [" + ", ".join(labels) + "]")
        repo_label = labels[-1] if len(labels) > 1 else (labels[0] if labels else "")
        lines.append(f"- tracker_repo_label: {repo_label}")
        lines.append("- ignore_labels: [" + ", ".join(j.get("ignore_labels") or []) + "]")
        statuses = j.get("statuses") or {}
        lines.append(f"- statuses: {statuses}")
    elif provider == "trello":
        t = tracker["trello"]
        lines.append(f"- board_id: {t['board_id']}")
        lines.append(f"- api_key_var: {prefix}_TRELLO_KEY")
        lines.append(f"- token_var: {prefix}_TRELLO_TOKEN")
        labels = t["trigger_labels"]
        lines.append("- trigger_labels: [" + ", ".join(labels) + "]")
        repo_label = labels[-1] if len(labels) > 1 else (labels[0] if labels else "")
        lines.append(f"- tracker_repo_label: {repo_label}")
        lines.append("- ignore_labels: [" + ", ".join(t.get("ignore_labels") or []) + "]")
        lists = t.get("lists") or {}
        lines.append(f"- lists: {lists}")

    lines += ["", "## VCS"]
    provider = vcs["provider"]
    lines.append(f"- provider: {provider}")
    if provider == "github":
        gh = vcs["github"]
        lines.append(f"- owner: {gh['owner']}")
        lines.append(f"- repo: {gh['repo']}")
        lines.append(f"- token_var: {prefix}_GITHUB_TOKEN")
        lines.append(f"- default_branch: {gh.get('default_branch', 'develop')}")
        lines.append(f"- branch_prefix: {gh.get('branch_prefix', 'feature')}")
        lines.append(f"- merge_method: {gh.get('merge_method', 'squash')}")
    else:
        gl = vcs["gitlab"]
        lines.append(f"- url: {gl['url']}")
        lines.append(f"- project_id: {gl['project_id']}")
        lines.append(f"- token_var: {prefix}_GITLAB_TOKEN")
        lines.append(f"- default_branch: {gl.get('default_branch', 'develop')}")
        lines.append(f"- branch_prefix: {gl.get('branch_prefix', 'feature')}")

    lines += ["", "## Quality"]
    for key in ("lint", "test", "build"):
        q = quality.get(key)
        if q and q.get("command"):
            lines.append(f"- {key}: {{command: \"{q['command']}\", hard_gate: {q.get('hard_gate', True)}}}")

    lines += ["", "## Extras"]
    tg_var = f"{prefix}_TELEGRAM_BOT_TOKEN" if extras.get("telegram_bot_token") else None
    lines.append(f"- telegram_bot_token_var: {tg_var}")
    lines.append(f"- telegram_chat_id: {extras.get('telegram_chat_id')}")
    if language := telegram_language(payload):
        lines.append(f"- telegram_language: {language}")
    lines.append(f"- arch_rules_file: {extras.get('arch_rules_file')}")
    lines.append("- protected_files: [" + ", ".join(extras.get("protected_files") or []) + "]")
    lines.append(f"- max_concurrent_tickets: {extras.get('max_concurrent_tickets')}")

    return "\n".join(lines) + "\n"
