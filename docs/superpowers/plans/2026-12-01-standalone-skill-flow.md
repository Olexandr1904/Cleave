# Standalone Skill Flow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A repo on `ticket_flow: skill` gets its tickets worked by the skill flow alone: no workspace, no comparison, an ordinary PR and the tracker writes, on GitHub or GitLab.

**Architecture:** The skill flow gets its own way in. `SkillIntake.take` is the one entrance (fetch the ticket's files, store the run, move the ticket to in progress); a label scan and the Telegram "analyze" intent both call it. A run made this way is `standalone`: its push step opens a ready PR without a mark and makes the tracker writes itself. The staged flow is left working and only learns to keep its hands off such repos and tickets.

**Tech Stack:** Python 3.12, asyncio, SQLite (`reviewer.db`, autocommit), pytest with the existing rigs in `tests/unit/skillflow_rig.py`, httpx fakes for the forge adapters.

**Spec:** `docs/superpowers/specs/2026-12-01-skill-flow-replaces-staged-design.md`, Part 2. Read it before any task: it holds the reasons and the anti-goals.

## Global Constraints

- The repo is public. No real ticket key, company or repo name, login or local path in code, tests, docs or commit messages. Fixtures use `acme/app`, `ACME-1`, `octo`.
- Every task starts with a failing test, seen failing for the reason the step names, before any production code.
- `ticket_flow: both` keeps every behaviour it has today. A run stored before this work has `standalone` false and publishes as today.
- The forge token lives only in the environment of the two network git calls: never in a URL, in `.git/config` or in the session's environment. Only `https` forge URLs.
- Telegram text goes through `tr()` / `N_()`; each new English line gets its Ukrainian line in `orchestrator/tg_uk/skillflow.py`. The first line of a message says whether the operator must act now.
- Nothing written here may make project 5 (deleting the staged flow) more than deletion: new skill-flow code never imports `workspace`, `orchestrator.pipeline`, `orchestrator.ingest` or `orchestrator.orchestrator`. What it needs from them arrives as a callable.
- Run tests as `python -m pytest -q -p no:cacheprovider <file> -k <name>` under a timeout: the suite can hang after its summary line. Before the last task's commit, run all of `tests/unit` and name every failure in the report, also one that fails on the base branch.
- Commit after each task, message `feat(skillflow): …` or `fix(…): …`, in the style of `git log`.

## Review Focus

Failure modes the spec implies and a person would hit; each has its test in the task named.

1. **A ticket attachment whose name is a path** (`../x`, `a/b.png`, an absolute path): it is written inside `attachments/` under its last name component, or skipped; never outside the directory. Task 2.
2. **Two takes of one ticket at the same moment** (the scan and an "analyze", or two "analyze"): one run, the second answer says the ticket already has a run. Task 4.
3. **A Jira search that never says it is done** (a repeated or missing page token): the poll ends, at most 20 pages, and returns what it has. Task 6.
4. **An explicit take refused because of an earlier run**: the reason names that run's state (`already has a run (pr_open)`), so the operator knows what holds the ticket. Task 4.
5. **A GitLab project in nested groups, a trailing slash or `.git` in the configured URL, credentials inside `git.clone_url`**: the clone URL is built right, and a URL that holds credentials or another host is refused at load. Task 8.

---

## File Structure

| File | Responsibility | Tasks |
|---|---|---|
| `config/schemas.py`, `config/config_loader.py` | `ticket_flow: skill`, its validation | 1, 8 |
| `config/skill_forge.py` (new) | The skill checkout's clone URL and git auth user for a repo's forge | 8 |
| `orchestrator/ticket_sync.py` | Writing a ticket's files into a directory | 2 |
| `orchestrator/reviewer/db.py`, `orchestrator/skillflow/store.py`, `orchestrator/skillflow/models.py` | The skip table, `standalone`, `tracker_tried`, `QUEUE_STATES` | 3 |
| `orchestrator/skillflow/intake.py` | The entrance, `take` | 4 |
| `orchestrator/skillflow/scan.py` (new) | The label scan | 5 |
| `orchestrator/skillflow/manual.py` (new) | The explicit take by ticket key | 7 |
| `integrations/jira/jira_adapter.py` | A poll that reads every page | 6 |
| `orchestrator/ingest.py`, `orchestrator/orchestrator.py` | The staged flow keeping off `skill` repos and standalone tickets | 6 |
| `integrations/base/vcs.py`, `integrations/gitlab/gitlab_adapter.py` | `open_prs_for_key` on the interface | 8 |
| `orchestrator/reviewer/clone.py`, `orchestrator/skillflow/checkout.py` | Git auth for any `https` forge host | 8 |
| `orchestrator/pr_creation.py` | Title limit 255, a title with no mark | 10 |
| `orchestrator/skillflow/messages.py`, `orchestrator/tg_uk/skillflow.py` | A standalone run's messages | 9 |
| `orchestrator/skillflow/prompts.py`, `publish.py`, `runner.py` | A standalone run's prompt and publish | 10 |
| `main.py` | Wiring | 11 |
| `docs/skill-flow.md`, `deploy/README.md` | The operator's documentation | 12 |

---

### Task 1: `ticket_flow: skill` in the config

**Files:**
- Modify: `config/config_loader.py` (`_parse_skill_flow`), `config/schemas.py:520` (comment)
- Test: `tests/unit/test_config_skill_flow.py`

**Interfaces:**
- Produces: `RepoConfig.ticket_flow` may be `"skill"`. Its `skill_flow` section is validated exactly as for `"both"`.

- [ ] **Step 1: Write the failing tests**

In `test_config_skill_flow.py`: remove `({"ticket_flow": "skill"}, "ticket_flow")` from the refused cases and add

```python
def test_skill_is_a_flow_of_its_own(tmp_path):
    repo = load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": VALID})
    assert repo.ticket_flow == "skill" and repo.skill_flow.bug_skill == VALID["bug_skill"]

@pytest.mark.parametrize("data, field_name", [
    ({"ticket_flow": "skill", "skill_flow": None}, "skill_flow"),
    ({"ticket_flow": "skill", "skill_flow": {**VALID, "notes_dir": "notes"}}, "skill_flow.notes_dir"),
    ({"ticket_flow": "neither"}, "ticket_flow"),
])
def test_skill_is_validated_like_both(tmp_path, data, field_name):
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, data)
    assert e.value.field == field_name
```

(GitLab on `skill` is Task 8's; `both` on GitLab stays refused, and its existing test stays.)

- [ ] **Step 2: Run them, see them fail** with `ticket_flow must be 'staged' or 'both'`.
- [ ] **Step 3: Implement.** `_parse_skill_flow` accepts `"skill"`; the message becomes `ticket_flow must be 'staged', 'both' or 'skill'`; the section is validated when the flow is `both` or `skill`; the GitHub-only refusal stays for `both` alone; the "needs a skill_flow section" message names the flow given. Update the docstring and the schema comment.
- [ ] **Step 4: Run the file, all pass.**
- [ ] **Step 5: Commit.**

### Task 2: The ticket's files written into any directory

**Files:**
- Modify: `orchestrator/ticket_sync.py`, `orchestrator/ingest.py:95-106` (the parent fetch)
- Test: `tests/unit/test_ticket_sync.py` (create if absent; else add)

**Interfaces:**
- Produces:
  - `async def write_ticket_files(dest: Path, ticket_id: str, tracker: TrackerInterface | None) -> TicketData | None` — writes `ticket.md`, `comments.md`, `history.md`, `attachments/` into `dest` with today's content and today's append-on-rerun behaviour; returns the ticket as fetched, `None` when the tracker is `None` or the ticket could not be fetched.
  - `async def write_parent_file(dest: Path, ticket: TicketData, tracker: TrackerInterface | None) -> None` — writes `parent.md` for the first linked issue of type "is child of" / "parent", as `create_workspace_for_ticket` does inline today.
  - `refetch_ticket_data(workspace, tracker)` keeps its signature and calls `write_ticket_files(workspace.meta_dir, …)`.

- [ ] **Step 1: Write the failing tests**

With a fake tracker (`get_ticket`, `get_comments`, `get_status_history`, `download_attachment`):

```python
async def test_the_files_are_written_into_the_directory(tmp_path): ...
    # ticket.md, comments.md ("# Ticket Comments" + the comment), history.md, attachments/log.txt; returns the ticket
async def test_a_ticket_that_cannot_be_fetched_returns_none_and_writes_no_ticket_md(tmp_path): ...
async def test_the_parent_is_written(tmp_path): ...          # linked_issues=[{"key": "ACME-9", "type": "Parent"}]
@pytest.mark.parametrize("name, kept_as", [("../evil.txt", "evil.txt"), ("a/b.txt", "b.txt"), ("/etc/x.txt", "x.txt")])
async def test_an_attachment_name_never_leaves_the_directory(tmp_path, name, kept_as):
    ...
    assert [p.name for p in (tmp_path / "attachments").iterdir()] == [kept_as]
    assert not (tmp_path.parent / "evil.txt").exists()
async def test_an_attachment_with_no_usable_name_is_skipped(tmp_path): ...   # "..", "", "/"
async def test_refetch_ticket_data_still_fills_the_workspaces_meta(tmp_path): ...
```

- [ ] **Step 2: Run, see them fail** (`write_ticket_files` not defined).
- [ ] **Step 3: Implement.** Move the body of `refetch_ticket_data` into `write_ticket_files`, with `dest` for `workspace.meta_dir`. An attachment is written under `Path(filename).name`; a name that is empty, `.` or `..` after that is skipped with a log line. Move the parent block out of `create_workspace_for_ticket` into `write_parent_file` and call it there.
- [ ] **Step 4: Run the new tests and `tests/unit/test_ingest.py`; all pass.**
- [ ] **Step 5: Commit.**

### Task 3: Skips, and the run's two new fields

**Files:**
- Modify: `orchestrator/reviewer/db.py` (`MIGRATIONS`), `orchestrator/skillflow/store.py`, `orchestrator/skillflow/models.py`
- Test: `tests/unit/test_skillflow_store.py`

**Interfaces:**
- Produces:
  - Table `skill_skips (scope TEXT NOT NULL, ticket_id TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (scope, ticket_id))`, as one new entry at the end of `MIGRATIONS`.
  - `SkillStore.add_skip(scope: str, ticket_id: str, reason: str, now: str) -> None` (a second call for the same ticket keeps the first row); `SkillStore.has_skip(scope: str, ticket_id: str) -> bool`.
  - `SkillRun.standalone: bool = False`, `SkillRun.tracker_tried: bool = False`.
  - `models.QUEUE_STATES = ("queued", "running", "gates", "deferred")`.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_skip_is_kept_once(store):
    store.add_skip("acme/app", "ACME-1", "worked by the staged flow", NOW)
    store.add_skip("acme/app", "ACME-1", "again", LATER)
    assert store.has_skip("acme/app", "ACME-1") and not store.has_skip("acme/app", "ACME-2")
    assert not store.has_skip("acme/web", "ACME-1")

def test_a_run_stored_before_is_not_standalone(store):
    # a row whose data JSON has neither key loads with standalone False and tracker_tried False

def test_a_database_of_the_last_version_gets_the_table(tmp_path):
    # connect() on a db whose user_version is len(MIGRATIONS) - 1 creates skill_skips
```

- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement** the migration, the two store methods (under the store's lock for the write) and the fields.
- [ ] **Step 4: Run `test_skillflow_store.py`; all pass.**
- [ ] **Step 5: Commit.**

### Task 4: The entrance, `SkillIntake.take`

**Files:**
- Modify: `orchestrator/skillflow/intake.py`
- Test: `tests/unit/test_skillflow_intake.py` (a second fixture `standalone_rig`; the existing tests stay untouched)

**Interfaces:**
- Consumes: `write_ticket_files`, `write_parent_file` (Task 2); `add_skip`, `has_skip`, `standalone` (Task 3); `resolve_ticket_model` from `orchestrator/model_resolver.py`.
- Produces:

```python
@dataclass(frozen=True)
class Taken:
    run: SkillRun | None
    reason: str = ""          # why no run was made; "" when one was

class SkillIntake:
    def __init__(self, store, runs_dir, chat_id_for, wake, now=utcnow, *, serves=..., comparisons=None,
                 default_model: Callable[[], str] = lambda: "",
                 staged_dir: Callable[[str, str, str], Path] | None = None,       # (project, repo, ticket) -> its workspace directory
                 staged_active: Callable[[str], bool] = lambda ticket_id: False): ...

    async def take(self, ticket: TicketData, project_id: str, repo_id: str, repo_cfg: RepoConfig,
                   tracker: TrackerInterface, *, explicit: bool) -> Taken: ...
```

Reasons, exact (English, shown through `detail()` in the "analyze" answer):
`no skill runner serves {scope}` · `already has a run ({state})` · `already active` · `skipped: worked by the staged flow` · `ticket not fetched`.

- [ ] **Step 1: Write the failing tests**

`standalone_rig`: a repo config with `ticket_flow="skill"`, a fake tracker that records its calls in order, `staged_dir` pointing under `tmp_path`.

```python
async def test_a_take_stores_a_standalone_run_with_the_tickets_files(standalone_rig):
    taken = await rig.take(issue_type="Bug", explicit=False)
    run = taken.run
    assert (run.state, run.skill, run.standalone, run.scope) == ("queued", "fix-this", True, "acme/app")
    assert run.facts == {"assignee": "Ann", "status": "To Do"}          # no staged_branch
    assert (rig.runs_dir / run.id / "ticket" / "ticket.md").exists()
    assert rig.comparisons.for_run(run.id) is None and rig.woken == 1

async def test_the_ticket_moves_to_in_progress_only_after_the_run_is_stored(standalone_rig):
    # the tracker's transition_ticket("ACME-1", "In Progress") call sees the run already in the store

async def test_a_move_that_fails_keeps_the_run(standalone_rig): ...
async def test_a_ticket_that_cannot_be_fetched_stores_nothing(standalone_rig):
    assert taken == Taken(None, "ticket not fetched") and rig.store.runs_for_ticket("acme/app", "ACME-1") == []
    assert not any(rig.runs_dir.iterdir()) and rig.tracker.transitions == []

async def test_the_model_is_the_labels_else_the_default(standalone_rig): ...
    # labels=["model-<short>"] -> that model; none -> default_model(); an unknown label -> default and the warning comment

@pytest.mark.parametrize("state", ["queued", "pr_open", "dropped", "failed"])
async def test_the_scan_takes_a_ticket_once(standalone_rig, state):
    # a run of the ticket in `state` exists -> Taken(None, f"already has a run ({state})"), nothing stored

@pytest.mark.parametrize("state, taken", [("dropped", True), ("failed", True), ("pr_open", False), ("waiting", False)])
async def test_an_explicit_take_runs_an_ended_ticket_again(standalone_rig, state, taken): ...
    # the refusal's reason is f"already has a run ({state})"

async def test_a_ticket_the_staged_flow_worked_gets_a_skip_and_no_run(standalone_rig):
    rig.staged_dir("acme", "app", "ACME-1").mkdir(parents=True)
    assert (await rig.take(explicit=False)) == Taken(None, "skipped: worked by the staged flow")
    shutil.rmtree(rig.staged_dir("acme", "app", "ACME-1"))
    assert (await rig.take(explicit=False)).run is None                 # the skip holds without the directory
    assert (await rig.take(explicit=True)).run is not None              # an explicit take ignores it

async def test_an_explicit_take_is_refused_while_the_staged_workspace_works(standalone_rig):
    # staged_active returns True -> Taken(None, "already active"); the scan's take never asks staged_active

async def test_two_takes_at_once_make_one_run(standalone_rig):
    a, b = await asyncio.gather(rig.take(explicit=True), rig.take(explicit=True))
    assert sorted(t.run is not None for t in (a, b)) == [False, True]
    assert [t.reason for t in (a, b) if t.run is None] == ["already has a run (queued)"]

async def test_a_repo_no_runner_serves_gets_no_run(standalone_rig): ...   # reason "no skill runner serves acme/app"
```

- [ ] **Step 2: Run, see them fail** (`take` not defined).
- [ ] **Step 3: Implement `take`** in the spec's order (section "The entrance"): refusals → fetch into a staging directory under `runs_dir` → model → store the run → rename → in-progress move → wake. The whole call runs under one `asyncio.Lock` of the intake, so a second take sees the first one's run. The in-progress status is `repo_cfg.tracker.jira.statuses.in_progress` for Jira, `"in_progress"` otherwise. Share the staging/rename/failure handling with `create` rather than copying it.
- [ ] **Step 4: Run `test_skillflow_intake.py`; all pass, the old tests among them.**
- [ ] **Step 5: Commit.**

### Task 5: The label scan

**Files:**
- Create: `orchestrator/skillflow/scan.py`
- Test: `tests/unit/test_skillflow_scan.py`

**Interfaces:**
- Consumes: `SkillIntake.take` (Task 4), `QUEUE_STATES` (Task 3), `filter_tickets` / `route_tickets` / `prioritize_tickets` from `orchestrator/ticket_prioritizer.py`.
- Produces:

```python
class TicketScan:
    def __init__(self, projects: Mapping[str, LoadedProject], tracker_for: Callable[[str], TrackerInterface | None],
                 intake: SkillIntake, store: SkillStore, served: frozenset[str], *,
                 is_running: Callable[[str, str], bool], on_polled: Callable[[], None] = lambda: None,
                 interval_seconds: float = 300.0): ...
    async def cycle(self) -> None: ...                      # one pass over every project; never raises for one project's failure
    async def loop(self, stop: asyncio.Event) -> None: ...  # cycle(), then wait interval_seconds or stop
```

- [ ] **Step 1: Write the failing tests**

```python
async def test_the_scan_takes_the_tickets_of_skill_repos_only(rig): ...     # a second repo on "staged": its ticket is not offered to the intake
async def test_a_project_with_every_skill_repo_paused_is_not_polled(rig): ...
async def test_a_paused_repo_is_left_while_its_neighbour_is_taken(rig): ...
async def test_tickets_are_taken_in_priority_order(rig): ...
async def test_the_scan_stops_at_the_projects_capacity(rig):
    # max_concurrent_tickets=2, one run queued and one running: nothing taken; one of them parked as waiting: one taken
async def test_a_tracker_that_raises_costs_that_project_one_cycle(rig): ...  # the other project's ticket is still taken
async def test_a_take_that_raises_holds_back_only_its_ticket(rig): ...
async def test_the_poll_listener_hears_each_answer(rig): ...
async def test_a_repo_no_runner_serves_is_left(rig): ...                     # scope not in `served`
```

- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement** as the spec's "The label scan", steps 1-5. Trigger and ignore labels are read as `poll_and_create_workspaces` reads them (Jira's or Trello's by the project's provider). Capacity: `len(store.in_states(QUEUE_STATES))` restricted to the project's scopes, counted again after each take that made a run. Log one line per ticket taken (`Skill run queued for ACME-1 (acme/app)`) and nothing for a ticket that already has a run.
- [ ] **Step 4: Run the file; all pass.**
- [ ] **Step 5: Commit.**

### Task 6: The staged flow keeps off; the Jira poll reads every page

**Files:**
- Modify: `orchestrator/ingest.py` (`poll_and_create_workspaces`, `analyze_ticket_ids`), `orchestrator/orchestrator.py` (a setter and the two forwards), `integrations/jira/jira_adapter.py` (`poll_tickets`)
- Test: `tests/unit/test_ingest.py`, the Jira adapter's poll test file

**Interfaces:**
- Produces:
  - `poll_and_create_workspaces(..., skill_worked: Callable[[str, str, str], bool] | None = None)` — `(project_id, repo_id, ticket_id) ->` whether a standalone run of the ticket exists.
  - `Orchestrator.set_skill_worked(fn)`.
  - `JiraAdapter.poll_tickets` returns every page.

- [ ] **Step 1: Write the failing tests**

```python
async def test_the_staged_poll_leaves_a_skill_repos_tickets(...): ...           # repo on "skill": no workspace made
async def test_a_project_with_only_skill_repos_is_not_polled_by_the_staged_flow(...): ...   # tracker.poll_tickets not awaited
async def test_the_staged_poll_skips_a_ticket_a_standalone_run_worked(...): ... # repo back on "staged", skill_worked -> True
async def test_staged_analyze_refuses_a_skill_repos_ticket(...):
    assert result["invalid"] == ["ACME-1: its repo runs the skill flow"]

async def test_the_poll_reads_every_page(adapter):
    # _request answers {"issues": [A], "nextPageToken": "t1"}, then {"issues": [B]}: both returned, the second
    # request's body carries "nextPageToken": "t1"
async def test_a_poll_that_never_ends_stops_after_twenty_pages(adapter): ...     # every answer repeats the same token
```

- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** In the poll: skip the project when none of its repos is on `staged` or `both`; skip a routed ticket whose repo is on `skill`; next to the directory check, skip when `skill_worked` says so. In `analyze_ticket_ids`: the refusal above, after routing. In the Jira poll: follow `nextPageToken` until it is absent, repeats, or 20 pages were read.
- [ ] **Step 4: Run both files; all pass.**
- [ ] **Step 5: Commit.**

### Task 7: The explicit take

**Files:**
- Create: `orchestrator/skillflow/manual.py`
- Test: `tests/unit/test_skillflow_manual.py`

**Interfaces:**
- Consumes: `SkillIntake.take` (Task 4).
- Produces:

```python
class ManualTake:
    def __init__(self, projects: Mapping[str, LoadedProject], trackers: Mapping[str, TrackerInterface],
                 intake: SkillIntake, *, staged: Callable[[list[str]], Awaitable[dict[str, list[str]]]],
                 is_running: Callable[[str, str], bool], paused_globally: Callable[[], bool]): ...
    async def __call__(self, ticket_ids: list[str]) -> dict[str, list[str]]: ...   # {"valid": [...], "invalid": ["KEY: reason", ...]}
```

- [ ] **Step 1: Write the failing tests**

```python
async def test_a_skill_repos_ticket_goes_to_the_entrance_as_explicit(rig):
    assert await rig.take(["ACME-1"]) == {"valid": ["ACME-1"], "invalid": []} and rig.staged_calls == []
async def test_any_other_ticket_goes_to_the_staged_path(rig): ...        # staged called once with the rest, its answer merged in, order kept
async def test_the_entrances_reason_is_the_answers(rig):
    assert (await rig.take(["ACME-1"]))["invalid"] == ["ACME-1: already has a run (pr_open)"]
@pytest.mark.parametrize("globally", [True, False])
async def test_a_pause_refuses_the_take(rig, globally): ...              # the staged path's two messages, word for word
async def test_a_ticket_no_tracker_knows_goes_to_the_staged_path(rig): ...   # it answers "not found in any tracker" as today
```

- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** For each key: the first tracker that returns the ticket; route by the repo's `tracker_label` over the loaded projects (a few lines of its own, not an import from `ingest.py`); a repo on `skill` → pause checks, then `intake.take(..., explicit=True)`; anything else is collected and passed to `staged` in one call.
- [ ] **Step 4: Run the file; all pass.**
- [ ] **Step 5: Commit.**

### Task 8: GitLab under the skill flow

**Files:**
- Create: `config/skill_forge.py`
- Modify: `integrations/base/vcs.py`, `integrations/gitlab/gitlab_adapter.py`, `orchestrator/reviewer/clone.py` (`git_env`), `orchestrator/skillflow/checkout.py`, `config/config_loader.py`
- Test: `tests/unit/test_config_skill_forge.py` (new), `tests/unit/test_gitlab_adapter_mr.py`, `tests/unit/test_reviewer_clone.py`, `tests/unit/test_skillflow_checkout.py`, `tests/unit/test_config_skill_flow.py`

**Interfaces:**
- Produces:
  - `config.skill_forge.clone_target(vcs: VCSConfig, git: GitConfig) -> tuple[str, str]` — `(https clone URL, git auth user)`; raises `ValueError(message)` when none can be had.
    - GitHub: `("https://github.com/<owner>/<repo>.git", "x-access-token")`.
    - GitLab, `project_id` a path: `("<url>/<project_id>.git", "oauth2")`, with the URL's trailing `/` and the path's leading or trailing `/` and trailing `.git` dropped first.
    - GitLab, `project_id` all digits: `git.clone_url` when it is `https`, holds no user or password, and its host is the host of `vcs.gitlab.url`; else `ValueError`.
  - `VCSInterface.open_prs_for_key(key: str) -> list[tuple[int, str, str]]` (abstract): `(number, title, head branch)` of the open PRs whose title or head branch carries the key (`carries_key`).
  - `git_env(token: str, *, user: str = "x-access-token", host: str = "https://github.com/") -> dict[str, str]`.
  - `SkillCheckout(path, url, base_branch, token, timeout=300.0, *, auth_user: str = "x-access-token")`.

- [ ] **Step 1: Write the failing tests**

```python
# test_config_skill_forge.py
@pytest.mark.parametrize("url, project, want", [
    ("https://gitlab.com", "acme/app", "https://gitlab.com/acme/app.git"),
    ("https://git.acme.example/", "/group/sub/app.git/", "https://git.acme.example/group/sub/app.git"),
])
def test_a_gitlab_path_gives_the_clone_url(url, project, want):
    assert clone_target(gitlab(url=url, project_id=project), GitConfig()) == (want, "oauth2")

def test_a_numeric_project_takes_the_configured_clone_url(): ...
@pytest.mark.parametrize("clone_url", ["", "git@gitlab.com:acme/app.git", "http://gitlab.com/acme/app.git",
                                       "https://octo:secret@gitlab.com/acme/app.git", "https://evil.example/acme/app.git"])
def test_a_numeric_project_with_no_usable_clone_url_is_refused(clone_url): ...   # ValueError
def test_github_is_as_before(): ...

# test_config_skill_flow.py
def test_skill_is_allowed_on_gitlab(tmp_path): ...
def test_a_gitlab_repo_with_no_clone_target_stops_the_load(tmp_path): ...   # ConfigError, field "git.clone_url"

# test_reviewer_clone.py
def test_the_header_is_bound_to_the_given_host_and_user():
    env = git_env("tok", user="oauth2", host="https://git.acme.example/")
    assert env["GIT_CONFIG_KEY_1"] == "http.https://git.acme.example/.extraheader"
    assert base64.b64decode(env["GIT_CONFIG_VALUE_1"].split()[-1]) == b"oauth2:tok"
def test_the_default_is_githubs(): ...                                      # today's exact key and user

# test_skillflow_checkout.py
async def test_the_network_calls_authenticate_to_the_checkouts_own_host(...): ...  # url https://git.acme.example/g/app.git, auth_user "oauth2"
async def test_local_calls_carry_no_header(...): ...                                 # already true; pinned for the new host

# test_gitlab_adapter_mr.py
async def test_open_prs_for_key_lists_the_open_merge_requests_that_carry_it(adapter):
    # GET <mr path> state=opened, per_page=100; of "ACME-1: x" / source "feature/ACME-10-y" / source "task/ACME-1-z"
    # the first and third come back as (iid, title, source_branch)
```

- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** `clone_target` as specified. `_parse_skill_flow`: for an enabled repo on `skill`, call it and turn its `ValueError` into a `ConfigError` on `git.clone_url`. `git_env` builds the key from `host`. `SkillCheckout` passes its `auth_user` and the scheme-and-host of its own URL to `git_env`; its callers elsewhere are unchanged. Add the abstract method and the GitLab implementation; `FakeVcs` in the rig already has it.
- [ ] **Step 4: Run the five files and `tests/unit/test_reviewer_*.py`; all pass** (reviewer mode's clone keeps GitHub's defaults).
- [ ] **Step 5: Commit.**

### Task 9: A standalone run's messages

**Files:**
- Modify: `orchestrator/skillflow/messages.py`, `orchestrator/tg_uk/skillflow.py`
- Test: `tests/unit/test_skillflow_messages.py`, the tg_i18n completeness test

**Interfaces:**
- Consumes: `SkillRun.standalone` (Task 3).
- Produces: `result_note`, `no_change_message` and `failed_line` read `run.standalone`; `pr_message(run, gates, *, tracker: list[str] | None = None, reviewed: bool = False)` where `tracker` is `None` for "no tracker", `[]` for "both writes made", else one line per write that was not made (from `tracker_writes_for_pr`, or Task 10's line for writes cut by a restart). Today's callers pass neither argument and get today's text.

Exact English copy for a standalone run (a compared run's copy does not change):

| Message | Line |
|---|---|
| `result_note`, first | `{header} — {outcome}: Cleave publishes it now (commit, gates, PR); nothing to do now` |
| `result_note`, closing | `What the skill needs from a person is in its report (above, and REPORT.md in the notes). Next: the PR message.` |
| `no_change_message`, closing | `A reply resumes the session with what you add.` |
| `failed_line`, second | `The run has ended. Send "analyze {ticket}" to run the ticket again.` |
| `pr_message`, first, all writes made or no tracker | `{header} — PR opened, nothing to do now: {url}` |
| `pr_message`, first, a write failed | `{header} — PR opened, tracker writes left to you: {url}` |
| `pr_message`, tracker | `Tracker: the "PR opened" comment and the move to review are made.` · `Tracker: {problem}` (one per failed write) · `Tracker: none configured.` |
| `pr_message`, next, `reviewed` | `Next: reviewer mode takes the PR from here; its turns come to the reviewer chat.` |
| `pr_message`, next, not `reviewed` | `Cleave answers no review comments on this PR.` |
| `pr_message`, last, a write failed | `Make the failed tracker writes by hand: Cleave does not try them again.` |

`pr_message` keeps the status line and the `Gates: …` line between the first line and the tracker lines.

- [ ] **Step 1: Write the failing tests** — one per row group, asserting the whole message text for a standalone run, and one that a compared run's four messages are byte-for-byte today's.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement,** and add the Ukrainian line for each new English one (the three tracker lines and the last line already have theirs).
- [ ] **Step 4: Run `test_skillflow_messages.py`, `test_skillflow_runner.py`, `test_skillflow_publish.py` and the tg_i18n tests; all pass.**
- [ ] **Step 5: Commit.**

### Task 10: A standalone run's prompt and publish

**Files:**
- Modify: `orchestrator/pr_creation.py` (`TITLE_LIMIT`, `pr_title`), `orchestrator/skillflow/prompts.py` (`_host_notes`), `orchestrator/skillflow/publish.py` (`_push`, `_open_pr`), `orchestrator/skillflow/runner.py` (constructor, `SkillRepo`)
- Test: `tests/unit/test_pr_creation.py`, `tests/unit/test_skillflow_prompts.py`, `tests/unit/test_skillflow_publish.py`, `tests/unit/skillflow_rig.py`

**Interfaces:**
- Consumes: `standalone`, `tracker_tried` (Task 3); `pr_message(run, gates, *, tracker, reviewed)` (Task 9); `tracker_writes_for_pr` from `orchestrator/pr_creation.py`.
- Produces:
  - `TITLE_LIMIT = 255`; `pr_title(ticket_id: str, summary: str, mark: str = "") -> str`.
  - `SkillRepo.reviewed: bool = False` — reviewer mode is on for the repo.
  - `SkillRunner(..., tracker_for: Callable[[str], TrackerInterface | None] = lambda project_id: None)`.
  - The push step calls `pr_message(run, gates, tracker=<lines>, reviewed=repo.reviewed)` for a standalone run. A push step entered with `tracker_tried` already true passes the one line `the writes were cut by a restart; check the ticket`.
  - `Rig(..., standalone: bool = False)`: its run is standalone, its repo config on `skill`, with a fake tracker at `rig.tracker` (`transitions`, `comments`, `fail_transition`).

- [ ] **Step 1: Write the failing tests**

```python
# test_pr_creation.py
def test_a_title_fits_both_forges():
    assert len(pr_title("ACME-1", "x" * 400)) == 255 and pr_title("ACME-1", "Login crashes") == "ACME-1: Login crashes"

# test_skillflow_prompts.py
def test_a_standalone_runs_host_notes_name_no_staged_attempt(): ...   # "second attempt" not in the prompt; a compared run's still has the line

# test_skillflow_publish.py
async def test_a_standalone_run_opens_a_ready_pr_without_a_mark(tmp_path):
    rig = publishing_rig(tmp_path, standalone=True); run = await rig.go()
    title, _, head, base, draft = rig.vcs.opened[0]
    assert (title, draft, run.state, run.released) == ("ACME-1: Login crashes", False, "pr_open", True)

async def test_a_standalone_run_makes_the_tracker_writes_once(tmp_path):
    # after go(): rig.tracker.transitions == [("ACME-1", "In Review")], comments == [("ACME-1", f"PR opened: {PR_URL}")]
    # then the push step run again (state forced back to stopped in phase push, Approve): no second write

async def test_tracker_writes_tried_before_a_restart_are_not_made_again(tmp_path):
    # tracker_tried saved True, run back in phase push: go() opens no second PR and writes nothing to the tracker;
    # its message has "Tracker: the writes were cut by a restart; check the ticket" and "tracker writes left to you"

async def test_a_failed_tracker_write_does_not_stop_the_run(tmp_path): ...   # fail_transition: state pr_open, the comment still made
async def test_a_project_with_no_tracker_publishes_all_the_same(tmp_path): ...
async def test_a_compared_run_publishes_as_before(tmp_path): ...             # draft True, " [skill]", no tracker call, released False
async def test_a_gitlab_forge_error_stops_the_run(tmp_path): ...             # open_pr raises RuntimeError("GitLab POST … → 500: …") -> Stop "pull request not opened: …"
```

- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** `_open_pr`: for a standalone run, `pr_title(run.ticket_id, run.summary)` and `open_pr(title, body, branch, base)` with no `draft` argument. `_push`: after the PR is saved on the run, for a standalone run that has not `tracker_tried`: set and save `tracker_tried`, then call `tracker_writes_for_pr` (or note there is no tracker); park as `pr_open` with `released=True`. Saving `tracker_tried` before the writes is deliberate: a write cut by a restart is reported as not known, never repeated. `_host_notes` leaves the staged line out when `run.standalone`.
- [ ] **Step 4: Run the four files; all pass.**
- [ ] **Step 5: Commit.**

### Task 11: Wiring in `main.py`

**Files:**
- Modify: `main.py` (`_skill_repos`, the skill-flow block, `_start_skill` or beside it, the command handler's `analyze_callback`)
- Test: `tests/unit/test_main_skillflow.py`

**Interfaces:**
- Consumes: everything above.
- Produces: no new public names. Behaviour:
  - `_skill_repos` serves a repo on `both` or `skill`; the checkout's URL and auth user come from `clone_target`; `SkillRepo.reviewed` is whether a reviewer context exists for the scope.
  - Each of the three "cannot be served" cases of a repo on `skill` prints `  Skill flow: off for <project>/<repo> (<why>); its tickets are not worked` (`no forge token`, `no Telegram chat`, `a repo id two projects share`) and logs its warning. A repo on `both` keeps today's lines.
  - The intake is built with `default_model`, `staged_dir` (from `global_config.workspaces.base_dir`) and `staged_active` (an active workspace of the ticket that is neither `DONE` nor `ARCHIVED`).
  - A `TicketScan` (its `tracker_for` is `orchestrator.get_tracker_for_project`, its `is_running` the tickets switch) runs as the background task `"Ticket scan"` when at least one served repo is on `skill`, started after the first credential round like the runner, with the daemon's poll interval and the command handler's `update_last_poll_time` as its listener.
  - `analyze_callback` is a `ManualTake` whose `staged` is `orchestrator.analyze_ticket_ids`, when the skill flow is on; else as today.
  - `orchestrator.set_skill_worked(...)` is given a check over the one `SkillStore`, built whether or not a repo is served, so a repo moved back to `staged` is still guarded.
  - The runner gets `tracker_for=orchestrator.get_tracker_for_project`.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_repo_on_skill_is_served(...): ...
def test_a_gitlab_repo_on_skill_gets_its_checkout_url_and_user(...): ...
@pytest.mark.parametrize("missing, why", [("token", "no forge token"), ("chat", "no Telegram chat"), ("unique id", "a repo id two projects share")])
def test_a_skill_repo_that_cannot_be_served_says_its_tickets_are_not_worked(capsys, missing, why): ...
async def test_main_starts_the_ticket_scan_only_with_a_skill_repo(...): ...      # with the existing main() harness of this file
async def test_analyze_reaches_the_entrance_for_a_skill_repo(...): ...
async def test_the_staged_poll_is_told_which_tickets_the_skill_flow_worked(...): ...
```

- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `test_main_skillflow.py`; then all of `tests/unit` under a timeout.** Expected: only the failures the base branch has; list them by name in the report.
- [ ] **Step 5: Commit.**

### Task 12: The operator's documentation

**Files:**
- Modify: `docs/skill-flow.md`, `deploy/README.md` (the skill-flow host prerequisites), `config-live.example/` repo YAML if it shows `ticket_flow`

- [ ] **Step 1: Write.** In `docs/skill-flow.md`: the three values of `ticket_flow` at the top; a section "A repo on `skill`" covering when a run is created (the scan, its once-per-ticket rule, the skip for a ticket the staged flow worked, the capacity rule), `analyze KEY` and its refusals, the ready PR and the tracker writes with the message table's new rows, that such a ticket has no dashboard card yet, moving a repo between the flows (every comparison decided first; going back is guarded), and the GitLab notes (the URL rules, `https` only, not yet run against a real GitLab). In `deploy/README.md`: the hand-made checkout applies to GitLab too.
- [ ] **Step 2: Check** every message line quoted in the doc against `messages.py` (they must match word for word) and every config key against `config/schemas.py`.
- [ ] **Step 3: Commit.**

---

## After the last task

Not part of the plan's code, and each needs the operator's own word: merging into the default branch and restarting the daemon; moving the live repo from `both` to `skill` (its open comparison decided first); pushing.
