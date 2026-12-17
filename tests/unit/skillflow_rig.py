# tests/unit/skillflow_rig.py — the skill runner's test rig, shared by the runner's and the publish steps' tests
from __future__ import annotations

import asyncio
import shutil
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace

from config.schemas import RepoConfig, RepoInfo, SkillFlowConfig, TelegramConfig
from integrations.llm.llm_interface import LLMResponse
from orchestrator.reviewer.commands import redact
from orchestrator.reviewer.db import connect
from orchestrator.skillflow import publish as publish_module
from orchestrator.skillflow.chat import SkillChat
from orchestrator.skillflow.runner import SkillRepo, SkillRunner
from orchestrator.skillflow.store import SkillStore
from orchestrator.switches import Switches
from orchestrator.tg_live import LiveMessages, LiveStore

T0 = datetime(2026, 11, 16, 10, 0, tzinfo=timezone.utc)
NOW = T0.isoformat()
SCOPE = "acme/app"
CHAT_ID = "-100"
TOKEN = "ghp_not_a_real_token"     # the checkout's forge token, as its redact() masks it
PR_URL = "https://github.com/acme/app/pull/5"
BASE_SHA = "c" * 40                # what FakeCheckout answers for a fetched branch


class Clock:
    def __init__(self, start: datetime):
        self.t = start

    def now(self) -> datetime:
        return self.t

    def advance(self, **delta) -> None:
        self.t += timedelta(**delta)


class FakeCheckout:
    """The skill checkout with canned answers and a real directory under `path`. `calls` holds a method without a
    meaningful argument as its name and the others as (name, arg); prepare notes whether the slot was held, and
    `under_slot` names every other git call made while it was. `states` are commit_state's answers in order, the
    last one standing for every later check; `sha` is the worktree's HEAD; `forge_branches` are on the forge (none,
    so a run's own branch is never refused as someone else's); `pushed_shas` are the commits push was given.
    `bases` holds each call's (name, base) that takes one. A fetched branch's sha is BASE_SHA; `off_base` is
    base_problem's answer. merge_base answers `merge_bases` by base, else "a" * 40. base_worktree makes a real
    directory under `path`'s parent holding `base_files` (name: text), and with `base_error` set raises it instead;
    `base_dirs` are the directories it made, each removed when its block ends. sweep_bases records in `sweeps` how
    many calls came before it (not in `calls`), and raises `sweep_error` when it is set."""
    base_branch = "develop"

    def __init__(self, path, slot):
        self.path, self.slot = path, slot
        self.calls, self.ticket = [], None
        self.prepare_error, self.missing, self.branches, self.changed = None, [], [], False
        self.slot_during_prepare, self.change_error = None, None
        self.states, self.files, self.push_errors, self.remove_answer = [], [], [], ""
        self.worktree_errors, self.on_remove, self.under_slot = {}, None, []
        self.sha, self.forge_branches, self.pushed_shas = "b" * 40, set(), []
        self.bases, self.off_base = [], ""
        self.base_files, self.base_error, self.base_dirs, self.merge_bases = {}, None, [], {}
        self.sweep_error, self.sweeps = None, []
        path.mkdir(parents=True)

    async def prepare(self, *, move=True):
        self.calls.append("prepare" if move else "prepare without a move")
        self.slot_during_prepare = self.slot.locked()
        if self.prepare_error:
            raise self.prepare_error
        return "a" * 40

    def missing_files(self, required):
        self.calls.append("missing_files")
        return [rel for rel in required if rel in self.missing]

    def write_ticket(self, source, notes_rel):
        self.calls.append("write_ticket")
        self.ticket = notes_rel
        dest = self.path / notes_rel / "ticket"
        if dest.exists():                   # as the real one: an earlier copy is replaced
            shutil.rmtree(dest)
        shutil.copytree(source, dest)       # as the real one: a missing copy fails it
        return dest

    def redact(self, text):
        return redact(text, [TOKEN])

    async def branches_with(self, key):
        self.calls.append("branches_with")
        return list(self.branches)

    def worktree(self, rel):
        if rel in self.worktree_errors:
            raise self.worktree_errors[rel]
        return self.path / rel

    async def has_change(self, worktree, base=""):
        self.calls.append(("has_change", worktree))
        self.bases.append(("has_change", base))
        if self.change_error:
            raise self.change_error
        return self.changed

    async def commit_state(self, worktree, base=""):
        self._git("commit_state")
        self.bases.append(("commit_state", base))
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    async def on_forge(self, branch):
        self._git(("on_forge", branch))
        return branch in self.forge_branches

    async def fetched_sha(self, branch):
        self._git(("fetched_sha", branch))
        return BASE_SHA

    async def base_problem(self, worktree, base, sha):
        self._git(("base_problem", base, sha))
        return self.off_base

    async def changed_files(self, worktree, base=""):
        self._git("changed_files")
        self.bases.append(("changed_files", base))
        return list(self.files)

    async def head(self, worktree):
        self._git("head")
        return self.sha

    async def merge_base(self, worktree, base=""):
        self._git("merge_base")
        self.bases.append(("merge_base", base))
        return self.merge_bases.get(base, "a" * 40)

    @asynccontextmanager
    async def base_worktree(self, sha, required):
        self._git(("base_worktree", sha))
        if self.base_error:
            raise self.base_error
        base = self.path.parent / f"base-{len(self.base_dirs)}"
        base.mkdir()
        self.base_dirs.append(base)
        for name, text in self.base_files.items():
            (base / name).write_text(text)
        try:
            yield base
        finally:
            shutil.rmtree(base)

    async def sweep_bases(self):
        self.sweeps.append(len(self.calls))
        if self.sweep_error:
            raise self.sweep_error

    async def push(self, branch, sha, base=""):
        self._git(("push", branch))
        self.bases.append(("push", base))
        self.pushed_shas.append(sha)
        if self.push_errors:
            raise self.push_errors.pop(0)

    async def remove_worktree(self, worktree):
        self._git(("remove_worktree", worktree))
        if self.on_remove:
            self.on_remove()
        return self.remove_answer

    def _git(self, call):
        self.calls.append(call)
        if self.slot.locked():
            self.under_slot.append(call)


