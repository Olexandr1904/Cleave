# Untangling the Daemon from the Staged Flow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move the daemon's loop, its registry of projects, trackers and forge adapters, the build slot, and the three helpers the skill flow imports out of the staged modules, with nothing deleted and no change in behaviour.

**Architecture:** Two new staying modules form the daemon's shell: `orchestrator/daemon_loop.py` (`DaemonLoop`) and `orchestrator/projects.py` (`Projects`). `Runtime` and `Orchestrator` become guests that register with the shell and keep their old methods as thin calls onto it, so the staged tests run the new code. Three pure moves give the skill flow staying modules to import from. A boundary test records which staying module still imports which going one, and can only shrink.

**Tech Stack:** Python 3.12, asyncio, pytest + pytest-asyncio, Starlette (dashboard). No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-07-untangle-daemon-from-staged-design.md`

## Global Constraints

- **No behaviour change.** Same Telegram texts, dashboard, config, database, and order of work in a cycle: the rescan first, then the staged cycle (reconcile, deferred sweep, poll, advance, cleanup).
- **Log texts stay word for word:** `Orchestrator started (poll_interval=%ds, dry_run=%s)`, `Shutdown signal received`, `Poll cycle error: %s` (with `exc_info=True`), `Orchestrator shutting down gracefully`, `Rescan: load_config failed: %s` (warning), `Rescan: unexpected error reading %s` (`logger.exception`), `on_project_added hook failed for %s` (`logger.exception`), `Rescan added projects: %s`. Only the logger name in front changes with the module.
- **Nothing staged or comparison is deleted**: no module, test, doc or config key.
- **Staged test files** (those that test a module on the boundary test's `GOING` list) may be edited in two ways only: a patch target or a logger name that moved with its code; taking out the tests of a function that moved (they go to the new module's test file, unchanged). No assertion's meaning changes. If a staged test cannot be kept green within that rule, stop and report.
- **One implementation.** `Runtime.run/poll_cycle/wake/shutdown`, `Orchestrator.run/poll_cycle/rescan_projects/_rescan_projects_from_disk/register_tracker/register_repo_vcs/get_tracker_for_project/build_slot` stay and call the shell. No loop or rescan logic exists twice.
- **Staying code never calls those old doors.** After Task 6, `main.py` uses `orchestrator.<member>` only for the members in the boundary test's `STAGED_MEMBERS`.
- New skill-flow or shell code imports no module on the `GOING` list.
- **Public repository:** fixtures use `acme`, `acme/app`, `ACME-1`, `octo`; no real names, tracker keys, hosts or local paths.
- Run tests from the worktree root with the main checkout's interpreter, always under `timeout`:
  `timeout 900 <main checkout>/.venv/bin/python -m pytest -q -p no:cacheprovider tests/unit`. Four tests fail on master for host reasons and must be the only failures: `test_health_validators.py::TestCheckGitIdentity::test_not_a_git_dir` and three in `test_main.py::TestMain`.
- Commit after each task, message style `refactor(daemon): …` / `test(daemon): …`, each ending with the attribution line the repo's recent commits carry.

## Review Focus

1. **A wake that arrives while a cycle runs** must start the next cycle at once, not wait out the interval (the wake event is cleared before the cycle, never after). Task 3 tests it on `DaemonLoop`; the staged `test_runtime_wake.py` checks it again through `Runtime.run()`.
2. **SIGTERM during a long cycle:** the handler only sets the event; the cycle ends, no further cycle starts, the drains are awaited, then `run()` returns. Task 3.
3. **A hook registered twice or in the wrong order:** in production the loop's cycle functions are exactly the registry's rescan, then the staged cycle; a `Runtime` given a loop registers its start, cycle and drain once and never the rescan. Tasks 5 and 6.
4. **A tracker registered at hot reload must reach every holder** (the reviewer's job runner, the board's take, `analyze`, the command handler, the skill runner, the staged poll): one dict object. Tasks 4 and 6.
5. **The staged start must not run before the loop does.** `main()` emits a `workspace_resumed` event per active workspace just before the loop; the list is empty there today. A start hook that ran at registration, or a call placed earlier, would begin sending those events. Task 3 (hooks run inside `run()`), Task 6 (no earlier call).

---

### Task 1: The boundary test, recording today's reaches

**Files:**
- Create: `tests/unit/test_staged_boundary.py`

**Interfaces:**
- Produces: module constants `GOING_PACKAGES`, `GOING_MODULES`, `STILL_REACHED: dict[str, set[str]]`, `STAGED_MEMBERS: set[str]`, `SHELL_MEMBERS_STILL_ON_ORCHESTRATOR: set[str]`. Tasks 2 and 6 delete entries from them.

- [ ] **Step 1: Write the test file**

`GOING_PACKAGES = ("orchestrator.pipeline", "workspace")`.

`GOING_MODULES`: `orchestrator.` + each of `orchestrator`, `runtime`, `agent_runtime`, `tool_sandbox`, `pr_creation`, `ticket_sync`, `ingest`, `escalation`, `escalation_view`, `approval_gate`, `stage_verifier`, `agent_failure_summarizer`, `comment_classifier`, `resolution_report`, `safeguards`, `git_ops`, `constants`, `workflow_router`, `ticket_actions`, `notify`, `tg_format`, `ticket_announce`, `gradle_remediation`, `tg_uk.pipeline`; `dashboard.actions`; `integrations.telegram.handlers.approval`; `orchestrator.skillflow.` + each of `board`, `compare_models`, `compare_messages`, `compare_store`, `keeper`, `sides`, `verdict`; `dashboard.comparisons_api`.

Helper `_imports() -> dict[str, set[str]]`: for `main.py` and every `*.py` under `config/`, `dashboard/`, `health/`, `integrations/`, `orchestrator/`, `workspace/` of the repo root (found from `__file__`), parse with `ast`, walk the whole tree (function-level imports count), and for each `import a.b` / `from a.b import c` (level 0) resolve to the repo modules it names: `a.b` itself, and `a.b.c` when that is a module. Return, for each module *not* going, the set of going modules it imports. A module is going when it is in `GOING_MODULES` or is, or lies under, a `GOING_PACKAGES` entry.

`STILL_REACHED` today (each entry gets a short comment naming the staged or `both`-only code that needs it):

```python
STILL_REACHED = {
    "dashboard.web": {"workspace.workspace", "dashboard.actions", "dashboard.comparisons_api"},
    "integrations.telegram.command_handler": {
        "integrations.telegram.handlers.approval", "orchestrator.tg_format", "orchestrator.ticket_actions",
        "workspace.workspace", "orchestrator.escalation_view", "orchestrator.gradle_remediation"},
    "main": {
        "workspace.workspace", "workspace.workspace_manager", "orchestrator.agent_runtime",
        "orchestrator.orchestrator", "orchestrator.workflow_router", "orchestrator.agent_failure_summarizer",
        "orchestrator.ticket_announce", "orchestrator.skillflow.board", "orchestrator.skillflow.compare_store",
        "orchestrator.skillflow.keeper", "orchestrator.skillflow.sides"},
    "orchestrator.reviewer.jobs": {"orchestrator.pr_creation"},
    "orchestrator.skillflow.actions": {"orchestrator.skillflow.compare_store"},
    "orchestrator.skillflow.intake": {
        "orchestrator.pr_creation", "orchestrator.ticket_sync", "orchestrator.skillflow.compare_store",
        "workspace.workspace"},
    "orchestrator.skillflow.publish": {"orchestrator.pr_creation"},
    "orchestrator.skillflow.replies": {
        "orchestrator.skillflow.compare_messages", "orchestrator.skillflow.compare_models",
        "orchestrator.skillflow.compare_store"},
    "orchestrator.skillflow.runs_board": {"orchestrator.skillflow.compare_store"},
    "orchestrator.skillflow.session": {"orchestrator.agent_runtime"},
    "orchestrator.tg_uk": {"orchestrator.tg_uk.pipeline"},
}
```

Tests:

```python
def test_code_that_stays_reaches_going_code_only_where_listed():
    assert _imports() == STILL_REACHED   # a new reach fails; so does a listed reach that is gone

