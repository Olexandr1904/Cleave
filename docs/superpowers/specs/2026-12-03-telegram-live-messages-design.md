# Telegram live messages — Design

Status: written 2026-12-03, amended 2026-12-04 after an independent review of the plan (job kinds on one PR,
turn state on a line, fallbacks). The operator set the direction on 2026-12-02 and 2026-12-03 and asked for it to be
written and built without a further round of questions; the choices marked "my call" below are the author's.

## Decisions (operator, 2026-12-02 / 2026-12-03)

- Telegram is a control panel, not a history: the chat shows what is live and what can be pressed.
- One message per ticket. A new status for it either replaces the old message (the old one is deleted, so there
  is no duplicate) or edits it (so there is no spam).
- The message carries the history of the presses made on it.
- Of the four messages one "Push + reply all" sends today (checking before the push, pushed, checking before the
  post, posted), only the result is wanted.
- The staged flow is on its way out and the skills stay: nothing here is built for the staged flow's messages.

## Intent

Since 2026-11-20 Cleave sent 530 messages to the operator's chat and edited 9. Every event is a new message:

| Share | What |
|---|---|
| 45% | Answers to the operator's own presses. One "Push + reply all" is four replies |
| 12% | "your turn — merge" lines, repeated when a turn comes and goes (one PR got the same line nine times) |
| 12% | Skill-run messages: a question, the answer's acknowledgement, the PR message |
| 12% | The job messages with buttons — the panel itself |
| 13% | The staged flow's messages (untouched here) |

After this project a PR, and a ticket before it has a PR, has one live message. A press is answered inside that
message, as a line of its log. A new status for the same PR replaces the message or edits it. What the chat
holds is then a list of live things, each with its current state, its buttons and what was last done to it.

## How it works today

- `TelegramAdapter.send_message` sends plain text, with buttons and a reply target. `edit_message` replaces the
  text only; Telegram removes an inline keyboard when an edit does not pass one. `set_buttons` replaces the
  keyboard. `delete_message` exists; the skill flow uses it for a message it could not anchor.
- **Reviewer mode.** `JobRunner._deliver` sends a job's message in parts (at most 3900 UTF-16 units each), the
  buttons on the last, and keeps the ids in `JobRun.message_ids`. The text comes from the saved run alone.
  Every part is a reply anchor to the job (`anchors` in reviewer.db).
- A tap or a typed reply is run by `ReviewerReplies`: `_start` answers a progress line, `ReviewerActions.run`
  hands each text to `say`, and `ReviewerReplies._answer` sends each one as a reply to the message, anchored like
  it. `refresh_buttons` then sets the job message's buttons from the job's state. A command run from the
  dashboard is announced by `announce_dashboard` as one more reply.
- A turn that queues no job ("merge", "resolve_conflicts", "finish_draft", "request_review") is a line of
  `plan_jobs` (`lines.turn_line`), sent by `ReviewerService._finish` once per new turn. `BoardUpdate.gone_turns`
  is computed and not sent anywhere.
- **Skill flow.** A run's messages go through its outbox: `SkillRunner._send_outbox` sends an entry with
  `SkillChat.send` (parts, each anchored to the run), and the ids of an entry with buttons become
  `SkillRun.ask_message_ids`. `SkillReplies` answers a tap or a reply with `SkillChat.answer`, a reply to the
  message ("Approved — the session goes on."). The buttons of an answered question stay on it.
- Both flows keep their state in reviewer.db. A skill run has `scope` ("<project>/<repo>", the reviewer's scope
  format), `ticket_id` and, once published, `pr_url`.

## Goals

1. A press on a job message, a skill-run message or from the dashboard changes that message: a log line with the
   time, the command and its result. No reply is sent when the result fits a line.
2. One live message per subject. A new message about the same subject takes the place of the old one, which is
   deleted, and carries its log over.
3. A turn line never repeats: a PR has at most one, and a PR with a job message shows its turn inside that
   message.
4. A skill run's messages and the reviewer's messages for the PR it opened are one chain: the PR message replaces
   the run's last message, the reviewer's first message for that PR replaces the PR message.
