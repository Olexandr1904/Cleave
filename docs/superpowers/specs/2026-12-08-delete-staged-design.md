# Deleting the staged flow — Design

Status: approved by the operator on 2026-12-08; the builder's check of that day is worked in.

Deploy 3 of project 5 of `2026-12-01-skill-flow-replaces-staged-design.md` ("Removal of the staged flow"):

1. Untangling: done (`2026-12-07-untangle-daemon-from-staged-design.md`).
2. The dashboard's project wizard on the skill flow (`2026-12-08-project-wizard-on-skill-flow-design.md`),
   built by another session at the same time as this one. It merges first.
3. **Deletion of the staged flow** (this document).

## Intent and the why

On 2026-12-01 the operator decided that the skill flow replaces the staged flow entirely. Since 2026-12-07
every live repo is on `ticket_flow: skill`. Nothing calls the staged flow any more, but its code is still
there:

- about eleven thousand lines of Python and one and a half thousand lines of agent prompts;
- the Board, the ticket detail and the Comparison in the dashboard;
- half the Telegram commands;
- half the test suite.

Every change to the skill flow still has to step around it. The untangling deploy left the daemon's shell
standing without it, and the wizard deploy takes away its last user outside the flow itself. This deploy
removes what is left, so that Cleave is one flow: a ticket is taken, a skill session works it, a PR comes out.

## Goals

- **G1. No staged code.** Every module on `tests/unit/test_staged_boundary.py`'s GOING lists is gone, with:
  - the agent prompts, the workflow, the tasks and the checklists;
  - the comparison;
  - the dashboard JS of the Board, the detail and the Comparison;
  - the tests of all of them.

  Nothing that stays imports or calls any of them.
- **G2. The skill flow works exactly as before.** Runs, replies, approvals, the To do column, the reviewer and
  the wizard behave as on the day before the deploy, apart from the staged-only surfaces this document removes.
- **G3. The daemon starts on today's live config unchanged.** No config edit has to happen together with
  the deploy.
- **G4. The dashboard opens on Tickets.** What the Board hosted and the skill flow needs moves there:
  - the tickets switch panel;
  - the credential health strip;
  - "+ New Project".

## Non-goals

- Removing the workspace directories on disk: about 50 GB in 15 ticket dirs under
  `<workspaces.base_dir>/<project>/<repo>/tickets/`. Cleave stops reading them. The operator removes them, or
  asks for it separately. The deploy deletes no file outside the repo.
- Rewriting the history in `events.db`. Staged event rows stay and are shown in the Event Log as any other row.
- Renaming the skill flow's own names (`skill_runs`, `sk_` callbacks, `SkillRepo`, `skillflow/`).
- Removing `ClaudeAdapter` or the free-text intent parser: they stay for the Telegram commands that stay.
- Serving a new repo without a restart (named in the wizard's design as a later project).
- Making `claude_code_adapter.py` smaller than the removal makes it. Its `TOOL_MAP` stays if a staying
  reader uses it.

## Anti-goals

- A run, a reviewer job or a post cut or broken by the deploy, other than by the restart itself.
- A skill-flow behaviour that changes because a shared helper lost a staged branch the skill flow also went
  through. Each removed branch is either staged-only or both-only, and the tests that stay prove the rest.
- A daemon that refuses to start because the live YAML still carries a staged key.
- A Telegram command that used to work and now answers nothing. A removed command gets a plain answer
  saying it is gone.

## Constraints

- **The repo is public.** No colleagues' logins, company repos, ticket keys, real Jira ids or local paths go
  into a commit, this document included.
- **The seam with deploy 2.** Agreed with the session building it on 2026-12-08:
  - Deploy 2 removes these itself: `dashboard/atlas_runner.py`, `dashboard/setup_workspace.py`,
    `_production_atlas_fn`, the `atlas_fn=`/`rescan=` arguments, `rescan_now` and its call of `poll_added`,
    `redact_to_input_md`, and the wizard's polling of `/api/workspaces`.
  - This deletion must keep:
    - the wizard's own files: what deploy 2 leaves of them (`project_create_payload.py`, `env_writer.py`,
      `telegram_language.py`, `project-wizard.js`) and what it adds (`orchestrator/setup/`,
      `dashboard/setup_api.py`, `setup_validate.py`, `daemon_restart.py`,
      `integrations/config/setup_files.py`, `scripts/setup_draft_check.py`);
    - the routes `/api/projects/*` (`create` becomes `setup` in deploy 2);
    - `/api/daemon/status` under its path;
    - `health/validators.py`'s `check_jira/trello/github/gitlab`;
    - `integrations/config/config_tools.py` and `setup_cli.py`;
    - `plugins/cleave/skills/fix-this/environment.example.md`;
    - `orchestrator/reviewer/clone.py` and `skillflow/checkout.py`.
  - In shared files each side edits only its own blocks. In `main.py`, deploy 2 marks one line
    `# STAGED: goes with the staged flow's deletion`, which feeds the restart check with the running staged
    stages. On the rebase that line and its argument go.
  - This branch rebases onto deploy 2 before its merge. Neither side merges without telling the other and
    without the operator's word.
