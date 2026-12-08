"""The setup service: the one object that moves a setup of the dashboard's wizard through its states (clone, draft,
review, written, done) with the record, the clone, the draft session, the uploads and the write. The dashboard's
routes call it; the clone and the draft run as its background task. Its store is used from the event loop's thread
only, so that the store's file operations are serialised."""
from __future__ import annotations

import asyncio
import dataclasses
import logging
import os
import shutil
from collections.abc import Callable, MutableMapping
from pathlib import Path

from config.schemas import (
    CLEAVE_SKILLS,
    GitConfig,
    GitHubConfig,
    GitLabConfig,
    VCSConfig,
    is_cleave_skill,
)
from config.skill_forge import clone_target
from dashboard.env_writer import (
    EnvCollisionError,
    EnvValueError,
    append_vars,
    read_existing_vars,
    remove_vars,
)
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
from orchestrator.setup.clone import SetupCloneError, checkout_dir, clear_part, clone_checkout, part_dir
from orchestrator.setup.draft import (
    SCALAR_FACTS,
    NotADraft,
    draft_prompt,
    fields_from_draft,
    parse_draft,
    run_draft,
)
from orchestrator.setup.record import SetupBusy, SetupRecord, SetupStore
from orchestrator.setup.uploads import UploadRefused, place_upload
from orchestrator.setup.write import (
    WriteFailed,
    check_config,
    environment_preview,
    files_to_write,
    write_config,
)

logger = logging.getLogger(__name__)

# Host check 5 (CLI 2.1.332): two `claude -p` sessions in a checkout the wizard's path made, with no trust entry for it
# in the CLI's config, listed and ran Cleave's plugin skill and a skill of the repo's own, and ran `git status` and
# Read; the CLI only said it ignores the repo's own permissions.allow, which Cleave does not use. No trust step.
CHECKOUT_TRUST_NEEDED = False
TEMPLATE = Path("plugins/cleave/skills/fix-this/environment.example.md")
_REPLY_KEPT = 100_000
_BEFORE_WRITTEN = ("cloning", "clone_failed", "drafting", "draft_failed", "review")
_LIST_SOURCES = {"required_files": "path", "build_env": "name", "traps": "value"}
_STRING_LISTS = ("bug_types", "build_env", "traps")
_WRITE_CUT = "the write was cut by a restart: press Write config again"


class SetupRefused(Exception):
    """The call did nothing; `code` says why, `detail` holds what the page shows with it."""

    def __init__(self, code: str, **detail) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


class _Gone(Exception):
    """The record the background task works on is no longer in the store."""