class FakeVcs:
    """The forge: `existing` maps a head branch to its open PR; open_pr records its arguments and opens PR 5.
    `sources` maps an open PR's number to its head branch. comment_on_pr (VCSInterface's) records each
    (number, body) in `comments`, or raises `comment_error`."""

    def __init__(self):
        self.prs, self.error, self.keys = [], None, []
        self.existing, self.opened, self.finds, self.sources = {}, [], [], {}
        self.comments, self.comment_error = [], None

    async def comment_on_pr(self, pr_number, body):
        if self.comment_error:
            raise self.comment_error
        self.comments.append((pr_number, body))

    async def open_pr_source_branch(self, number):
        return self.sources.get(number)

    async def open_prs_for_key(self, key):
        self.keys.append(key)
        if self.error:
            raise self.error
        return list(self.prs)

    async def find_pr_by_branch(self, branch):
        self.finds.append(branch)
        return self.existing.get(branch)

    async def open_pr(self, title, body, head_branch, base_branch, draft=False):
        self.opened.append((title, body, head_branch, base_branch, draft))
        self.existing[head_branch] = (5, PR_URL)
        return self.existing[head_branch]


class FakeTracker:
    """The project's tracker: records each move and comment made; with `fail_transition` set a move raises.
    `ticket` and `ticket_comments` are what it reads back (`read_error` raises instead); `reads` counts the ticket's
    reads, `comment_reads` its comments'."""

    def __init__(self):
        self.transitions, self.comments, self.fail_transition = [], [], False
        self.ticket, self.ticket_comments, self.read_error, self.reads = None, [], None, 0
        self.comment_reads = 0

    async def get_ticket(self, ticket_id):
        self.reads += 1
        if self.read_error:
            raise self.read_error
        return self.ticket

    async def get_comments(self, ticket_id):
        self.comment_reads += 1
        return list(self.ticket_comments)

    async def transition_ticket(self, ticket_id, status):
        if self.fail_transition:
            raise RuntimeError("tracker said no")
        self.transitions.append((ticket_id, status))

    async def add_comment(self, ticket_id, text):
        self.comments.append((ticket_id, text))