- **One deploy:** the merge, then a restart at once. The dashboard's static JS is read from disk on every
  request, while its Python is the code loaded at the start.
- **Test runs:**
  - Python runs with `.venv/bin/python -m pytest -q -p no:cacheprovider` from the main checkout's venv.
  - JS runs with `node --test` and explicit files.
  - The failures already known on master stay as they are: the four that only fail on this host, and one
    JQL test.

## Approaches

1. **One branch, one deploy (chosen by the operator on 2026-12-08).** Everything in **What goes** leaves
   together, the comparison included. The staged code is already unreachable, so the risk is a staying
   module that still uses something that leaves, and the test suite and an import check across every
   module catch that. One review, one restart.
2. *Two deploys, the comparison first:* a smaller first diff, but a second rebase onto deploy 2's merge and a
   second restart, for code that nothing runs.
3. *Leave the code, cut the wiring:* the cheapest diff. But dead code keeps its tests, its docs and its
   weight on every later change, and that weight is the reason for the project.

## The operator's decisions (2026-12-08)

1. **Dashboard.**
   - The Board, the ticket detail and the Comparison views leave.
   - Tickets becomes the default view, under `#/tickets` and with no hash.
   - The tickets switch panel, the credential health strip and "+ New Project" move to Tickets.
   - The sidebar's project list is built from the loaded config, not from workspaces.
2. **The Auto/Manual toggle stays**, because auto makes skill runs unattended.
   - `/api/daemon/mode` and `/api/daemon/status` keep their paths and move out of `dashboard/actions.py`,
     which leaves.
   - `/api/daemon/status` stops reading workspaces (see **Dashboard**).
3. **Telegram.**
   - Stays: `status`, `analyze`, `set_mode`, the switch commands, every `sk_` callback and the skill
     flow's replies.
   - Goes:
     - the commands `approve`, `reject`, `retry`, `provide_input`, `reviewed` and `unanswered`;
     - the staged buttons, and the replies to escalation and PR-comment messages.
   - `/status` keeps the skill runs block.
4. **The reviewer** loses "the pipeline's own PRs" and "held by a comparison".
5. **Config.**
   - `ticket_flow` no longer chooses anything: every repo is served on the skill flow.
   - Obsolete keys are tolerated, with one startup log line (see **Config**).
6. **Docs.** The docs only about staged are deleted; the history stays in git. Mixed docs are edited.
7. **Order.** One branch, merged after the wizard. The comparison goes whole, with its table.

And one call of this document, from an answer that did not settle it: **the workspace directories stay on
disk** (see **Non-goals**). Deleting 50 GB cannot be undone, so it waits for the operator's own word.

## What goes

**Python.**
- Everything on `test_staged_boundary.py`'s GOING_PACKAGES and GOING_MODULES:
  - `orchestrator/pipeline/`, `workspace/`;
  - the 23 staged `orchestrator/*.py` modules, `orchestrator/tg_uk/pipeline.py`;
  - `dashboard/actions.py`, `integrations/telegram/handlers/approval.py`;
  - the comparison: `skillflow/{board, compare_models, compare_messages, compare_store, keeper, sides,
    verdict}.py` and `dashboard/comparisons_api.py`.
