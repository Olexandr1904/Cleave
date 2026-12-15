"""The "New Project" wizard's live check of each step: `POST /api/projects/validate-step` and
`GET /api/projects/telegram-globals`.

The texts R3, R4, R5 come from `check_against_config`; S4 and S5 are `/add-project`'s, character for character.
No answer holds a token: a borrowed token is named by its variable only.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from dashboard.project_create_payload import (
    PayloadValidationError,
    borrowed_token_refusal,
    check_against_config,
    forge_token_var,
    gitlab_url_refusal,
    is_plain_branch,
    jira_project_note,
    org_token_refusal,
    shared_forge,
    validate_payload,
)
from health import validators
from integrations.config import config_tools
from integrations.config.config_tools import read_project_config

NO_CHAT = "No Telegram chat: give one here, or set telegram.default_chat_id in global.yaml."
NO_BOT = "No Telegram bot: give a bot token here, or set telegram.bot_token in global.yaml."
SKILLS_NONE = ("The repo has no skills of its own (.claude/skills/ on {branch}). Cleave's skills will be used: "
               "cleave:fix-this for bugs, cleave:implement-this for tasks.")
SKILLS_SOME = "The repo has skills of its own on {branch}: {names}."
SKILLS_FAILED = "Could not look for the repo's own skills: {error}."
CONTRACT = ('A repo\'s own skill must keep the contract in docs/skill-flow.md, section "A repo\'s own skill". '
            "A repo's own skill gets no plan review.")
# The identity fields of the Repository step (repo_label), not of the Organization step (identity).
REPO_IDENTITY = ("identity.repo_id", "identity.repo_display_name")


def _check(name: str, ok: bool, reason: str = "", fix_hint: str = "") -> dict[str, Any]:
    return {"name": name, "ok": ok, "reason": reason, "fix_hint": fix_hint}


def _answer(r: validators.ValidatorResult, **extra: Any) -> JSONResponse:
    return JSONResponse({"ok": r.ok, "checks": [_check(r.name, r.ok, r.reason, r.fix_hint)], **extra})


def _config_errors(payload: dict[str, Any], config_dir: Path, global_chat_id: str) -> tuple[dict[str, str], dict]:
    """(errors, notes) of `check_against_config`."""
    try:
        return {}, check_against_config(payload, config_dir, global_chat_id=global_chat_id)
    except PayloadValidationError as e:
        return e.field_errors, {}


def _only(errors: dict[str, str], keep) -> dict[str, str]:
    return {path: text for path, text in errors.items() if keep(path)}


def build_validate_routes(*, config_dir: Path, global_chat_id: str, global_bot_token: str,
                          environ: Mapping[str, str] = os.environ) -> list[Route]:

    def forge_token(data: dict[str, Any]) -> tuple[str, str]:
        """(token, "") from the step's data, or ("", why there is none). A GitLab URL that is not plain https gets
        no token, typed or borrowed. `token_from` names a project and one of its repos (that repo's token), or the
        project only (its organization's shared token)."""
        url = data.get("url") or "https://gitlab.com"
        if data.get("provider") == "gitlab" and (refusal := gitlab_url_refusal(url)):
            return "", refusal
        token_from = data.get("token_from")
        if not token_from:
            return data.get("token", ""), ""
        project_id = token_from.get("project_id") if isinstance(token_from, dict) else None
        repo_id = token_from.get("repo_id") if isinstance(token_from, dict) else None
        if not project_id:
            return "", "token_from needs an organization"
        provider = data.get("provider")
        try:
            config = read_project_config(str(config_dir), project_id)
        except (ValueError, FileNotFoundError):
            return "", f"no organization '{project_id}'"
        if not repo_id:
            forge = shared_forge(config["project"], provider)
            if forge is None:
                return "", f"organization '{project_id}' has no shared token"
            if refusal := org_token_refusal(project_id, forge, url):
                return "", refusal
            name = forge["token_var"]
        else:
            name = forge_token_var({"mode": "add_repo", "identity": {"project_id": project_id},
                                    "vcs": {"provider": provider, "token_from_repo": repo_id}}, config_dir)
            if not name:
                return "", f"repo '{repo_id}' has no {provider} token variable"
            if refusal := borrowed_token_refusal(provider, repo_id, config["repos"].get(repo_id) or {}, url):
                return "", refusal
        if not environ.get(name):
            return "", f"{name} is not set in the daemon's environment"
        return environ[name], ""

    def identity(data: dict[str, Any]) -> JSONResponse:
        keep = lambda path: path == "mode" or (path.startswith("identity.") and path not in REPO_IDENTITY)  # noqa: E731
        try:
            validate_payload(data)
            shape_errors: dict[str, str] = {}
        except PayloadValidationError as e:
            shape_errors = _only(e.field_errors, keep)
        if shape_errors:
            return JSONResponse({"ok": False, "errors": shape_errors})
        # The repo id and name are the repo_label step's, and so is the label; the chat is the telegram step's: only
        # the organization's identity.* is kept. The repo id, not given yet or not a slug, is not looked for on disk.
        payload = {**data, "identity": {**data["identity"], "repo_id": ""}, "vcs": {"tracker_label": ""}}
        errors, _ = _config_errors(payload, config_dir, global_chat_id)
        errors = _only(errors, keep)
        return JSONResponse({"ok": not errors, "errors": errors})

    def repo_label(data: dict[str, Any]) -> JSONResponse:
        """The Repository step's check of the repo id, the repo name and the tracker label."""
        try:
            validate_payload(data)
            shape_errors: dict[str, str] = {}
        except PayloadValidationError as e:
            shape_errors = _only(e.field_errors, lambda path: path in ("mode", "vcs.tracker_label")
                                 or path.startswith("identity."))
        if shape_errors:
            return JSONResponse({"ok": False, "errors": shape_errors, "note": ""})
        # A label-free organization's repo sends no label.
        vcs = data.get("vcs")
        label = (vcs.get("tracker_label") if isinstance(vcs, dict) else None) or ""
        # The chat is the telegram step's (a later one): a placeholder keeps its refusal from hiding the note.
        telegram = {**(data.get("telegram") or {}), "chat_id": "-"}
        payload = {**data, "vcs": {"tracker_label": label}, "telegram": telegram}
        errors, notes = _config_errors(payload, config_dir, global_chat_id)
        errors = _only(errors, lambda path: path in ("vcs.tracker_label", "identity.repo_id"))
        return JSONResponse({"ok": not errors, "errors": errors, "note": notes.get("vcs.tracker_label", "")})

    async def vcs(data: dict[str, Any]) -> JSONResponse:
        provider = data.get("provider")
        if provider not in ("github", "gitlab"):
            return JSONResponse({"ok": False, "error": "unknown provider"}, status_code=400)
        token, why_not = forge_token(data)
        if why_not:
            return JSONResponse({"ok": False, "checks": [_check(provider, False, why_not)]})
        if provider == "gitlab":
            r = await validators.check_gitlab(token=token, project_id=data.get("project_path", ""),
                                              url=data.get("url") or "https://gitlab.com")
            return _answer(r)
        owner, repo = data.get("owner", ""), data.get("repo", "")
        r = await validators.check_github(token=token, owner=owner, repo=repo)
        if not r.ok:
            return _answer(r)
        found = await config_tools.validate_github(token=token, owner=owner, repo=repo)
        # The branch is the repo admin's text: one that is not a plain name is left for the operator to fill.
        branch = found.get("default_branch") if found.get("success") else None
        return _answer(r, **({"default_branch": branch} if is_plain_branch(branch) else {}))

    async def skills(data: dict[str, Any]) -> JSONResponse:
        branch = data.get("default_branch", "")
        token, why_not = forge_token(data)
        if why_not:
            result: dict[str, Any] = {"success": False, "error": why_not}
        else:
            result = await config_tools.list_repo_skills(
                data.get("provider", ""), token, branch=branch, owner=data.get("owner", ""),
                repo=data.get("repo", ""), project_id=data.get("project_path", ""),
                url=data.get("url") or "https://gitlab.com")
        if not result.get("success"):
            outcome, names, line = "failed", [], SKILLS_FAILED.format(error=result.get("error", ""))
        elif result["skills"]:
            names = list(result["skills"])
            outcome, line = "some", SKILLS_SOME.format(branch=branch, names=", ".join(names))
        else:
            outcome, names, line = "none", [], SKILLS_NONE.format(branch=branch)
        return JSONResponse({"ok": True, "outcome": outcome, "skills": names, "line": line,
                             "contract": "" if outcome == "none" else CONTRACT})

    async def telegram(data: dict[str, Any]) -> JSONResponse:
        token = data.get("token") or global_bot_token
        chat_id = data.get("chat_id") or global_chat_id
        if not chat_id:
            return JSONResponse({"ok": False, "checks": [_check("telegram", False, NO_CHAT)]})
        if not token:
            return JSONResponse({"ok": False, "checks": [_check("telegram", False, NO_BOT)]})
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={"chat_id": chat_id, "text": "Hello World"},
                )
                rj = resp.json()
        except Exception as e:
            # The URL holds the bot token and some errors quote it: the class name only.
            return JSONResponse({"ok": False, "checks": [
                _check("telegram", False, type(e).__name__, "Check network and bot token")]})
        if rj.get("ok"):
            return JSONResponse({"ok": True, "checks": [_check("telegram", True)]})
        return JSONResponse({"ok": False, "checks": [
            _check("telegram", False, rj.get("description", f"HTTP {resp.status_code}"),
                   "Check bot token and chat ID")]})

    async def validate_step(request: Request) -> JSONResponse:
        """Validate wizard step data against live APIs and the config on disk."""
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"ok": False, "error": "invalid JSON"}, status_code=400)
        step = body.get("step")
        data = body.get("data", {})

        if step == "jira":
            # A new organization's tracker step: the note, not an error, names another organization on its Jira project.
            note = jira_project_note({"tracker": {"provider": "jira", "jira": data}}, config_dir)
            return _answer(await validators.check_jira(
                url=data.get("url", ""), email=data.get("email", ""),
                token=data.get("token", ""), project_key=data.get("project_key", ""),
            ), note=note.get("tracker.jira.project_key", ""))
        if step == "trello":
            r = await validators.check_trello(
                api_key=data.get("api_key", ""), token=data.get("token", ""), board_id=data.get("board_id", ""),
            )
            return _answer(r, lists=r.extra.get("lists", []) if r.ok else [])
        if step == "identity":
            return identity(data)
        if step == "vcs":
            return await vcs(data)
        if step == "repo_label":
            return repo_label(data)
        if step == "skills":
            return await skills(data)
        if step == "telegram":
            return await telegram(data)
        return JSONResponse({"ok": True, "checks": []})

    async def telegram_globals(request: Request) -> JSONResponse:
        """Whether global.yaml gives the wizard a bot and a chat."""
        has_bot, has_chat = bool(global_bot_token), bool(global_chat_id)
        return JSONResponse({"has_bot": has_bot, "has_chat": has_chat, "has_global": has_bot and has_chat})

    return [
        Route("/api/projects/validate-step", validate_step, methods=["POST"]),
        Route("/api/projects/telegram-globals", telegram_globals),
    ]
