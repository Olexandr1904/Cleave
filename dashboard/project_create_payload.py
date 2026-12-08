"""The "New Project" wizard's payload: its shape, its checks against the config on disk, its secrets' variables.

The payload is a new project (with its tracker and Telegram) or one more repo of a project that exists. The texts
of the refusals R3, R4 and R5 are `/add-project`'s (.claude/project-setup-agent.md), character for character.
"""

from __future__ import annotations

import copy
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from config.schemas import CLEAVE_SKILLS, TELEGRAM_LANGUAGES, is_cleave_skill
from integrations.config.config_tools import read_project_config

logger = logging.getLogger(__name__)

MODES = ("new_project", "add_repo")
SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
VCS_PROVIDERS = {"github", "gitlab"}
SKILL_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_:-]*")
TOKEN_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
# The rule the reviewer's clone keeps for a branch it fetches (a name the config loader cannot read as a variable),
# less the shapes git refuses.
PLAIN_BRANCH_RE = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._/-]*")
PLAIN_BRANCH = "must be a plain branch name: letters, digits, '.', '_', '-' and '/'"
VAR_REF = "must not hold ${: the config would replace ${NAME} with a variable's value"
STRING = "must be a string"
STRINGS = "must be a list of strings"
STATES = ("todo", "in_progress", "in_review", "done")


@dataclass
class PayloadValidationError(Exception):
    field_errors: dict[str, str] = field(default_factory=dict)

    def __str__(self) -> str:
        return "; ".join(f"{k}: {v}" for k, v in self.field_errors.items())


def is_plain_branch(name: Any) -> bool:
    """A branch name of letters, digits, '.', '_', '-' and '/', which git takes as one: no '..', no '//', no
    trailing '/' and no '.lock' at the end."""
    return (isinstance(name, str) and bool(PLAIN_BRANCH_RE.fullmatch(name)) and ".." not in name
            and "//" not in name and not name.endswith("/") and not name.endswith(".lock"))


class _Checker:
    """The payload's checks by shape. Every string that reaches a YAML file is checked for `${` by its path; the
    secrets, which go to .env only, are strings that are not."""

    def __init__(self) -> None:
        self.errors: dict[str, str] = {}
        self.written: list[tuple[str, str]] = []    # (path, value) of each string written to a YAML file

    def section(self, parent: Any, key: str, path: str) -> dict:
        """The object at `key`, {} when it is absent; another type is a field error."""
        value = parent.get(key) if isinstance(parent, dict) else None
        if value is None:
            return {}
        if not isinstance(value, dict):
            self.errors[path] = "must be an object"
            return {}
        return value

    def string(self, obj: dict, key: str, path: str, *, required: bool = True, written: bool = True) -> str | None:
        """The string at `key`: absent or "" is `required` when it must be given; another type is refused."""
        value = obj.get(key)
        if value is None or value == "":
            if required:
                self.errors[path] = "required"
            return None
        if not isinstance(value, str):
            self.errors[path] = STRING
            return None
        if written:
            self.written.append((path, value))
        return value

    def strings(self, obj: dict, key: str, path: str, *, required: bool) -> None:
        """A list of strings at `key`, each written to a YAML file; `required`: it must hold one at least."""
        value = obj.get(key)
        if value is None or value == []:
            if required:
                self.errors[path] = "must be a non-empty list"
            return
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            self.errors[path] = STRINGS
            return
        self.written += [(f"{path}.{i}", item) for i, item in enumerate(value)]

    def var_refs(self) -> None:
        for path, value in self.written:
            if "${" in value:
                self.errors.setdefault(path, VAR_REF)


def _require_slug(errors: dict[str, str], value: Any, path: str) -> None:
    if value is None:
        return
    if not SLUG_RE.fullmatch(value):
        errors[path] = "must be lowercase alnum/hyphen slug starting with a letter"