- Other staged-only modules:
  - `config/resource_registry.py`;
  - `integrations/telegram/handlers/analyze.py`, if its only importer is the staged ingest;
  - `health/validators.py`'s `check_git_identity`/`read_git_identity`, whose only caller is the tool
    sandbox;
  - `scripts/pipeline_stats.py`.
- Deploy 2 named these "left for the deletion":
  - the agents' runtime, the tool sandbox and its config-tool handlers;
  - `AdminWorkspace`;
  - the Board's setup cards;
  - the staged line of the restart route's "what is live" check.

**Prompts and data.**
- `agents/` except `project-setup-agent.md`, which moves (see **Moved**);
- `workflows/`, `tasks/`, `checklists/`, `data/coding-standards.md`.

**Dashboard JS.** `board.js`, `detail.js`, `ticket-actions.js`, `comparison.js` and `reports.js`. Also the
staged calls in `actions.js`; `setMode` and `showConfirmDialog` stay, in whichever file the builder finds
right.

**Tests.**
- `tests/e2e/` whole: every test drives the Board.
- `tests/integration/test_e2e_dry_run.py`, `tests/js/ticket-actions.test.mjs`.
- Every unit test of going code: about 80 files, listed by the recon of 2026-12-08.
- `test_staged_boundary.py` itself, once its lists are empty: it has nothing left to guard. Its place is
  taken by the import check in **Testing**.

**Data.** The `comparisons` table and its two indexes are dropped by a new migration in
`orchestrator/reviewer/db.py`.

**Docs.**
- `docs/agent-contracts.md`, `architecture.md`, `architecture-v2.md`, `implementation-plan-v2.md`,
  `prd.md`, `project-brief.md`, `cleanup-plan.md`, `multi-stack-readiness.md`;
- `docs/legacy/`, `docs/decisions/2026-04-08-architecture-decisions.md`;
- the staged feature docs in `docs/features/` (agent-permissions, agent-system, orchestrator,
  pr-comment-responder, qa-pipeline, scope-guard, tool-sandbox, workspace-isolation, telegram-notifications,
  per-ticket-model-selection) and their lines in `features/index.md`;
- `agents/README.md`;
- the root `Cleave-agent-tooling-findings-2026-08-27.md`.

## Moved

`agents/project-setup-agent.md` moves out of `agents/` (`agents/` itself leaves). The builder picks the new
place: next to the other prompts Cleave keeps, or under `.claude/`. These move with it:
- the skeleton test's path in `tests/unit/test_setup_agent_skeletons.py`;
- the three pointers in `.claude/commands/{add,list,remove}-project.md`;
- `docs/features/project-setup-agent.md`.

The `<!-- skeleton: skill-github/gitlab -->` markers stay as they are. The prompt's staged parts go:
- the question "Which flow: `skill` or `staged`?";
- the staged templates;
- "step 31 on the staged flow".

What deploy 2 left in it is the skill flow's.

## What changes

### main.py

- The staged wiring goes, and the daemon's start builds only the shell:
  - `WorkspaceManager`, `AgentRuntime`, `Orchestrator`, `load_workflow`, `configure_summarizer`,
    `TicketAnnouncer`;
  - the comparison objects and the keeper's task, `_staged_active`, `_staged_dir`;
  - `_pipeline_prs`, `compared_tickets`, `set_poll_listener`'s staged feed.
- The shell keeps `DaemonLoop`, the `Projects` registry, the build slot, the skill runner, the label scan,
  the assigned poll, the reviewer, Telegram and the dashboard.
- `_start_skill` and the take paths no longer branch on the flow. A repo is served on the skill flow when it
  is enabled and its `skill_flow` section is valid. A repo whose section is missing or invalid is not served,
  with the reason in the log, as `_skill_off` says today.
- `analyze` goes only through `ManualTake`.

### Skill flow

