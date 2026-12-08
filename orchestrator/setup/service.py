"""The setup service: the one object that moves a setup of the dashboard's wizard through its states (clone, draft,
review, written, done) with the record, the clone, the draft session, the uploads and the write. The dashboard's
routes call it; the clone and the draft run as its background task. Its store is used from the event loop's thread
only, so that the store's file operations are serialised."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
from collections.abc import Callable, MutableMapping
from pathlib import Path

from config.schemas import CLEAVE_SKILLS, GitConfig, GitHubConfig, GitLabConfig, VCSConfig, is_cleave_skill
from config.skill_forge import clone_target
from dashboard.env_writer import EnvCollisionError, EnvValueError, append_vars, remove_vars
from dashboard.project_create_payload import (
    PayloadValidationError,
    check_against_config,
    derive_env_vars,
    forge_token_var,
    redacted,
    validate_payload,
)
from integrations.config.setup_files import needs_environment_file
from orchestrator.reviewer.service import utcnow
from orchestrator.setup.clone import SetupCloneError, checkout_dir, clone_checkout
from orchestrator.setup.draft import NotADraft, draft_prompt, fields_from_draft, parse_draft, run_draft
from orchestrator.setup.record import SetupBusy, SetupRecord, SetupStore
from orchestrator.setup.uploads import UploadRefused, place_upload
from orchestrator.setup.write import WriteFailed, check_config, environment_preview, files_to_write, write_config

logger = logging.getLogger(__name__)

# Host check 5 decides its final value: whether a skill session in a checkout nobody trusted runs as in a trusted one.
CHECKOUT_TRUST_NEEDED = True
TEMPLATE = Path("plugins/cleave/skills/fix-this/environment.example.md")
_REPLY_KEPT = 100_000
_BEFORE_WRITTEN = ("cloning", "clone_failed", "drafting", "draft_failed", "review")
_LIST_SOURCES = {"required_files": "path", "build_env": "name", "traps": "value"}


class SetupRefused(Exception):
    """The call did nothing; `code` says why, `detail` holds what the page shows with it."""

    def __init__(self, code: str, **detail) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


def _paths_of_vars(value, path: tuple[str, ...] = ()) -> dict[str, str]:
    """{variable name: the payload's field path} of every {"var": NAME} in the redacted payload."""
    if isinstance(value, dict):
        if set(value) == {"var"}:
            return {value["var"]: ".".join(path)}
        return {name: p for key, item in value.items() for name, p in _paths_of_vars(item, (*path, key)).items()}
    return {}


def _skills(answers: dict) -> tuple[str, str]:
    skills = answers.get("skills") or {}
    return skills.get("bug_skill") or CLEAVE_SKILLS[0], skills.get("task_skill") or CLEAVE_SKILLS[1]


def _forge(answers: dict) -> tuple[VCSConfig, GitConfig]:
    vcs = answers["vcs"]
    if vcs["provider"] == "gitlab":
        gitlab = GitLabConfig(url=vcs["gitlab"]["url"], project_id=vcs["gitlab"]["project_path"])
        return VCSConfig(provider="gitlab", default_branch=vcs["default_branch"], gitlab=gitlab), GitConfig()
    github = GitHubConfig(owner=vcs["github"]["owner"], repo=vcs["github"]["repo"])
    return VCSConfig(provider="github", default_branch=vcs["default_branch"], github=github), GitConfig()


def _sources(draft: dict | None) -> dict:
    sources: dict = {}
    for fact, value in ((draft or {}).get("facts") or {}).items():
        if fact in _LIST_SOURCES:
            sources[fact] = {item[_LIST_SOURCES[fact]]: item["source"] for item in value}
        else:
            sources[fact] = value["source"]
    return sources


class SetupService:
    def __init__(self, *, store: SetupStore, config_dir: Path, env_path: Path, skill_dir: Path, repo_root: Path,
                 llm, read_model: Callable[[], str], secret_paths: list[Path], global_chat_id: str,
                 environ: MutableMapping[str, str] = os.environ) -> None:
        self.store = store
        self._config_dir = config_dir
        self._env_path = env_path
        self._skill_dir = skill_dir
        self._repo_root = repo_root
        self._llm = llm
        self._read_model = read_model
        self._secret_paths = list(secret_paths)
        self._global_chat_id = global_chat_id
        self._environ = environ
        self._task: asyncio.Task | None = None
        self._write_lock = asyncio.Lock()

    # --- the record ---

    def _active(self, states: tuple[str, ...]) -> SetupRecord:
        """The active record when it is in one of `states` and no write holds the lock."""
        record = self.store.active()
        if record is None:
            raise SetupRefused("no_setup")
        if record.state not in states or self._write_lock.locked():
            raise SetupRefused("state", state=record.state)
        return record

    def _checkout(self, record: SetupRecord) -> Path:
        return checkout_dir(self._skill_dir, record.project_id, record.repo_id)

    def _template(self) -> str:
        return (self._repo_root / TEMPLATE).read_text(encoding="utf-8")

    def recover(self) -> None:
        self.store.recover()

    # --- start ---

    async def start(self, payload: dict) -> dict:
        try:
            validate_payload(payload)
            check_against_config(payload, self._config_dir, global_chat_id=self._global_chat_id)
        except PayloadValidationError as e:
            raise SetupRefused("validation_failed", fields=e.field_errors) from None
        busy = self.store.active()
        if busy is not None:
            raise SetupRefused("busy", project_id=busy.project_id, repo_id=busy.repo_id, state=busy.state)
        identity = payload["identity"]
        project_id, repo_id = identity["project_id"], identity["repo_id"]
        project_dir = self._config_dir / "projects" / project_id
        if payload["mode"] == "new_project" and project_dir.exists():
            raise SetupRefused("project_exists")
        if (project_dir / "repos" / f"{repo_id}.yaml").exists():
            raise SetupRefused("repo_exists")
        answers = redacted(payload, self._config_dir)
        token_var = forge_token_var(payload, self._config_dir)
        env_vars = derive_env_vars(payload)
        try:
            append_vars(self._env_path, env_vars)
        except EnvCollisionError as e:
            raise SetupRefused("env_var_conflict", vars=list(e.vars)) from None
        except EnvValueError as e:
            field = _paths_of_vars(answers).get(e.name, e.name)
            raise SetupRefused("validation_failed",
                               fields={field: "holds a quote, a line break or a NUL"}) from None
        self._environ.update(env_vars)
        record = SetupRecord(project_id=project_id, repo_id=repo_id, mode=payload["mode"], state="cloning",
                             answers=answers, token_var=token_var,
                             env_added=list(env_vars))
        try:
            self.store.create(record)
        except BaseException as e:
            self._take_back(list(env_vars))
            if isinstance(e, SetupBusy):
                raise SetupRefused("busy", project_id=e.record.project_id, repo_id=e.record.repo_id,
                                   state=e.record.state) from None
            raise
        self._run(record, clone=True)
        return self.view()

    def _take_back(self, names: list[str]) -> None:
        if names:
            remove_vars(self._env_path, names)
        for name in names:
            self._environ.pop(name, None)

    # --- the background task ---

    def _run(self, record: SetupRecord, *, clone: bool) -> None:
        self._task = asyncio.create_task(self._steps(record, clone=clone))

    async def _steps(self, record: SetupRecord, *, clone: bool) -> None:
        failed = "clone_failed" if clone else "draft_failed"
        try:
            if clone and not await self._clone(record):
                return
            failed = "draft_failed"
            await self._draft(record)
        except Exception as e:
            logger.error("The setup of %s/%s failed (%s)", record.project_id, record.repo_id, type(e).__name__)
            self._fail(record, failed, f"internal error ({type(e).__name__})")

    def _fail(self, record: SetupRecord, state: str, error: str) -> None:
        record.state, record.error = state, error
        self.store.save(record)

    async def _clone(self, record: SetupRecord) -> bool:
        record.state, record.error = "cloning", ""
        self.store.save(record)
        token = self._environ.get(record.token_var)
        if token is None:
            self._fail(record, "clone_failed", f"{record.token_var} is not set in the daemon's environment")
            return False
        url, auth_user = clone_target(*_forge(record.answers))
        try:
            made = await clone_checkout(self._checkout(record), url=url, auth_user=auth_user, token=token,
                                        branch=record.answers["vcs"]["default_branch"])
        except SetupCloneError as e:
            record.made_clone = record.made_clone or e.made
            self._fail(record, "clone_failed", str(e))
            return False
        record.made_clone = record.made_clone or made
        record.state = "drafting"
        self.store.save(record)
        return True

    async def _draft(self, record: SetupRecord) -> None:
        record.state, record.error = "drafting", ""
        self.store.save(record)
        clone_dir = self._checkout(record)
        both_own = not needs_environment_file(*_skills(record.answers))
        deny = [*self._secret_paths, *((clone_dir / u["path"]).absolute() for u in record.uploads)]
        outcome = await run_draft(
            self._llm, clone_dir=clone_dir,
            session_dir=self.store.dir_of(record.project_id, record.repo_id) / "session",
            prompt=draft_prompt(record.answers, clone_dir=clone_dir, both_own=both_own),
            model=self._read_model(), deny=deny, environ=self._environ)
        if outcome.kind == "quota":
            lifts = f": it lifts at {outcome.retry_at.isoformat()}" if outcome.retry_at else ""
            self._fail(record, "draft_failed", f"the usage limit{lifts}")
            return
        if outcome.kind == "login":
            self._fail(record, "draft_failed", "the claude login on the host has failed: log in there")
            return
        if outcome.kind != "ok":
            self._fail(record, "draft_failed", outcome.error or "the draft session failed")
            return
        record.draft_reply = outcome.text[:_REPLY_KEPT]
        self.store.save(record)
        try:
            draft = await asyncio.to_thread(parse_draft, outcome.text, clone_dir=clone_dir)
        except NotADraft:
            self._fail(record, "draft_failed", "the session's reply was not a draft")
            return
        record.draft = draft
        record.fields = fields_from_draft(draft, both_own=both_own)
        record.draft_cost_usd, record.draft_turns = outcome.cost_usd, outcome.turns
        record.state = "review"
        self.store.save(record)

    async def idle(self) -> None:
        if self._task is not None:
            await asyncio.wait({self._task})

    async def _cancel(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait({task})

    async def aclose(self) -> None:
        await self._cancel()

    # --- the operator's steps ---

    async def retry(self) -> dict:
        record = self._active(("clone_failed", "draft_failed"))
        if record.state == "clone_failed":
            record.state, record.error = "cloning", ""
        else:
            record.state, record.error = "drafting", ""
        self.store.save(record)
        self._run(record, clone=record.state == "cloning")
        return self.view()

    async def redraft(self) -> dict:
        record = self._active(("review",))
        record.state, record.error = "drafting", ""
        self.store.save(record)
        self._run(record, clone=False)
        return self.view()

    def save_fields(self, fields: dict) -> dict:
        record = self._active(("review",))
        record.fields = fields
        self.store.save(record)
        return self.view()

    async def upload(self, rel: str, body: bytes) -> dict:
        record = self.store.active()
        if record is None:
            raise SetupRefused("no_setup")
        if record.state not in ("review", "written"):
            raise SetupRefused("state", state=record.state)
        if rel not in [item.get("path") for item in record.fields.get("required_files", [])]:
            raise SetupRefused("upload", text="not one of the listed files")
        try:
            size = await place_upload(self._checkout(record), rel, body)
        except UploadRefused as e:
            raise SetupRefused("upload", text=str(e)) from None
        record = self.store.get(record.project_id, record.repo_id)   # as it is now, after the await
        if record is None:
            raise SetupRefused("no_setup")
        record.uploads = [u for u in record.uploads if u["path"] != rel]
        record.uploads.append({"path": rel, "size": size, "at": utcnow().isoformat()})
        self.store.save(record)
        return self.view()

    def preview(self) -> dict:
        record = self.store.active()
        if record is None:
            raise SetupRefused("no_setup")
        return {"environment": environment_preview(record, self._config_dir, self._template()),
                "files": files_to_write(record)}

    async def write(self, build_values: dict[str, str]) -> dict:
        record = self._active(("review",))   # refused while a write holds the lock: never queued
        async with self._write_lock:
            try:
                files = await write_config(
                    record, config_dir=self._config_dir, env_path=self._env_path, template=self._template(),
                    build_values=build_values, environ=self._environ,
                    check=lambda staged: check_config(staged, self._env_path, repo_root=self._repo_root))
            except WriteFailed as e:
                current = self.store.get(record.project_id, record.repo_id)
                if current is not None:
                    current.error = str(e)
                    self.store.save(current)
                raise SetupRefused("write", text=str(e), fields=e.fields, file=e.file, field=e.field) from None
            current = self.store.get(record.project_id, record.repo_id) or record   # keeps an upload made meanwhile
            current.build_env_added, current.files_written = record.build_env_added, files
            current.state, current.error = "written", ""
            self.store.save(current)
        return self.view()

    async def discard(self) -> None:
        record = self._active(_BEFORE_WRITTEN)
        await self._cancel()
        record = self.store.get(record.project_id, record.repo_id) or record   # as the task left it
        self._take_back([*record.env_added, *record.build_env_added])
        if record.made_clone:
            path = self._checkout(record)
            shutil.rmtree(path, ignore_errors=True)
            shutil.rmtree(path.with_name(path.name + ".setup-clone"), ignore_errors=True)
        self.store.remove(record)

    def close(self) -> None:
        record = self._active(("written",))
        record.state = "done"
        self.store.save(record)

    # --- what the page and the restart read ---

    def busy(self) -> list[str]:
        record = self.store.active()
        if record is None:
            return []
        if record.state in ("cloning", "drafting"):
            return [f"the setup of {record.project_id}/{record.repo_id} ({record.state})"]
        if self._write_lock.locked():
            return [f"the setup of {record.project_id}/{record.repo_id} (writing its config)"]
        return []

    def _left_on_host(self, record: SetupRecord, checkout: Path) -> list[str]:
        skills = _skills(record.answers)
        lines = []
        if any(is_cleave_skill(s) for s in skills):
            lines.append("Install the plugins the skills call for the host user (superpowers for Cleave's skills): "
                         "once per host.")
        if not all(is_cleave_skill(s) for s in skills):
            lines.append("The repo's own skill reads its own environment file in the checkout, not the one Cleave's "
                         "skills read.")
        if CHECKOUT_TRUST_NEEDED:
            lines.append(f"Accept the workspace trust of the checkout once: run claude in {checkout}.")
        lines.append("Reviewer mode is off for this repo: Cleave answers no review comments on its PRs until it is "
                     "set up by hand.")
        lines.append('See deploy/README.md, section "Skill flow: host prerequisites".')
        return lines

    def view(self) -> dict | None:
        record = self.store.active()
        if record is None:
            return None
        checkout = self._checkout(record)
        uploads = {u["path"]: {"size": u["size"], "at": u["at"]} for u in record.uploads}
        files = [{"path": item["path"], "why": item.get("why", ""), "present": (checkout / item["path"]).is_file(),
                  "uploaded": uploads.get(item["path"])}
                 for item in record.fields.get("required_files", [])]
        return {
            "project_id": record.project_id, "repo_id": record.repo_id, "mode": record.mode,
            "state": record.state, "error": record.error,
            "answers": record.answers,
            "both_own": not needs_environment_file(*_skills(record.answers)),
            "sources": _sources(record.draft),
            "open": list((record.draft or {}).get("open", [])),
            "fields": record.fields,
            "files": files,
            "variables": [{"name": name, "set": name in self._environ} for name in record.fields.get("build_env", [])],
            "checkout": str(checkout),
            "files_written": record.files_written,
            "env_added": [*record.env_added, *record.build_env_added],
            "left_on_host": self._left_on_host(record, checkout),
            "draft_cost_usd": record.draft_cost_usd, "draft_turns": record.draft_turns,
        }
