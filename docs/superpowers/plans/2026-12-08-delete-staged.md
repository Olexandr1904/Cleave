# Deleting the Staged Flow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the staged flow, its comparison and everything only they use, leaving Cleave one flow (the skill flow) that works exactly as before.

**Architecture:** `tests/unit/test_staged_boundary.py` already lists, for each staying module, which going modules it still reaches (`STILL_REACHED`), and fails when a listed reach is gone. Tasks 1–6 cut those reaches one area at a time, each shrinking the list and proving it with the boundary test plus the area's tests. Task 7 deletes the going code once nothing reaches it, and replaces the boundary test with an import-every-module check. Task 8 does the config, examples, docs and repo files. Task 9 is the rebase onto deploy 2 and the scratch-daemon check.

**Tech Stack:** Python 3.12 (asyncio, Starlette, sqlite3, pytest), vanilla ES modules (node --test).

**Spec:** `docs/superpowers/specs/2026-12-08-delete-staged-design.md`

## Global Constraints

- The repo is public: no colleagues' logins, company repos, ticket keys, real Jira ids or local paths in any committed line, test data included (use `ACME-1`, `acme/app`).
- Python tests: `/Users/olexandrbrazhenko/Cleave/.venv/bin/python -m pytest -q -p no:cacheprovider <paths>`, run from the worktree, wrapped in `timeout 900`. pytest may hang after printing its summary; the summary line is the result.
- JS tests: `node --test <explicit files>`; never a directory.
- Known failures on master, left alone: `test_health_validators.py::TestCheckGitIdentity::test_not_a_git_dir` (until Task 7 deletes it), the three `test_main.py::TestMain` host failures, `tests/integration/test_jira_adapter.py::test_build_jql_ands_multiple_trigger_labels`.
- Deploy 2's files are not edited before the rebase (Task 9): `dashboard/project_create*.py`, `env_writer.py`, `telegram_language.py`, `project-wizard.js`, `integrations/config/config_tools.py`, `setup_cli.py`, `web.py`'s validate-step and project-create blocks, `main.py`'s wizard block.
- `ModeHandler`, `ClaudeAdapter`, `claude_code_adapter.py`, `orchestrator/reviewer/clone.py`, `skillflow/checkout.py`, `health/validators.py`'s `check_jira/trello/github/gitlab` stay.
- Telegram texts: every new or changed operator-facing string goes through `tr()` with its Ukrainian line in `orchestrator/tg_uk/`.
- Commit messages in English, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A stored `skill_runs` row whose JSON has `"standalone": false` or a `facts.staged_branch` must load and draw like any run (5 such rows at `pr_open` on the live host). Pinned in Task 1.
2. A live repo YAML still carrying `ticket_flow: both`, `agent_budget`, `workspaces.max_age_days` etc. must load, serve the repo on the skill flow, and log one line — not refuse to start. Pinned in Task 3.
3. A Telegram user typing `approve ACME-1`, `retry ACME-1` or `unanswered` gets a plain "gone" answer, not silence and not a crash. Pinned in Task 4.
4. Opening the dashboard at `/`, `#/board`, `#/comparison` or `#/ticket/ACME-1` (old bookmarks) lands on Tickets. Pinned in Task 5.
5. A reviewer PR that used to carry `pipeline: true` now gets Fix now / address jobs like any own PR, and `posting` no longer refuses its push. Pinned in Task 2.

---

### Task 1: The comparison leaves the skill flow