5. Nothing that works today is lost when the live layer cannot act: every path falls back to today's message.

## Non-goals

- The staged flow's messages (`orchestrator/notify.py`, `ticket_announce.py`, `command_handler.py`), the
  comparison messages of the `both` setting, and the command answers (`/status`).
- Messages sent before the deploy: they stay as they are, and a press on one is answered as today.
- Deleting the operator's own messages.
- A switch to turn the layer off. Rolling back is reverting the merge.

## Anti-goals

- A message that waits for the operator must never disappear because of an unrelated message. A message of one
  flow with buttons on it is not replaced by a message of the other flow.
- An edit must never drop a keyboard that should stay, or bring back one that was removed.
- A result the operator has to read in full (a partial post, a refusal with its reasons) must not be cut to fit
  a line: it stays a message.
- No failure of the live layer may stop a post, a push, a poll or a run. It logs and falls back.

## Approaches

1. **One service owns every message of a ticket.** The flows stop sending and report state to a service that
   renders the ticket's message from sections. One message, always; but both flows' rendering, anchors, outbox
   and retry logic move into it. Too large a change to code that works, and the reply routing of one message
   owned by two flows has no clean answer.
2. **A live layer that adopts what the flows send (chosen).** The flows keep rendering, sending and anchoring
   their messages. After a message is out, a small layer adopts it as the live message of its subject: it
   deletes the subject's previous message, carries the log over, and from then on edits the message for log
   lines, state and buttons. Small, falls back naturally, and each message keeps one owner.
3. **Merge the four answers of a press into one reply.** Cheap, and the chat still only grows.

Approach 2. It was first offered in two steps (reviewer first, skill runs with a later project) because the
skill flow was being rewritten; that work is merged, so both are built here.

## The design

### Subjects

A live message is about one **subject**:

- a PR: `"<scope>#<number>"` (a skill run's PR message, a turn line);
- a reviewer job's message: `"<scope>#<number>/<kind>"`, the kind being review, recheck, address or findings;
- a ticket that has no PR yet: `"<scope>:<ticket>"` (a skill run before it publishes);
- a repo's poll: `"<scope>!poll"` (the poll-failed and readiness-failed lines).

A skill run's subject is the ticket until `pr_url` names a PR (`…/pull/<n>` or `…/merge_requests/<n>`), then the
PR; its first message under the PR subject also replaces the ticket subject's message. So "one message per
ticket" holds wherever a ticket has one PR, and two PRs of one ticket (a stack, a comparison's two sides) keep
one message each: keyed by the ticket, their messages would delete each other's buttons.

A job's message is keyed by its kind because jobs of different kinds stand on one PR at once, each with buttons
that still work: a review waiting for its Approve beside the re-check of an earlier one, a self-review beside
the fix of its findings, a threads fix beside a findings fix. Only a newer job of the same kind supersedes a
job. So a job's message always replaces the previous message of its kind, and it also replaces the PR
subject's message and the messages of the PR's other kinds that have **nothing left to press** (no button but
Diff). A PR therefore shows one message, except while two of its jobs both wait for a press.

### The live layer: `orchestrator/tg_live.py`

One row per `(chat_id, subject)` in a new table `live_messages` of reviewer.db (a migration in
`orchestrator/reviewer/db.py`): `message_ids`, `parts` (the text of each part as sent), `short` (the collapsed
text, may be empty), `buttons`, `owner`, `state` (one line, may be empty), `log` (at most 5 entries) and
`touched_at`.

`owner` is `"job:<job id>"`, `"run:<run id>"` or `"line"`. Its part before the colon is the owner's **family**.

`LiveMessages(notifier, store, now, local_time)` has these operations. Each takes the layer's one lock, saves the
row before it calls Telegram, never raises (it logs the exception's class), and returns whether it acted:

- **`adopt(chat_id, subject, message_ids, parts, buttons, *, owner, short="", replaces=(), take=None)`** — a
  message that is already out becomes the subject's live message. Every row it takes over (the subject's own, and
  those of `replaces`) gives its log, merged with the rows oldest-touched first. The state is the subject's own
  row's, else that of the first row of `replaces` that has one; a closed row gives none. The new message's footer
  is edited first, then the old messages are retired, whether or not that edit worked. When the footer is not
  empty the last part is edited to show it. A row with buttons and another family is never taken over: when it is
  the subject's own row the adoption is refused (returns False, nothing changes, the new message stays an ordinary
  message); when it is one of `replaces` it is left alone. `take`, when given, is asked under the layer's lock
  about each `replaces` row and can leave it alone (the reviewer leaves a job message of another kind that still
  has a button to press).
