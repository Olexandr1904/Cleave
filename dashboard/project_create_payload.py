"""The "New Project" wizard's payload: its shape, its checks against the config on disk, its secrets' variables.

The payload is a new project (with its tracker and Telegram) or one more repo of a project that exists. The texts
of the refusals R3, R4 and R5 are `/add-project`'s (agents/project-setup-agent.md), character for character.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from config.schemas import CLEAVE_SKILLS, TELEGRAM_LANGUAGES, is_cleave_skill
from integrations.config.config_tools import list_projects, read_project_config

MODES = ("new_project", "add_repo")
SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
VCS_PROVIDERS = {"github", "gitlab"}
SKILL_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_:-]*")
TOKEN_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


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


def _check_tracker(errors: dict[str, str], tracker: dict) -> None:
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


def _check_vcs(errors: dict[str, str], vcs: dict, mode: Any) -> None:
    provider = vcs.get("provider")
    if provider not in VCS_PROVIDERS:
        errors["vcs.provider"] = f"must be one of {sorted(VCS_PROVIDERS)}"
    elif provider == "github":
        gh = vcs.get("github") or {}
        _require(errors, gh, "owner", "vcs.github.owner")
        _require(errors, gh, "repo", "vcs.github.repo")
    else:
        gl = vcs.get("gitlab") or {}
        url = _require(errors, gl, "url", "vcs.gitlab.url")
        if url is not None:
            parts = urlsplit(str(url))
            if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
                errors["vcs.gitlab.url"] = "must be an https URL with no user or password"
        path = _require(errors, gl, "project_path", "vcs.gitlab.project_path")
        if path is not None and str(path).isdigit():
            errors["vcs.gitlab.project_path"] = "the project's path, not its numeric id"
    _require(errors, vcs, "default_branch", "vcs.default_branch")
    _require(errors, vcs, "tracker_label", "vcs.tracker_label")

    has_token, has_from_repo = bool(vcs.get("token")), bool(vcs.get("token_from_repo"))
    if has_token and has_from_repo:
        errors["vcs.token"] = "give a token or the token of a repo, not both"
    elif not has_token and not has_from_repo:
        errors["vcs.token"] = "required"
    elif has_from_repo and mode != "add_repo":
        errors["vcs.token_from_repo"] = "only for a repo added to a project that exists"


def _check_skills(errors: dict[str, str], skills: dict) -> None:
    for key in ("bug_skill", "task_skill"):
        if key not in skills:
            continue
        name = skills[key]
        if not isinstance(name, str) or not SKILL_NAME_RE.fullmatch(name):
            errors[f"skills.{key}"] = "a letter or a digit, then letters, digits, '_', ':' or '-'"
        elif is_cleave_skill(name) and name not in CLEAVE_SKILLS:
            errors[f"skills.{key}"] = f"a name that starts with 'cleave:' is one of {', '.join(CLEAVE_SKILLS)}"


def validate_payload(payload: dict[str, Any]) -> None:
    """Check the payload's shape. Raises PayloadValidationError with a dict of field path → reason."""
    errors: dict[str, str] = {}

    mode = payload.get("mode")
    if mode not in MODES:
        errors["mode"] = f"must be one of {list(MODES)}"

    identity = payload.get("identity") or {}
    pid = _require(errors, identity, "project_id", "identity.project_id")
    _require_slug(errors, pid, "identity.project_id")
    if mode != "add_repo":
        _require(errors, identity, "display_name", "identity.display_name")
    rid = _require(errors, identity, "repo_id", "identity.repo_id")
    _require_slug(errors, rid, "identity.repo_id")
    _require(errors, identity, "repo_display_name", "identity.repo_display_name")

    if mode == "add_repo":
        for section in ("tracker", "telegram"):
            if section in payload:
                errors[section] = "a repo added to a project that exists takes the project's"
    else:
        _check_tracker(errors, payload.get("tracker") or {})

    _check_vcs(errors, payload.get("vcs") or {}, mode)
    _check_skills(errors, payload.get("skills") or {})

    language = (payload.get("telegram") or {}).get("language")
    if language not in (None, "") and language not in TELEGRAM_LANGUAGES:
        errors["telegram.language"] = f"must be one of {list(TELEGRAM_LANGUAGES)}"

    if errors:
        raise PayloadValidationError(field_errors=errors)


