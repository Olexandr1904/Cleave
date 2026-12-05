# A board of skill runs — Design

Project 4 of seven in [The skill flow replaces the staged flow](2026-12-01-skill-flow-replaces-staged-design.md).
Status: written 2026-12-04, approved by the operator on 2026-12-05.

## Decisions (operator, 2026-12-04)

- A ticket's card moves to **Done** once its pull request is open. From there the PR is run from the Reviews view,
  which already shows every PR the operator has a part in, whoever opened it.
- That is a temporary split: later the two views may become one board with a filter. Nothing here is built for
  that merge, and nothing may make it harder.
- No objection to the rest as proposed: a new view beside the old Board; one action layer that Telegram and the
  dashboard both call; the run keeps its newest message for the card; a compared run's verdict stays a Telegram
  tap.

## Intent

A ticket of a repo on `ticket_flow: skill` has no card on the dashboard: it is steered from Telegram alone. That
is the last thing that keeps the live repo on `both`. The operator runs every PR move from the Reviews view and
wants the same for tickets: see what is in progress and whose move it is, read the session's question or plan,
approve, drop or answer it, and take a new ticket, each press answered on its card.

## How it works today

- **The Board view** is a grid of the staged flow's workspaces, read from `state.json` files on disk
  (`dashboard/web.py`, `dashboard/static/js/board.js`). It has no columns, no drag, and answers a press with an
  alert and a reload. It knows nothing of skill runs.
- **The Reviews view** is the pattern to follow: four columns, a pure module that turns a PR's data into lines and
  buttons (`reviews-board.js`, tested in `tests/js/`), a press answered on its card (`reviews.js`: a result per
  card, "Working…" while it waits), one log line per press in the daemon log (`reviews_api.py`), and the press
  announced as a `🖥 Dashboard: …` line in the PR's live Telegram message. Its actions are one layer
  (`ReviewerActions`) that Telegram and the dashboard share.
- **A skill run's actions are tied to Telegram.** `SkillReplies` (`orchestrator/skillflow/replies.py`) finds the
  run through the anchor of the message that was pressed or replied to, and takes Approve and Drop only from the
  run's newest asking message (`ask_message_ids`). The decision itself is a pure function (`_move`), and the claim
  (`SkillStore.claim`), the runner's wake and `SkillChat.settle` need only the run.
- **Taking a ticket by hand** (`analyze KEY`) needs only ticket keys. On a daemon that serves a repo on `skill`
  the callback is `ManualTake`, which takes a key routed to a repo on `skill` itself and passes every other key
  to the staged flow's `analyze`; on a daemon without such a repo (the live host today, on `both`) the callback
  is the staged flow's alone.
- **The run does not keep the text it showed the operator.** The message is built into the outbox, translated
  once before it is sent, and after the send it lives only in Telegram and in the live-message row.
- **A run's `updated_at` is no time of its state:** it moves with every save (a part sent, a translation kept,
  the worktree swept).
- **`SkillStore`** reads runs by id, by ticket and by state; it has no read for "the board".
- **`/status`** counts staged workspaces only.
- **The only run data on the dashboard** is the Comparison section, read-only, for runs of a repo on `both`.

## Goals

1. A **Tickets view** with a card for every skill run: **In progress** and **Done**.
2. Every action Telegram offers on a run is on its card: Approve, Drop, a typed reply, and taking a ticket by its
   key. Each press is answered on the card.
3. One set of rules for an action, whoever calls it.
4. A press from the dashboard shows in the ticket's live Telegram message as a line of its log.
5. `/status` counts skill runs.

## Non-goals

- One board with the Reviews view; a "Pull request" column; asking the forge whether a PR was merged.
- The "Assigned to me" column and the drag (project 6).
- The comparison's verdict buttons on the dashboard: the comparison goes with the staged flow in project 5.
- Any change to the old Board view, which goes in project 5 too.
- Reviewer jobs in `/status`.
- A Close button in Telegram (below); push updates instead of the 30-second poll.

## Anti-goals