def test_every_going_module_exists():
    # a name on the list that matches no file would make the list lie
    ...assert each GOING_MODULES entry and GOING_PACKAGES entry resolves to a file or package

def test_main_asks_the_orchestrator_only_for_what_is_staged():
    used = {node.attr for node in ast.walk(ast.parse(main_source))
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "orchestrator"}
    assert used == STAGED_MEMBERS | SHELL_MEMBERS_STILL_ON_ORCHESTRATOR
```

`STAGED_MEMBERS = {"set_mode_handler", "set_switches", "set_skill_intake", "set_comparisons", "set_skill_worked", "set_poll_listener", "set_reviewed_repos", "get_active_workspaces", "get_recent_completions", "compared_tickets", "analyze_ticket_ids", "_get_chat_id"}`.

`SHELL_MEMBERS_STILL_ON_ORCHESTRATOR = {"run", "build_slot", "_wake_event", "_trackers", "register_tracker", "register_repo_vcs", "get_tracker_for_project"}` with the comment `# Task 6 empties this`.

- [ ] **Step 2: Run it**

Run: `timeout 120 <python> -m pytest -q -p no:cacheprovider tests/unit/test_staged_boundary.py`
Expected: 3 passed. If `_imports()` or `used` differs from the constants above, do not edit the constants to fit: report the difference (the map this plan was built on missed something).

- [ ] **Step 3: Prove each assertion can fail**

Temporarily remove one pair from `STILL_REACHED`, then add a made-up pair, then remove one name from `STAGED_MEMBERS`; each run must fail. Restore.

- [ ] **Step 4: Commit** `test(daemon): record what still reaches the staged modules`

---

### Task 2: Three moves

