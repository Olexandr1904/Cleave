# The "To do" column: the operator's tickets Cleave does not take yet — Design

Status: approved by the operator on 2026-12-07, after the builder's check.

Project 6 of `2026-12-01-skill-flow-replaces-staged-design.md` ("Assigned to me" column). Builds on project 4
(the Tickets view, `2026-12-04-board-of-skill-runs-design.md`) and on the explicit take of project 1.

## Intent and the why

The Tickets view shows skill runs only: a ticket enters Cleave by its trigger labels (the label scan) or by its
key typed into the take field. The operator's own work queue in the tracker, the tickets assigned to them that
nobody has started, is invisible on the dashboard. To hand one to Cleave today the operator opens the tracker,
adds two labels by hand (the trigger label and the repo's label), and waits for the scan, or copies the key into
the take field, which refuses a ticket without the repo's label because the label is how a ticket is routed to a
repo.

After this project the Tickets view opens with a **To do** column: the operator's open tickets that Cleave does
not take. One press on a card labels the ticket in the tracker and takes it; its card moves to In progress as a
run.

## Goals

- **G1. The column.** A first column, **To do**, on the Tickets view, before In progress and Done. It lists, for
  each project Cleave serves through Jira, the tickets that are:
  - assigned to the Jira account Cleave signs in with (the operator's own; `assignee = currentUser()`),
  - in a status of Jira's **To Do** category (`statusCategory = "To Do"`; on the live project that is `Open` and
    `Reopened`),
  - not taken by the label scan as they are: they lack a trigger label, **or** they carry every trigger label but
    no eligible repo's `tracker_label` (labelled by hand without the repo's label, such a ticket is taken by
    nothing: not the scan, not the take field). The builder's call, settled on the builder check; Take then adds
    only the missing labels,
  - carrying none of the project's ignore labels.
- **G2. One press hands a ticket over.** **Take** on a card adds to the ticket, in Jira, the project's trigger
  labels and the chosen repo's `tracker_label`, then calls the same take as the take field (`ManualTake`). The
  answer is shown on the card, as every press of the Tickets view is.
- **G3. The list is read by the daemon, not by the page.** A background task beside the label scan reads each
  project's list every poll interval and stores it; the board reads the store. The column says when the list was
  last read, and why when the last read failed.

## Non-goals

- Dragging a card between columns. The board has no drag at all; the Take button is the way in.
- Trello. A Trello project gets no To do column (its tracker answers "not supported"); the live project is on
  Jira.
- Tickets of Jira projects Cleave does not serve, or assigned to anyone else.
- Any change to a ticket on display: no status move, no assignee change, no comment. The only write is the
  labels, and only on a press.
- A Telegram counterpart (a list of assigned tickets, or a take button in a message).
- Hiding or snoozing a ticket from the column.

## Anti-goals

- **A write to the tracker without a press.** The poll only reads.
- **Labels put on an arbitrary key.** Take acts only on a ticket the stored list holds for that project; a key
  typed into a crafted request is refused.
- **A ticket routed to a repo the operator did not pick.** The repo label written is the one the card's press
  named, and a ticket that already carries a repo's label is offered that repo only (see 2).
- **The page waiting on Jira.** Opening or refreshing the Tickets view never calls the tracker.
- **The same ticket in two columns.** A ticket listed in To do that has a run that has not ended is not shown in
  To do.

## Constraints

- Cleave signs in to Jira with the operator's own account (the project's `tracker.jira.email` and token), so
  `currentUser()` is the operator. A config whose account is a bot's would show the bot's tickets; the docs say
  so.