- **`intake.py`.**
  - `create()` goes: only the staged flow called it, and only for `both`.
  - `take()` loses the "worked by the staged flow" skip and the staged "already active" check. Its own
    "already has a run" check stays.
  - The `skill_skips` rows written by the staged check stay in the table. `has_skip` still holds them: a
    ticket skipped before stays skipped, until the operator takes it explicitly, as today.
  - No backfill is needed. On 2026-12-08 each of the 15 staged ticket directories had either a skip row or a
    skill run, and any run, an ended one included, keeps a ticket out of an unasked take.
  - The "the ticket has Cleave's PR comment" skip stays. It reads the ticket, not the disk, and keeps out a
    staged ticket whose directory was cleaned earlier.
- **`publish.py`.** The compared path goes: the draft PR, parking without tracker writes, the `[skill]` mark.
  Every run is published as a standalone run is today.
- **`models.py`.** `SkillRun.standalone` and `run.facts["staged_branch"]` stop driving any code.
  - Stored rows keep their JSON.
  - The 5 runs from the comparisons still at `pr_open` all have a closed comparison and `released` set.
    After the deploy they are `pr_open` runs like any other: shown, not acted on. Only the `compared` refusal
    goes. No action changes what Close applies to.
  - Whether the field stays in the dataclass, ignored when read, or is dropped while old rows still load, is
    left to the builder.
- **`prompts.py`** loses the "Branch of Cleave's own second attempt" line.
- **`messages.py`** loses its non-standalone branches.
- **`actions.py`** loses the `compared` refusal.
- **`replies.py`** loses the comparison message's replies and taps (`sk_win_*`, `sk_retry`, notes).
- **`runs_board.py`** loses the card fields `compared` and `comparison`, and `runs.js` their drawing.
- **`pr_writes.pr_title`** loses its `mark` parameter, and `pr_creation.py`'s marks go with it.
- **`tg_uk/__init__.py`** stops importing `pipeline`.

### Reviewer

- `BoardRow.pipeline` goes, with what it drives:
  - the address-job block;
  - the reasons "a ticket workspace holds it";
  - the push refusal in `posting.py`;
  - the "pipeline" flag in `reviews_api.py`, `reviews.js` and `reviews-board.js`.
- `held_prs`, `COMPARED_MARKS` and "held by a comparison" go.
- A skill run's PR reaches the reviewer exactly as today, through `SkillRepo.reviewed`.
- **The staged flow's PRs still open.** There were 5 on 2026-12-08. With `pipeline` gone they become the
  operator's own PRs to the reviewer: address jobs on their threads, a push only on the operator's `push`, as
  for any own PR. The operator agreed to this on 2026-12-08: nothing else would answer their threads.

### Dashboard

- **`web.py`.**
  - The staged parts go: the workspace scan, `get_workspaces`, `get_workspace_report`, the `Stage` import,
    the `build_action_routes` block and the `comparisons_api` block.
  - `/api/workspaces*` leave.
- **A small new module** serves `/api/daemon/mode` (unchanged) and `/api/daemon/status`. The status returns:
  - `mode`;
  - `active`: the skill runs in `QUEUE_STATES`;
  - `blocked`: the skill runs in `PARKED_STATES`, which are waiting for the operator.

  The sidebar line keeps its words: "Active: n · Blocked: n".
- **`index.html`.** The Board and Comparison nav links go, and the view title starts as "Tickets". The Event
  Log's type filter lists the types staying code emits:
  - `daemon_started`, `project_loaded`, `switch_changed`, `intent_parsed`;
  - `tg_message_*`, `reviewer_job`, `skill_run_state`, `mode_changed`.

  Rows of other types are still shown when the filter is empty.
- **`app.js`.**
  - Routing: no hash or an unknown one goes to `#/tickets`. `#/board`, `#/comparison` and `#/ticket/...`
    go there too, so old bookmarks land somewhere.
  - `showBoardControls` becomes the toolbar of Tickets, Event Log and Settings, with "+ New Project".
  - `updateProjectSidebar` lists the projects of the loaded config, from an existing route if one gives
    them, otherwise from a small read-only one. A project with no runs is listed.