**Files:**
- Modify: `orchestrator/skillflow/actions.py` (the `compared` refusal, its `ComparisonStore` arg), `intake.py` (`create()`, its `ComparisonStore` and `Stage` use), `publish.py` (draft/parked path, `SKILL_MARK`), `replies.py` (comparison replies and `sk_win_*`/`sk_retry` taps), `runs_board.py` (`compared`, `comparison` fields), `messages.py` and `prompts.py` (non-standalone branches), `orchestrator/pr_writes.py` (`pr_title` loses `mark`), `orchestrator/tg_uk/__init__.py` (stop importing `pipeline`), `dashboard/static/js/runs.js` / `runs-board.js` (drawing of compared cards)
- Modify: `main.py` comparison wiring only (ComparisonStore/Keeper/Board/Workspaces, `set_comparisons`, keeper task, `comparisons_api` passing), `dashboard/web.py` (`comparisons_api` block, its param), `dashboard/static/index.html` + `app.js` (Comparison nav and view)
- Test: `tests/unit/test_skillflow_{actions,intake,publish,replies,runs_board,messages,prompts}.py`, `tests/unit/test_staged_boundary.py`, `tests/js/runs-board.test.mjs`

**Interfaces:**
- Produces: `pr_title(ticket_id: str, summary: str) -> str`; `SkillActions(...)` and `SkillReplies(...)` without a comparisons argument; `SkillIntake` without `create()`; `RunsBoard` cards without `compared`/`comparison`.
- `SkillRun.standalone` stays in the dataclass, read and ignored (ruling: old rows keep loading with no migration).

- [ ] **Step 1: Write the failing tests**
  - `test_skillflow_runs_board.py::test_a_run_stored_as_compared_draws_like_any_pr_open_run`: a run saved with `standalone=False`, state `pr_open`, `released=True` → its card equals a standalone run's card apart from ids, and has no `compared`/`comparison` key.
  - `test_skillflow_publish.py::test_every_run_opens_a_ready_pr_with_tracker_writes`: a run with `standalone=False` publishes with `draft` not passed, title `pr_title(key, summary)` with no mark, tracker writes made.
  - `test_skillflow_actions.py::test_close_of_a_formerly_compared_no_change_run_is_not_refused`: a `no_change` run with `standalone=False` → Close answers `closed`, not `compared`.
  - `test_pr_writes`/existing: `pr_title("ACME-1", "Fix x")` has no trailing mark.
  - `test_staged_boundary.py`: remove the comparison modules from the `STILL_REACHED` entries of `actions`, `intake` (compare_store only), `publish`, `replies`, `runs_board`, `main` (board/compare_store/keeper/sides), `dashboard.web` (comparisons_api), `tg_uk`.
- [ ] **Step 2: Run them, see them fail** — `timeout 900 …pytest -q -p no:cacheprovider tests/unit/test_skillflow_runs_board.py tests/unit/test_skillflow_publish.py tests/unit/test_skillflow_actions.py tests/unit/test_staged_boundary.py` → FAIL on the new tests and on the boundary entries still reached.
- [ ] **Step 3: Cut the code** listed in Files. Delete tests that test only removed behaviour (comparison replies, draft path, `create()`, compared refusal); keep the rest.
- [ ] **Step 4: Run the skill-flow unit tests, the boundary test and `node --test tests/js/runs-board.test.mjs tests/js/runs.test.mjs`** → PASS.
- [ ] **Step 5: Commit** `refactor(skillflow): the comparison leaves the skill flow`.

### Task 2: The reviewer forgets staged PRs and comparisons

**Files:**
- Modify: `orchestrator/reviewer/board.py` (`BoardRow.pipeline`), `jobs.py` (`COMPARED_MARKS`, `held_prs`, the pipeline blocks), `service.py` (reasons "a ticket workspace holds it", "held by a comparison", `compared_tickets` param), `posting.py` (the push refusal), `dashboard/reviews_api.py`, `dashboard/static/js/reviews.js`, `reviews-board.js`; `main.py` (`_pipeline_prs`, `compared_tickets=`)
- Test: `tests/unit/test_reviewer_*.py` that cover these, `tests/unit/test_main_reviewer.py`, `tests/js/reviews-board.test.mjs`, the boundary test

**Interfaces:**
- Produces: `ReviewerService(...)` and `JobRunner(...)` without the pipeline-PRs callable and `compared_tickets`; `BoardRow` without `pipeline`.