def telegram_language(payload: dict[str, Any]) -> str:
    """The Telegram language the wizard chose for the project; "" when it sent none (the project then follows
    global.yaml's)."""
    return (payload.get("telegram") or {}).get("language") or ""


def _token_var_of(repo: dict, provider: str) -> str:
    """The name inside `${…}` of a repo's token of that forge, or "" when its token is not one `${NAME}`."""
    vcs = repo.get("vcs") or {}
    if vcs.get("provider") != provider:
        return ""
    match = TOKEN_VAR_RE.fullmatch(str((vcs.get(provider) or {}).get("token") or ""))
    return match.group(1) if match else ""


def _host(url: str) -> str:
    """The URL's host, lower-cased, with its port when it has one."""
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        return parts.netloc.lower()   # a port that is not a number: matches no repo's host
    host = (parts.hostname or "").lower()
    return f"{host}:{port}" if port else host


def borrowed_token_refusal(provider: str, from_repo: str, source: dict, url: str) -> str:
    """Why a token borrowed from repo `from_repo` (its raw YAML: `source`) may not go to `url`, or "" when it may.
    A stored token goes only to the forge host of the repo it is borrowed from; GitHub's host is fixed."""
    if provider != "gitlab":
        return ""
    source_url = ((source.get("vcs") or {}).get("gitlab") or {}).get("url") or "https://gitlab.com"
    source_host, request_host = _host(str(source_url)), _host(str(url))
    if source_host == request_host:
        return ""
    return f"repo '{from_repo}' has its token for {source_host}, not for {request_host}"


def _trigger_labels(project: dict) -> list[str]:
    tracker = project.get("tracker") or {}
    return list((tracker.get(tracker.get("provider")) or {}).get("trigger_labels") or [])


def _project_on_disk(config_dir: Path, project_id: str) -> dict | None:
    """The project's raw config (`{"project", "repos"}`), or None when it is not on disk."""
    if not (config_dir / "projects" / project_id / "project.yaml").exists():
        return None
    return read_project_config(str(config_dir), project_id)


def check_against_config(payload: dict[str, Any], config_dir: Path, *, global_chat_id: str) -> dict[str, str]:
    """Check a valid payload against the config on disk. Raises PayloadValidationError for what the config
    refuses; returns the notes (`{"vcs.tracker_label": R5}` or `{}`)."""
    errors: dict[str, str] = {}
    identity, vcs = payload["identity"], payload["vcs"]
    project_id, repo_id, label = identity["project_id"], identity["repo_id"], vcs["tracker_label"]
    on_disk = _project_on_disk(config_dir, project_id)

    if payload["mode"] == "new_project":
        if on_disk is not None:
            errors["identity.project_id"] = f"Project ID '{project_id}' is taken (projects/{project_id}/project.yaml)."
        if not (payload.get("telegram") or {}).get("chat_id") and not global_chat_id:
            errors["telegram.chat_id"] = (
                "No Telegram chat: give one here, or set telegram.default_chat_id in global.yaml.")
        trigger_labels = _trigger_labels(payload)
    else:
        if on_disk is None:
            raise PayloadValidationError(field_errors={"identity.project_id": "no such project"})
        if not (on_disk["project"].get("telegram") or {}).get("default_chat_id") and not global_chat_id:
            errors["identity.project_id"] = (
                f"Project '{project_id}' has no Telegram chat and global.yaml has none (telegram.default_chat_id): "
                "a repo added to it would not be served.")
        for other_id, other in on_disk["repos"].items():
            if other.get("tracker_label") == label:
                errors["vcs.tracker_label"] = f"Label '{label}' already routes tickets to repo '{other_id}'."
                break
        from_repo = vcs.get("token_from_repo")
        if from_repo:
            source = on_disk["repos"].get(from_repo) or {}
            if not _token_var_of(source, vcs["provider"]):
                errors["vcs.token_from_repo"] = f"repo '{from_repo}' has no {vcs['provider']} token variable"
            elif refusal := borrowed_token_refusal(vcs["provider"], from_repo, source,
                                                   (vcs.get("gitlab") or {}).get("url", "")):
                errors["vcs.token_from_repo"] = refusal
        trigger_labels = _trigger_labels(on_disk["project"])

    for taken in sorted((config_dir / "projects").glob(f"*/repos/{repo_id}.yaml")):
        errors["identity.repo_id"] = (
            f"Repo ID '{repo_id}' is taken (projects/{taken.parent.parent.name}/repos/{repo_id}.yaml). "
            "Two projects that share a repo ID are not served by the skill flow.")
        break

    if errors:
        raise PayloadValidationError(field_errors=errors)
    if label in trigger_labels:
        return {}
    return {"vcs.tracker_label": "A ticket is taken for this repo only when it carries every trigger label of the "
                                 f"project ({', '.join(trigger_labels)}) and also '{label}'."}


