# A Board of Skill Runs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Tickets view on the dashboard with a card for every skill run, every Telegram action of a run as a button answered on its card, and `/status` counting runs.

**Architecture:** The rules of a run's actions move out of `SkillReplies` into one layer keyed by the run (`SkillActions`), which returns an outcome that each caller renders in its own language; Telegram's handler keeps what is about a message and calls it, a new dashboard route calls it too. The run keeps the newest message it sent (`shown`) and the time it entered its state (`state_at`); a reader (`RunsBoard`) turns the store's runs into card facts, and a pure JavaScript module turns those into columns, lines and buttons, as the Reviews view is built.

**Tech Stack:** Python 3.12 (asyncio, Starlette, sqlite3), pytest; vanilla JavaScript modules, `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-04-board-of-skill-runs-design.md`

## Global Constraints

- The repo is public. No ticket key, tracker host, company or repo name, login or local path of the operator's in any file or commit message. Fixtures use `acme`, `app`, `ACME-1`, `octo`, `tracker.example.com`.
- Committed text is English. The dashboard's own words are English; a text that reaches Telegram is a `tr()` msgid with its Ukrainian entry in `orchestrator/tg_uk/`.
- **A run's Telegram behaviour does not change.** Every answer `SkillReplies` gives today, for every state and action, stays word for word; its existing tests stay as they are and pass. Whatever touches a run's Telegram message (the buttons `SkillChat.settle` leaves, the log line) is built in the run's language (`telegram_language(language_of(run.scope))`), also when the press came from the dashboard, whose own requests run in English.
- The only new Telegram output of a press is one log line in the run's live message (`SkillChat.note`) after a dashboard press that did something. No new message, no reply, no edit of buttons beyond what `SkillChat.settle` already does. (`/status` is Task 6's and is a command's answer.)
- Every route handler is `async def`: a sync handler would run in a thread pool, off the event loop the next rule relies on.
- Between the read of a run and the claim that takes it there is no `await` (the comparison's verdict cannot be claimed in between): the version check, the comparison read, the state check, the unsent check and `SkillStore.claim` are synchronous and adjacent.
- New skill-flow code imports nothing of the staged flow (`workspace`, `orchestrator.pipeline`, `orchestrator.ingest`, `orchestrator.orchestrator`, `orchestrator.agent_runtime`).
- A typed reply's text is never logged. A write request is same-origin JSON (the Reviews routes' check).
- Everything the page shows that came from a session, a ticket or a forge (a run's message, a title, a reason) is escaped before it is put into HTML.
- Tests run from the worktree with the main checkout's interpreter, under a timeout: `timeout 900 <main checkout>/.venv/bin/python -m pytest -q -p no:cacheprovider tests/unit`; JavaScript: `node --test 'tests/js/*.test.mjs'`. Four unit tests fail on this host on every branch (`test_health_validators::TestCheckGitIdentity::test_not_a_git_dir` and three in `test_main.py::TestMain`); any other failure is yours.
- Exact strings:
  - the stale-card refusal: `The run has moved on since this card was drawn; nothing was done.`
  - Close's answers, Drop's three with `Closed.` in front: `Closed. Nothing was pushed.` · `Closed. The branch {branch} is on the forge; Cleave pushes nothing more.` · `Closed. A push of {branch} was started and may have reached the forge; Cleave pushes nothing more.`; its reason on the run: `closed by the operator`
  - Close refused for a compared run: `This run is compared with the staged flow: its comparison's verdict ends it; nothing was done.`
  - a key the board does not take: `ACME-1: not found, or its repo is not on the skill flow`
  - the Telegram line: the msgid reviewer mode already has, `🖥 Dashboard: {command} — {outcome}`, with `command` the translated one of `Approve`, `Drop`, `Reply`, `Close`
  - a card whose message is still going out: `its message is going out to Telegram`

## Review Focus

1. **A press that races.** The runner, a Telegram tap or a second browser tab takes the run between the card's draw and the press: nothing is done twice, and the card says what happened. (Tasks 2, 4)
2. **A run stored before this change** (no `shown`, no `state_at`): its card draws, its version falls back to `updated_at`, its buttons work. (Tasks 1, 3)
3. **What the reply box may send.** Empty or whitespace-only text is refused; `ok` typed in the box is a reply, not an approval (the approval is the button); a very long text is taken as Telegram takes it. (Task 4)
4. **The line in Telegram failing**: no live layer, a note that returns False, a note that raises — the press still answers on the card. (Tasks 2, 4)
5. **Hostile text**: a run's message or a ticket title that holds `<script>` or `"><img onerror=…>` shows as text. (Task 5)

---

### Task 1: The run keeps what it showed and when it entered its state

**Files:**
- Modify: `orchestrator/skillflow/models.py` (`SkillRun`), `orchestrator/skillflow/store.py`, `orchestrator/skillflow/runner.py` (`_change`, `_say`, the deferred line's entry, `_clean`'s worktree line, `_send_outbox`, `_flush`), `orchestrator/skillflow/publish.py` (`_gates`, the one change of state that goes through neither `claim` nor `_change`)
- Test: `tests/unit/test_skillflow_store.py`, `tests/unit/test_skillflow_runner.py` (the rig is `tests/unit/skillflow_rig.py`)

**Interfaces:**
- Produces:
  - `SkillRun.shown: dict` (default `{}`; `{"text": str, "at": str}` — the newest message sent about the run, as sent, and when) and `SkillRun.state_at: str` (default `""`; ISO time the run entered its state).
  - `SkillStore.add_run` sets `state_at` to `now`. `SkillStore.claim` sets `state_at` to `now` when `state` differs from the stored state, and leaves it otherwise.
  - `SkillStore.drop_sent(run_id, count, now, ask_message_ids=None, shown: str | None = None)`: with `shown`, also sets the run's `shown` to `{"text": shown, "at": now}`, on the row as it is now.
  - `SkillStore.board(done_since: datetime | None, limit: int) -> list[SkillRun]`: every run whose state is not in `DONE_STATES`, oldest first, then the runs in `DONE_STATES` whose `state_at` (or `updated_at` when it is empty) is at or after `done_since` (every one when it is None), newest first by that time, at most `limit` of them. The times are compared as parsed datetimes in Python, not as strings (`isoformat()` drops a zero microsecond). `DONE_STATES = ("pr_open", "dropped", "failed")` in `models.py`. A run stored before this falls back to `updated_at`, which the sweep moves: such an old Done run can come back into the window once; that is accepted.
  - An outbox entry may carry `"card": False`: the lines of `_say`, the deferred line, and the worktree line `_clean` appends. Any other entry is a card message. The four places that append to a run's outbox are `recover`, `_clean`, `_change` and `_say`.

- [ ] **Step 1: Failing store tests**

```python
def test_a_new_run_enters_its_state_at_its_creation(store):
    assert store.add_run("acme/app", "ACME-1", "2026-12-05T10:00:00+00:00").state_at == "2026-12-05T10:00:00+00:00"

def test_a_claim_that_changes_the_state_moves_state_at(store):
    run = store.add_run("acme/app", "ACME-1", T0)
    assert store.claim(run.id, ("queued",), T1, "running").state_at == T1

def test_a_claim_that_keeps_the_state_leaves_state_at(store):      # the sweep's `cleaned` claim
    run = store.add_run("acme/app", "ACME-1", T0)
    assert store.claim(run.id, ("queued",), T1, "queued", cleaned=True).state_at == T0

def test_a_sent_message_becomes_what_the_run_showed(store):
    run = store.add_run("acme/app", "ACME-1", T0, outbox=[{"text": "Q?", "buttons": True}])
    store.drop_sent(run.id, 1, T1, ask_message_ids=[7], shown="Питання?")
    assert store.run(run.id).shown == {"text": "Питання?", "at": T1}

def test_a_sent_line_that_is_no_card_message_leaves_shown(store):   # drop_sent without `shown`
def test_other_saves_leave_state_at(store):    # drop_sent, mark_parts, keep_translation, set_ask_message_ids

def test_the_board_reads_every_open_run_and_the_done_window(store):
    # open: queued (T0), waiting (T1), no_change (T0); done: pr_open at T1, dropped at T2, failed at T-old (before
    # done_since), and a run with state_at "" whose updated_at is T2
    runs = store.board(done_since=T1, limit=2)
    assert [r.state for r in runs[:3]] == ["queued", "no_change", "waiting"] or ...   # oldest first by created_at
    assert [r.id for r in runs[3:]] == [<the two newest done ids>]                    # capped at 2, newest first
```

Write the last test with exact ids and one expected list; the comment shows the cases it must hold.

- [ ] **Step 2: Run, see them fail. Step 3: Implement the fields and the store changes. Run: PASS.**

- [ ] **Step 4: Failing runner tests** (the rig drives a run through turns with scripted session texts):

```python
async def test_the_question_as_sent_is_what_the_run_showed(tmp_path):
    # manual run, first turn ends with a question; after the flush
    run = rig.store.runs_for_ticket("acme/app", "ACME-1")[0]
    assert run.state == "waiting" and run.shown["text"] == rig.notifier.sent[-1].text and run.shown["at"]

async def test_the_translation_is_what_the_run_showed(tmp_path):
    # a rig whose chat translates ("uk"): shown["text"] is the translated text that went out, not the built one

async def test_shown_survives_the_runners_next_save(tmp_path):
    # after the question is sent, the runner's own object is saved again (the next turn starts): the stored
    # run still has the question's shown — _flush carries it back as it carries the outbox

async def test_a_line_sent_while_the_run_goes_on_is_not_shown(tmp_path):
    # a result with `needs user: yes` sends the result note (_say), then the PR message: shown is the PR message;
    # and a deferred run's deferred line does not replace the question's shown

async def test_the_pr_message_that_leaves_tracker_writes_is_shown(tmp_path):   # sent not live, still a card message
async def test_the_recovery_message_is_shown_once_sent(tmp_path):              # recover(), then a flush
async def test_the_runner_moves_state_at_only_with_the_state(tmp_path):
    # state_at changes at queued→running→waiting and at running→gates (publish's _gates); a save in the same state
    # (cost, turn_count) leaves it, and so does a second _gates of a run already in its gates (a re-gate)

async def test_the_worktree_line_of_the_sweep_is_not_shown(tmp_path):
    # a dropped run whose worktree git refuses to remove: the line goes out, shown stays the stop's message
```

- [ ] **Step 5: Run, fail. Step 6: Implement in the runner:** `_change` sets `run.state_at` to its stamp when the state it sets differs from the run's, and publish's `_gates` does the same where it sets `gates`; `_say`, the deferred line and `_clean`'s worktree line put `"card": False` on their entries; `_send_outbox` passes `shown=text` (the text as sent) to `drop_sent` for a card entry; `_flush` copies `shown` back with the outbox. **Step 7: both files and the whole suite. Step 8: Commit** `feat(skillflow): a run keeps the message it sent and the time it entered its state`

---

### Task 2: One layer for a run's actions, and SkillReplies on it

**Files:**
- Create: `orchestrator/skillflow/actions.py`
- Modify: `orchestrator/skillflow/replies.py` (`_act` calls the layer; `_move`, `_skills_stop`, `_state_line` and `_TAKES` move), `orchestrator/tg_uk/skillflow.py` (the new msgids), `main.py` (build the layer, pass it to `SkillReplies`)
- Test: `tests/unit/test_skillflow_actions.py` (new); `tests/unit/test_skillflow_replies.py` unchanged

**Interfaces:**
- Consumes: Task 1's `state_at`.
- Produces:
  ```python
  # orchestrator/skillflow/actions.py
  ACTIONS = ("approve", "text", "drop", "close")
  @dataclass(frozen=True)
  class Outcome:
      done: bool
      code: str                    # a done code or a refusal code (below)
      values: dict[str, str] = field(default_factory=dict)   # what the text needs: branch, phase or state; never the claim's changes
      run: SkillRun | None = None  # the run as taken, when done
  def outcome_text(outcome: Outcome) -> str      # in the current Telegram language; today's texts for today's cases
  def version_of(run: SkillRun) -> str           # run.state_at or run.updated_at
  class SkillActions:
      def __init__(self, store: SkillStore, chat: SkillChat, wake: Callable[[], None],
                   now: Callable[[], datetime] = utcnow, *, comparisons: ComparisonStore | None = None,
                   language_of: Callable[[str], str] = lambda scope: ENGLISH) -> None
      def check(self, run: SkillRun, what: str) -> Outcome | None      # the refusal, or None; no await
      async def take(self, run: SkillRun, what: str, text: str = "") -> Outcome   # move, claim, wake, settle
      async def act(self, run_id: str, what: str, *, text: str = "", version: str | None = None) -> Outcome
      def offers(self, run: SkillRun) -> tuple[str, ...]   # the actions check() would not refuse now, of ACTIONS
      async def announce(self, what: str, outcome: Outcome) -> None    # the Telegram line; never raises
  ```
- Codes. Refusals: `not_known` (act: no such run), `unreadable`, `moved_on` (act: `version` given and not `version_of(run)`), `decided` (its comparison is not open), `state` (values `state`: the state does not take the action), `unsent` (approve and drop: an outbox entry with buttons is still unsent; close: any card entry is still unsent), `compared` (close on a run that is not `standalone`). Done: `dropped`, `dropped_pushed` (values `branch`), `dropped_push_started` (values `branch`), `review_reply`, `review_continues`, `replied`, `approved`, `continuing` (values `phase`), `closed`, `closed_pushed` (values `branch`), `closed_push_started` (values `branch`) — Close's three chosen as Drop's are, by `pushed` and `push_branch`.
- `check` order: `decided`, `state`, `unsent`, `compared`. Which state takes which action: today's `_TAKES` plus `"close": ("no_change",)`.
- `take`: the move and the claim come before its first `await`; then the wake; then, inside `with telegram_language(self._language_of(run.scope))`, `await self._chat.settle(taken)` (settle builds the Drop button's label in the language that is current). After a lost claim it returns `unreadable` when the run is gone, else `state` with the state it has now (today's behaviour).
- `act` = read the run (`not_known`), the version (`moved_on`), `check`, then — for approve only — a run that has no asking message out (`ask_message_ids` empty: a row of an older version) is refused with `unsent`, as Telegram cannot approve it either; then `take`. That last rule is `act`'s and `offers`', not `check`'s: `SkillReplies` calls `check` and `take` around its own message check, so its order of answers stays today's — the layer's refusal, then "not this run's latest message", then the take.
- `announce(what, outcome)`: `what` is the layer's action name (`text` for a reply). Only for `outcome.done`; in `language_of(run.scope)`: `tr("🖥 Dashboard: {command} — {outcome}", command=tr(_LABELS[what]), outcome=outcome_text(outcome))` through `SkillChat.note(outcome.run, …)`, where `_LABELS = {"approve": N_("Approve"), "drop": N_("Drop"), "text": N_("Reply"), "close": N_("Close")}` — literal `N_()` arguments, because the catalogue's test (`tests/unit/test_tg_i18n.py`) finds msgids only as literals. `Approve`, `Drop` and the line's msgid have their Ukrainian entries already; `Reply`, `Close`, the stale-card text, the compared refusal and Close's three answers are new entries. A False or an exception is swallowed with a warning that names only the exception's class.
- `SkillReplies.__init__` gains `actions: SkillActions | None = None` (built from its own arguments when not given, so its tests need no change).

- [ ] **Step 1: Failing tests of the layer** — a fixture with a real `SkillStore` on `tmp_path`, a recording fake chat (`settle`, `note`), a counting `wake`.

  The matrix, one parametrized test (`act(run.id, what)` on a run put in each state; assert `(done, code)`, and for done the stored state and changes):

  | what | takes in | else |
  |---|---|---|
  | approve | waiting, stopped, interrupted | `state` |
  | text | waiting, stopped, interrupted, no_change | `state` |
  | drop | queued, deferred, waiting, stopped, interrupted | `state` |
  | close | no_change | `state` |

  And these, each a test:

```python
async def test_the_texts_are_todays(actions, store):
    # for each done code and each refusal code that exists today, outcome_text(outcome) under telegram_language(ENGLISH)
    # equals the literal SkillReplies answers today (copy each literal from replies.py into the test's table)

async def test_approve_on_a_question_and_on_cleaves_stop(actions, store):
    # waiting → code "approved", and the stored run has approved True and pending ""; stopped with a reason in phase
    # gates → code "continuing" with values {"phase": "gates"}

async def test_inside_the_plan_review_nothing_reaches_the_session(actions, store):   # phase "review": review_continues / review_reply, pending stays ""

async def test_close_ends_a_run_without_a_change(actions, store):
    run = waiting_run(store, state="no_change", standalone=True)
    out = await actions.act(run.id, "close")
    assert (out.done, out.code) == (True, "closed") and outcome_text(out) == "Closed. Nothing was pushed."
    assert (store.run(run.id).state, store.run(run.id).reason) == ("dropped", "closed by the operator")

async def test_close_says_what_was_pushed(actions, store):           # pushed → closed_pushed with the branch; push_branch → closed_push_started
async def test_close_waits_for_the_message_to_go_out(actions, store):  # a no_change run whose card message is unsent → `unsent`
async def test_a_compared_run_is_not_closed(actions, store):         # standalone False → refusal `compared`, its text
async def test_a_run_whose_comparison_has_its_verdict_takes_nothing(actions, store, comparisons): ...   # `decided`, all four actions
async def test_an_asking_message_still_unsent_refuses_approve_drop_and_close_and_takes_a_reply(actions, store): ...
async def test_a_stale_version_does_nothing(actions, store):
    out = await actions.act(run.id, "approve", version="2000-01-01T00:00:00+00:00")
    assert (out.done, out.code) == (False, "moved_on") and store.run(run.id).state == "waiting"
async def test_the_current_version_is_taken_and_none_is_no_check(actions, store): ...
async def test_a_run_without_an_asking_message_is_not_approved_by_id(actions, store):
    # waiting, ask_message_ids [] → act(..., "approve") is `unsent`; "drop" and "text" are taken; check(run, "approve") is None
async def test_a_second_press_finds_the_run_taken(actions, store):   # Review Focus 1: two acts in a row → done, then `state`
async def test_a_claim_lost_to_the_runner_is_said(actions, store):   # the store's claim returns None → `state` of the run as it is
async def test_a_take_wakes_the_runner_and_settles_the_message(actions, chat, wake): ...
async def test_offers_are_what_check_would_take(actions, store):     # per state; none while unsent but "text"; no "close" compared
async def test_a_run_from_before_has_updated_at_as_its_version(actions, store): ...   # Review Focus 2
async def test_the_dashboard_line_is_in_the_runs_language(actions, chat):
    # language_of → "uk": chat.note got the catalogue's line — build the expected text from the TEXTS entries of the
    # line's msgid, of "Approve" and of the answer, not from a literal

async def test_a_take_leaves_the_runs_own_language_on_its_buttons(actions, chat):
    # language_of → "uk", the test's own context English: the settle call saw the Ukrainian language current
    # (the fake chat records current language at settle) — a dashboard press must not turn "Скасувати" into "Drop"
async def test_a_refusal_is_not_announced(actions, chat): ...
@pytest.mark.parametrize("note", [returns_false, raises_runtime_error])
async def test_a_line_that_fails_fails_nothing(actions, chat, note): ...   # Review Focus 4
```

- [ ] **Step 2: Run, fail** (`ModuleNotFoundError`). **Step 3: Implement `actions.py`**, moving `_move`'s logic into `take` (it returns the outcome instead of the text; `outcome_text` holds the `tr()` calls with the same literal msgids) and adding the Ukrainian entries for the new msgids. Run `tests/unit/test_tg_i18n.py`: it fails for a catalogue entry no literal uses and for a literal without an entry.
- [ ] **Step 4: Put `SkillReplies` on the layer.** `_act` becomes: the refusal of `self._actions.check(run, what)` answered with `outcome_text`; then, for approve and drop, the message check with `_NOT_LATEST`; then `await self._actions.take(run, what, text)` answered with `outcome_text`. Nothing else of the class changes. Run `tests/unit/test_skillflow_replies.py` **without editing it**: PASS. If a test there fails, the layer differs from today's behaviour: fix the layer.
- [ ] **Step 5: `main.py`**: build one `SkillActions(skill_store, skill_chat, skill_runner.wake, comparisons=comparisons, language_of=_scope_language)` and pass it to `SkillReplies(…, actions=…)`.
- [ ] **Step 6: The suite. Step 7: Commit** `feat(skillflow): one layer for a run's actions, called by Telegram's replies`

---

### Task 3: The board's reader

**Files:**
- Create: `orchestrator/skillflow/runs_board.py`
- Test: `tests/unit/test_skillflow_runs_board.py`

**Interfaces:**
- Consumes: `SkillStore.board`, `DONE_STATES`, `SkillActions.offers`, `version_of`.
- Produces:
  ```python
  DONE_WINDOW = timedelta(days=7)
  DONE_LIMIT, OLDER_LIMIT = 50, 200
  class RunsBoard:
      def __init__(self, store: SkillStore, actions: SkillActions, *, comparisons: ComparisonStore | None = None,
                   ticket_url: Callable[[str, str], str] = lambda scope, key: "",
                   in_reviews: Callable[[str], bool] = lambda scope: False,
                   take_scopes: frozenset[str] = frozenset(),      # the scopes the board's take serves
                   notes_dir: Callable[[SkillRun], str] = lambda run: "",
                   now: Callable[[], datetime] = utcnow) -> None
      def overview(self, older: bool = False) -> dict      # {"runs": [card, …], "take": bool}
      def card(self, run_id: str) -> dict | None           # one card with the detail keys
  ```
- A card (every key always present):
  `id`, `scope`, `ticket_id`, `summary`, `ticket_url`, `skill`, `state`, `phase`, `column` (`"progress"` | `"done"`), `waits_for` (`"you"` for waiting, stopped, interrupted, no_change; `"cleave"` for queued, running, gates, deferred; `""` in Done), `since` (the version's time), `version`, `reason`, `outcome`, `retry_at`, `review_step` (the plan review's step while `phase == "review"`, else `""`), `sending` (an outbox entry that is a card message is unsent), `compared` (not `standalone`), `comparison` (its comparison's state, `""` without one), `pr_number`, `pr_url`, `pr_in_reviews`, `offers` (the list of `SkillActions.offers(run)`, with `"text"` named `"reply"`, plus `"take"` for a Done card in dropped or failed whose scope is in `take_scopes` and whose ticket has no run outside `ENDED_STATES`), `has_text`.
- The detail adds: `text` (`shown["text"]` or `""`), `shown_at`, `model`, `turns`, `tokens_in`, `tokens_out`, `started_at`, `notes_dir`.
- `overview(older)`: `store.board(now() - DONE_WINDOW, DONE_LIMIT)`, or with `older` `store.board(None, OLDER_LIMIT)`; `take` is whether `take_scopes` is not empty.

- [ ] **Step 1: Failing tests**

```python
def test_columns_follow_the_state(board, store):
    # one run per state: progress = queued, running, gates, deferred, waiting, stopped, interrupted, no_change;
    # done = pr_open, dropped, failed; waits_for as the Interfaces say

def test_a_card_offers_what_the_layer_takes(board, store):
    # waiting → ["approve", "reply", "drop"] in this order; no_change standalone → ["reply", "close"];
    # running → []; a compared no_change → ["reply"]; decided comparison → []

def test_a_done_card_offers_take_again_only_where_the_board_takes(board, store):
    # dropped on a scope in take_scopes → ["take"]; with another run of the ticket not ended → []; scope not in it → [];
    # pr_open → []

def test_a_message_still_going_out_is_said_and_offers_no_approval(board, store):   # sending True, offers ["reply"]
def test_the_plan_review_step_is_on_the_card(board, store):     # phase review, review={"step": "answer"} → review_step "answer"
def test_a_run_from_before_draws(board, store):                 # Review Focus 2: no shown, no state_at → has_text False, version updated_at
def test_the_detail_carries_the_text_as_sent(board, store): ...
def test_the_pr_link_knows_reviews(board, store):               # in_reviews(scope) → pr_in_reviews
def test_older_lifts_the_window(board, store): ...
def test_an_unknown_run_has_no_card(board): assert board.card("nope") is None
```

- [ ] **Step 2: Run, fail. Step 3: Implement. Step 4: The file and the suite. Step 5: Commit** `feat(skillflow): the board's reader turns runs into cards`

---

### Task 4: The routes, and the daemon's wiring

**Files:**
- Create: `dashboard/runs_api.py`
- Modify: `dashboard/web.py` (`create_app`), `main.py` (a helper `_board_take` beside `_analyze_callback`, and the wiring)
- Test: `tests/unit/test_dashboard_runs.py` (new), `tests/unit/test_main_skillflow.py` (the wiring)

**Interfaces:**
- Consumes: `RunsBoard`, `SkillActions`, `Outcome`, `outcome_text`; `ManualTake`.
- Produces:
  ```python
  # dashboard/runs_api.py
  def build_run_routes(board, actions, take: Callable[[list[str]], Awaitable[dict[str, list[str]]]] | None = None) -> list[Route]
  ```
  - `GET /api/runs` (`?older=1`) → `board.overview(older)`.
  - `GET /api/runs/run?id=` → `board.card(id)`; 404 `{"error": "run not known"}`.
  - `POST /api/runs/act` body `{"id": str, "what": "approve"|"drop"|"reply"|"close", "version": str, "text"?: str}` → `{"state": "done"|"refused", "text": str, "card": card | null}`. The route maps `reply` to the layer's `text` once, and passes that name to `act` and to `announce`. The answer's text is `outcome_text` under `telegram_language(ENGLISH)`. After a done outcome the line goes out after the answer: the response carries `background=BackgroundTask(actions.announce, what, outcome)`, so a slow Telegram never holds the card. 400 for a body that is not this shape; a `reply` whose text is empty or whitespace is 400 `{"error": "a reply needs a text"}`, one over 4000 characters 400 `{"error": "a reply is at most 4000 characters"}`; `version` is required.
  - `POST /api/runs/take` body `{"keys": [str, …]}`: a list of 1 to 20 strings (the count is checked first, on the list as sent), each matching `[A-Za-z][A-Za-z0-9_]*-[0-9]+` after stripping (a tracker whose keys have another shape, Trello's, is not taken from the board), then upper-cased and duplicates dropped → `{"taken": [...], "refused": ["KEY: reason", …]}`; 404 when `take` is None.
  - Every write goes through the Reviews routes' same-origin JSON check: import `_cross_site` and `_body` from `dashboard/reviews_api.py` (no import cycle), do not copy them.
  - One log line per press: `Dashboard <what> on run <id> (<scope> <ticket>): <done|refused> [<the refusal's text, quoted, at most 300 characters>]`; for a take: `Dashboard take of <n> key(s): <n> taken, <m> refused`. Never the reply's text.
- `create_app(..., runs=None, run_actions=None, run_take=None)`: the routes are registered when `runs` is given.
- `main.py`:
  - a module-level helper beside `_analyze_callback`: `_board_take(intake, switches, *, projects, trackers, skill_repos) -> Callable[[list[str]], Awaitable[dict[str, list[str]]]] | None` — None unless a served repo is on `skill`; else a `ManualTake` built as `_analyze_callback` builds its own, with `staged=` a function that refuses every key it is given with `<KEY>: not found, or its repo is not on the skill flow` (`ManualTake` hands it the keys no tracker knows and the keys routed elsewhere: the board never reaches the staged flow). It is called where the skill flow is built, outside the Telegram branch: the board's take must exist on a daemon whose notifier is not Telegram's too.
  - where the skill flow is built: `RunsBoard(skill_store, skill_actions, comparisons=comparisons, ticket_url=…, in_reviews=…, take_scopes=…, notes_dir=…)`. `take_scopes` is the served scopes on `skill` when `_board_take` returned a callback, else empty, so the field never shows without its route. `ticket_url(scope, key)` is `_jira_url(projects, project_id)` of `dashboard/reviews_api.py` plus `/browse/<key>` (as `reviews-board.js` builds a PR's ticket link), `""` for a project without a Jira URL, read from `projects` at each call. `in_reviews` is membership in `_reviewed_scopes(reviewer_contexts)`, which `main.py` already has.
  - `create_app(…, runs=runs_board, run_actions=skill_actions, run_take=board_take)` in the dashboard branch.

- [ ] **Step 1: Failing route tests** (Starlette `TestClient`, as `tests/unit/test_dashboard_reviews.py`; the layer and the board real, on a store in `tmp_path`, with a recording fake chat):

```python
def test_the_runs_route_returns_the_cards(client, store): ...
def test_without_a_board_the_route_is_absent():            # create_app(bus, store) → GET /api/runs is 404

def test_a_press_is_answered_and_the_run_moves(client, store, chat):
    run = waiting_run(store)
    r = client.post("/api/runs/act", json={"id": run.id, "what": "approve", "version": version_of(run)})
    assert r.json()["state"] == "done" and r.json()["text"] == "Approved — the session goes on."
    assert store.run(run.id).state == "queued" and r.json()["card"]["state"] == "queued"
    assert chat.notes == [(run.id, "🖥 Dashboard: Approve — Approved — the session goes on.")]   # sent after the answer (a background task; the test client runs it)

def test_the_answer_on_the_card_is_english_and_the_line_the_runs_language(client_uk, store, chat): ...
def test_a_stale_card_is_refused_and_redrawn(client, store):     # old version → refused, the exact text, card = the run as it is
def test_a_refusal_is_not_announced(client, store, chat): ...
def test_a_reply_goes_to_the_session_and_ok_is_a_reply(client, store):   # Review Focus 3: text "ok" → pending "ok", approved False
@pytest.mark.parametrize("text", ["", "   ", None])
def test_a_reply_needs_a_text(client, store, text): ...           # 400, the run untouched
def test_close_and_drop_through_the_route(client, store): ...
@pytest.mark.parametrize("body", [{}, {"id": 1}, {"id": "x", "what": "merge", "version": "v"}, {"id": "x", "what": "approve"}, []])
def test_a_malformed_press_is_400(client, body): ...
def test_a_cross_site_write_is_refused(client, store):            # no JSON content type / a foreign Origin → 403, nothing done
def test_the_log_line_never_holds_the_reply(client, store, caplog): ...
def test_take_takes_keys_and_says_why_not(client_with_take):      # fake take: {"valid": ["ACME-1"], "invalid": ["ACME-2: already has a run (waiting)"]}
def test_take_cleans_its_keys(client_with_take):                   # " acme-1, ACME-1 ,acme-2" as a list → ["ACME-1", "ACME-2"]
@pytest.mark.parametrize("keys", [[], ["x"], ["ACME-1"] * 21, "ACME-1", [1]])   # 21 entries: refused before duplicates are dropped
def test_take_refuses_what_are_no_keys(client_with_take, keys): ...
def test_a_reply_over_4000_characters_is_400(client, store): ...
def test_without_a_take_callback_the_route_is_404(client): ...
def test_a_line_that_fails_does_not_fail_the_press(client, store, failing_chat): ...   # Review Focus 4
```

  And for the wiring (`tests/unit/test_main_skillflow.py`), on the helper directly (the file's `_run_main` runs with the dashboard off): `_board_take` refuses a key routed to a repo not on `skill`, and a key no tracker knows, with the exact line, and never reaches a staged callback; it is None when the served repos are all on `both`.

- [ ] **Step 2: Run, fail. Step 3: Implement the routes, `create_app`, the wiring. Step 4: The files and the suite. Step 5: Commit** `feat(dashboard): the routes of the Tickets view`

---

### Task 5: The Tickets view

**Files:**
- Create: `dashboard/static/js/runs-board.js` (pure: no DOM, no fetch), `dashboard/static/js/runs.js` (the view), `tests/js/runs-board.test.mjs`
- Modify: `dashboard/static/js/api.js` (four calls; a 404 of `GET /api/runs` reads as "no skill flow here", as the comparisons' call does), `dashboard/static/js/app.js`, `dashboard/static/index.html` (the sidebar entry `nav-tickets`, **Tickets**, above Board), the stylesheet the Reviews view uses
- In `app.js`, every place a view is named: the hash pattern (`^#\/(board|reviews|comparison|eventlog|settings|ticket)` gains `tickets` — mind that `ticket` is the old detail view's), `loadView`'s dispatch, a `showTickets` that hides the Board's controls and schedules the auto-refresh as `showReviews` does, and the nav binding in `init`.
- `esc` (`helpers.js`) does not escape `'`: every attribute the module writes is double-quoted.

**Interfaces:**
- Consumes: Task 3's card and Task 4's routes, exactly as named there.
- Produces (pure module, the names the view and the tests use):
  ```js
  export const COLUMNS = [{key: 'progress', title: 'In progress'}, {key: 'done', title: 'Done'}];
  export function boardColumns(cards)            // {progress: [...], done: [...]}: progress — waits_for "you" first, the
                                                 // longest wait on top, then the others oldest first; done — newest first
  export function stateLine(card, now)           // one line of text: see the table below
  export function moveText(card, now)            // "waiting for you · 14 min" | "working · 12 min" | ""
  export function buttonsOf(card)                // [{action, label, confirm?}] from card.offers, in this order:
                                                 // approve, drop, close, take
  export function prLink(card)                   // {href, text} | null: "#/reviews/<scope>" when pr_in_reviews, else pr_url
  export function cardHtml(card, view)           // view = {now, result}; everything from the card escaped
  export function panelHtml(detail, view)        // the full text in a <pre>, the buttons, the reply box when "reply" is offered
  export function resultLineHtml(result)         // {state: 'running'|'done'|'refused'|'failed', text}
  export function takeKeys(text)                 // "acme-1, ACME-2 acme-1" → ["ACME-1", "ACME-2"]
  ```
- `stateLine`:

  | Card | Line |
  |---|---|
  | `sending` | `its message is going out to Telegram` |
  | queued | `queued` |
  | running, any phase but review | `working: <phase>` |
  | running, phase review | `plan review: <review_step>` (`read` → `the reader reads the plan`, `answer` → `the author answers`, `relay` → `the stop is on its way`) |
  | gates | `gates` |
  | deferred | `deferred until <retry_at, local HH:MM>` |
  | waiting | `asked you` |
  | stopped | `stopped: <reason>` (`stopped by the skill` without a reason) |
  | interrupted | `interrupted by a restart` |
  | no_change | `no change: <outcome>` |
  | pr_open | `PR #<pr_number>`; `draft PR #<pr_number>` for a compared run |
  | dropped / failed | `dropped: <reason>` / `failed: <reason>` |

  Every card of a compared run whose comparison is not closed has one more line, `compared — the verdict is a Telegram tap` (`compareLine(card)`, exported; `""` otherwise).
- `buttonsOf`: Drop carries `confirm: 'Drop <ticket_id>? Nothing more is pushed.'`; Close and Take again none.
- The view (`runs.js`), built like `reviews.js`: a `results` map per card id and a `running` set; a press shows `Working…` on its card, a second press on a card that waits is answered on the card; the route's answer is shown on the card (its first line) and in the panel (all of it); a refused press whose answer carries a card redraws that card; after every press the board is loaded again. A click on a card opens the panel (`GET /api/runs/run`). The field under the board sends `takeKeys(value)` to the take route and shows the taken keys and each refusal line under it; it is drawn only when the overview's `take` is true. A checkbox "show older" loads with `?older=1`.

- [ ] **Step 1: Failing tests** `tests/js/runs-board.test.mjs`, with a `card(fields)` factory as `tests/js/reviews-board.test.mjs` has its `pr(...)`:
  - `boardColumns`: the order rules above, with five cards whose expected order is written out;
  - `stateLine`: one case per row of the table, the three review steps, `running` in the phase `gates`; `compareLine` for a compared card with an open, a closed and no comparison;
  - `moveText` for a waiting and a working card at a fixed `now`;
  - `buttonsOf`: order from shuffled `offers`; Drop's confirm text; `reply` gives no button (it is the panel's box);
  - `prLink`: Reviews link, forge link, none;
  - `cardHtml` and `panelHtml` with a `summary`, `reason` and `text` holding `<script>alert(1)</script>` and `"><img src=x onerror=alert(1)>`: the output holds no `<script` and no `<img`, and holds the escaped text (Review Focus 5);
  - `panelHtml`: the reply box only when `reply` is offered; "the message is in Telegram" when `has_text` is false;
  - `takeKeys`: commas, spaces, new lines, case, duplicates, junk dropped.
- [ ] **Step 2: Run** `node --test tests/js/runs-board.test.mjs` — fail. **Step 3: Implement the pure module. Run: PASS; then all of** `node --test 'tests/js/*.test.mjs'`.
- [ ] **Step 4: The view, the API calls, the route and the sidebar entry.** Read `reviews.js`, `app.js` and `api.js` first and follow their structure (how a view is registered, how the auto-refresh timer is set and stopped, how the panel opens and closes, how `esc` is used). No new library.
- [ ] **Step 5: The unit suite (some tests read the static files' list) and the JS tests. Step 6: Commit** `feat(dashboard): the Tickets view`

---

### Task 6: /status counts skill runs

**Files:**
- Modify: `integrations/telegram/handlers/status.py`, `integrations/telegram/command_handler.py` (`_handle_status`), `main.py` (hand the handler a reader of runs), the Ukrainian catalogue that holds the status texts
- Test: the existing tests of the status handler and of the command handler's status (find them with `grep -rl "format_summary\|_handle_status" tests/unit`)

**Interfaces:**
- Consumes: `SkillStore.board`, `DONE_STATES`.
- Produces: the command handler takes `skill_runs: Callable[[], list[SkillRun]] | None = None` (the runs not in `ENDED_STATES`, so a run with a PR is among them; `None` on a daemon without the skill flow), and `StatusHandler.format_runs(runs: list[SkillRun]) -> str` — `""` when none of them waits or works; else a block in the summary's style, appended after the staged block only when it is not empty:

  ```
  Skill runs
  Waiting for you (2):
    ACME-1 — a question
    ACME-2 — stopped: gates still failing after 2 rounds: test
  Working (1): ACME-3
  ```

  The wait's words: `a question` (waiting), `stopped: <reason>` / `stopped by the skill`, `interrupted by a restart`, `no change: <outcome>`. A reason is cut at 80 characters. Runs with a PR are not counted.
- `status KEY`: when no workspace has the key and a run of the reader has it (the newest of that ticket), the answer is that run: key, title, state, the same wait or work words, the PR's URL when it has one, and since when (`state_at`); no buttons. Workspaces keep the first say. `_resolve_key`, which turns `status 12` into a key, is given the runs' ticket keys beside the workspaces'; an ambiguity is answered as today.

- [ ] **Step 1: Failing tests**: `format_runs` for no runs, waiting runs of each kind, working runs, a long reason cut; the summary with and without the block (the summary without runs is byte for byte today's); `status KEY` for a waiting run, for a run with a PR open, by its number alone, and for a key both a workspace and a run have (the workspace's answer); the Ukrainian catalogue has every new msgid.
- [ ] **Step 2: Run, fail. Step 3: Implement. Step 4: The files and the suite. Step 5: Commit** `feat(telegram): /status counts skill runs`

---

### Task 7: Documentation

**Files:**
- Modify: `docs/dashboard.md`, `docs/skill-flow.md`, `docs/telegram.md` (only if it describes `/status`)

No test. Each statement is checked against the code of Tasks 1–6 in the worktree; where the code and the spec differ, the documentation says what the code does and the report names the difference.

- [ ] **Step 1: `docs/dashboard.md`**: the sidebar's list; a section "Tickets view" after "Board view" (the two columns and what puts a run in each, the order, the card's lines with the table of Task 5, the buttons and when each shows, the panel, the reply box, Close, the take field and when it is there, "show older", what a card shows while its message is going out, the stale-card refusal, the line in Telegram, the log line); the REST list gains the four routes.
- [ ] **Step 2: `docs/skill-flow.md`**: "No dashboard card yet" becomes the card (keep the anchor's sense: a heading that says where a run shows); the sentence "the dashboard shows the comparisons, not the runs" and its sqlite query stay as the way to list every run; "Replies and buttons" gains a paragraph on the dashboard's presses (the same rules, the version in place of the newest-message rule, Close, no age limit); "States" says where each state's card is; `/status`; Known limits: a run with a PR stays in Done and is not followed to its merge; the board's take never starts the staged flow.
- [ ] **Step 3: Grep the diff for the private strings. Commit** `docs(dashboard): the Tickets view`

---

## After the tasks (the controller's, not a task)

1. Whole-branch review, one fix wave, re-review.
2. **Host check:** the dashboard of the branch on a copy of the live database (a second process on another port, no Telegram, no runner), the Tickets view opened in headless Chrome: screenshots of the board with the live runs' cards, of a panel, of a refused stale press and of the take field's absence on a daemon on `both`; then, on the copy, a run put into `waiting` by hand to press Approve, Drop and Reply against the layer.
3. **Rollout**, each step at the operator's word: merge, restart, push.