def _fields_shape(fields, *, strict: bool) -> dict:
    """The operator's fields in their shape: keys outside it dropped, a required file's missing `why` "". With
    `strict` a value of the wrong shape is refused (validation_failed); without, it is left out."""
    def wrong(text: str) -> None:
        if strict:
            raise SetupRefused("validation_failed", fields={"fields": text})

    if not isinstance(fields, dict):
        wrong("must be an object")
        return {}
    shaped: dict = {}
    for key, value in fields.items():
        if key in SCALAR_FACTS:
            if isinstance(value, str):
                shaped[key] = value
            else:
                wrong(f"{key} must be a string")
        elif key in _STRING_LISTS:
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                wrong(f"{key} must be a list of strings")
            if isinstance(value, list):
                shaped[key] = [v for v in value if isinstance(v, str)]
        elif key == "required_files":
            items = value if isinstance(value, list) else []
            good = [i for i in items if isinstance(i, dict) and isinstance(i.get("path"), str)
                    and isinstance(i.get("why", ""), str)]
            if not isinstance(value, list) or len(good) != len(items):
                wrong("required_files must be a list of objects, each with a string path and a string why")
            shaped[key] = [{"path": i["path"], "why": i.get("why", "")} for i in good]
    return shaped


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
        self._uploads = 0          # uploads under way
        self._discarding = False

    # --- the record ---

    def _active(self, states: tuple[str, ...], *, during_upload: bool = False) -> SetupRecord:
        """The active record when it is in one of `states` and no write, discard or (unless `during_upload`) upload
        is under way."""
        record = self.store.active()
        if record is None:
            raise SetupRefused("no_setup")
        if (record.state not in states or self._write_lock.locked() or self._discarding
                or (self._uploads and not during_upload)):
            raise SetupRefused("state", state=record.state)
        return record

    def _task_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def _checkout(self, record: SetupRecord) -> Path:
        return checkout_dir(self._skill_dir, record.project_id, record.repo_id)

    def _template(self) -> str:
        return (self._repo_root / TEMPLATE).read_text(encoding="utf-8")

    def _files_live(self, record: SetupRecord) -> bool:
        """A record in review whose every file is already in the live config directory: a write was cut after its
        final renames, before the record was saved as written."""
        return record.state == "review" and all((self._config_dir / f).exists() for f in files_to_write(record))

    def recover(self) -> None:
        """Settle what a restart cut: a clone or a draft becomes its failed state; a write cut after its renames is
        written, its build variables kept; a write cut before them has its build variables, which the record names
        before the write adds them, taken back."""
        self.store.recover()
        record = self.store.active()
        if record is not None and self._files_live(record):
            record.state, record.error, record.files_written = "written", "", files_to_write(record)
            self.store.save(record)
        elif record is not None and record.state == "review" and record.build_env_added:
            self._take_back(record.build_env_added)
            record.build_env_added, record.error = [], _WRITE_CUT
            self.store.save(record)

    # --- start ---

    async def start(self, payload: dict) -> dict:
        if self._discarding:
            active = self.store.active()
            raise SetupRefused("state", state=active.state if active else "")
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
        self._task = asyncio.create_task(self._steps(record.project_id, record.repo_id, clone=clone))

    def _set(self, project_id: str, repo_id: str, **changes) -> SetupRecord:
        """Save `changes` on the record as the store has it now: the task never saves a copy it held across an
        await, so what another call saved meanwhile (an upload) stays."""
        record = self.store.get(project_id, repo_id)
        if record is None:
            raise _Gone
        for key, value in changes.items():
            setattr(record, key, value)
        self.store.save(record)
        return record

    async def _steps(self, project_id: str, repo_id: str, *, clone: bool) -> None:
        failed = "clone_failed" if clone else "draft_failed"
        try:
            if clone and not await self._clone(project_id, repo_id):
                return
            failed = "draft_failed"
            await self._draft(project_id, repo_id)
        except _Gone:
            return
        except Exception as e:
            logger.error("The setup of %s/%s failed (%s)", project_id, repo_id, type(e).__name__)
            try:
                self._set(project_id, repo_id, state=failed, error=f"internal error ({type(e).__name__})")
            except _Gone:
                pass

    async def _clone(self, p: str, r: str) -> bool:
        record = self._set(p, r, state="cloning", error="")
        token = self._environ.get(record.token_var)
        if token is None:
            self._set(p, r, state="clone_failed", error=f"{record.token_var} is not set in the daemon's environment")
            return False
        url, auth_user = clone_target(*_forge(record.answers))
        try:
            made = await clone_checkout(self._checkout(record), url=url, auth_user=auth_user, token=token,
                                        branch=record.answers["vcs"]["default_branch"])
        except SetupCloneError as e:
            self._set(p, r, state="clone_failed", error=str(e), **({"made_clone": True} if e.made else {}))
            return False
        self._set(p, r, state="drafting", **({"made_clone": True} if made else {}))
        return True

    async def _draft(self, p: str, r: str) -> None:
        record = self._set(p, r, state="drafting", error="")
        clone_dir = self._checkout(record)
        both_own = not needs_environment_file(*_skills(record.answers))
        deny = [*self._secret_paths, *((clone_dir / u["path"]).absolute() for u in record.uploads)]
        outcome = await run_draft(
            self._llm, clone_dir=clone_dir, session_dir=self.store.dir_of(p, r) / "session",
            prompt=draft_prompt(record.answers, clone_dir=clone_dir, both_own=both_own),
            model=self._read_model(), deny=deny, environ=self._environ)
        if outcome.kind == "quota":
            lifts = f": it lifts at {outcome.retry_at.isoformat()}" if outcome.retry_at else ""
            self._set(p, r, state="draft_failed", error=f"the usage limit{lifts}")
            return
        if outcome.kind == "login":
            self._set(p, r, state="draft_failed", error="the claude login on the host has failed: log in there")
            return
        if outcome.kind != "ok":
            self._set(p, r, state="draft_failed", error=outcome.error or "the draft session failed")
            return
        self._set(p, r, draft_reply=outcome.text[:_REPLY_KEPT])
        try:
            draft = await asyncio.to_thread(parse_draft, outcome.text, clone_dir=clone_dir)
        except NotADraft:
            self._set(p, r, state="draft_failed", error="the session's reply was not a draft")
            return
        self._set(p, r, draft=draft, fields=fields_from_draft(draft, both_own=both_own),
                  draft_cost_usd=outcome.cost_usd, draft_turns=outcome.turns, state="review")

    async def idle(self) -> None:
        if self._task is not None:
            await asyncio.wait({self._task})

    async def _cancel(self) -> None:
        """Cancel the task and wait until it has ended; it stays referenced, so a caller that comes meanwhile sees
        it running."""
        task = self._task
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
        record = self._active(("review",), during_upload=True)
        record.fields = _fields_shape(fields, strict=True)
        self.store.save(record)
        return self.view()

    async def upload(self, rel: str, body: bytes) -> dict:
        record = self.store.active()
        if record is None:
            raise SetupRefused("no_setup")
        if record.state not in ("review", "written") or self._discarding or self._task_running():
            raise SetupRefused("state", state=record.state)
        listed = _fields_shape(record.fields, strict=False).get("required_files", [])
        if rel not in [item["path"] for item in listed]:
            raise SetupRefused("upload", text="not one of the listed files")
        self._uploads += 1      # a redraft, a discard and a write wait for it to end: the session never sees it
        try:
            size = await place_upload(self._checkout(record), rel, body)
        except UploadRefused as e:
            raise SetupRefused("upload", text=str(e)) from None
        finally:
            self._uploads -= 1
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
        record = dataclasses.replace(record, fields=_fields_shape(record.fields, strict=False))
        return {"environment": environment_preview(record, self._config_dir, self._template()),
                "files": files_to_write(record)}

    async def write(self, build_values: dict[str, str]) -> dict:
        record = self._active(("review",))   # refused while a write holds the lock: never queued
        async with self._write_lock:
            # The record names the variables this write is about to add, so that recover() can take them back
            # after a restart cuts the write; never a name .env or the daemon's environment already held.
            existing = read_existing_vars(self._env_path)
            record.build_env_added = [name for name in build_values
                                      if name not in existing and name not in self._environ]
            self.store.save(record)
            try:
                files = await write_config(
                    record, config_dir=self._config_dir, env_path=self._env_path, template=self._template(),
                    build_values=build_values, environ=self._environ,
                    check=lambda staged: check_config(staged, self._env_path, repo_root=self._repo_root))
            except BaseException as e:       # write_config has taken its variables back
                current = self.store.get(record.project_id, record.repo_id)
                if current is not None:
                    current.build_env_added = []
                    if isinstance(e, WriteFailed):
                        current.error = str(e)
                    self.store.save(current)
                if isinstance(e, WriteFailed):
                    raise SetupRefused("write", text=str(e), fields=e.fields, file=e.file, field=e.field) from None
                raise
            current = self.store.get(record.project_id, record.repo_id) or record   # keeps an upload made meanwhile
            current.build_env_added, current.files_written = record.build_env_added, files
            current.state, current.error = "written", ""
            self.store.save(current)
        return self.view()

    async def discard(self) -> None:
        record = self._active(_BEFORE_WRITTEN)
        if self._files_live(record):      # its files are live: taking its variables back would break them
            raise SetupRefused("state", state=record.state)
        self._discarding = True      # one discard at a time; every other step is refused meanwhile
        try:
            await self._cancel()
            record = self.store.get(record.project_id, record.repo_id) or record   # as the task left it
            self._take_back([*record.env_added, *record.build_env_added])
            path = self._checkout(record)
            if record.made_clone:
                shutil.rmtree(path, ignore_errors=True)
            try:
                clear_part(part_dir(path))     # always the setup's own: a clone a discard cut is one
            except SetupCloneError as e:
                logger.warning("The setup's partial clone was left: %s", e)
            self.store.remove(record)
        finally:
            self._discarding = False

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
        fields = _fields_shape(record.fields, strict=False)    # a record damaged by hand still gives a view
        uploads = {u["path"]: {"size": u["size"], "at": u["at"]} for u in record.uploads}
        files = [{"path": item["path"], "why": item["why"], "present": (checkout / item["path"]).is_file(),
                  "uploaded": uploads.get(item["path"])}
                 for item in fields.get("required_files", [])]
        return {
            "project_id": record.project_id, "repo_id": record.repo_id, "mode": record.mode,
            "state": record.state, "error": record.error,
            "answers": record.answers,
            "both_own": not needs_environment_file(*_skills(record.answers)),
            "sources": _sources(record.draft),
            "open": list((record.draft or {}).get("open", [])),
            "fields": fields,
            "files": files,
            "variables": [{"name": name, "set": name in self._environ} for name in fields.get("build_env", [])],
            "checkout": str(checkout),
            "files_written": record.files_written,
            "env_added": [*record.env_added, *record.build_env_added],
            "left_on_host": self._left_on_host(record, checkout),
            "draft_cost_usd": record.draft_cost_usd, "draft_turns": record.draft_turns,
        }
