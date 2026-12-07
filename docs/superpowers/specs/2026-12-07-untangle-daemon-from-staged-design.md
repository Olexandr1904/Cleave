# Untangling the daemon from the staged flow — Design

Status: approved by the operator on 2026-12-07, after the builder's check.

Part of project 5 of `2026-12-01-skill-flow-replaces-staged-design.md` ("Removal of the staged flow"). The
operator split project 5 into three deploys on 2026-12-07, in this order:

1. **Untangling** (this document): what stays is moved out of the staged modules. Nothing is deleted, nothing
   the operator sees changes, the live repo stays on `ticket_flow: both`.
2. **The dashboard's project wizard** on a `claude -p` session, with the skill flow in its form. Its own design.
3. **Deletion**, after the live repo moves to `skill` at the operator's word. Its own design.

## Intent and the why

The overall design said project 5 must be deletion only: "whatever the skill flow needs from staged code is
moved or copied in the project that first needs it". A map of the code made on 2026-12-07 shows that this did
not hold. The daemon itself stands on staged classes:

- The only blocking loop of the daemon, its SIGTERM/SIGINT handling, its wake event and its shutdown are
  `Runtime.run()` (`orchestrator/runtime.py`), reached through `Orchestrator.run()`. The reviewer, the skill
  runner, the label scan and the comparison keeper are background tasks beside it. Delete the two classes and
  the daemon exits at once.
- The build slot the skill runner waits on is `Runtime._build_semaphore`.
- The trackers by project, the forge adapters by repo, the loaded projects and their hot reload (a project
  added on disk is served without a restart) are attributes and methods of `Orchestrator`.
- The skill flow imports three things from modules that import the workspace or belong to the agents:
  the PR title and the tracker writes (`orchestrator/pr_creation.py`), the ticket files
  (`orchestrator/ticket_sync.py`) and the session's safety rules (`orchestrator/agent_runtime.py`).

Doing these moves in the same deploy as the deletion would mean one change that both rebuilds the daemon's
skeleton and removes ten thousand lines: hard to review, and hard to roll back when the first start after it
goes wrong. Done first and alone, the moves are small, are checked by the whole existing test suite (the staged
flow still runs through the new skeleton), and leave the deletion as what it was meant to be.

## Goals

- **G1. The daemon's shell stands on its own.** The loop (signals, shutdown, wake, the wait between cycles),
  the build slot, and the registry (loaded projects, trackers by project, forge adapters by repo, hot reload)
  live in modules that import no staged module. The staged flow becomes a guest of the shell: it registers
  what it does each cycle.
- **G2. What the skill flow imports comes from modules that stay.** The PR helpers, the ticket-file writers
  and the safety rules are in modules that import neither the workspace nor the agents.
- **G3. The boundary is written down as a test.** One test holds the list of modules that go and the list of
  imports that still reach them from code that stays. It fails on a new reach, and on a listed reach that no
  longer exists, so the list can only shrink. The deletion is done when both lists are gone.
- **G4. No change in behaviour.** Same Telegram texts, same dashboard, same config, same database, same
  timing of the cycle. The staged flow works a ticket exactly as before.

## Non-goals

- Deleting any staged or comparison code, test, doc or config key.
- Changing `ticket_flow`, its default, or which flow takes which ticket.
- The project wizard (deploy 2), the Board tab, the comparison tab.
- The staged commands of the Telegram command handler, `/status`'s workspace part, the reviewer's knowledge of
  compared tickets, the consumers of the active-workspace list. They reach staged *data*, not the skeleton;
  each needs a decision about what replaces it, and those decisions belong to the deletion's design
  (listed under "Left for the deletion's design").

## Anti-goals

- A compatibility layer that outlives the deletion: a forwarder on `Orchestrator` that staying code calls.
  After this deploy, staying code asks the shell, and only staged code asks `Orchestrator`.