**Files:**
- Create: `orchestrator/pr_writes.py`, `orchestrator/ticket_files.py`, `orchestrator/safety_rules.py`
- Create: `tests/unit/test_pr_writes.py`, `tests/unit/test_ticket_files.py`, `tests/unit/test_safety_rules.py`
- Modify: `orchestrator/pr_creation.py`, `orchestrator/ticket_sync.py`, `orchestrator/agent_runtime.py`
- Modify: `orchestrator/skillflow/intake.py`, `orchestrator/skillflow/publish.py`, `orchestrator/skillflow/session.py`
- Modify (tests taken out only): `tests/unit/test_pr_creation.py`, `tests/unit/test_staged_compared.py`, `tests/unit/test_ticket_sync.py`, `tests/unit/test_orchestrator_refetch.py`, `tests/unit/test_agent_runtime.py`
- Modify (import only): `tests/unit/test_skillflow_intake.py`
- Modify: `tests/unit/test_staged_boundary.py`

**Interfaces:**
- Produces: `orchestrator.pr_writes`: `PR_COMMENTS`, `TITLE_LIMIT`, `pr_title(ticket_id, summary, mark="")`, `tracker_writes_for_pr(tracker, repo_config, ticket_id, pr_url)`. `orchestrator.ticket_files`: `MAX_ATTACHMENT_BYTES`, `attachment_is_keepable`, `ticket_to_markdown`, `write_ticket_files(dest, ticket_id, tracker)`, `write_parent_file(dest, ticket, tracker)` and their private helpers. `orchestrator.safety_rules`: `HARD_SAFETY_RULES`. Signatures and bodies unchanged.

- [ ] **Step 1: Shrink the boundary first (the failing test)**