- **An approval from a stale card.** A press acts only on the run as the card showed it.
- **Two rule sets.** No copy of "which state takes which action" in the dashboard's Python or JavaScript.
- **A press without an answer on its card**, a refusal included.
- **The dashboard reshaping Telegram.** It adds a log line to the run's live message and nothing else: it never
  sends, replaces or deletes a message. A failure of that line never fails the press.
- **A typed reply in a log.**
- **A press that gets past the comparison's verdict**, or a write request from another site.

## Approaches

**The actions.** (a) The dashboard passes the run's `ask_message_ids` and poses as a Telegram press: no new code,
but the answer goes to Telegram and the guard is the wrong one. (b) The dashboard gets its own copy of the rules:
two rule sets. (c) Chosen: the rules move into one layer keyed by the run's id, `SkillReplies` keeps what is
Telegram's (anchors, the age of a reply, the comparison's taps) and calls it, the dashboard calls it too — as
`ReviewerActions` is shared today.

**The card's text.** (a) Read it from the live-message row: only live messages are there, so a PR message that
leaves tracker writes to the operator, which is sent as an ordinary message, would never show. (b) Keep the text
on the run when the message is built: the card would then show, and let the operator approve, a question
Telegram has not got yet, and that message would later go out with buttons for a run that had moved on.
(c) Chosen: the run keeps the newest message **as it was sent**, set at the send. The rule that follows is one
sentence: the card shows what Telegram got, and offers Approve and Drop when Telegram's own message does.

## The board

```
In progress                      Done
┌────────────────────────────┐   ┌────────────────────────────┐
│ ACME-12  Login loops       │   │ ACME-9   Export misses…    │
│ fix-this · waiting for you │   │ PR #214 → Reviews          │
│ asked 14 min ago           │   │ opened 2 h ago             │
│ [Approve] [Drop]           │   ├────────────────────────────┤
├────────────────────────────┤   │ ACME-3   Old crash         │
│ ACME-14  Add the filter    │   │ dropped · yesterday        │
│ implement-this · working   │   │ [Take again]               │
│ gates, 12 min              │   └────────────────────────────┘
└────────────────────────────┘
Take a ticket: [ KEY, KEY … ] [Take]                  □ show older
```

**Times.** "Since when", the order and the Done window all read the time the run entered its state (below), not
`updated_at`.

**Columns.** A run is **In progress** in the states `queued`, `running`, `gates`, `deferred`, `waiting`,
`stopped`, `interrupted` and `no_change`; **Done** in `pr_open`, `dropped` and `failed`. A run that ended without
a change (`no_change`: not an app bug, owned elsewhere) stays In progress, waiting for the operator, as the
project's first design decided; it leaves through Close (below) or a reply.

**Order.** In progress: the cards that wait for the operator first (`waiting`, `stopped`, `interrupted`,
`no_change`), the longest wait on top; then the working ones, the oldest first. In progress has no window: every
card there waits for someone. Done: the newest first, the last seven days; "show older" lifts the limit to the
newest 200.

**A card** shows: the ticket key and title, both links to the tracker; the skill; whose move it is and since
when; one line of state — the phase for a working run (`work`, the plan review and its step, `commit`, `gates`,
`push`), the reason for a stopped one, the outcome for `no_change`, the retry time for `deferred`; for a run with
a PR, its number and a link (below); for a run of a repo on `both`, "compared — the verdict is a Telegram tap";
its buttons; and the answer to the last press on it.

**The PR link** of a Done card opens the Reviews view at the run's repo when reviewer mode serves it, with the PR
named; otherwise the PR on the forge.