- [ ] **Step 1: Failing tests**
  - `test_reviewer_jobs`: an own PR with a thread turn and `address_doc` gets an address job; there is no way left to mark it held (assert the planner's signature has no pipeline/held argument by building it the new way).
  - `test_reviewer_posting`: a push of a fix on a PR that a workspace used to hold is not refused (the refusal text "a ticket of the pipeline" no longer appears in `posting.py`'s outcomes).
  - `reviews-board.test.mjs`: a PR row has no "pipeline" flag drawn; `can_fix` alone decides Fix now.
  - Boundary test: drop the `orchestrator.reviewer.jobs` entry.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Cut the code**; drop the docs' reason lines in Task 8, not here.
- [ ] **Step 4: Run** `tests/unit/test_reviewer_*.py tests/unit/test_main_reviewer.py tests/unit/test_staged_boundary.py` and `node --test tests/js/reviews-board.test.mjs` → PASS.
- [ ] **Step 5: Commit** `refactor(reviewer): no PR is held by the staged flow or a comparison`.

### Task 3: Every repo is on the skill flow

**Files:**
- Modify: `config/schemas.py` (`RepoConfig.ticket_flow` goes; staged-only fields go after a grep shows no staying reader), `config/config_loader.py` (`_parse_skill_flow`, the obsolete-key collection), `main.py` (every `ticket_flow` test at the lines grep shows: `_skill_repos`, the scan/ManualTake/analyze guards, `take_scopes`; `_staged_dir`, `_staged_active` and their arguments), `orchestrator/skillflow/intake.py` (`staged_dir`, `staged_active`), `skillflow/manual.py`, `scan.py`, `assigned.py` (their `ticket_flow` checks)
- Test: `tests/unit/test_config_skill_flow.py`, `tests/unit/test_tracker_config_loader.py`, `tests/unit/test_skillflow_intake.py`, `test_skillflow_assigned.py`, `test_main_skillflow.py`

**Interfaces:**
- Produces: `load_config(...)` result carries `obsolete_keys: list[str]` (dotted, with the project/repo they came from) on the loaded config object the builder finds natural (global config or the loader's return); `main` logs once at start: `Config keys no longer read (remove them when convenient): <keys>`. A repo is served when enabled and its `skill_flow` section parses; otherwise `_skill_off` records the reason.
- `SkillIntake(...)` without `staged_dir`/`staged_active`.

- [ ] **Step 1: Failing tests**
  - `test_config_skill_flow.py::test_ticket_flow_skill_loads_silently`, `::test_ticket_flow_staged_or_both_loads_and_is_named_obsolete` (`"ticket_flow"` in `obsolete_keys`), `::test_ticket_flow_other_value_is_an_error`, `::test_a_repo_without_skill_flow_loads_but_is_not_served` (via `_skill_repos` in `test_main_skillflow.py`), `::test_both_is_no_longer_github_only`.
  - `test_tracker_config_loader.py::test_staged_only_keys_load_and_are_named_obsolete`: a global YAML with `agent_budget`, `defaults.max_iterations`, `workspaces.max_age_days`, `failure_summarizer` loads; each is in `obsolete_keys`.
  - `test_skillflow_intake.py::test_take_ignores_a_staged_directory`: a ticket with only a directory under the old workspaces path and no run/skip is taken.
  - `test_main_skillflow.py::test_the_label_scan_starts_for_any_served_repo` (no `ticket_flow` in the repo YAML).
  - Edit the tests that assert the `staged` default (`test_config_skill_flow.py` l.44, l.115).
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Grep each staged key named in the spec's **Config** before removing its field; a key with a staying reader stays. The obsolete-key list is a constant next to the loader.
- [ ] **Step 4: Run** the config, intake, assigned, main-skillflow tests and the boundary test (intake's `workspace.workspace` reach goes from `STILL_REACHED`) → PASS.
- [ ] **Step 5: Commit** `feat(config): every repo is served on the skill flow; staged keys are named obsolete`.

### Task 4: Telegram keeps only what the skill flow uses

**Files:**
- Modify: `integrations/telegram/command_handler.py`, `intent_parser.py`, `integrations/telegram/handlers/status.py` (or wherever `_summary_text`/`status_buttons` live), `orchestrator/tg_uk/*` (new strings), `main.py` (the `CommandHandler(...)` call: no `active_workspaces_fn`, no recent-completions; the poll listener fed by the label scan only)
- Test: `tests/unit/test_command_handler.py`, `test_handler_status.py`, `test_intent_parser.py`, `test_commands_language.py`, `tests/integration/test_manual_mode_flow.py`

**Interfaces:**
- Produces: `CommandHandler(...)` without `active_workspaces_fn` and the staged collaborators; a constant `GONE_INTENTS = ("approve", "reject", "retry", "provide_input", "reviewed", "unanswered")` whose dispatch answers `tr("This command was for the old pipeline and is gone; use the ticket's own message.")`.

- [ ] **Step 1: Failing tests**
  - `test_command_handler.py::test_a_gone_command_gets_its_answer` parametrized over the six intents and over the fixed form `retry ACME-1`: the reply is the gone text; nothing else is called.
  - `test_handler_status.py::test_status_has_no_workspace_lines_and_no_staged_buttons`: summary has mode, uptime, "Last Jira poll", the runs block; no "Active (", no "Recent"; markup has no Retry/Skip.
  - `test_handler_status.py::test_status_key_shows_the_run`.
  - `test_intent_parser.py::test_prompt_lists_only_the_staying_intents`.
  - `test_command_handler.py::test_a_reply_to_an_unknown_message_goes_to_the_parser`.
  - Ukrainian: `test_commands_language.py` gets the gone text in Ukrainian.
  - Boundary test: drop the `command_handler` entry.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Cut** the workspace paths, `ApprovalHandler`, `_pipeline_reply`, `_ticket_callback`'s staged callbacks, `/unanswered`, gradle button, per-workspace language; rewrite the LLM context to the runs counts.
- [ ] **Step 4: Run** the Telegram tests, `tests/integration/test_manual_mode_flow.py`, boundary test → PASS.
- [ ] **Step 5: Commit** `refactor(telegram): only the skill flow's commands stay; gone commands say so`.

### Task 5: The dashboard opens on Tickets

**Files:**
- Create: `dashboard/daemon_api.py` — `build_daemon_routes(mode_handler, runs: Callable[[], list[SkillRun]]) -> list[Route]` serving `POST/GET /api/daemon/mode` (body and answers as `actions.py` today) and `GET /api/daemon/status` → `{"mode", "active": count in QUEUE_STATES, "blocked": count in PARKED_STATES}`; a read-only `GET /api/projects` → `[{"id", "name"}]` in config order, if no existing route gives that.
- Modify: `dashboard/web.py` (drop the workspace scan, `get_workspaces`, `get_workspace_report`, `Stage`, `build_action_routes`; mount `daemon_api`), `dashboard/static/index.html` (no Board nav, title "Tickets", Event Log filter types), `app.js` (routing; toolbar with "+ New Project" on Tickets, Event Log, Settings; sidebar projects from `/api/projects`), `runs.js` (switch panel, health strip, empty state "+ New Project", moved from `board.js`), `actions.js` (keep `setMode`, `showConfirmDialog` only), `main.py` (pass mode handler and the skill store to the dashboard)
- Test: `tests/unit/test_dashboard_web.py`, new `tests/unit/test_dashboard_daemon_api.py`, `tests/js/app-routing.test.mjs` (new, or the existing app test file), `tests/js/runs.test.mjs`

- [ ] **Step 1: Failing tests**
  - `test_dashboard_daemon_api.py::test_status_counts_runs` (2 queued + 1 running → active 3; 1 waiting + 1 stopped → blocked 2; pr_open not counted), `::test_mode_get_and_set_round_trip`, `::test_projects_in_config_order`.
  - `test_dashboard_web.py::test_no_workspace_routes` (`/api/workspaces` → 404).
  - JS: `routeOf('')`, `routeOf('#/board')`, `routeOf('#/comparison')`, `routeOf('#/ticket/ACME-1')` → `'tickets'` (export the routing function from `app.js` or a small `routes.js` to test it); `runs.js` draws the switch panel and the health strip.
  - Boundary test: drop the `dashboard.web` entry.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement**; move the Board's switch-panel and health-strip code into `runs.js` (or a shared module both used), do not rewrite it.
- [ ] **Step 4: Run** dashboard unit tests and the JS files → PASS; look at the page once in headless Chrome (memory: dashboard preview recipe) on a DB copy.
- [ ] **Step 5: Commit** `feat(dashboard): Tickets is the home; the Board, the detail and the Comparison leave`.

### Task 6: The daemon starts without the Orchestrator

**Files:**
- Modify: `main.py` — remove `WorkspaceManager`, `AgentRuntime`, `Orchestrator`, `load_workflow`, `configure_summarizer`, `TicketAnnouncer`, `ClaudeAdapter`'s agent use (keep it for the intent parser), `workspace_resumed` emit, and every `orchestrator.set_*`/`get_*` call; switches, mode handler, the build slot, `Projects` and `DaemonLoop` are wired directly.
- Test: `tests/unit/test_main*.py`, the boundary test

- [ ] **Step 1: Failing test** — boundary test with the `main` entry emptied and `STAGED_MEMBERS` emptied; `test_main_skillflow.py::test_daemon_starts_with_no_orchestrator` asserting `main` never imports `orchestrator.orchestrator` (patch `sys.modules` guard or check `"orchestrator.orchestrator" not in sys.modules` after a scratch start the existing tests already perform).
- [ ] **Step 2: Run, see it fail.**
- [ ] **Step 3: Rewire.**
- [ ] **Step 4: Run** `tests/unit/test_main*.py tests/unit/test_staged_boundary.py` → PASS (known host failures aside).
- [ ] **Step 5: Commit** `refactor(main): the daemon starts with no staged object`.

### Task 7: Delete the staged code

**Files:**
- Delete: every module in GOING_PACKAGES/GOING_MODULES, `config/resource_registry.py`, `integrations/telegram/handlers/analyze.py` (if its only importer is gone), `health/validators.py`'s `check_git_identity`/`read_git_identity`, `scripts/pipeline_stats.py`, `agents/` (after moving `project-setup-agent.md` to `prompts/project-setup-agent.md` and fixing `tests/unit/test_setup_agent_skeletons.py`, `.claude/commands/{add,list,remove}-project.md`), `workflows/`, `tasks/`, `checklists/`, `data/coding-standards.md`, `dashboard/static/js/{board,detail,ticket-actions,comparison,reports}.js`, `tests/e2e/`, `tests/integration/test_e2e_dry_run.py`, `tests/js/ticket-actions.test.mjs`, every unit test whose imports are only deleted modules, `tests/unit/test_staged_boundary.py`
- Modify: `orchestrator/reviewer/db.py` — append migration `"DROP INDEX IF EXISTS comparisons_ticket; DROP INDEX IF EXISTS comparisons_run; DROP TABLE IF EXISTS comparisons"`
- Create: `tests/unit/test_imports.py`
- Test: `tests/unit/test_imports.py`, `tests/unit/test_reviewer_store.py`

- [ ] **Step 1: Failing tests**
  - `test_imports.py::test_every_module_imports`: walk `config`, `dashboard`, `health`, `integrations`, `orchestrator`, `scripts` and `main.py`; `importlib.import_module` each; collect failures; assert none. Also `::test_no_module_names_a_deleted_one`: an AST scan finds no import of `orchestrator.pipeline`, `workspace`, or any formerly GOING name (list kept in the test).
  - `test_reviewer_store.py::test_migrations_applied` count 10 (deploy 2 adds no migration), `::test_the_comparisons_table_is_gone`, `::test_the_other_tables_stay` (skill_runs, skill_skips, assigned_tickets keep their rows across the migration).
- [ ] **Step 2: Run** — `test_no_module_names_a_deleted_one` passes already (Tasks 1–6), the migration tests fail.
- [ ] **Step 3: Delete**; for every deleted unit test, `grep` that no kept test imports from it; any helper a kept module still uses moves next to its user.
- [ ] **Step 4: Run the whole suite** (`tests/unit tests/integration`, JS files) → green apart from the known failures.
- [ ] **Step 5: Commit** `chore: delete the staged flow, its comparison and its agents`.

### Task 8: Config examples, docs and repo files

**Files:**
- Modify: `config-live.example/global.yaml`, `config-live.example/**/repos/example-repo.yaml`, `tests/fixtures/config/global.yaml` (staged keys and the `ticket_flow` comment), `CLAUDE.md` §5 (rewritten per the spec), `scripts/pre-commit` (`TRACKED_DIRS`), `scripts/deploy.sh` (workspaces dir only if a staying reader needs it), `deploy/environment.template`, `README.md`, `docs/README.md`, `docs/dashboard.md`, `docs/telegram.md`, `docs/skill-flow.md`, `docs/setup-guide.md`, `docs/troubleshooting.md`, `docs/labels.md`, `deploy/README.md`, `docs/features/index.md`, `docs/features/project-setup-agent.md` (path), `prompts/project-setup-agent.md` (the staged parts the spec's **Moved** names: the flow question, the staged templates, "step 31 on the staged flow")
- Delete: the staged docs the spec lists under **What goes → Docs**
- Test: `tests/unit/test_tracker_config_loader.py` (fixtures still load with no obsolete key), a link check: `grep -rn` for links to deleted docs returns nothing

- [ ] **Step 1: Failing test** — `test_tracker_config_loader.py::test_the_example_config_has_no_obsolete_key`: loading `config-live.example` yields an empty `obsolete_keys`.
- [ ] **Step 2: Run, see it fail.**
- [ ] **Step 3: Edit** examples, fixtures, docs and files; `grep -rnE '\]\((\.\./)*(docs/)?(agent-contracts|architecture|prd|legacy|features/(agent-|orchestrator|scope-guard|qa-pipeline|tool-sandbox|workspace-isolation|telegram-notifications|per-ticket|pr-comment))' --include=*.md .` → nothing.
- [ ] **Step 4: Run** the config tests → PASS; the whole suite once more.
- [ ] **Step 5: Commit** `docs: one flow; the staged docs leave and the rest say so`.

### Task 9: Rebase onto deploy 2 and check on a scratch daemon

Runs only after deploy 2 is merged into master.

- [ ] **Step 1:** `git rebase master`; resolve `main.py`, `web.py`, `app.js`, `index.html`, `test_staged_boundary.py` (deleted here), `db.py` (deploy 2 adds no migration; ours stays 10), `agents/project-setup-agent.md` (deploy 2's edit applied to the moved file). Delete the `# STAGED:` line and its argument in `main.py` and the restart check's staged input; drop `ticket_flow: skill` from deploy 2's YAML builder and its test if that is a one-line change, and tell the other session.
- [ ] **Step 2:** The whole suite → green apart from the known failures.
- [ ] **Step 3:** Scratch daemon: copy `reviewer.db`, `events.db` and `config-live/` to the scratchpad, start `main.py --config <copy>` on another dashboard port with Telegram off, read its log (the obsolete-keys line, the repo served on skill, no traceback), open the dashboard in headless Chrome (Tickets with switch panel, health strip, "+ New Project"; sidebar projects; `#/board` → Tickets).
- [ ] **Step 4: Commit** any fix with its test; message the other session; the merge waits for the operator's word. The deploy itself copies `reviewer.db` to `reviewer.db.bak-<date>` before the restart (the spec's rollback).