- A behaviour change riding along with the moves ("while I am here").
- A rewrite of `main.py` beyond the wiring lines that change hands.
- Rewriting staged tests. They are the safety net of this deploy and are deleted by the third one. The only
  edits allowed in a staged test file: a patch target or a logger name that moved with its code, and taking
  out the tests of a function that moved (they go to the new module's test file).

## Constraints

- The live daemon serves one repo on `both`; this deploy is a merge and a restart with no config change, and
  its rollback is a revert and a restart.
- One event loop; the cycle's order of work must stay what it is (rescan, then the staged poll and advance).
- The repository is public: fixtures use `acme/app`, `ACME-1`, `octo`.
- Python 3.12, no new dependency.

## Approaches

**A. Extract the shell (chosen).** Two small staying modules take over the skeleton: a loop and a registry.
`Orchestrator` receives them and registers its cycle with the loop. `main.py` hands the shell to everything
that stays. The deletion then removes `orchestrator.py` and `runtime.py` whole, plus the lines of `main.py`
that build and register the staged guest.

**B. Shrink in place at deletion time.** Leave everything where it is now; when staged goes, cut the staged
methods out of `Orchestrator` and `Runtime` and keep the rest. Nothing to do now. Rejected: the deletion stops
being deletion only at exactly its riskiest point (the daemon's loop), the two classes keep names and
attributes that describe a flow that no longer exists, and their ~40 tests are rewritten in the same change
that deletes a thousand others.

**C. No shell objects: plain values in `main.py`.** A semaphore, two events, three dicts and a rescan function
as closures of `main()`. The least code. Rejected for the loop and the registry: `main()` is already 1,500
lines of nested closures, hot reload carries state and rules that deserve their own tests, and the loop's
wake-during-a-cycle rule is subtle enough to have been a bug once. Taken from C: the build slot is a plain
semaphore made once, not a member of anything.

The operator chose the order of the three deploys and handed the how of this one to the builder; A is the
builder's pick.

## The design

### 1. The loop — `orchestrator/daemon_loop.py`

`DaemonLoop` owns what `Runtime.run()` owns today apart from workspaces:

- the SIGTERM/SIGINT handlers, which set the shutdown event and log `Shutdown signal received`;
- the wake event, with the rule kept as it is: cleared *before* a cycle, so a wake that arrives while the
  cycle runs starts the next cycle instead of waiting out the interval;
- the wait between cycles: `defaults.poll_interval_seconds`, ended early by a wake or the shutdown;
- the cycle itself: the registered cycle functions, awaited in the order registered inside one `try`, so an
  exception logs `Poll cycle error: …` with its traceback and the loop goes on, as today;
- after the loop ends, the registered drain functions (the staged flow's "let the running stages end").

Interface: `add_cycle(fn)`, `add_drain(fn)`, `wake()`, `shutdown()`, `async run()`.

The order of a cycle stays: the registry's rescan first, then the staged flow's cycle (reconcile, deferred
sweep, poll, advance, cleanup: today's `Runtime.poll_cycle()` without its first step). What `Runtime.run()`
does before its `while` (discover the workspaces on disk, log, emit `daemon_started`) is the staged flow's
start. It runs where `orchestrator.run()` is awaited today and no earlier: `main()` emits a
`workspace_resumed` event for each active workspace just before that point, and the list is still empty
there, so today no such event is sent. A start moved above those lines would begin sending them.

**One implementation, the old doors kept for staged callers.** `Runtime.run()`, `Runtime.poll_cycle()`,
`Runtime.wake()`, `Orchestrator.run()`, `Orchestrator.poll_cycle()`, `Orchestrator.rescan_projects()` and
`Orchestrator._rescan_projects_from_disk()` stay as thin calls onto the loop and the registry. Staged code
and the staged tests keep using them, so those tests do run the new code; no rescan or loop logic exists
twice. Code that stays never calls them (the boundary test's third assertion). Where a staged test patches a
name that moved (`load_config` for the rescan) or asserts a logger name, the target is updated and nothing
else in the test.

Log texts are kept word for word; the logger name in front of the loop's own lines changes with the module.
One order changes by a few lines of code and nothing else: the staged start's `daemon_started` event is emitted
just before the `Orchestrator started` log line instead of just after it.

### 2. The registry — `orchestrator/projects.py`

`Projects` owns what `Orchestrator` owns today about what the daemon serves:

- the loaded projects (the same dict `main()` loaded), the trackers by project id, the forge adapters by repo
  id with the repo's config. One trackers dict: today `main()` keeps its own `trackers` and `Orchestrator`
  keeps a copy, and every registration updates both. The registry holds `main()`'s dict; the reviewer's job
  runner, the board's take and `analyze` keep reading that object, and `Orchestrator._trackers` is the same
  object. The two were equal at every moment, so nothing observable changes;
- `register_tracker`, `tracker_for(project_id)`, `register_repo_vcs`, and read access to the three maps;
- `async rescan() -> list[str]`: today's `_rescan_projects_from_disk`, rule for rule: only new project ids are
  added, a loaded project is never touched, a `ConfigError` (a YAML mid-edit) is logged as a warning and adds
  nothing, each new project is passed to the listeners (an exception in one is logged and does not stop the
  others), and the loop is woken when something was added.

The staged flow's "poll at once for a project just added" (`Orchestrator.rescan_projects()`'s second half)
stays staged: the wizard's route is given one `rescan` callable by `main()`, which awaits the registry's
rescan and then the staged poll. That line of `main()` loses its second half at the deletion. So
`create_app` (`dashboard/web.py`) and `build_create_route` (`dashboard/project_create.py`) gain a `rescan`
parameter, and the route stops calling `orchestrator.rescan_projects()`. `create_app` still receives the
orchestrator, for the staged action routes of `dashboard/actions.py` only.

`Orchestrator` reads the three maps from the registry it is given, as the same dict objects, so every staged
method and staged test that reads `_projects`, `_trackers` or `_repo_vcs` is untouched. Built without a
registry or a loop (the staged tests do so), it makes its own; that default dies with the class.

### 3. The build slot

One `asyncio.Semaphore(max(1, defaults.max_parallel_builds))`, made by a function in
`orchestrator/build_env.py` (the staying module that already caps build memory) and passed by `main()` to the
staged runtime and to the skill runner: the same object, as today, so a skill session's build and a staged
build stage still wait for each other.

### 4. Three moves

Each is a move of code as it is. The old module imports the names back, so no staged importer changes.

| New module (stays) | Takes | From | Stays behind |
|---|---|---|---|
| `orchestrator/pr_writes.py` | `PR_COMMENTS`, `TITLE_LIMIT`, `pr_title`, `tracker_writes_for_pr` | `pr_creation.py` | `create_pr`, the PR body, `STAGED_MARK`, `SKILL_MARK`, `COMPARED_MARKS` (compared runs only) |
| `orchestrator/ticket_files.py` | `write_ticket_files`, `write_parent_file`, `ticket_to_markdown`, `attachment_is_keepable`, their helpers and constants | `ticket_sync.py` | `refetch_ticket_data` (takes a workspace) |
| `orchestrator/safety_rules.py` | `HARD_SAFETY_RULES` | `agent_runtime.py` | everything else |

The skill flow's imports change to the new modules (`intake.py`, `publish.py`, `session.py`). `publish.py`
keeps one import from `pr_creation.py`: `SKILL_MARK`, for the title of a compared run's draft PR, code that
serves `both` and goes at the deletion. The tests of the moved functions move to test files of the new
modules, so the deletion removes the old test files whole; this includes the tests of `tracker_writes_for_pr`
that sit in the staged comparison's test file.

### 5. `main.py`

Only wiring changes hands:

- the shell is built first; `Orchestrator` is given the loop, the registry and the slot;
- `await orchestrator.run()` becomes the staged start followed by `await loop.run()`;
- every staying consumer takes from the shell: the skill runner's, the scan's and the keeper's tracker lookup,
  the command handler's trackers, `on_project_added`, the three wakes (the switches' listener, Telegram, the
  dashboard), the wizard's rescan, the skill runner's slot.

After this, `main()` touches `orchestrator` only for what is staged: its construction, its setters, its
start, the active-workspace list and the recent completions (`/status`), the compared tickets, `analyze`,
the staged poll, the chat lookup of the staged ticket announcer, and passing the object to `create_app` for
the staged action routes. Gone from `main()`: `orchestrator.run`, `.build_slot`, `._wake_event`,
`._trackers`, `.register_tracker`, `.register_repo_vcs`, `.get_tracker_for_project`.

### 6. The boundary test — `tests/unit/test_staged_boundary.py`

Two constants and two assertions:

- `GOING`: the modules that the deletion removes. The rule: a module is on the list when, once the staged
  flow and the comparison are gone, nothing that stays would call it. The list, from the map of 2026-12-07:
  - packages: `orchestrator/pipeline/`, `workspace/`;
  - in `orchestrator/`: `orchestrator`, `runtime`, `agent_runtime`, `tool_sandbox`, `pr_creation`,
    `ticket_sync`, `ingest`, `escalation`, `escalation_view`, `approval_gate`, `stage_verifier`,
    `agent_failure_summarizer`, `comment_classifier`, `resolution_report`, `safeguards`, `git_ops`,
    `constants`, `workflow_router`, `ticket_actions`, `notify`, `tg_format`, `ticket_announce`,
    `gradle_remediation`, and `tg_uk/pipeline` (the staged flow's Ukrainian messages);
  - elsewhere: `dashboard/actions`, `integrations/telegram/handlers/approval`;
  - the comparison: `orchestrator/skillflow/` `board`, `compare_models`, `compare_messages`, `compare_store`,
    `keeper`, `sides`, `verdict`, and `dashboard/comparisons_api`.

  Not on it, because the skill flow or reviewer mode uses them: `switches`, `tg_i18n`, `tg_live`,
  `tg_translate`, `quality_gates`, `fake_test_detector`, `ticket_prioritizer`, `model_resolver`, `build_env`,
  the mode handler, and the three new modules. The agents' runtime and sandbox are on it because the wizard
  moves to a session in deploy 2. The deletion's design may take a module off the list (to keep
  `gradle_remediation`'s command, say); this deploy only records the list.
- `STILL_REACHED`: for each staying module that imports a going one, the going modules it may import, each
  with a comment saying which staged or `both`-only code needs it.

The test reads the imports of every module outside `GOING` (function-level imports too) and fails when a
staying module imports a going one that is not listed, and when a listed pair no longer occurs. A third
assertion reads `main.py` and fails when `orchestrator.<member>` names a member outside the staged list above.

After this deploy `STILL_REACHED` holds only reaches that the deletion removes together with the code around
them: the Board and comparison routes of `dashboard/web.py`, the staged commands of the command handler, the
wiring of `main.py`, the reviewer's compared marks, the comparison store in the skill flow's replies, actions,
intake, board of runs and publish (and the stage enum in the intake's `both`-only `create()`, and
`SKILL_MARK` in publish), the staged catalogue in `tg_uk`. It no longer holds `session.py`, the PR-comment
and ticket-file imports of `intake.py`, or `pr_title` and `tracker_writes_for_pr` in `publish.py`.

## What the operator sees

Nothing new. The start banner, Telegram, the dashboard and `/status` are as before. In `cleave-daemon.log` the
lines `Orchestrator started (poll_interval=…)`, `Shutdown signal received`, `Poll cycle error` and
`Orchestrator shutting down gracefully` keep their text and carry the new module's logger name.

## Rollout

One deploy: fast-forward merge, restart, push, each at the operator's word, with the usual checks before the
restart (no run, job or post live). No config or data change. Rollback: revert the merge and restart.

Checks on the host before the merge, on a scratch config with a scratch database:

- the daemon starts, cycles, and ends cleanly on SIGTERM with `Shutdown signal received`;
- a project directory added to the scratch config while it runs is picked up at the next cycle
  (`Rescan added projects: …`) and its adapters are registered;
- a wake (a switch flipped) starts a cycle at once.

After the deploy: the start banner and the first cycle in the log, `/status`, the Board listing the
workspaces, the Tickets tab.

## Tests

- New: the loop (a signal ends it; a wake between cycles starts the next at once; a wake during a cycle is not
  lost; a failing cycle function is logged and the loop goes on; the drains are awaited at the end), the
  registry (only new projects are added; a listener per new project; a broken YAML adds nothing and warns; a
  failing listener does not stop the others; the wake), the boundary test, the build slot's size.
- Moved with their functions: the tests of the PR helpers and of the ticket files.
- Changed: the wiring tests of `main` that assert whose slot, trackers and wake the skill flow got.
- Green with at most the edits the anti-goals allow: every staged test. They reach the loop and the rescan
  through the old doors, so they check the new code. Unit suite: the same four host-dependent failures as on
  master.

## Left to the builder

- The exact names and signatures inside the two new modules, and whether the staged start is a method the
  loop calls or a call `main()` makes before the loop.
- How `Orchestrator` and `Runtime` take the loop, the registry and the slot while staying constructible the
  way the staged tests construct them.
- Which of today's runtime and hot-reload tests are copied for the new modules and which already cover them
  through `Orchestrator`.

## Left for the deletion's design

Each of these reaches staged data and needs a decision, not a move:

- the consumers of the active-workspace list: the reviewer's "the pipeline's own PRs", the command handler's
  constructor and `/status`, the intake's "already active", the dashboard's daemon status;
- the reviewer's compared tickets and held PRs;
- the staged commands and intents of Telegram, the Board as the default view and the home of "New project";
- `/status`'s "last tracker poll", which the staged poll reports today;
- `ticket_flow`'s default and validation, the staged-only config keys, the `comparisons` table, the workspace
  directories on disk, the staged event types;
- the `mark` parameter of `pr_title` and the draft-PR path of the skill flow's publish.