def _check_tracker(c: _Checker, payload: dict) -> None:
    tracker = c.section(payload, "tracker", "tracker")
    provider = tracker.get("provider")
    if provider == "jira":
        j = c.section(tracker, "jira", "tracker.jira")
        for key in ("url", "project_key", "email"):
            c.string(j, key, f"tracker.jira.{key}")
        c.string(j, "token", "tracker.jira.token", written=False)
        states, states_path = c.section(j, "statuses", "tracker.jira.statuses"), "tracker.jira.statuses"
    elif provider == "trello":
        j = c.section(tracker, "trello", "tracker.trello")
        c.string(j, "api_key", "tracker.trello.api_key", written=False)
        c.string(j, "token", "tracker.trello.token", written=False)
        c.string(j, "board_id", "tracker.trello.board_id")
        states, states_path = c.section(j, "lists", "tracker.trello.lists"), "tracker.trello.lists"
    else:
        c.errors["tracker.provider"] = "must be 'jira' or 'trello'"
        return
    c.strings(j, "trigger_labels", f"tracker.{provider}.trigger_labels", required=True)
    c.strings(j, "ignore_labels", f"tracker.{provider}.ignore_labels", required=False)
    for state in STATES:
        c.string(states, state, f"{states_path}.{state}")


def gitlab_url_refusal(url: str) -> str:
    """Why a token may not go to this GitLab URL, or "" when it may: only https, with no user or password."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return "must be an https URL with no user or password"
    return ""


def _check_vcs(c: _Checker, payload: dict, mode: Any) -> None:
    vcs = c.section(payload, "vcs", "vcs")
    provider = vcs.get("provider")
    if not isinstance(provider, str) or provider not in VCS_PROVIDERS:
        c.errors["vcs.provider"] = f"must be one of {sorted(VCS_PROVIDERS)}"
    elif provider == "github":
        gh = c.section(vcs, "github", "vcs.github")
        c.string(gh, "owner", "vcs.github.owner")
        c.string(gh, "repo", "vcs.github.repo")
    else:
        gl = c.section(vcs, "gitlab", "vcs.gitlab")
        url = c.string(gl, "url", "vcs.gitlab.url")
        if url is not None and (refusal := gitlab_url_refusal(url)):
            c.errors["vcs.gitlab.url"] = refusal
        path = c.string(gl, "project_path", "vcs.gitlab.project_path")
        if path is not None and path.isdigit():
            c.errors["vcs.gitlab.project_path"] = "the project's path, not its numeric id"
    branch = c.string(vcs, "default_branch", "vcs.default_branch")
    if branch is not None and not is_plain_branch(branch):
        c.errors["vcs.default_branch"] = PLAIN_BRANCH
    c.string(vcs, "tracker_label", "vcs.tracker_label")

    token = c.string(vcs, "token", "vcs.token", required=False, written=False)
    from_repo = c.string(vcs, "token_from_repo", "vcs.token_from_repo", required=False, written=False)
    has_token = token is not None or "vcs.token" in c.errors
    has_from_repo = from_repo is not None or "vcs.token_from_repo" in c.errors
    if has_token and has_from_repo:
        c.errors["vcs.token"] = "give a token or the token of a repo, not both"
    elif not has_token and not has_from_repo:
        c.errors["vcs.token"] = "required"
    elif has_from_repo and mode != "add_repo":
        c.errors["vcs.token_from_repo"] = "only for a repo added to a project that exists"


def _check_skills(c: _Checker, payload: dict) -> None:
    skills = c.section(payload, "skills", "skills")
    for key in ("bug_skill", "task_skill"):
        if key not in skills:
            continue
        name = skills[key]
        if not isinstance(name, str) or not SKILL_NAME_RE.fullmatch(name):
            c.errors[f"skills.{key}"] = "a letter or a digit, then letters, digits, '_', ':' or '-'"
        elif is_cleave_skill(name) and name not in CLEAVE_SKILLS:
            c.errors[f"skills.{key}"] = f"a name that starts with 'cleave:' is one of {', '.join(CLEAVE_SKILLS)}"
        else:
            c.written.append((f"skills.{key}", name))


def validate_payload(payload: dict[str, Any]) -> None:
    """Check the payload's shape. Raises PayloadValidationError with a dict of field path → reason. Every value
    written to a YAML file is a string (or a list of strings) and holds no `${`; every secret is a string."""
    c = _Checker()
    if not isinstance(payload, dict):
        raise PayloadValidationError(field_errors={"payload": "must be an object"})

    mode = payload.get("mode")
    if not isinstance(mode, str) or mode not in MODES:
        c.errors["mode"] = f"must be one of {list(MODES)}"

    identity = c.section(payload, "identity", "identity")
    pid = c.string(identity, "project_id", "identity.project_id", written=False)
    _require_slug(c.errors, pid, "identity.project_id")
    c.string(identity, "display_name", "identity.display_name", required=mode != "add_repo")
    rid = c.string(identity, "repo_id", "identity.repo_id", written=False)
    _require_slug(c.errors, rid, "identity.repo_id")
    c.string(identity, "repo_display_name", "identity.repo_display_name")

    if mode == "add_repo":
        for section in ("tracker", "telegram"):
            if section in payload:
                c.errors[section] = "a repo added to a project that exists takes the project's"
    else:
        _check_tracker(c, payload)
        telegram = c.section(payload, "telegram", "telegram")
        c.string(telegram, "chat_id", "telegram.chat_id", required=False)
        c.string(telegram, "bot_token", "telegram.bot_token", required=False, written=False)
        language = telegram.get("language")
        if language not in (None, "") and not (isinstance(language, str) and language in TELEGRAM_LANGUAGES):
            c.errors["telegram.language"] = f"must be one of {list(TELEGRAM_LANGUAGES)}"

    _check_vcs(c, payload, mode)
    _check_skills(c, payload)
    c.var_refs()

    if c.errors:
        raise PayloadValidationError(field_errors=c.errors)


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
    """The trigger labels that are strings: a step's check runs on a payload whose tracker step may be refused."""
    tracker = project.get("tracker")
    provider = tracker.get("provider") if isinstance(tracker, dict) else None
    section = tracker.get(provider) if isinstance(provider, str) else None
    labels = section.get("trigger_labels") if isinstance(section, dict) else None
    return [label for label in labels if isinstance(label, str)] if isinstance(labels, list) else []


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