- **`begin(chat_id, subject, label, *, owner="")`** — a log entry `— 13:50 <label> → ⏳`, returned as a
  handle with `add(piece)` (a result piece, a text with or without links:
  `— 13:50 <label> → pushed 5a6b7c8d9 · replies 1 2 posted`) and `end()` (drops the ⏳). None when the subject
  has no live message (with `owner`, none of that owner's), or when the entry could not be shown whole (it is
  taken back out: nothing would end it).
- **`note(chat_id, subject, text, *, owner="")`** — a log entry that is one line: `— 13:50 <text>`, the text
  with or without links. With `owner`, only in that owner's.
- `begin`, `add` and `note` say whether the message shows the entry now, whole. When the edit failed, or the
  entry is left out of the text or cut to fit the limit, they say no, and the caller sends today's message
  instead: an answer never vanishes. A note or a piece they say no to stays in the row for the next edit. An
  edit Telegram refuses because the message is gone (the operator deleted it: "message to edit not found")
  removes the row; any other error ("chat not found" too) keeps it.
- **`set_buttons(chat_id, subject, owner, buttons, *, ids=None)`** — only when the row is that owner's; the
  keyboard and the stored buttons change together. With `ids`, only while the live message is the one of those
  ids: a newer message of the same owner keeps its own buttons.
- **`collapse(chat_id, subject, owner)`** — the body becomes `short`: every part but the last is deleted, the
  last is edited. Nothing when `short` is empty or the row is another owner's.
- **`turn(chat_id, subject, state, line, send, *, quiet=False)`** — the PR's turns changed. `send(line)` sends
  the full turn line as today and returns its message id.
  - No row, or the row is a `line`: the line is sent and adopted as a `line` (the old line is retired). The
    row keeps `state` without showing it (a line is its own state), so a job's message that replaces the line
    shows the turn.
  - The row is a job's or a run's message: `state` becomes its state line. If the message was touched (adopted,
    pressed, moved) in the last 10 minutes it is edited in place, silently: the operator is looking at it.
    Otherwise it **moves**: its parts are sent again at the bottom of the chat (with sound, quiet hours aside),
    the owner's family re-anchors the new ids, the old parts are retired.
  - `quiet` (a turn went, others stand): nothing is sent and nothing moves. A job's or a run's message is
    edited in place, a line's text is edited in place.
- **`clear_turn(chat_id, subject)`** — the turn is gone: a `line` is deleted with its row; a job's or run's
  message loses its state line, silently.
- **`close(chat_id, subject, state, *, family="")`** — the PR left the board: a `line` is deleted with its row;
  a job's or run's message gets `state` as its state line, loses its buttons for good (a later `set_buttons` on
  the closed row does nothing) and collapses. With `family`, a message of another family is left as it is: the
  reviewer closes job messages only, never a run's, and then takes the turn off a run's message on the PR
  (`clear_turn`): no turn stands on a PR that left the board.
