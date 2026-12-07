# The "To do" Column Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A first column, **To do**, on the dashboard's Tickets view: the operator's open Jira tickets that Cleave does not take, each with a Take button that labels the ticket and takes it.

**Architecture:** Two tracker methods (list the signed-in account's To Do tickets; add labels). A background poller beside the label scan stores each project's list, with the repos each ticket may go to, in two new tables of the reviewer database. The board reads the store; a new route labels a stored ticket and hands it to the existing `ManualTake`. The JS model gains the column and its card.

**Tech Stack:** Python 3.12, asyncio, sqlite3, Starlette, httpx + respx (tests), pytest + pytest-asyncio, plain ES modules tested with `node --test`. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-07-assigned-tickets-column-design.md`

## Global Constraints

- **Start only after the daemon's untangling is merged** (`docs/superpowers/plans/2026-12-07-untangle-daemon-from-staged.md`). Wire the poller with the same `tracker_for` the label scan gets in `main.py` at that point; never reach into `Orchestrator`.
- **Eligible repo** = a repo of the project with a `tracker_label`, with `ticket_flow == "skill"`, whose scope is served (`SkillRepo.scope` in the served set). A repo on `both` is never eligible. Decided by the operator on 2026-12-07.
- **Listed ticket** (G1): returned by `list_assigned_todo()`; carries no ignore label; and either lacks one of the trigger labels **or** carries no eligible repo's `tracker_label`; and has no run that has not ended (`state not in ENDED_STATES`) under any repo of the project.
- **The only write to the tracker is `add_labels`, only on a press, only for a ticket in the stored list of that project, only with a repo the stored row offers.**
- Answer texts, word for word: `Labelled and taken.` · `Labelled; not taken: <the take's refusal>. The label scan takes it when it can.` · `Not labelled: <error>. Nothing was taken.` · refused request: `ACME-1 is not in the To do list of acme.` (key and project filled in).
- Log lines, word for word: `Assigned poll of %s failed: %s` (warning; project, `_where(e)`), `Dashboard take-assigned %s %s → %s: %s` (project, key, repo, result). Never log the summary.
- Column header texts: `read <N> min ago` (`read just now` under a minute); on a failed last read `Jira not read: <error> (list from <N> min ago)`, or `Jira not read: <error>` when no list was ever stored.
- At most `TODO_LIMIT = 100` cards per project, in Jira's order.
- Trello: `list_assigned_todo()` returns `None` (base class default) and the poller skips the project.
- **Public repository:** fixtures use `acme`, `acme/app`, `ACME-1`, `octo`; no real names, keys, hosts or paths.
- Python tests from the checkout root, always under `timeout` (the suite can hang after its summary): `timeout 900 <main checkout>/.venv/bin/python -m pytest -q -p no:cacheprovider <files>`. JS: `node --test tests/js/runs-board.test.mjs`.
- Commit after each task, `feat(skillflow): …` / `feat(dashboard): …` / `docs(…): …`, each ending with the attribution line the repo's recent commits carry.

## Review Focus

1. **A ticket with no labels at all** must be listed. Jira's `labels NOT IN (…)` would drop it, so no label clause goes into the JQL. Test in Task 1 (the JQL has no `labels`), Task 3 (`test_a_ticket_without_labels_is_listed`).
2. **Two presses on the same card** (a double click, or two tabs): only one labels and takes. The row is claimed (deleted) atomically before the label write and restored if the write fails. Test in Task 2 (`test_claim_takes_the_row_once`), Task 4 (`test_a_second_press_is_refused`).
3. **Jira down at a poll:** the stored list stays and the error is recorded; the board still answers from the store. Test in Task 3 (`test_a_failed_read_keeps_the_list_and_records_the_error`).
4. **A ticket that already has some of the labels:** only the missing ones are sent; with none missing, `add_labels` is not called. Test in Task 4 (`test_only_missing_labels_are_added`).
5. **Summary or key from Jira carrying HTML:** escaped on the card, and a non-web URL gets no href. Test in Task 6 (`todo card escapes the summary`).

---

### Task 1: The tracker's two methods

**Files:**
- Modify: `integrations/base/tracker.py` (after `list_transitions`)
- Modify: `integrations/jira/jira_adapter.py` (beside `poll_tickets`)
- Test: `tests/integration/test_jira_adapter.py`

**Interfaces:**
- Produces: `TrackerInterface.list_assigned_todo(self) -> list[TicketData] | None` (non-abstract; base returns `None`); `TrackerInterface.add_labels(self, ticket_id: str, labels: list[str]) -> None` (non-abstract; base raises `NotImplementedError`). `JiraAdapter` implements both.

- [ ] **Step 1: Write the failing tests** in a new class `TestJiraAssigned`:

```python
@respx.mock
async def test_assigned_todo_asks_for_the_signed_in_accounts_to_do_tickets(self, adapter):
    route = respx.post("https://test.atlassian.net/rest/api/3/search/jql").mock(
        return_value=httpx.Response(200, json={"issues": [MOCK_ISSUE]}))
    tickets = await adapter.list_assigned_todo()
    assert [t.id for t in tickets] == ["TEST-123"]
    jql = json.loads(route.calls[0].request.content)["jql"]
    assert jql == ('project = TEST AND assignee = currentUser() AND statusCategory = "To Do" '
                   'ORDER BY priority ASC, created ASC')
    assert "labels" not in jql

@respx.mock
async def test_assigned_todo_reads_every_page(self, adapter): ...  # two pages via nextPageToken → both issues

@respx.mock
async def test_add_labels_adds_each_label_and_keeps_the_others(self, adapter):
    route = respx.put("https://test.atlassian.net/rest/api/3/issue/TEST-1").mock(return_value=httpx.Response(204))
    await adapter.add_labels("TEST-1", ["ai-ready", "repo:app"])
    assert json.loads(route.calls[0].request.content) == {
        "update": {"labels": [{"add": "ai-ready"}, {"add": "repo:app"}]}}

@respx.mock
async def test_add_labels_raises_on_a_refusal(self, adapter):  # 400 → raises
```

Plus, in the same file, `test_the_base_tracker_lists_nothing_and_labels_nothing`: a minimal subclass of `TrackerInterface` implementing only the abstract methods → `await t.list_assigned_todo() is None`; `add_labels` raises `NotImplementedError`.

- [ ] **Step 2: Run, verify they fail** — `timeout 900 .venv/bin/python -m pytest -q -p no:cacheprovider tests/integration/test_jira_adapter.py -k "Assigned or base_tracker"` → FAIL (`AttributeError`).
- [ ] **Step 3: Implement.** Factor `poll_tickets`'s page loop into `async _search(self, jql: str) -> list[TicketData]` (same fields, same page cap and warnings) and call it from both; `list_assigned_todo` builds the JQL above. `add_labels` → `self._request("PUT", f"/issue/{ticket_id}", json={"update": {"labels": [{"add": l} for l in labels]}})`; check that `_request` accepts a 204 with no body and adjust it only if it does not.
- [ ] **Step 4: Run the file** — all of `tests/integration/test_jira_adapter.py` PASS (the poll's tests guard the refactor).
- [ ] **Step 5: Commit** `feat(tracker): list the signed-in account's To Do tickets, and add labels`.

### Task 2: The stored list

**Files:**
- Modify: `orchestrator/reviewer/db.py` (append one entry to `MIGRATIONS`)
- Create: `orchestrator/skillflow/assigned_store.py`
- Test: `tests/unit/test_skillflow_assigned_store.py`

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class AssignedTicket:
    key: str
    summary: str
    status: str
    priority: str
    issue_type: str
    url: str
    labels: tuple[str, ...]
    offers: tuple[str, ...]   # repo ids Take may label for, in order; empty when `blocked`
    blocked: str = ""         # the repo id a ticket is labelled for that is not eligible, else ""

@dataclass(frozen=True)
class AssignedRead:
    read_at: str   # ISO, the last successful read; "" when none
    error: str     # the last read's error, "" when it succeeded

class AssignedStore:
    def __init__(self, conn: sqlite3.Connection): ...
    def replace(self, project: str, tickets: list[AssignedTicket], now: str) -> None   # one transaction; error cleared
    def failed(self, project: str, error: str, now: str) -> None                       # list and read_at kept
    def listed(self, project: str) -> list[AssignedTicket]                             # in stored order
    def read_of(self, project: str) -> AssignedRead | None
    def projects(self) -> list[str]                                                    # those with a read row
    def claim(self, project: str, key: str) -> AssignedTicket | None                   # deletes and returns, atomically
    def restore(self, project: str, ticket: AssignedTicket) -> None                    # back at its position
```

Migration: `CREATE TABLE assigned_tickets (project TEXT NOT NULL, key TEXT NOT NULL, position INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY (project, key)); CREATE TABLE assigned_reads (project TEXT PRIMARY KEY, read_at TEXT NOT NULL, error TEXT NOT NULL, updated_at TEXT NOT NULL)`. `data` is the ticket's JSON, as `skill_runs` keeps its own.

- [ ] **Step 1: Tests** (on `connect(tmp_path / "reviewer.db")`): `test_replace_then_listed_keeps_the_order`; `test_replace_drops_the_tickets_no_longer_listed`; `test_failed_keeps_the_list_and_the_last_read_time` (`read_of` → `read_at` of the replace, `error` set); `test_replace_clears_the_error`; `test_claim_takes_the_row_once` (second `claim` → `None`); `test_restore_puts_it_back_in_place`; `test_projects_are_kept_apart`; `test_a_damaged_row_is_skipped` (a row whose `data` is not JSON → left out of `listed`, warning logged, as `SkillStore` skips one).
- [ ] **Step 2: Run, verify FAIL** (`ModuleNotFoundError`).
- [ ] **Step 3: Implement** the migration and the store. `claim` is a `DELETE … RETURNING data` (SQLite ≥ 3.35) inside one statement.
- [ ] **Step 4: Run** the new file, plus `tests/unit/test_reviewer_db*.py` if one exists (migration count) → PASS.
- [ ] **Step 5: Commit** `feat(skillflow): the stored list of the operator's assigned tickets`.

### Task 3: The poller

**Files:**
- Create: `orchestrator/skillflow/assigned.py`
- Test: `tests/unit/test_skillflow_assigned.py`

**Interfaces:**
- Consumes: Task 1's `list_assigned_todo`, Task 2's `AssignedStore`, `AssignedTicket`; `SkillStore.runs_for_ticket`; `ENDED_STATES`; `scope_of`.
- Produces:

```python
TODO_LIMIT = 100

def eligible_repos(project: LoadedProject, project_id: str, served: frozenset[str]) -> dict[str, str]:
    """tracker_label -> repo id, for the project's eligible repos (Global Constraints), in the repos' order."""

def ticket_of(ticket: TicketData, project: LoadedProject, project_id: str,
              served: frozenset[str]) -> AssignedTicket | None:
    """The stored ticket, or None when it is not listed (G1's label rules; the run check is the poller's)."""

class AssignedPoll:
    def __init__(self, projects: Mapping[str, LoadedProject], tracker_for: Callable[[str], TrackerInterface | None],
                 store: AssignedStore, runs: SkillStore, served: frozenset[str], *,
                 interval_seconds: float = 300.0, now: Callable[[], datetime] = utcnow): ...
    async def loop(self, stop: asyncio.Event) -> None   # as TicketScan.loop
    async def cycle(self) -> None                      # every project; one's failure holds back only itself
```

Rules of `ticket_of`: an ignore label → `None`. Find the first of the ticket's labels (ticket's order) that is any repo's `tracker_label` in the project: if that repo is eligible → `offers=(repo,)` and listed only when a trigger label is missing; if it is not eligible → `blocked=repo`, `offers=()`, listed. No repo label → `offers` = every eligible repo, listed (trigger labels or not). `cycle` per project: no tracker, `None` from the tracker, or no eligible repo → skip without writing; else `ticket_of` each, drop those with a run not ended under any `scope_of(project_id, repo)` of the project, keep the first `TODO_LIMIT`, `store.replace`. An exception → `store.failed(project, _where(e)[:300], now)` and the warning of Global Constraints.

- [ ] **Step 1: Tests** with a fake tracker and a project of two repos (`app` on `skill` with label `repo-app`, `web` on `both` with label `repo-web`), trigger labels `["ai-pipeline"]`, ignore `["blocked"]`:
  - `test_a_ticket_without_labels_is_listed` → offers `("app",)`
  - `test_a_ticket_with_every_trigger_label_and_its_repo_label_is_not_listed`
  - `test_a_ticket_with_the_trigger_label_but_no_repo_label_is_listed`
  - `test_a_ticket_labelled_for_its_repo_without_the_trigger_is_offered_that_repo_only`
  - `test_a_ticket_labelled_for_a_repo_on_both_is_listed_blocked`
  - `test_an_ignore_label_keeps_a_ticket_out`
  - `test_a_ticket_with_a_run_not_ended_is_not_listed` (a `dropped` run does not keep it out)
  - `test_a_project_without_an_eligible_repo_is_not_read` (tracker never called, nothing stored)
  - `test_a_tracker_that_does_not_support_it_is_skipped` (`None` → nothing stored)
  - `test_a_failed_read_keeps_the_list_and_records_the_error` (and the warning's text)
  - `test_the_list_is_cut_at_the_limit`
  - `test_one_failing_project_does_not_stop_the_next`
- [ ] **Step 2: Run, verify FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(skillflow): the poll of the operator's assigned tickets`.

### Task 4: Take from the list

**Files:**
- Modify: `orchestrator/skillflow/assigned.py`
- Test: `tests/unit/test_skillflow_assigned.py`

**Interfaces:**
- Consumes: Task 2's `claim`/`restore`, Task 1's `add_labels`, a take callable shaped as `ManualTake.__call__` (`(list[str]) -> {"valid": [...], "invalid": ["KEY: reason", ...]}`).
- Produces:

```python
@dataclass(frozen=True)
class TakeAnswer:
    state: str   # "done" | "refused"
    text: str

class AssignedTake:
    def __init__(self, projects: Mapping[str, LoadedProject], tracker_for: Callable[[str], TrackerInterface | None],
                 store: AssignedStore, take: Callable[[list[str]], Awaitable[dict[str, list[str]]]]): ...
    async def __call__(self, project_id: str, key: str, repo_id: str) -> TakeAnswer | None
        # None: the key is not in the project's list, or the repo is not one its row offers (the route's 400)
```

Order: `claim` (None → return None; a repo not in `offers` → `restore`, return None) → the labels to add = the project's trigger labels + the repo's `tracker_label`, minus the ticket's stored labels → `add_labels` when not empty (exception → `restore`, `refused`, `Not labelled: <_where(e)>. Nothing was taken.`) → `take([key])` → `valid` → `done`, `Labelled and taken.`; else `refused`, `Labelled; not taken: <the refusal with its "KEY: " prefix cut>. The label scan takes it when it can.`

- [ ] **Step 1: Tests:** `test_take_labels_then_takes`; `test_only_missing_labels_are_added` (ticket has `ai-pipeline` → only `repo-app`; ticket has both → `add_labels` not called, take still called); `test_a_failed_label_write_takes_nothing_and_keeps_the_card`; `test_a_refused_take_says_the_scan_takes_it` (text exact); `test_a_key_not_listed_is_refused` → `None`; `test_a_repo_not_offered_is_refused_and_the_card_stays`; `test_a_second_press_is_refused` (two concurrent calls via `asyncio.gather` → exactly one `add_labels`, one `None`).
- [ ] **Step 2: Run, verify FAIL.** **Step 3: Implement.** **Step 4: Run → PASS.**
- [ ] **Step 5: Commit** `feat(skillflow): take a ticket from the assigned list`.

### Task 5: The board's data and the route

**Files:**
- Modify: `orchestrator/skillflow/runs_board.py` (`RunsBoard.__init__`, `overview`)
- Modify: `dashboard/runs_api.py` (`build_run_routes`), `dashboard/web.py` (`create_app` passes it through)
- Test: `tests/unit/test_skillflow_runs_board.py`, `tests/unit/test_dashboard_runs.py`

**Interfaces:**
- Consumes: `AssignedStore` (Task 2), `AssignedTake` (Task 4).
- Produces: `RunsBoard(..., assigned: AssignedStore | None = None)`; `overview()` adds `"todo"`: `[]` without a store, else per `store.projects()`:
  `{"project": id, "read_at": str, "error": str, "cards": [{"key", "url", "summary", "status", "priority", "issue_type", "offers": [...], "blocked": str}]}`.
  `build_run_routes(board, actions, take=None, take_assigned: AssignedTake | None = None)`; `create_app(..., run_take_assigned=None)`. Route `POST /api/runs/take-assigned`, body `{"project", "key", "repo"}`, all strings, key matching `TAKE_KEY` → `{"state", "text"}`; `None` from the take → 400 `{"error": "ACME-1 is not in the To do list of acme."}`. Registered only when `take_assigned` is given. Same cross-site check as `/api/runs/take`.

- [ ] **Step 1: Tests:** board — `test_overview_has_no_todo_without_a_store`, `test_overview_lists_each_projects_todo_in_order_with_its_read`. Route — `test_take_assigned_answers_the_take`, `test_take_assigned_of_a_key_not_listed_is_400` (text exact), `test_take_assigned_needs_project_key_and_repo` (400), `test_take_assigned_is_absent_without_its_take` (404/405), and add the new path to the existing `test_a_cross_site_write_is_refused` parametrisation. The log line of Global Constraints is asserted once with `caplog`.
- [ ] **Step 2: Run, verify FAIL.** **Step 3: Implement.** **Step 4: Run both files → PASS.**
- [ ] **Step 5: Commit** `feat(dashboard): the To do list and its take route`.

### Task 6: The column on the page

**Files:**
- Modify: `dashboard/static/js/runs-board.js`, `dashboard/static/js/runs.js`, `dashboard/static/js/api.js`, `dashboard/static/style.css`
- Test: `tests/js/runs-board.test.mjs`

**Interfaces:**
- Consumes: Task 5's `overview().todo` and route.
- Produces (runs-board.js): `COLUMNS` = `[{key:'todo', title:'To do'}, {key:'progress', …}, {key:'done', …}]`; `todoReadLine(project, now) -> string` (texts of Global Constraints); `todoCardHtml(card, project) -> string`; api.js `takeAssigned(project, key, repo) -> Promise<{state, text}>`.

Card: the key (linked via `webUrl`), the summary, `status · priority · type`, then: with `blocked` the line `labelled for <repo>, which is not on the skill flow` and no button; with one offer a **Take** button; with several a `<select>` of the offers (no default chosen) and **Take** disabled until one is picked. With several projects in `todo`, each project's cards under a heading with its id; the read line under the column title (per project when several). A press: `Working…` on the card, then the answer line via `resultLineHtml`; a failed request is an answer on the card too, as `takeAgain` does. After a `done` answer the board reloads.

- [ ] **Step 1: Tests:** `todo read line says how long ago`, `todo read line says why Jira was not read`, `todo card escapes the summary`, `todo card without a web url has no link`, `todo card with one offer has a Take button`, `todo card with several offers asks for the repo`, `todo card blocked names the repo and has no button`, and update the existing columns test for three columns.
- [ ] **Step 2: Run** `node --test tests/js/runs-board.test.mjs` → FAIL. **Step 3: Implement** (runs.js draws `todo` in `boardHtml` and wires the press in `onAct`). **Step 4: Run → PASS.**
- [ ] **Step 5: Commit** `feat(dashboard): the To do column`.

### Task 7: Wiring and documentation

**Files:**
- Modify: `main.py` (`_start_skill`, the block that builds `board_take` and `RunsBoard`, the `create_app` call)
- Modify: `docs/dashboard.md`, `docs/skill-flow.md`
- Test: `tests/unit/test_main_skillflow.py`

**Interfaces:**
- Consumes: everything above.
- Produces: `_start_skill(..., scan=None, assigned=None)` starts the poller as it starts the scan (own stop event, name `"Assigned poll"`, loop only after `ready`). The poller, `AssignedStore` and `AssignedTake` are built only when `board_take` is not `None`; `AssignedTake`'s `take` is `board_take`; `served` is the scan's served set; interval is `defaults.poll_interval_seconds` (the scan's).

- [ ] **Step 1: Tests:** `test_start_skill_starts_the_assigned_poll_when_ready`, `test_start_skill_stops_the_assigned_poll_by_its_event`, `test_the_board_has_no_todo_without_a_served_repo_on_skill` (beside `test_the_board_takes_nothing_without_a_served_repo_on_skill`).
- [ ] **Step 2: Run, verify FAIL.** **Step 3: Implement.** **Step 4: Run** the whole unit suite and the JS tests: `timeout 900 .venv/bin/python -m pytest -q -p no:cacheprovider tests/unit tests/integration/test_jira_adapter.py` → no failures beyond the four host failures on master; `node --test tests/js/` → PASS.
- [ ] **Step 5: Docs.** `docs/dashboard.md`, Tickets view: the To do column (who is listed, the read line, the card, Take, its answers word for word, the route and its 400). `docs/skill-flow.md`: a third way in beside the label scan and the explicit take; the account rule (Cleave's Jira account is the one whose tickets are listed; a bot's account lists the bot's); only repos on `skill`; Trello has no column; Known limits: a ticket labelled while its run check races the label scan is refused by the take as `already has a run`, and its labels stay.
- [ ] **Step 6: Commit** `feat(skillflow): start the assigned poll and document the To do column`.

### Task 8: Check on a host copy

- [ ] Run the daemon on a copy of the config with a test repo on `ticket_flow: skill` (never the live repo, which stays on `both`), open the Tickets view, check the column lists the account's To Do tickets, and press Take on one throwaway ticket; check its labels in Jira and its card in In progress. Report what was seen; nothing is committed.