In `STILL_REACHED`: delete the `orchestrator.skillflow.session` entry; `orchestrator.skillflow.intake` loses `orchestrator.pr_creation` and `orchestrator.ticket_sync`. `orchestrator.skillflow.publish` keeps `orchestrator.pr_creation` (it still imports `SKILL_MARK`, for a compared run's draft title).
Run the boundary test. Expected: FAIL, the three imports still exist.

- [ ] **Step 2: Move the code**

Cut the names listed under Interfaces, with the private helpers and module constants only they use, into the new modules, text unchanged. Each new module imports nothing on the `GOING` list (in particular not `workspace` and not `orchestrator.constants`). Each old module imports the moved names back from the new one (`from orchestrator.pr_writes import PR_COMMENTS, TITLE_LIMIT, pr_title, tracker_writes_for_pr  # noqa: F401` and likewise), so no staged importer changes. `STAGED_MARK`, `SKILL_MARK`, `COMPARED_MARKS`, `create_pr`, the PR body and `refetch_ticket_data` stay where they are. A logger used by a moved function becomes the new module's own `logging.getLogger(__name__)`.

- [ ] **Step 3: Point the skill flow at the new modules**

`intake.py`: `PR_COMMENTS` from `orchestrator.pr_writes`; `write_parent_file`, `write_ticket_files` from `orchestrator.ticket_files`. `publish.py`: `pr_title`, `tracker_writes_for_pr` from `orchestrator.pr_writes`; `SKILL_MARK` still from `orchestrator.pr_creation`. `session.py`: `HARD_SAFETY_RULES` from `orchestrator.safety_rules`.

- [ ] **Step 4: Move the tests of the moved functions**

To `tests/unit/test_pr_writes.py`: `test_a_title_fits_both_forges` (and any other test of `pr_title` alone) from `test_pr_creation.py`; the four `test_tracker_writes_report_*` tests from `test_staged_compared.py`, with the fixtures they use copied. To `tests/unit/test_ticket_files.py`: every test of `test_ticket_sync.py` except `test_refetch_ticket_data_still_fills_the_workspaces_meta`, with their fixtures, and the tests of `attachment_is_keepable` and `ticket_to_markdown` in `test_orchestrator_refetch.py`. To `tests/unit/test_safety_rules.py`: the test of `HARD_SAFETY_RULES`' content in `test_agent_runtime.py` (the one asserting `"Operator Replies"` and `"Rules 2 and 3"`). Test bodies unchanged except for what moved with the code: imports name the new modules, a test that patches a name inside a moved function patches it in the new module, and a `caplog` logger name follows the function (`orchestrator.ticket_sync` → `orchestrator.ticket_files`). `tests/unit/test_skillflow_intake.py` (a test file that stays) imports `PR_COMMENTS` and `tracker_writes_for_pr` from `orchestrator.pr_writes`.

- [ ] **Step 5: Run**

Run: the boundary test, the two new test files, `tests/unit/test_pr_creation.py tests/unit/test_staged_compared.py tests/unit/test_ticket_sync.py tests/unit/test_agent_runtime.py tests/unit/test_skillflow_intake.py tests/unit/test_skillflow_publish.py tests/unit/test_skillflow_session.py` (use the files that exist), then the whole unit suite.
Expected: all pass but the four host failures; the number of collected tests equals master's plus Task 1's three.

- [ ] **Step 6: Commit** `refactor(daemon): the PR writes, the ticket files and the safety rules in modules that stay`

---

### Task 3: The loop

**Files:**
- Create: `orchestrator/daemon_loop.py`
- Test: `tests/unit/test_daemon_loop.py`

**Interfaces:**
- Produces:

```python
class DaemonLoop:
    def __init__(self, global_config, *, dry_run: bool = False) -> None: ...
    shutdown_event: asyncio.Event
    wake_event: asyncio.Event
    _starts: list    # the functions added, in order; Tasks 5 and 6 assert on these three lists
    _cycles: list
    _drains: list
    def add_start(self, fn: Callable[[], Awaitable[None]]) -> None: ...   # once, inside run(), before the first cycle
    def add_cycle(self, fn: Callable[[], Awaitable[None]]) -> None: ...   # every cycle, in the order added
    def add_drain(self, fn: Callable[[], Awaitable[None]]) -> None: ...   # once, after the last cycle
    def wake(self) -> None: ...
    def shutdown(self) -> None: ...
    async def cycle(self) -> None: ...   # one pass over the cycle functions; raises what they raise
    async def run(self) -> None: ...
```

`run()` is today's `Runtime.run()` (`orchestrator/runtime.py`) with the workspace parts replaced by the hooks, in this order: install the SIGTERM and SIGINT handlers (each logs `Shutdown signal received` and sets `shutdown_event`); await the start functions; log `Orchestrator started (poll_interval=%ds, dry_run=%s)`; then, until `shutdown_event` is set: clear `wake_event`, `await self.cycle()` inside `try/except Exception` that logs `Poll cycle error: %s` with `exc_info=True`, then wait for the first of shutdown, wake, or `poll_interval` seconds, reaping the losing waiter as today; after the loop, await the drains and log `Orchestrator shutting down gracefully`. The interval is read from `global_config.defaults.poll_interval_seconds` inside `run()`, as today, not in the constructor.

One known difference, accepted: the staged start's `daemon_started` event is now emitted just before the `Orchestrator started` log line instead of just after.

- [ ] **Step 1: Write the failing tests** (`pytest.mark.asyncio`; `cfg(interval)` is a `SimpleNamespace(defaults=SimpleNamespace(poll_interval_seconds=interval))`)

```python
async def test_a_wake_during_a_cycle_starts_the_next_cycle_at_once():
    loop, seen = DaemonLoop(cfg(60)), []
    async def work():
        seen.append(len(seen))
        if len(seen) == 1:
            loop.wake()            # arrives while this cycle runs
        else:
            loop.shutdown()
    loop.add_cycle(work)
    await asyncio.wait_for(loop.run(), timeout=5)   # the interval is 60 s
    assert seen == [0, 1]

async def test_a_wake_between_cycles_ends_the_wait():
    # one cycle, then loop.wake() from a call_later(0.05); the second cycle shuts down; run() returns well under 60 s

async def test_cycle_functions_run_in_the_order_added_every_cycle():
    # add a, b; two cycles -> ["a", "b", "a", "b"]

async def test_a_failing_cycle_function_is_logged_skips_the_rest_of_that_cycle_and_the_loop_goes_on(caplog):
    # a raises RuntimeError("boom") in the first cycle only; b records
    # -> "Poll cycle error: boom" in caplog at ERROR with a traceback; b ran in the second cycle only

async def test_the_starts_run_once_inside_run_before_the_first_cycle():
    # add_start(s): nothing has run after add_start and construction; after run(): order == ["start", "cycle", ...] and "start" once

async def test_the_drains_are_awaited_after_the_last_cycle():
    # order ends with [..., "cycle", "drain"]; "drain" once

async def test_sigterm_lets_the_running_cycle_end_and_starts_no_other(caplog):
    # the cycle sends os.kill(os.getpid(), signal.SIGTERM), then awaits asyncio.sleep(0.05), then records "end"
    # -> run() returns; recorded == ["end"]; the drain ran after "end"; "Shutdown signal received" logged
    # (a real signal to the test process: safe because run() installs its handlers before the first cycle; say so in the test)

async def test_a_shutdown_before_run_runs_no_cycle_but_the_starts_and_the_drains():
    # loop.shutdown(); await loop.run() -> cycles == [], starts == 1, drains == 1 (as Runtime.run does today)

async def test_the_interval_is_read_when_the_loop_runs(caplog):
    # cfg mutated after construction (poll_interval_seconds 300 -> 7); "Orchestrator started (poll_interval=7s, dry_run=False)" logged
```

- [ ] **Step 2: Run them.** Expected: FAIL, `orchestrator.daemon_loop` does not exist.
- [ ] **Step 3: Implement `DaemonLoop`.** No import from the `GOING` list.
- [ ] **Step 4: Run them, then the boundary test.** Expected: PASS.
- [ ] **Step 5: Commit** `refactor(daemon): the daemon's loop in a module of its own`

---

### Task 4: The registry

**Files:**
- Create: `orchestrator/projects.py`
- Test: `tests/unit/test_projects_registry.py`

**Interfaces:**
- Produces:

```python
class Projects:
    def __init__(self, projects: dict[str, LoadedProject], *, trackers: dict[str, TrackerInterface] | None = None,
                 config_dir: str | None = None, wake: Callable[[], None] | None = None) -> None: ...
    projects: dict[str, LoadedProject]                       # the dict given, the same object
    trackers: dict[str, TrackerInterface]                    # the dict given, the same object ({} when None)
    repo_vcs: dict[str, tuple[VCSInterface, RepoConfig]]
    def register_tracker(self, project_id: str, tracker: TrackerInterface) -> None: ...
    def tracker_for(self, project_id: str) -> TrackerInterface | None: ...
    def register_repo_vcs(self, repo_id: str, vcs: VCSInterface, repo_config: RepoConfig) -> None: ...
    def on_added(self, fn: Callable[[str, LoadedProject], None]) -> None: ...
    async def rescan(self) -> list[str]: ...
```

`rescan()` is today's `Orchestrator._rescan_projects_from_disk()` (`orchestrator/orchestrator.py`), rule for rule: no `config_dir` → `[]`; `load_config(config_dir)` (imported in this module as `from config.config_loader import ConfigError, load_config`); a `ConfigError` → warning `Rescan: load_config failed: %s`, `[]`; any other exception → `logger.exception("Rescan: unexpected error reading %s", config_dir)`, `[]`; each project id not already in `projects` is added and passed to every `on_added` function in the order added, an exception in one logged with `logger.exception("on_project_added hook failed for %s", pid)` and the others still called; when something was added: `logger.info("Rescan added projects: %s", added)` and `wake()` once. A loaded project is never replaced.

- [ ] **Step 1: Write the failing tests** (`load_config` patched with `monkeypatch.setattr("orchestrator.projects.load_config", fake)`; projects are `MagicMock()`s)

```python
def test_the_dicts_given_are_the_dicts_held():
    projects, trackers = {}, {}
    served = Projects(projects, trackers=trackers)
    served.register_tracker("acme", t := MagicMock())
    assert trackers == {"acme": t} and served.trackers is trackers and served.projects is projects
    assert served.tracker_for("acme") is t and served.tracker_for("other") is None

def test_a_tracker_registered_again_replaces_the_first(): ...
def test_a_forge_adapter_is_kept_with_its_repo_config(): ...     # repo_vcs["app"] == (vcs, cfg)

async def test_rescan_adds_a_new_project_tells_every_listener_and_wakes():
    # fake load_config asserts its path == "cfg-dir" and returns (MagicMock(), {"demo": new})
    # -> returns ["demo"]; projects["demo"] is new; both listeners called once with ("demo", new), in order; wake called once

async def test_rescan_leaves_a_loaded_project_alone():
    # {"demo": existing} loaded, load_config returns {"demo": other} -> [], projects["demo"] is existing, no listener, no wake

async def test_a_listener_that_raises_is_logged_and_the_next_still_runs(caplog):
    # "on_project_added hook failed for demo" in caplog; the second listener called; "demo" still added and returned

async def test_a_config_that_does_not_load_adds_nothing_and_warns(caplog):
    # ConfigError("bad yaml") -> [], projects == {}, "Rescan: load_config failed: bad yaml" at WARNING, no wake

async def test_an_unexpected_error_adds_nothing_and_is_logged(caplog):
    # PermissionError("denied") -> [], "Rescan: unexpected error reading cfg-dir" at ERROR

async def test_without_a_config_dir_rescan_reads_nothing():
    # load_config patched to fail the test if called -> []
```

- [ ] **Step 2: Run them.** Expected: FAIL, `orchestrator.projects` does not exist.
- [ ] **Step 3: Implement `Projects`.** No import from the `GOING` list.
- [ ] **Step 4: Run them, then the boundary test.** Expected: PASS.
- [ ] **Step 5: Commit** `refactor(daemon): the registry of what the daemon serves in a module of its own`

---

### Task 5: The staged flow as a guest

**Files:**
- Modify: `orchestrator/build_env.py`, `orchestrator/runtime.py`, `orchestrator/orchestrator.py`
- Test: `tests/unit/test_staged_guest.py` (new), `tests/unit/test_build_env.py` (add; create if absent)
- Modify within the allowed edits only: staged tests whose patch target or logger name moved (`tests/unit/test_orchestrator_hot_reload.py`: `orchestrator.orchestrator.load_config` → `orchestrator.projects.load_config`, logger `orchestrator.orchestrator` → `orchestrator.projects`; any other the suite shows)

**Interfaces:**
- Consumes: `DaemonLoop` (Task 3), `Projects` (Task 4).
- Produces:
  - `orchestrator.build_env.build_slot(global_config) -> asyncio.Semaphore`: `asyncio.Semaphore(max(1, int(global_config.defaults.max_parallel_builds)))`, and size 1 when the value is missing or not a number (today's `try/except (TypeError, ValueError, AttributeError)` in `Runtime.__init__`).
  - `Runtime.__init__(..., loop: DaemonLoop | None = None, build_slot: asyncio.Semaphore | None = None)`, keyword-only, after the existing parameters.
  - `Runtime.start()` (async): what `run()` does before its `while` apart from the signal handlers and the `Orchestrator started` line: discover the workspaces, log `Resumed %d active workspace(s) from disk`, emit `daemon_started`.
  - `Runtime.staged_cycle()` (async): today's `poll_cycle()` without the rescan.
  - `Orchestrator.__init__(..., loop: DaemonLoop | None = None, serving: Projects | None = None, build_slot: asyncio.Semaphore | None = None)`, keyword-only, after the existing parameters.
  - `Orchestrator.poll_added()` (async): `if self._trackers: await self._poll_and_create_workspaces()`: the staged poll for a project just added.

Rules:

- `Runtime`: `self._loop = loop or DaemonLoop(global_config, dry_run=dry_run)`. It registers `add_start(self.start)`, `add_drain(self.wait_for_advances)`, and one cycle function: the bound method `self.staged_cycle` when a loop was given (the owner of the loop registers the rescan before it); `lambda: self.poll_cycle()` when it made its own, so that `poll_cycle` is looked up on the instance at each cycle (`tests/unit/test_runtime_wake.py` replaces `rt.poll_cycle` after construction and then calls `rt.run()`). `poll_cycle()` = the rescan callback (when set), then `staged_cycle()`. `run()` = `await self._loop.run()`. `wake()`, `shutdown()`, `_wake_event`, `_shutdown_event` are the loop's (reads and assignments both: staged tests assign `_shutdown_event`). `_build_semaphore` = `build_slot` when given, else `build_env.build_slot(global_config)`: import the module (`from orchestrator import build_env`), not the function, in `runtime.py` and `orchestrator.py`, since the parameter of the same name would hide it. Everything else in `Runtime` is untouched.
- `Orchestrator`: `serving` given → `self._projects`, `self._trackers`, `self._repo_vcs` are `serving.projects`, `serving.trackers`, `serving.repo_vcs` (the same objects; the `projects` and `trackers` parameters are then not read). Not given → it builds `Projects(projects, trackers=dict(trackers or {}), config_dir=config_dir, wake=<the runtime's wake>)`, adds `on_project_added` as a listener when one was passed, and takes the three dicts from it. `register_tracker`, `register_repo_vcs`, `get_tracker_for_project` keep working on those dicts. `_rescan_projects_from_disk()` = `await <the registry>.rescan()`, the registry looked up on `self` when called (a staged test replaces it after construction). `rescan_projects()` = `added = await self._rescan_projects_from_disk(); if added: await self.poll_added(); return added`. `loop` and `build_slot` are passed on to `Runtime`. `build_slot` (the property), `run()`, `poll_cycle()`, `shutdown()`, the `_RuntimeAttr` forwarders and `_ensure_runtime_for_tests` keep working for the staged tests, including an `Orchestrator` built with `__new__`.
- `orchestrator.py` no longer imports `load_config`/`ConfigError` unless something else in it uses them.

- [ ] **Step 1: Write the failing tests** (`tests/unit/test_staged_guest.py`; build `Runtime`/`Orchestrator` the way `test_runtime_wake.py` and `test_orchestrator_hot_reload.py` do)

```python
def test_a_runtime_given_a_loop_registers_its_start_its_cycle_without_the_rescan_and_its_drain():
    loop = DaemonLoop(cfg)
    rt = Runtime(cfg, wm, poll_callback=..., advance_callback=..., rescan_callback=rescan, loop=loop)
    assert loop._starts == [rt.start] and loop._cycles == [rt.staged_cycle] and loop._drains == [rt.wait_for_advances]

async def test_a_runtime_with_its_own_loop_still_rescans_first_each_cycle():
    # order of calls in one rt.run() cycle: ["rescan", "poll"]

async def test_staged_cycle_does_not_rescan_and_poll_cycle_does(): ...

def test_the_runtimes_wake_and_shutdown_are_the_loops():
    # rt.wake() -> loop.wake_event.is_set(); rt.shutdown() -> loop.shutdown_event.is_set(); rt._wake_event is loop.wake_event

def test_the_runtime_takes_the_slot_it_is_given_and_makes_one_otherwise():
    # Runtime(..., build_slot=slot)._build_semaphore is slot; without: _value == max_parallel_builds

def test_an_orchestrator_given_the_registry_holds_its_dicts():
    served = Projects({"acme": project}, trackers={})
    orch = make_orch(projects=served.projects, serving=served)
    assert orch._projects is served.projects and orch._trackers is served.trackers and orch._repo_vcs is served.repo_vcs
    orch.register_tracker("acme", t := MagicMock()); assert served.tracker_for("acme") is t
    served.register_repo_vcs("app", vcs, repo_cfg); assert orch._repo_vcs["app"] == (vcs, repo_cfg)

def test_an_orchestrator_given_a_loop_and_a_slot_hands_them_to_its_runtime():
    # orch.build_slot is slot is orch._runtime._build_semaphore; orch._runtime._loop is loop; orch.shutdown() sets loop.shutdown_event

async def test_the_orchestrators_rescan_is_the_registrys(monkeypatch):
    # served.rescan = AsyncMock(return_value=["demo"]) -> await orch._rescan_projects_from_disk() == ["demo"]

async def test_poll_added_polls_only_when_a_tracker_is_registered():
    # orch._poll_and_create_workspaces = AsyncMock(); no tracker -> not awaited; with one -> awaited once

async def test_rescan_projects_polls_for_what_it_added_and_not_otherwise(): ...
```

In `tests/unit/test_build_env.py`: `build_slot` sizes 2 → 2, 1 → 1, 0 → 1, a config without the key → 1.

- [ ] **Step 2: Run them.** Expected: FAIL (unknown keyword `loop`, no `staged_cycle`, no `build_slot`, no `poll_added`).
- [ ] **Step 3: Implement** in `build_env.py`, `runtime.py`, `orchestrator.py`.
- [ ] **Step 4: Run** the new tests, then every test file that names `Runtime` or `Orchestrator` (`grep -rlE 'Runtime\(|Orchestrator\b' tests`), then the whole unit suite, then `tests/integration` and `tests/e2e` as far as they run on master (compare with master's result for the same command; an e2e directory that needs playwright is skipped as on master).
Expected: the same results as master plus the new tests. Staged tests changed only within the allowed edits: list each edit in the report.
- [ ] **Step 5: Commit** `refactor(daemon): the staged flow registers with the daemon's loop and registry`

---

### Task 6: `main.py` and the dashboard take from the shell

**Files:**
- Modify: `main.py`, `dashboard/web.py` (`create_app`), `dashboard/project_create.py` (`build_create_route`)
- Modify: `tests/unit/test_staged_boundary.py`, `tests/unit/test_main_skillflow.py`, `tests/unit/test_main_reviewer.py`, `tests/unit/test_main_startup.py`, `tests/integration/test_project_create_flow.py` (the route's test, around lines 357-396: it passes `orchestrator=MagicMock(rescan_projects=fake_rescan)` to `create_app`)

**Interfaces:**
- Consumes: `DaemonLoop`, `Projects`, `build_slot`, `Orchestrator(loop=, serving=, build_slot=)`, `Orchestrator.poll_added()`.
- Produces: `create_app(..., rescan: Callable[[], Awaitable[list[str]]] | None = None)` and `build_create_route(..., rescan: Callable[[], Awaitable[list[str]]] | None = None)`; `build_create_route` no longer takes `orchestrator`.

- [ ] **Step 1: Shrink the boundary first (the failing test)**

In `tests/unit/test_staged_boundary.py`: `SHELL_MEMBERS_STILL_ON_ORCHESTRATOR` and its comment are deleted (the assertion becomes `used == STAGED_MEMBERS`), and `STAGED_MEMBERS` gains `"poll_added"`. Run it. Expected: FAIL, listing the seven shell members `main.py` still asks the orchestrator for.

- [ ] **Step 2: Write the failing wiring tests**

In `tests/unit/test_main_skillflow.py`. Its `_run_main` helper ends the daemon by patching `Orchestrator.run` and takes the orchestrator from that method's `self`; `main()` will await the loop instead, and a loop does not lead back to the orchestrator. So: `main()` imports `DaemonLoop` and `Projects` inside the function, next to its import of `Orchestrator`, and the helper wraps the three classes on their modules with its `recorder` (`orchestrator.orchestrator.Orchestrator` as `built["orchestrator"]`, `orchestrator.projects.Projects` as `built["serving"]`, and for `orchestrator.daemon_loop.DaemonLoop` a subclass whose `run()` returns at once, as `built["loop"]`). `test_main_reviewer.py`'s helper and `test_main_startup.py`'s use of `Orchestrator.run` change the same way. Below, `served` is `built["serving"]`:

```python
def test_main_builds_one_shell_and_gives_it_to_both_flows(tmp_path, monkeypatch):
    _, built, _ = _run_main(tmp_path, monkeypatch)
    orch, loop, served, runner = built["orchestrator"], built["loop"], built["serving"], built["runner"]
    assert orch._runtime._loop is loop
    assert loop._cycles == [served.rescan, orch._runtime.staged_cycle]      # the rescan first, once
    assert loop._starts == [orch._runtime.start] and loop._drains == [orch._runtime.wait_for_advances]
    assert runner.kwargs["slot"] is orch._runtime._build_semaphore            # one slot for both flows
    assert orch._trackers is served.trackers and orch._projects is served.projects

def test_a_tracker_registered_later_reaches_every_holder(tmp_path, monkeypatch):
    _, built, _ = _run_main(tmp_path, monkeypatch)
    served, tracker = built["serving"], MagicMock()
    served.register_tracker("acme", tracker)
    assert built["runner"].kwargs["tracker_for"]("acme") is tracker
    assert built["keeper"].kwargs["tracker_for"]("acme") is tracker
    assert built["orchestrator"].get_tracker_for_project("acme") is tracker
    # and the command handler's resolver, the scan's lookup, and the dict the board's take and analyze were given

def test_the_switches_and_telegram_wake_the_loop(tmp_path, monkeypatch):
    # flipping a switch (its listener) and calling the command handler's _wake_fn each set built["loop"].wake_event
    # (clear the event between the two)
```

In `tests/unit/test_main_reviewer.py`, on its path that runs with the dashboard on (`with_dashboard=True`), where the arguments `create_app` got are visible:

```python
def test_the_dashboard_gets_the_loops_wake_and_a_rescan_that_polls_for_what_it_added(...):
    # create_app's `wake` argument sets the loop's wake_event
    # create_app's `rescan` argument: with the registry's rescan returning ["demo"], awaiting it returns ["demo"] and
    #   awaits orchestrator.poll_added once; with it returning [], poll_added is not awaited
```

For the route, in `tests/integration/test_project_create_flow.py`: the existing test passes `rescan=fake_rescan` to `create_app` instead of `orchestrator=MagicMock(rescan_projects=fake_rescan)` and keeps its assertion (the rescan is called once the agent has written `project.yaml`); add that with no `rescan` given the route still answers 202 and schedules nothing.

- [ ] **Step 3: Run them.** Expected: FAIL.

- [ ] **Step 4: Rewire `main.py`**

The registry's variable in `main()` is `serving`: `served` is already a name there (the frozenset of the skill flow's scopes) and `registry` is the resource registry.

Before the orchestrator is built: `loop = DaemonLoop(global_config, dry_run=args.dry_run)`; `serving = Projects(projects, trackers=trackers, config_dir=args.config, wake=loop.wake)` (`trackers` is `main()`'s own dict, so the reviewer's job runner, the board's take and `analyze` read the registry's dict); `loop.add_cycle(serving.rescan)`; `slot = build_env.build_slot(global_config)`. `Orchestrator(...)` gets `loop=loop, serving=serving, build_slot=slot` and no longer `trackers=`, `config_dir=` or `on_project_added=`; `serving.on_added(on_project_added)` replaces the last (`on_project_added` is defined above the construction and names `orchestrator` and `command_handler` only when called, which is inside `loop.run()`).

Then, each by its line:

| Today | Becomes |
|---|---|
| `orchestrator.register_repo_vcs(...)` (two places) | `serving.register_repo_vcs(...)` |
| `orchestrator.get_tracker_for_project` (four places) | `serving.tracker_for` |
| `orchestrator.register_tracker(project_id, new_tracker)` and the parallel `trackers[project_id] = new_tracker` | `serving.register_tracker(project_id, new_tracker)` alone (one dict) |
| `dict(orchestrator._trackers)` (two places) | `dict(serving.trackers)` |
| `orchestrator._wake_event.set()` (three places) | `loop.wake()` |
| `slot=orchestrator.build_slot` | `slot=slot` |
| `await orchestrator.run()` | `await loop.run()` |
| `create_app(..., orchestrator=orchestrator, ...)` | the same, plus `rescan=rescan_now` |

```python
async def rescan_now() -> list[str]:
    """The wizard's route: a project just written is served at once, and the staged flow polls its tickets."""
    added = await serving.rescan()
    if added:
        await orchestrator.poll_added()
    return added
```

Nothing else in `main.py` changes: the order of the start is as it is, and no call to the staged start is added (the loop runs it; Review Focus 5).

- [ ] **Step 5: `dashboard/web.py` and `dashboard/project_create.py`**

`create_app` takes `rescan` and passes it to `build_create_route` in place of `orchestrator`. In the route, `_asyncio.ensure_future(orchestrator.rescan_projects())` under `if orchestrator is not None and …` becomes `_asyncio.ensure_future(rescan())` under `if rescan is not None and …`; the log text of its `except` is unchanged.

- [ ] **Step 6: Run** the boundary test, the wiring tests, `tests/integration/test_project_create_flow.py`, then the whole unit suite, then `tests/integration` (compare with master's result for the same command: some integration tests fail on master for host reasons, among them `test_bad_payload_returns_400`), then `node --test 'tests/js/*.test.mjs'`.
Expected: the unit suite as on master (the four host failures) plus the new tests; integration and JS as on master.

- [ ] **Step 7: Read `git diff master -- main.py`** and check that every changed line is one of the table's, the shell's construction, or `rescan_now`.

- [ ] **Step 8: Commit** `refactor(daemon): the daemon's wiring asks the shell, and the orchestrator only for what is staged`