- The live repo is on `ticket_flow: both` until the operator moves it to `skill`; the column waits for that (see "A repo on `both`").
- The repository is public: fixtures use `acme`, `acme/app`, `ACME-1`, `octo`.
- Python 3.12, no new dependency. Built after the daemon's untangling (`2026-12-07-untangle-daemon-from-staged-
  design.md`) is merged: the poller gets its trackers from the registry (`Projects.tracker_for`), not from
  `Orchestrator`.

## Approaches

**A. The dashboard asks Jira, with a short cache.** A route reads the list on demand, at most once a minute per
project. Smallest; no storage. The page's refresh then depends on Jira's speed and availability.

**B. The daemon polls and stores; the board reads the store (chosen by the operator).** A background task, like
the label scan, reads the list every poll interval and replaces the stored list. The board never waits on Jira
and works the same when Jira is down; a new assigned ticket shows within one interval.

**C. Read on a button only.** The column is empty until the operator presses "Load". Least traffic; the column
is useless at a glance.

The operator chose B on 2026-12-07. It does not touch the daemon's cycle (the task runs beside it, as the label
scan does), so it does not collide with the untangling.

## The design

### 1. The tracker interface

Two methods on `TrackerInterface` (`integrations/base/tracker.py`):

- `async list_assigned_todo() -> list[TicketData] | None` — the tickets of the tracker's project assigned to the
  signed-in account, in a status of the To Do category, in the tracker's order (priority, then created). `None`
  means the tracker does not support it (Trello's answer); the base class returns `None`.
- `async add_labels(ticket_id: str, labels: list[str]) -> None` — adds the labels, keeping the ticket's others.
  Raises on failure. The base class raises `NotImplementedError`.

Jira: the JQL is `project = <KEY> AND assignee = currentUser() AND statusCategory = "To Do" ORDER BY priority
ASC, created ASC`, read every page as `poll_tickets` does, with the same fields. The label rules of G1 are
applied in Python (the poller, 3), not in JQL: Jira's `labels NOT IN (…)` drops tickets that have no labels, the
very tickets wanted here. `add_labels` is `PUT /issue/<key>` with `{"update": {"labels": [{"add": "<label>"},
…]}}`.

### 2. Which repo a ticket goes to

The repos a ticket can be taken into ("eligible"): the project's repos that are enabled, served by this daemon,
have a `tracker_label`, and are on `ticket_flow: skill` (see "A repo on `both`").

- A ticket that already carries the `tracker_label` of an eligible repo goes to that repo, and its card offers
  no choice (the label scan and `ManualTake` would route it there anyway: first such label in the ticket's
  order).
- A ticket that carries the label of a repo that is not eligible is shown with no Take button and the line
  `labelled for <repo>, which is not on the skill flow`.
- Otherwise, with one eligible repo, Take labels for it; with several, the card shows a choice of them, and Take
  is enabled once one is picked.
- A project with no eligible repo gets no To do cards (the poller skips it).

### 3. The poller — `orchestrator/skillflow/assigned.py`

`AssignedPoll`, built like `TicketScan`: `loop(stop)` runs `cycle()` every `defaults.poll_interval_seconds`
until `stop`, never raises; `cycle()` goes over every project, and one project's failure holds back only
itself. It is started by `main()` where the label scan is, for the same projects (a Jira tracker and at least
one eligible repo), and only when the board's take exists (`_board_take` in `main()`, which is built only when a
served repo is on `skill`); `/api/runs/take-assigned` is registered under the same condition as `/api/runs/take`. It does not depend on the repo's pause switch: a paused repo's tickets are still listed
(Take then answers with the pause's refusal, as the take field does).

For each project it:

1. calls `list_assigned_todo()`; `None` → the project is skipped;
2. keeps the tickets of G1: no ignore label, and either a trigger label missing or no eligible repo's label;
3. drops the tickets that have a run that has not ended under any repo of the project (the same check the
   take uses);
4. replaces the project's stored list in one transaction, with the time read.

On an exception it keeps the stored list and stores the time and the error (`type: message`, at most 300
characters), logged as a warning `Assigned poll of %s failed: %s`.

**Storage:** two tables in the skill flow's database (`SkillStore`): `assigned_tickets` (project, key, summary,
status, priority, issue type, url, the labels as the poll read them, position) and `assigned_reads` (project,
read at, error or empty). Nothing else reads or writes them.

### 4. The board

`RunsBoard.overview()` gains `todo`: per project, its cards (key, Jira link, summary, status, priority, issue
type, the repos offered or the not-eligible line), and its read (`read_at`, `error`). The JS model
(`runs-board.js`) gets a third column first: `{ key: 'todo', title: 'To do' }`. Its header line reads
`read 3 min ago`, or `Jira not read: <error> (list from 25 min ago)`. Cards in Jira's order. With several
projects, each project's cards are under its name.

A To do card: the key (linking to Jira), the summary, then `status · priority · type`, then the Take button (and
the repo choice when 2 offers one). No avatar, no "whose move": every To do card is the operator's.

### 5. Take — `POST /api/runs/take-assigned`

Body: `{"project": "<id>", "key": "ACME-1", "repo": "<id>"}`. Refused with 400 when the key is not in that
project's stored list, or the repo is not one the card offered. Then:

1. `add_labels(key, trigger_labels + [repo.tracker_label])` (labels the ticket already has are left out of the
   call). On failure: `Not labelled: <error>. Nothing was taken.`, nothing else changes.
2. The ticket's row is deleted from the stored list at once, so its card leaves To do on the next draw.
3. `ManualTake([key])`. Taken: `Labelled and taken.`, and the run's card appears in In progress. Refused:
   `Labelled; not taken: <the take's refusal>. The label scan takes it when it can.`

A press shows `Working…` on its card and then the answer, as the Tickets view's other presses. The press is
logged `Dashboard take-assigned %s %s → %s: %s` (project, key, repo, result), never the summary.

### 6. Documentation

`docs/dashboard.md` (the column, its card, Take and its answers, the route); `docs/skill-flow.md` (a third way
in beside the label scan and the explicit take; the account rule of Constraints; Trello has no column).

## A repo on `both`

Decided by the operator on 2026-12-07: **only repos on `skill` are eligible.** A repo on `both` gets no To do
cards; the column appears for the live repo once the operator moves it to `skill`. Until then the feature is
checked on a host by a test config only.

## Left to the builder

- Table and column names, the store's methods, the JSON keys of `overview()` beyond those named.
- The look of the To do card and the repo choice within the Tickets view's existing style.
- Where the To do list is cut when it is long (the Done column's limits are a precedent).