- **`runs.js`.** The Tickets view gains:
  - the tickets switch panel, as Reviews has its own;
  - the credential health strip.

  Both reuse the Board's code for them, moved, not rewritten. The empty state of Tickets offers
  "+ New Project" as the Board's did.

### Telegram

- **`command_handler.py`.**
  - `active_workspaces_fn` and every workspace path go: the context for the LLM, the approve, reject,
    reviewed, retry and provide_input handlers, `_pipeline_reply`/`_replied_workspace`, `_ticket_callback`,
    `/unanswered`, and the per-workspace language.
  - The removed intents and the `retry KEY` fixed form get one plain answer: "This command was for the old
    pipeline and is gone; use the ticket's own message." The builder words it like the existing answers and
    adds the Ukrainian line.
- **`/status`.**
  - It keeps the mode, the uptime, the "Last Jira poll" (fed by the label scan, which now always runs when a
    repo is served), and the skill runs block.
  - The "Active" and "Recent" workspace lines and the staged buttons (Retry / From stage… / Skip) go.
  - `/status KEY` shows the run.
- **`intent_parser.py`.**
  - The prompt lists the intents that stay (`status`, `analyze`, `set_mode`, `unknown`).
  - The context lines are about runs, not "Active workspaces / Awaiting approval / Blocked / Deferred".
  - What the context holds is left to the builder: at most the runs block's counts.
- **A reply to an old staged message** (escalation, PR comment) goes to the parser like any other text. No
  record of those message ids is kept, and the messages are weeks old.
- **`ModeHandler` stays:** the skill runner reads the mode through it. The wizard's design lists "the mode
  handler" as left for the deletion. That line meant its staged users, and the other session is told.
- **Gone with the staged flow:** `ApprovalHandler`, `tg_format`'s staged helpers (any helper a staying
  module still uses stays), `escalation_view`, and the gradle "Clear cache & retry" button.

### Config

- **`RepoConfig.ticket_flow`** leaves the dataclass.
- **The loader:**
  - `ticket_flow: skill` is read silently.
  - `staged` or `both` loads too, with one warning at the start: "ticket_flow is obsolete; the repo is
    served on the skill flow".
  - Any other value is still an error.
  - The skill-flow section is validated for every enabled repo. A repo without one is loaded but not served,
    as a `staged` repo was, with the reason in the log.
  - The `both`-only GitHub check goes.
- **Staged-only keys** are parsed into nothing and named once in the same startup log line, so the operator
  can remove them:
  - `workspaces.max_age_days`, `max_workspace_size_gb`;
  - `defaults.max_iterations`, `max_parallel_tickets`, `pr_comment_fetch_delay_minutes`;
  - `agent_budget`, `agent_budget_overrides`;
  - `failure_summarizer`, `dashboard.terminal_command`, the global `os`;
  - `pr_description_template`, `vcs.skip_pre_push_hook`, `helpers`, `architecture.rules_file`;
  - `operator.*` if no staying code reads it.

  The list is a starting point. The rule: a key goes when a grep finds no staying reader once the deletion is
  done. That covers the repo-level staged keys too (quality gates, protected files, branch prefix, merge
  method, commit author, in-review status) when nothing that stays reads them. A key the skill flow, the
  reviewer or deploy 2's wizard reads stays. Deploy 2's files are changed only after telling its session.
  A key a staying reader still uses stays. The recon names `pipeline.mode`, `workspaces.base_dir` and
  `min_free_disk_gb`, the build keys, `parallelism.max_concurrent_tickets`, `claude.api_key` and
  `intent_parser.timeout_seconds`; the builder checks each with a grep before removing anything.
- **Examples and fixtures:** `config-live.example/` and `tests/fixtures/config/` lose the staged keys and the
  `ticket_flow` comment.
- **Live config:** `config-live/` (git-ignored, on the host) is not edited by this deploy. Its obsolete keys
  produce the log line.

### Repo files