**The panel.** A click on a card opens a panel, as a PR's in Reviews: the run's newest message in full, as Telegram
got it (the session's question or plan with its plan-review block, a stop's reason, the gates' output); the
buttons; a text box with Send for a reply; the links; and the run's facts (skill, model, phase, turns, tokens,
when it started, the notes directory's path on the host).

## The actions

| On the card | Shown when | Does |
|---|---|---|
| **Approve** | the run takes an approval (`waiting`, `stopped`, `interrupted`) and its asking message is out in Telegram | what Telegram's Approve does: the session goes on, or the run continues from its step |
| **Drop** | the run can be dropped: `queued`, `deferred`, `waiting`, `stopped`, `interrupted` | what Telegram's Drop does. Asked once more before it is sent ("Drop ACME-12? Nothing more is pushed.") |
| **Reply** (the panel's box) | the run takes a reply: the three above and `no_change` | what a typed reply in Telegram does |
| **Close** | `no_change`, a run of a repo on `skill` only | new: the run becomes `dropped` with the reason `closed by the operator`, and its card goes to Done. Its worktree is then swept as any dropped run's; the tracker is not written to; the ticket can be taken again. The answer: `Closed. Nothing was pushed.`, or Drop's wording for a branch that was pushed. Not while the run's message is still going out. A compared run has no Close: its comparison's verdict ends it |
| **Take again** | Done cards in `dropped` or `failed` of a repo on `skill`, when the ticket has no other run that has not ended | takes the ticket by its key, as below |
| **Take a ticket** (the field under the board) | when the daemon serves a repo on `skill` | takes each key that is routed to a served repo on `skill`, as `analyze KEY` does there, and answers with the keys taken and, for each refused, the reason, in the lines Telegram gives. A key no tracker knows, or one routed to another repo, is refused (`ACME-1: not found, or its repo is not on the skill flow`): the board never starts the staged flow |

Which buttons a card has is decided on the server, from the same tables the action layer checks, and sent with
the card; the page draws what it is given.

**One layer.** A new `SkillActions` holds what `SkillReplies._act` and `_move` hold today, keyed by the run's id:
the run is known; its comparison, if it has one, is still open; its state takes the action; for Approve and Drop,
no asking message of the run is still unsent in its outbox (a check about the run, so it moves into the layer
and holds for both callers); then the move, the claim from the state that was read, the runner's wake and
`SkillChat.settle`. Between the read of the run and the claim there is no `await`, as today: the comparison
cannot be decided in between. The layer returns an outcome, not a text: what was done or which refusal, with
its values (the branch, the phase, the state). One function turns an outcome into its text in the language
that is current, so Telegram's caller gets today's texts in the run's language, and the dashboard renders the
same outcome twice, in English for the card and in the run's language for Telegram.

`SkillReplies` keeps finding the run by its anchor, the fifteen-minute age of a reply, the check that a press is
on the run's newest asking message, and the comparison's taps, and calls the layer; its behaviour and texts do
not change, and its tests stay as they are.

**The dashboard's guard.** A card carries the run's version (the time it entered its state), and a press sends it
back. A run that changed state since is refused: `The run has moved on since this card was drawn; nothing was done.` — and the card
is redrawn. This stands where Telegram's "not this run's latest message" stands. A reply typed on the dashboard
has no age limit: the version is its guard.

**The answer.** The route returns the layer's answer, and the card shows it (the first line on the card, all of it
in the panel), "Working…" while the press waits; a second press on a card that waits is refused on the card. The
board's own words are English, as the rest of the dashboard.

**In Telegram.** After a press that did something, the run's live message gets one log line through
`SkillChat.note`, in the run's language: `🖥 Dashboard: Approve — Approved — the session goes on.` A refusal is
not announced. The line goes out after the card got its answer. Whatever the press changes on the Telegram
message (the Drop button `settle` leaves) is in the run's language too, not the dashboard's. `settle` already leaves the Telegram message with Drop alone, as after a Telegram press.

**In the log.** One line per press in the daemon log, as the Reviews view writes: what, the run, the scope and
ticket, the outcome, and for a refusal its reason. A reply's text is never in it.

## What the run keeps

`SkillRun` gains two things.

**`shown`**: the text of the newest message the operator was sent about the run, as it was sent (translated when
the project's language asks for it), and when. It is written where a sent message leaves the outbox, with the
store's own write, and carried back into the runner's object as the outbox is, so that a later save of that
object does not undo it. Every message that comes with a change of the run's state counts, live or not: the
question, a stop, the interruption, no change, the failure, and the PR message, also the one that leaves tracker
writes to the operator. The lines sent while a run goes on (the result note, the worktree line) and the deferred
line do not replace it. A run stored before this has none: its card shows its state and reason, and the panel
says the message is in Telegram.

While a run's newest message is still on its way out, the card shows the state with "its message is going out to
Telegram" and offers no Approve or Drop; the text and the buttons appear with the send.

**`state_at`**: when the run entered its present state, set with every change of state (the runner's, an
action's claim, the recovery after a restart) and by nothing else. A run stored before this falls back to
`updated_at`.

`SkillStore` gains one read for the board: every run not in Done, and the Done runs of the window asked for,
newest first, capped.

## The routes

A new `dashboard/runs_api.py`, registered only when the daemon serves a repo with the skill flow (the page reads
a 404 as "no skill flow here", as it does for the Comparison section):

- `GET /api/runs` (`?older=1`): the cards of both columns.
- `GET /api/runs/run?id=`: one card with the full text.
- `POST /api/runs/act` `{id, what, version, text?}`: a press; returns the state of the answer and its text.
- `POST /api/runs/take` `{keys}`: takes tickets; returns the keys taken and the refusals.

Write requests are same-origin JSON, as the Reviews routes check. The app is given the action layer, the board's
reader and the take callback where it is given the reviewer's today.

## The page

A sidebar entry **Tickets** (`#/tickets`) above Board. A pure module builds columns, order, a card's lines and
buttons from the route's JSON, tested in `tests/js/` like `reviews-board.js`; a second file draws it and keeps
the per-card results. It refreshes on the same 30-second timer, and after every press.

## /status

The summary gains a block for skill runs: how many wait for the operator, with their keys and what each waits on
(a question, a stop, an interruption, no change), and how many work. Runs with a PR are not counted: nothing
tells an open PR from a merged one here. `status KEY` answers
for a run's ticket too: state, phase, reason, PR, since when. No buttons: the run's live message has them.

## Rollout

Code only: a merge and a restart. No config key. Runs stored before it show without their text. Back: revert and
restart; the new field is ignored by the old code.

## Tests

- The layer: every action in every state (taken, refused, the refusal's text), the comparison's lock, the lost
  claim; `SkillReplies`' existing tests unchanged.
- Close: `no_change` → `dropped` with its reason; refused in every other state and for a compared run; the ticket
  can be taken again.
- The version guard: a press with an old version does nothing and says so; a save that is no change of state
  (a part sent, a translation kept, the sweep) does not age a card.
- An asking message still unsent: Approve and Drop refused for both callers, a reply taken.
- The outcome rendered in two languages from one action.
- `shown`: set at the send by each message that comes with a change of state, the non-live PR message included,
  with the text as sent; not by a line sent while the run goes on, nor by the deferred line; still there after
  the runner's next save of its own object, and after a restart's recovery message is sent.
- `state_at`: moved by every change of state and by nothing else.
- Take: a key of a repo on `skill` taken; a key routed elsewhere refused without reaching the staged flow; no
  field and no Take again on a daemon that serves `both` only.
- The board's read: columns by state, the order, the window, the cap, which buttons each card gets.
- The routes: each action through to the store; the take's answer; a cross-site write refused; the log line
  without the reply's text; the note sent after a press that did something and not after a refusal; a note that
  fails does not fail the press.
- The page's module: columns, order, lines and buttons from fixtures.
- `/status` with and without runs, no PR count; `status KEY` for a run.

## Documentation

`docs/dashboard.md` (the Tickets view, its routes), `docs/skill-flow.md` ("No dashboard card yet" becomes the
card; the sentence that the dashboard shows comparisons, not runs; Close; `/status`), `docs/telegram.md` if it
describes `/status`.

## Left to the builder

- The field names of the card's JSON, and the exact wording of the card's lines.
- Whether the Reviews view can open one PR's panel from a link, and the link's form.
- The wording and layout of the `/status` block, in the summary's existing style.
- The panel's layout and the styles, following the Reviews view's.