- **`line(chat_id, subject, text, send)`** — send a line and adopt it as a `line` (the repo's poll lines).

**Rendering.** The last part of a message is its text, then, when there is a state or a log:

```
<the part's text>

→ your turn — merge
— 12:22 push and post → pushed 0f1e2d3c4 · replies 1 2 posted
— 13:04 🖥 Dashboard: push — done
```

Log entries are oldest first, the time is the host's local time. Telegram's limit is 4096 UTF-16 units: when the
part and its footer are longer, the oldest log entries are left out of the text (they stay in the row), and a
single entry that still does not fit is cut. A link is a `text_link` entity on a word of a log entry (the commit
hash, a reply's number): the body stays plain text, and offsets are counted in UTF-16 units.

**Retiring a message.** Each of its parts is deleted. Telegram refuses to delete a message older than 48 hours:
a part that a newer message replaces is then edited to `Moved: the newest message about this is below.`,
without buttons; a line that is only removed (its turn went, its PR left the board) is left as it is. A part
that can be neither deleted nor edited is logged.

**Moving a message.** The parts are sent again in order (the last with footer, buttons and links). The row is then
saved with the new ids, and the family's handler, registered with `on_move(family, handler)`, gets
`(chat_id, owner, old_ids, new_ids)`; then the old parts are retired. A send that fails, a row that cannot be saved
or a handler that raises ends the move: the row keeps the old ids, the parts already sent are deleted (one that
cannot be deleted loses its keyboard), the old message stays live and gets the state line by an edit. A moved
message whose new parts are not anchored would take neither a tap nor a reply.

**A restart.** `⏳` marks are dropped from every row at start (`settle()`), without an edit: the next edit of a
message shows it without them. Rows untouched for 30 days are removed, except a row with buttons: they still
act, and the row is what keeps them right.

### The adapter

- `edit_message(chat_id, message_id, text, buttons=None, links=None)`: the keyboard of `buttons` (none: no
  keyboard) and `text_link` entities of `links` (`(offset, length, url)` in UTF-16 units). "Message is not
  modified" is not an error. An edit Telegram asks to retry later (a press ends with up to three edits of one
  message) is tried once more after the wait Telegram names, at most 5 seconds.
- `send_message(..., links=None)`: the same entities. A reply to a message that no longer exists is sent without
  the reply target, not refused.

### Reviewer mode

- **The job message.** `ReviewerChat` gets the layer and the reviewer's part of it: `card(job, message_ids,
  parts, buttons, short)`, `press(job, label)`, `note(job, text)`, `set_buttons(job, message_id, buttons)`,
  `collapse(job)`, `turn(...)`, `clear_turn(...)`, `close(...)`. `JobRunner._deliver` calls `card` once every
  part is out. `short` is the message's first two lines and the PR's URL (the title, the counts, the link).
  `card` names in `replaces` the PR's subject and the subjects of the PR's other job kinds whose rows have no
  button but Diff. A run whose message was adopted is marked (`JobRun.live`). Once another owner's message
  is the live one of its kind, nothing sets buttons on the job's message again (it was deleted, or reads
  "Moved"); when the kind has no row at all (pruned, or not read) the buttons are set on the message itself,
  as for a message never adopted.
- **Moves.** The `job` family's handler anchors every new id to the job and sets `JobRun.message_ids` to them.
- **A press.** A post or a push opens a log entry labelled with the command as `grammar.describe` words it,
  instead of answering the progress line; it does so first thing in the command's tracked task, so the
  Telegram handler never waits on the layer's lock. A command not started at shutdown has no entry: its
  progress line is answered, as before. `ReviewerActions.run` gains `told`, a callback that gets each text
  with what it is: `progress` (a line that says work started), an `outcome` (a `PostOutcome`: its state, text,
  and a `brief` with links when it has one), or an `answer`. With `told` given, `say` is not called.
  `ReviewerReplies` puts an outcome's `brief` into the entry; an outcome without one whose text is one line of
  at most 200 characters goes in whole; any other outcome is sent as today's reply and the entry gets the
  outcome's word ("partly done", "failed", "not verified", "refused"). A progress line only keeps the ⏳.
  The entry ends when the command has run; one that shutdown cuts gets `interrupted: the daemon is shutting
  down` first. A text is translated before it is measured or logged: the log holds
  final text only. Without a live message of the job's own everything is sent as today.
- **Briefs.** `PostOutcome` gains `brief`, set only on a clean `posted` whose text says nothing more than the
  brief: `pushed <sha>` (the hash links the commit), `replies <numbers> posted` (each number links its reply),
  `<EVENT> posted` (the event links the review). An outcome with a "held anyway" note has none, and neither has
  a review post with a moved anchor, a finding put in the body, a skipped one or more than one review, nor a
  replies post that names a number posted before it.
- **Other answers.** `ReviewerReplies._answer` puts an answer about a job into that job's own live message as
  a `note` when it has no buttons and is one line of at most 200 characters; else it is a reply as today. A
  press on a message that is not live (sent before the deploy, or refused adoption) is answered as today, all
  of it. The lines of posts a restart interrupted (`start()`) are always messages: nobody pressed anything,
  and they ask for a check.
- **Yes / No.** Once an echo's Yes or No is claimed, the echo is deleted and the answers go to the job's message.
- **Buttons.** `refresh_buttons` goes through `set_buttons`. It calls `collapse` when the job takes no command
  any more (its state is not a postable one), or when it is a fix or re-check job with no button but Diff left
  (pushed, every reply posted). A posted review stays whole: it still takes "post 4", "text 4" and "fix",
  typed, until the PR's next job message replaces it (it has nothing left to press); after that, from the
  dashboard.
- **The dashboard.** `announce_dashboard` is a `note` (`🖥 Dashboard: push — done`, the outcome word linking
  what landed); a reply as today without a live message.
- **Turns.** `plan_jobs` returns one entry per PR whose line-making turns changed: the PR's number, the state
  of all its turns that stand (`your turn — merge · your turn — resolve_conflicts`;
  `replies in 3 thread(s) — handle them locally`), their lines joined, and the lines of its new turns (none:
  the change is `quiet`). `ReviewerService._finish` sends each through `ReviewerChat.turn`, which picks the PR's
  message to carry it: the most recently touched run message of the PR or message of a job in a postable state
  (a superseded job's message must not move with its dead buttons; a job that cannot be read counts as not
  postable), else the PR subject's line. The
  PR's other messages lose their state first, then that message gets it: a card adopted in between carries
  the turn on instead of having it cleared after. A turn the layer could not show (its message was deleted, the
  store failed), its line not sent, is sent as a line: no later poll sees it new again. A PR whose last such
  turn went gets `clear_turn`, and so does a PR new to the board without such a turn (one back after it left
  keeps no closed state). A PR that left the board has its state read on the forge (`pr_full`, in the poll,
  out of the layer's lock): one no longer open gets `close` with `the PR is no longer on the board`; one still
  open, or whose state could not be read, only `clear_turn`: leaving the board can be for a while (a review
  request removed and made again), and its job can come back to `done`. The first
  poll of a repo sends nothing, as today. Without a live layer the lines of the new turns are sent one by one,
  as today.
- **Poll lines.** The poll-failed and readiness-failed lines go through `line` with the repo's poll subject: a
  new streak's line replaces the last one. A line is translated before it reaches the layer, out of its lock (a
  translation can take a model turn), so the row holds the text sent; a line the layer did not send (the store
  failed before it) is sent as today.

### Skill flow

- `SkillChat` gets the layer. `SkillRunner._send_outbox` calls `SkillChat.adopt(run, ids, text, buttons)` once an
  entry's parts are all out. The subject is the run's (see Subjects), `replaces` names the ticket subject when
  the subject is the PR, `short` is empty.
- The result note ("Cleave publishes it now …", sent while the run goes on, `SkillRunner._say`) is not adopted:
  it relays the skill's report with what a person must do, and the PR message that follows within minutes would
  delete it unread. It stays an ordinary message. (My call.) Neither is the "worktree left at …" line: it comes
  after the PR message and would delete the PR's link; nor the "deferred until …" line: it would replace the
  question the operator may still want to drop; nor a PR message that leaves tracker writes to the operator
  (failed, or cut by a restart): the reviewer's first message for the PR would delete the only notice of work
  only the operator can do. The PR message with nothing left to do is adopted.
- **Moves.** The `run` family's handler anchors every new id to the run and, when the moved message was the one
  that asked (`ask_message_ids` are its ids), sets `ask_message_ids` to the new ids.
- **A tap or a reply.** `SkillReplies._answer` for a run becomes a `note` on the run's live message, without the
  ticket prefix; a reply as today when the text has a line break, is longer than 200 characters, or the run's
  own message is not the live one. When the run was taken (approve, a reply), the message keeps Drop while the
  run can still be dropped; once it is dropped or has ended the buttons are removed. This acts only on the
  message that asked, through `set_buttons` with its ids: a newer message of the run keeps its own buttons, and
  a message that did not ask gets no Drop, which would be refused there.
- The comparison's messages and the answers about no run are sent as today.

### What the operator sees

A skill run asks (new message, with sound):

```
ACME-512 · skill run (fix-this) — waiting for your answer: reply or tap below
…
[Approve] [Drop]
```

Approve is tapped (edited in place), then the PR opens (the message is replaced by the PR message, the log kept):

```
ACME-512 · skill run (fix-this) — PR opened, nothing to do now: https://github.com/acme-org/acme-app/pull/412
…
— 23:06 Approved — the session goes on.
```

Review threads arrive (the PR message is replaced by the job's message):

```
[acme/app] Threads on your PR #412 "ACME-512: …"
head 1a2b3c4d5 · 2 drafted replies · fix: 1 file, +1 −0 — not built or tested here