class FakeLLM:
    """execute_in_workspace records its keyword arguments and answers the next text as a response (an LLMResponse
    as it is), or raises the next exception; on_call runs inside the call, after_call[i] once call i has its
    answer. holds[i]: call i waits for that event before it answers; `active` counts the calls under way, `peak`
    the most at once."""

    def __init__(self, items):
        self.items, self.calls, self.on_call, self.after_call = list(items), [], None, {}
        self.holds, self.active, self.peak = {}, 0, 0

    async def execute_in_workspace(self, **kwargs):
        self.calls.append(kwargs)
        index = len(self.calls) - 1
        if self.on_call:
            self.on_call()
        item = self.items.pop(0)   # the answer of the call's own turn: calls held at once answer in call order
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if (hold := self.holds.get(index)) is not None:
                await hold.wait()
        finally:
            self.active -= 1
        if hook := self.after_call.get(index):
            hook()
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, LLMResponse):
            return item
        return LLMResponse(item, input_tokens=1000, output_tokens=200, cost_usd=0.5, num_turns=3)


@dataclass
class Sent:
    chat_id: str
    text: str
    buttons: list | None
    message_id: int


class FakeNotifier:
    """Records each message and returns 500, 501, …; with `fail` set a send raises; `during` runs inside every
    send, before it fails or goes out. `deleted`: the ids of the messages deleted; `edits`: each edit's
    (message id, text, buttons)."""

    def __init__(self):
        self.sent, self.fail, self.during, self.deleted, self.edits = [], False, None, [], []

    async def send_message(self, chat_id, text, buttons=None, reply_to_message_id=None):
        if self.during:
            self.during()
        if self.fail:
            raise RuntimeError("telegram down")
        self.sent.append(Sent(chat_id, text, buttons, 500 + len(self.sent)))
        return self.sent[-1].message_id

    async def delete_message(self, chat_id, message_id):
        self.deleted.append(message_id)

    async def edit_message(self, chat_id, message_id, text, buttons=None, links=None):
        self.edits.append((message_id, text, buttons))