def _existing_project(config_dir: Path, project_id: str, global_chat_id: str) -> dict[str, Any]:
    config = read_project_config(str(config_dir), project_id)
    project = config["project"]
    repos = []
    for repo_id, repo in config["repos"].items():
        provider = (repo.get("vcs") or {}).get("provider") or ""
        repos.append({"id": repo_id, "provider": provider, "tracker_label": repo.get("tracker_label") or "",
                      "token_var": _token_var_of(repo, provider)})
    return {
        "id": project_id,
        "name": str((project.get("project") or {}).get("name") or project_id),
        "has_chat": bool((project.get("telegram") or {}).get("default_chat_id") or global_chat_id),
        "trigger_labels": _trigger_labels(project),
        "tracker": (project.get("tracker") or {}).get("provider") or "",
        "repos": repos,
    }


def existing_projects(config_dir: Path, *, global_chat_id: str) -> list[dict[str, Any]]:
    """The projects on disk for step 1, from the raw YAML, each by its directory's name as the config loader keys it;
    a token is named by its variable only. A project that does not read is left out and logged."""
    out = []
    projects_dir = config_dir / "projects"
    for directory in sorted(projects_dir.iterdir()) if projects_dir.is_dir() else []:
        if not (directory / "project.yaml").is_file():
            continue
        try:
            out.append(_existing_project(config_dir, directory.name, global_chat_id))
        except Exception as e:
            logger.warning("Project %s left out of the wizard: it does not read (%s)", directory.name,
                           type(e).__name__)
    return out