1. fixed · …
2. …

Reply to this message: "push" · "post replies 1 2" · "text 1" · "diff" · "again: …"
https://github.com/acme-org/acme-app/pull/412

— 23:06 Approved — the session goes on.
[Push + reply all] [Diff]
```

"Push + reply all" is tapped; a minute later the board says the PR can be merged (both edits in place):

```
[acme/app] Threads on your PR #412 "ACME-512: …"
head 1a2b3c4d5 · 2 drafted replies · fix: 1 file, +1 −0 — not built or tested here
https://github.com/acme-org/acme-app/pull/412

→ your turn — merge
— 23:06 Approved — the session goes on.
— 12:22 push and post → pushed 0f1e2d3c4 · replies 1 2 posted
[Diff]
```

Had the turn come an hour later, the same message would have moved to the bottom of the chat with a sound.

### Calls of the author's

- Edit or replace: a result of the operator's press and a state the operator is looking at are edits; anything
  new that needs the operator arrives at the bottom, with sound.
- The log keeps 5 entries.
- A finished PR's message stays, as its last state, without buttons.
- The freshness window of a silent turn edit is 10 minutes.
- The label of a press is the command's words (`push and post`), the same for a tap and a typed reply.

## Tests

- `tg_live`: rendering and its limit (dropped entries, a cut entry, UTF-16 offsets of links after an emoji);
  adopt (carry-over, retire, the 48-hour fallback, `replaces`, the refusal across families); begin / add / end;
  note; set_buttons and collapse by owner; turn (no row, a line, a fresh message, a stale one moved, a failed
  move); clear_turn; close; settle; the lock under two overlapping presses.
- The adapter: an edit with buttons and links, without them, "not modified"; a send with links; a reply whose
  target is gone.
- Reviewer: a tap's four texts become one entry and no message; a partial outcome is a reply and a word in the
  entry; no live message means today's messages (the existing tests stay as they are and prove it); the echo is
  deleted; `refresh_buttons` through the layer and the collapse; the dashboard's note; turns, gone turns and a
  PR that left the board in `_finish`; the move handler.
- Skill flow: an entry adopted under the ticket subject, then the PR subject with `replaces`; the result note
  not adopted; an answer as a note and the buttons removed; the move handler and `ask_message_ids`.
- The Ukrainian catalogue holds every new text.

## Rollout

One merge and one restart, at the operator's word. Messages already in the chat are not live; the first new
message of each PR or run is. `docs/telegram.md` gets a "Live messages" section and its reviewer and skill-run
sections are brought in line.

## Left to the builder

- The wording of the new texts and their Ukrainian translations, in the style of the catalogue.
- How `ReviewerChat` and `SkillChat` are handed the layer in `main.py`, and the fakes of the tests.
- Whether the table's helpers live in `tg_live.py` or beside the other stores.