- `CLAUDE.md` §5 "Pipeline Agent Permissions" is rewritten for what is left:
  - `.claude/settings.json` governs `claude` run in this checkout (`/add-project`, a person);
  - the skill and reviewer sessions pass their own `--settings`;
  - "Adding new agents" goes.

  The deny list stays as it is.
- `scripts/pre-commit`'s `TRACKED_DIRS` loses `agents/`, `workflows/`, `tasks/` and `checklists/`.
- `scripts/deploy.sh` keeps creating `workspaces.base_dir` only if a staying reader needs the directory.
- `deploy/environment.template` loses the agents' Bash timeout line.
- **Mixed docs edited:**
  - `README.md`, `docs/README.md`;
  - `docs/dashboard.md`: Board, card actions, detail, Take Control, and the wizard's place;
  - `docs/telegram.md`: free-text commands, inline buttons, replies, manual vs auto;
  - `docs/skill-flow.md`: "The comparison" goes, "Moving a repo between the flows" goes, `ticket_flow` is
    described as obsolete;
  - `docs/setup-guide.md`, `docs/troubleshooting.md`, `docs/labels.md`, `deploy/README.md`.

## Deploy

1. Deploy 2 is merged and live.
2. This branch is rebased onto it. The parts deploy 2 kept for this deletion now go, and the suite is green.
3. The other session is told, and the operator gives the word.
4. The branch is fast-forwarded into master, and the daemon restarted at once.
5. Checks after the restart:
   - the daemon log shows the start, the obsolete-keys line, and no traceback;
   - the dashboard opens on Tickets with the switch panel, the health strip and "+ New Project";
   - the To do column and the runs are listed;
   - `/status` in Telegram answers with the runs block;
   - the reviewer's next cycle runs.

Before the restart, `reviewer.db` is copied next to itself (`reviewer.db.bak-<date>`).

Rollback: master goes back to the previous commit, the copy is put back, and the daemon restarts. The
previous code needs the `comparisons` table and the old `user_version`, and only the copy gives both back.
Runs made between the deploy and the rollback are lost with it, so the rollback is for the first hour.

## Testing

- **The suite** (unit, integration, JS) is green apart from the failures already known on master. Mixed tests
  are edited, not deleted:
  - unit: `test_command_handler`, `test_main_skillflow`, `test_main_reviewer`, `test_skillflow_replies`,
    `test_skillflow_intake`, `test_skillflow_actions`, `test_dashboard_runs`, `test_dashboard_web`,
    `test_handler_status`, `test_skillflow_runs_board`, `test_commands_language`, `test_intent_parser`,
    `test_config_skill_flow`, `test_setup_agent_skeletons`;
  - integration: `test_project_create_flow`, `test_manual_mode_flow`.
- **The import check** replaces the boundary test: one test imports every Python module under the repo's
  packages and fails on an `ImportError`. It catches a staying module that still names a deleted one.
- **New tests**, each written to fail first:
  - the loader takes `ticket_flow: staged`/`both`/`skill` and an obsolete key, and logs the line;
  - a repo without a skill-flow section is not served;
  - `/api/daemon/status` counts runs;
  - the projects in the sidebar come from config;
  - a removed Telegram command gets its answer;
  - a stored run with `standalone: false` at `pr_open` loads and is drawn like any `pr_open` run;
  - the new migration drops `comparisons` and leaves the other tables.
- **JS:** routing of no hash and of the old hashes to Tickets; the switch panel and the health strip on Tickets.
- **Before the merge:** a scratch daemon on a copy of the live config and of the databases starts and serves
  the live repo, and the dashboard is looked at in headless Chrome.

## Left to the builder

- The order of the work: remove leaf modules first and keep the suite runnable after each step, or remove all
  at once and repair.
- Where `project-setup-agent.md` goes.
- Where `setMode`/`showConfirmDialog` live.
- The route the sidebar's projects come from.
- Whether `SkillRun.standalone` stays in the dataclass.
- The exact texts of the removed-command answer and of the obsolete-keys line, in English and Ukrainian.
- The context the intent parser gets.
- Any staged helper found on the way that a staying module still uses: it stays, or moves next to its user.