class Rig:
    """A runner on a real store, switches, chat, prompts, status reader and gates; a fake checkout, forge, LLM
    and notifier; a clock that moves only when told. One queued run for ACME-1, its ticket copy on disk, and its
    worktree a real directory the gate commands run in. With `standalone` the runs are standalone and the repo is
    on skill; `tracker` is project acme's tracker (None: the project has none). With `cleave` the runs are stored
    with Cleave's skill `cleave:fix-this` (the config's skill names stay bare), the repo's environment file is
    `environment` and the runner copies the small plugin at `plugin_source`.
    With `live` the chat has the live messages' layer (`live`) on the rig's database, the host's
    local time 12:22. `base_aware_gates` is the repo's skill_flow key: off, as by default."""

    def __init__(self, tmp_path, mode="auto", texts=(), idle_seconds=0.01, gates=None, gate_rounds=2,
                 language_of=None, translator=None, standalone=False, cleave=False, live=False, limit=None,
                 builds=1, slot_socket=None, base_aware_gates=False):
        conn = connect(tmp_path / "reviewer.db")
        self.store, self.switches = SkillStore(conn), Switches(conn)
        self.switches.set("tickets", "running")          # paused on a first boot
        self.clock, self.mode, self.failing, self.events, self.seen = Clock(T0), mode, set(), [], []
        self.slot = asyncio.Semaphore(builds)
        self.checkout = FakeCheckout(tmp_path / "skill" / "app", self.slot)
        self.vcs, self.llm, self.tracker, self.standalone = FakeVcs(), FakeLLM(texts), FakeTracker(), standalone
        self.worktree = self.checkout.path / "worktrees" / "ACME-1"
        self.worktree.mkdir(parents=True)
        cfg = RepoConfig(repo=RepoInfo(id="app"), ticket_flow="skill" if standalone else "both",
                         telegram=TelegramConfig(default_chat_id=CHAT_ID),
                         skill_flow=SkillFlowConfig(
                             bug_skill="fix-this", task_skill="implement-this", notes_dir="ai_instructions/{key}",
                             worktree_dir="worktrees/{key}", required_files=["local.properties"],
                             build_env=["JAVA_HOME"], effort="xhigh", gates=dict(gates or {}),
                             gate_rounds=gate_rounds, base_aware_gates=base_aware_gates))
        self.cleave = cleave
        if cleave:
            self.environment = tmp_path / "app.environment.md"
            self.environment.write_text("base branch: develop\n")
            cfg.skill_flow.environment_file = "app.environment.md"
            cfg.skill_flow.environment_path = str(self.environment)     # as the config loader sets it
            self.plugin_source = tmp_path / "plugin_source"
            for rel in (".claude-plugin/plugin.json", "skills/fix-this/SKILL.md", "skills/implement-this/SKILL.md",
                        "skills/review-plan/SKILL.md"):
                (self.plugin_source / rel).parent.mkdir(parents=True, exist_ok=True)
                (self.plugin_source / rel).write_text(f"{rel}\n")
        self.repo = SkillRepo("acme", "app", cfg, self.checkout, self.vcs)
        self.notifier = FakeNotifier()

        async def no_sleep(seconds):
            pass

        self.live = LiveMessages(self.notifier, LiveStore(conn), now=self.clock.now,
                                 local_time=lambda: time(12, 22)) if live else None
        self.chat = SkillChat(self.notifier, self.store, now=self.clock.now, sleep=no_sleep,
                              translator=translator, live=self.live)
        self.environ = {"HOME": "/home/octo", "PATH": "/usr/bin:/bin", "JAVA_HOME": "/jdk", "GITHUB_TOKEN": "t"}
        self.runs_dir = tmp_path / "runs"
        self.runner = SkillRunner(
            [self.repo], self.store, self.chat, self.llm, slot=self.slot, switches=self.switches,
            credential_failing=self.failing.__contains__, get_mode=lambda: self.mode, runs_dir=self.runs_dir,
            secret_paths=[tmp_path / ".env"], event_bus=self, now=self.clock.now, environ=self.environ,
            idle_seconds=idle_seconds, tracker_for=lambda project_id: self.tracker if project_id == "acme" else None,
            **({} if language_of is None else {"language_of": language_of}),
            **({"plugin_source": self.plugin_source} if cleave else {}),
            **({} if limit is None else {"limit_of": lambda project_id: limit}),
            **({} if slot_socket is None else {"build_slot": SimpleNamespace(path=slot_socket, serving=True)}))
        self.add_run("ACME-1", NOW, summary="Login crashes",
                     facts={"assignee": "Ann", "status": "To Do", "staged_branch": "feature/ACME-1-acme-1"})
        self.gate_seen = []

    def add_run(self, key, created, summary="", facts=None):
        """A queued run of `key` created at `created`, standalone and of a Cleave skill as the rig's, its ticket copy
        on disk."""
        run = self.store.add_run(SCOPE, key, created, skill="cleave:fix-this" if self.cleave else "fix-this",
                                 summary=summary, model="claude-opus-5-5", chat_id=CHAT_ID, facts=facts or {},
                                 standalone=self.standalone)
        (self.runs_dir / run.id / "ticket").mkdir(parents=True)
        (self.runs_dir / run.id / "ticket" / "ticket.md").write_text(f"# {key} {summary}")
        return run

    def emit(self, event_type, message, *, project_id=None, ticket_id=None, data=None):
        self.events.append(SimpleNamespace(type=event_type, message=message, project_id=project_id,
                                           ticket_id=ticket_id, data=data))

    async def go(self):
        run = self.runner.next_run()
        assert run is not None, "no run to take"
        await self.runner.run_job(run)
        return self.store.run(run.id)

    def block(self, gate):
        if gate == "tickets_paused":
            self.switches.set("tickets", "paused", scope=SCOPE)
        else:
            self.failing.add(gate)

    def unblock(self, gate):
        if gate == "tickets_paused":
            self.switches.set("tickets", "running", scope=SCOPE)
        else:
            self.failing.discard(gate)

    def write_description(self, text, key="ACME-1"):
        """The PR description the session writes in the main checkout's notes directory."""
        notes = self.checkout.path / "ai_instructions" / key
        notes.mkdir(parents=True, exist_ok=True)
        (notes / "PR_DESCRIPTION.md").write_text(text)

    @property
    def notes(self):
        """The ticket's notes directory in the main checkout."""
        return self.checkout.path / "ai_instructions" / "ACME-1"

    def plan(self, name, text):
        """A plan file the session writes in the ticket's notes directory."""
        self.notes.mkdir(parents=True, exist_ok=True)
        (self.notes / name).write_text(text)

    def spy_gates(self, monkeypatch):
        """While the gates run, record whether the slot is held and the run's stored state."""
        real = publish_module.run_gates

        async def spy(worktree, commands, env, **kwargs):
            [run] = self.store.runs_for_ticket(SCOPE, "ACME-1")
            self.gate_seen.append((self.slot.locked(), run.state))
            return await real(worktree, commands, env, **kwargs)

        monkeypatch.setattr(publish_module, "run_gates", spy)