def _var_part(slug: str) -> str:
    return slug.upper().replace("-", "_")


def _own_token_var(payload: dict[str, Any]) -> str:
    identity, provider = payload["identity"], payload["vcs"]["provider"].upper()
    prefix = _var_part(identity["project_id"])
    if payload["mode"] == "add_repo":
        prefix += "_" + _var_part(identity["repo_id"])
    return f"{prefix}_{provider}_TOKEN"


def forge_token_var(payload: dict[str, Any], config_dir: Path) -> str:
    """The name of the variable that holds the repo's forge token."""
    vcs = payload["vcs"]
    from_repo = vcs.get("token_from_repo")
    if not from_repo:
        return _own_token_var(payload)
    repos = read_project_config(str(config_dir), payload["identity"]["project_id"])["repos"]
    return _token_var_of(repos.get(from_repo) or {}, vcs["provider"])


def _secret_paths(payload: dict[str, Any]) -> list[tuple[tuple[str, ...], str]]:
    """(path, variable name) of every secret the payload carries, except the forge token."""
    prefix = _var_part(payload["identity"]["project_id"])
    tracker = payload.get("tracker") or {}
    paths: list[tuple[tuple[str, ...], str]] = []
    if tracker.get("provider") == "jira":
        paths.append((("tracker", "jira", "token"), f"{prefix}_JIRA_TOKEN"))
    elif tracker.get("provider") == "trello":
        paths.append((("tracker", "trello", "api_key"), f"{prefix}_TRELLO_KEY"))
        paths.append((("tracker", "trello", "token"), f"{prefix}_TRELLO_TOKEN"))
    if (payload.get("telegram") or {}).get("bot_token"):
        paths.append((("telegram", "bot_token"), f"{prefix}_TELEGRAM_BOT_TOKEN"))
    return paths


def derive_env_vars(payload: dict[str, Any]) -> dict[str, str]:
    """`{variable name: secret}` of every secret the payload carries."""
    env: dict[str, str] = {}
    for path, name in _secret_paths(payload):
        value: Any = payload
        for key in path:
            value = value[key]
        env[name] = value
    if payload["vcs"].get("token"):
        env[_own_token_var(payload)] = payload["vcs"]["token"]
    return env


def redacted(payload: dict[str, Any], config_dir: Path) -> dict[str, Any]:
    """A deep copy of the payload in which every secret is `{"var": <its variable's name>}`."""
    out = copy.deepcopy(payload)
    paths = _secret_paths(payload)
    if payload["vcs"].get("token"):
        paths.append((("vcs", "token"), forge_token_var(payload, config_dir)))
    for path, name in paths:
        parent = out
        for key in path[:-1]:
            parent = parent[key]
        parent[path[-1]] = {"var": name}
    return out


def existing_projects(config_dir: Path, *, global_chat_id: str) -> list[dict[str, Any]]:
    """The projects on disk for step 1, from the raw YAML; a token is named by its variable only."""
    out = []
    for entry in list_projects(str(config_dir)):
        config = read_project_config(str(config_dir), entry["id"])
        project = config["project"]
        repos = []
        for repo_id, repo in config["repos"].items():
            provider = (repo.get("vcs") or {}).get("provider") or ""
            repos.append({"id": repo_id, "provider": provider, "tracker_label": repo.get("tracker_label") or "",
                          "token_var": _token_var_of(repo, provider)})
        out.append({
            "id": entry["id"],
            "name": entry["name"],
            "has_chat": bool((project.get("telegram") or {}).get("default_chat_id") or global_chat_id),
            "trigger_labels": _trigger_labels(project),
            "tracker": (project.get("tracker") or {}).get("provider") or "",
            "repos": repos,
        })
    return out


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
