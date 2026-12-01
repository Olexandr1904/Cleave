# The skill flow replaces the staged flow — Design

Date: 2026-12-01. Builds on `2026-11-16-skill-flow-comparison-design.md`; where the two differ, this one
holds for a repo on `ticket_flow: skill`.

This document has two parts. Part 1 is the target picture: what Cleave looks like when the staged flow is
gone, and the seven projects that get it there. Part 2 is the full design of the first project. Each later
project gets its own design document when its turn comes.

## Decision (operator, 2026-12-01)

The comparison of the two flows ran on ten live tickets. Reviewed blind, the skill flow's result was better
on six, the staged flow's on three, one was a tie; the real cost was the same. The operator chose the skill
flow, and then:

- **The staged flow is removed entirely.** The skill flow replaces it everywhere; `staged` does not stay
  as an option.
- **GitLab stays supported.** The forge is behind an interface, and the skill flow must work through it.
- **The skills move into Cleave**, so a repo needs no skills of its own to be served.
- **Review comments on a PR are reviewer mode's**, as on every PR of a repo where it is on. The skill flow
  builds no comment loop of its own.
- **The ticket board becomes a board of skill runs**, in columns like a tracker's: assigned to me → in
  progress → pull request → done. Dragging a ticket into "in progress" (or a button) makes the skill take
  it. The label scan stays as a second way in. Every action Telegram offers is a button on the card.
- **A run that ends without a PR** (not an app bug, owned elsewhere, too little evidence) keeps its card in
  "in progress", waiting for the operator. Cleave writes nothing to the tracker on its own there.
- **Build order:** a new way in inside the skill flow, with the staged flow left untouched until it is
  deleted (approach A below).

## Part 1 — The target picture

### What Cleave is when this is done

One ticket flow. A ticket enters through **one entrance** that takes "this ticket, for this repo": the
label scan calls it, a Telegram command calls it, and later the board's drag calls it. The entrance fetches
the ticket's files from the tracker, moves the ticket to its in-progress status and stores a run. One
`claude` session works the run with a skill (the repo's own, or the one Cleave ships). Cleave relays the
session's stops and questions to the operator, runs its gates on the committed change, pushes, opens an
ordinary pull request and makes the tracker writes. From there the PR is reviewer mode's.

Trackers (Jira, Trello) and forges (GitHub, GitLab) are reached only through `TrackerInterface` and
`VCSInterface`. No workspace, no stage machine, no agent prompts of Cleave's own.

### The seven projects

Each is deployed on its own. A later one may assume the earlier ones are live.

| # | Project | Ends when |
|---|---|---|
| 1 | **Standalone skill flow** (Part 2) | A repo on `ticket_flow: skill` gets its tickets worked with no workspace, on GitHub or GitLab, ending in an ordinary PR and the tracker writes |
| 2 | **Skills in Cleave** | Cleave ships `fix-this` and `implement-this` and loads them into the session (`--plugin-dir`); each repo's environment file lives in its Cleave config; `bug_skill` / `task_skill` may still name a repo's own skill |
| 3 | **Plan review before the stop** | An independent reader's findings on the plan reach the operator with the stop before code |
| 4 | **Board and Telegram for skill tickets** | The dashboard's ticket board shows runs as cards in the columns in progress → pull request → done, every Telegram action is a button on the card and is answered on the card, and `/status` counts runs |
| 5 | **Removal of the staged flow** | The agents, the stage pipeline, the workspace, the comparison and its verdicts, their config, docs and tests are deleted; `ticket_flow` is gone or has one value |
| 6 | **"Assigned to me" column** | The board's first column lists the operator's tickets from the tracker; a drag or a button calls the entrance |
| 7 | **Reviewer mode for GitLab** | Review comments on a merge request are answered as on a GitHub PR |

Boundaries that matter now:

- Project 1 builds the entrance so that projects 4 and 6 only call it. It builds no board.
- Between projects 1 and 4 a ticket of a repo on `skill` has no card on the dashboard: the board shows
  workspaces. It is steered from Telegram alone. The operator decides when the live repo moves from `both`
  to `skill`.
- Until project 7, a GitLab repo's merge request gets no answers to its review comments once the staged
  flow is gone. Project 5 does not wait for project 7; the operator accepted this order.
- Project 5 must be deletion only. Whatever the skill flow needs from staged code is moved or copied in
  the project that first needs it, so nothing is rewritten at removal.

## Part 2 — Project 1: the standalone skill flow

### Intent

Today a skill run exists only beside a staged workspace: the staged flow polls the tracker, clones the
repo, fetches the ticket, moves it to in progress, and the run copies the workspace's ticket files. The
tracker writes for the PR are made by the comparison's verdict. A repo cannot run the skill flow alone.

After this project it can. `ticket_flow: skill` on a repo means: its tickets get a skill run and nothing
else. No workspace, no comparison, no verdict.

### Goals

1. `ticket_flow` takes `staged`, `both` or `skill`. `skill` is validated like `both`, and is allowed on a
   GitLab repo. `both` keeps its GitHub-only rule and all its behaviour: it is deleted in project 5, not
   changed here.
2. An **entrance**: one call that takes a ticket for a repo and returns the stored run, or says why none
   was made.
3. A **label scan** of the tracker that calls the entrance for the tickets of repos on `skill`.
4. An **explicit take** from Telegram: the existing "analyze KEY" intent, for a ticket routed to a repo on
   `skill`.
5. The run publishes an **ordinary PR** (not a draft, no `[skill]` mark) and then makes the **tracker
   writes** itself.
6. The skill flow works on a **GitLab** repo: fetch, push, open the merge request, find one by branch,
   list the open ones that carry the ticket key. The skill checkout itself is made by hand on either forge,
   as `deploy/README.md` says today; Cleave never clones it.
7. The two flows never work one ticket twice: the staged flow leaves the tickets of a repo on `skill`
   alone, and a ticket the skill flow worked is not taken by the staged flow if the repo goes back.

### Non-goals

- Shipping the skills in Cleave (project 2), plan review (3), any dashboard work (4), deleting anything of
  the staged flow (5), the assigned column (6), reviewer mode on GitLab (7).
- A change to the session's prompts, the skill's method, the gates, the Telegram replies or the run states.
- A comment loop for a repo where reviewer mode is off.
- Recomputing the costs stored before the cost fix.

### Anti-goals

What would make this a failure even if it works:

- **Old tickets taken again, in either direction.** The Jira poll asks for every ticket with the trigger
  labels in any status (fifteen on the live project today). The staged flow does not take them again only
  because their workspace directory is on disk. The day a repo moves to `skill`, the scan must not take a
  ticket the staged flow already worked; and if the repo is moved back to `staged` or `both`, the staged
  flow must not take a ticket a standalone run worked.
- **A ticket moved to in progress with no run**, or a queued run with no ticket files.
- **A second PR or a second set of tracker writes** after a restart or a retry of the push step.
- **The forge token in a URL, in `.git/config` or in the session's environment**, on either forge.
- **A changed `both`.** Comparisons still open when this ships (one is, on the live repo) end as they do
  today.

### Approaches

- **A — a new way in inside the skill flow; staged untouched (chosen).** The skill flow gets its own scan
  and entrance; the staged poll skips repos on `skill`. The staged flow stays a working fallback until it
  is deleted, and deleting it later rewrites nothing.
- **B — a thin workspace.** The staged flow keeps creating a workspace as the ticket's record and the run
  copies from it. Least new code, but it keeps the skill flow on top of the code the operator decided to
  remove: at removal the entrance would be rewritten as A.
- **C — everything at once.** The entrance, the board and the removal in one branch. Weeks with no
  fallback, on a long branch of a repo that other sessions merge into daily.

The operator chose A.

### The entrance

`SkillIntake` gets a second, asynchronous way to make a run; `create(workspace, …)` stays for `both`.

Input: the ticket as the tracker gave it (`TicketData`), the project id, the repo id and config, the
project's tracker, and whether the take is **explicit** (a person named this ticket) or from the scan.

It makes no run, and says why, when:

- no runner serves the repo (as today);
- the take is from the scan and the ticket has **any** run in this scope, in any state. The label stays on
  the ticket after a run ends, so the scan acts on a ticket once;
- the take is explicit and the ticket has a run that has not ended (today's rule: any state but `dropped`
  or `failed`). An explicit take is how a dropped or failed ticket is run again;
- the take is from the scan and the ticket was **skipped before** (below);
- the take is explicit and the ticket has a staged workspace that is still active (not `DONE`, not
  `ARCHIVED`): the answer is the staged path's own "already active". *(Designer's call: two uncompared
  efforts on one ticket are never what a take means.)*

Otherwise, in this order, each step done before the next:

1. Fetch the ticket's files into a staging directory under the runs directory: `ticket.md`, `comments.md`,
   `history.md`, `attachments/` and `parent.md`, the same files with the same content the staged flow
   writes into a workspace's `meta/` today. The code that writes them is shared with the staged flow: the
   writer takes a directory, and the workspace version calls it with `meta_dir`. If `ticket.md` cannot be
   written (the tracker did not answer), nothing is stored and the take fails: the scan tries again at its
   next cycle, an explicit take reports it.
2. Resolve the model: the ticket's model label, else the daemon's default, as `create_workspace_for_ticket`
   does today, including the comment to the tracker when a model label is not understood.
3. Store the run as `queued` with `standalone` set, the skill chosen by issue type (`choose_skill`), the
   chat, and the facts `assignee` and `status` as the tracker gave them, before Cleave moves the ticket.
4. Rename the staging directory to the run's. A failure here fails the stored run, as today.
5. Move the ticket to its in-progress status (`statuses.in_progress` for Jira, the `in_progress` key for
   Trello). A failed move is a warning in the log; the run stays.
6. Wake the runner.

No comparison is stored for a standalone run.

`standalone` is a new field of `SkillRun`, false by default: every run stored before this project was made
beside a workspace and stays compared.

### The label scan

A task of its own beside the runner, every `poll_interval` of the daemon, for each project that has a
tracker and at least one served repo on `skill`:

1. Skip the project while tickets are paused for all of those repos.
2. `poll_tickets()`; then the same `filter_tickets`, `route_tickets` and `prioritize_tickets` the staged
   poll uses, kept as they are.
3. Keep the tickets routed to a repo on `skill` whose tickets are running.
4. Stop taking for the project once the runs of its repos that still need the runner (`queued`, `running`,
   `gates`, `deferred`) number `parallelism.max_concurrent_tickets`. A run parked for the operator does
   not count: it holds no place in the queue. *(Designer's call. The staged flow counts every active
   workspace; a parked skill run would then block the queue for as long as the operator is away.)*
5. For each remaining ticket, in priority order, call the entrance.

The scan calls the daemon's "tracker answered" listener, so `/status` keeps showing the last poll. A
daemon in a dry run has no skill flow and so no scan, as today.

**All the labelled tickets, not the first fifty.** `JiraAdapter.poll_tickets` asks for 50 results and reads
no further page. Since the label stays on a ticket for good and the scan acts on a ticket once, the
fifty-first labelled ticket would never be seen. The poll reads every page. This changes the staged poll
too, which has the same limit today. *(Designer's call to fix it here: the scan's rule depends on it.)*

**Tickets the staged flow already worked.** When the scan meets a ticket that has no run and whose staged
workspace directory exists (`<workspaces>/<project>/<repo>/tickets/<key>`), it records a **skip** for it
and takes nothing. A skip is one row (scope, ticket, reason, time) in `reviewer.db`. The scan never takes a
ticket that has a skip, so the rule holds after the directory is cleaned up or the staged flow is deleted.
An explicit take ignores skips. *(Designer's call: a table of skips, not a run in `dropped`. A dropped run
would put a card on the board of project 4 for work the skill flow never did.)*

The staged poll (`poll_and_create_workspaces`) and the staged "analyze" path skip every ticket routed to a
repo on `skill`. A project with no repo on `staged` or `both` is not polled by the staged flow at all.

**Going back.** A repo may be moved from `skill` back to `staged` or `both` while the staged flow exists.
Its staged poll then skips a ticket that has a standalone run in the scope, in any state, as it skips one
whose workspace directory is on disk; `analyze KEY` still takes it. *(Designer's call: one more check where
the poll already looks for the directory, instead of a rule that the operator must remove labels first.)*

**Workspaces in flight.** A staged workspace that is still working when its repo moves to `skill` is
worked to its end by the staged flow, as on a `staged` repo: its PR, its tracker writes, its PR review.
Nothing freezes it. *(Designer's call.)*

### The explicit take

The Telegram intent "analyze KEY…" exists. For each key: the ticket is looked up in the trackers and
routed by its repo label, as today. A ticket routed to a repo on `skill` goes to the entrance as an
explicit take; any other goes to the staged path unchanged. The answer keeps today's shape (taken keys, and
`KEY: reason` for the rest), with the entrance's reason when it made no run. The global tickets pause and
the repo's pause refuse an explicit take as they refuse the staged one.

This lookup and routing live in the skill flow, not in `orchestrator/ingest.py`, so project 5 deletes the
staged path without touching it.

### The runner

One change: the first prompt's host notes. A standalone run has no staged branch, so the line "Branch of
Cleave's own second attempt at this ticket" is left out for it (today it would print "none"). Everything
else is unchanged, including the manual-mode hook and prompts shipped on 2026-12-01.

`open_prs_for_key` becomes part of `VCSInterface`, with a GitLab implementation that lists the open merge
requests whose title or source branch carries the key, by the same `carries_key` rule.

### Publish

For a standalone run the push step differs in three places:

1. **Title:** `<KEY>: <summary>`, no mark, cut as today. `TITLE_LIMIT` is 256, GitHub's limit; GitLab
   takes 255 characters. The limit becomes 255 for every title Cleave builds, so one rule fits both
   forges.
2. **PR:** opened ready for review, through `VCSInterface.open_pr` as it is (GitLab's has no draft
   argument, and none is needed).
3. **Tracker writes, after the PR stands:** `tracker_writes_for_pr` (the move to the in-review status, then
   the comment `PR opened: <url>`), the same function the verdict calls. They are made **once**: the run
   records that they were tried before the run parks, and a retry of the push step does not make them
   again. A write that fails is a line in the PR message (`Tracker: move to <status> failed: <class>`),
   with the closing line that the failed writes are left to the operator, as the verdict's message says
   today. A project with no tracker gets `Tracker: none configured.`

The run then ends as `pr_open` and is **released** at once, so the sweep removes its worktree as it does
after a winning verdict.

The PR message for a standalone run says the PR is open, what the tracker writes did, and what comes next:
on a repo where reviewer mode is on, that reviewer mode takes the PR from here; on any other repo, that
Cleave answers no review comments on it. It follows the rule of `docs/skill-flow.md` that the first line
says whether the operator must act now. It has no buttons.

**The other messages of a standalone run.** Three of today's messages promise a comparison that a
standalone run never gets (`orchestrator/skillflow/messages.py`: `result_note`, `no_change_message`,
`failed_line`). For a standalone run they say instead:

- a result on its way to the PR: Cleave publishes it now (commit, gates, PR); next comes the PR message;
- a run that ended with no change: nothing to do now; a reply to the message resumes the session with what
  the operator adds (a `no_change` run takes replies today);
- a failed run: nothing to do now; `analyze <KEY>` runs the ticket again.

A compared run's messages stay as they are.

`FORGE_ERRORS` must cover what the GitLab adapter raises when a request fails.

### GitLab in the checkout

`SkillCheckout` works on a URL and a token; three things are GitHub's today:

- **The clone URL** is built by `github_clone_url`. The skill repo's URL comes from the forge instead:
  GitHub as today; GitLab from its configured URL and project. If the project is configured by a numeric
  id from which no path can be built, the repo's `git.clone_url` is used when it is an `https` URL with no
  credentials in it, and the repo is refused at load otherwise, with an error that names the field.
- **The auth header's user.** `git_env` sends basic auth for the user `x-access-token`. GitLab takes a
  token as the password of the user `oauth2`. The user name becomes the forge's to give.
- **The auth header's host.** `git_env` binds the header to `https://github.com/`
  (`http.https://github.com/.extraheader`), so a call to any other host would go out with no credentials.
  The key is built from the scheme and host of the checkout's own URL. A `git.clone_url` whose host is not
  the host of `vcs.gitlab.url` is refused at load: the token is never sent to another host. Only `https`
  is supported.

`git_env` is also what reviewer mode's clone uses. Its callers there keep GitHub's user and host; reviewer
mode's behaviour does not change.

**What "works on GitLab" means here.** No GitLab repo is served today, so this project closes GitLab with
unit tests on fakes of the adapter and of git's environment. A run on a real GitLab repo is a check to make
when one is first served; the document does not claim it was made.

The rule of the checkout stands on both forges: the token lives only in the environment of the two network
calls, never in a URL, `.git/config` or the session's environment.

### Wiring

- `_skill_repos` serves a repo on `both` or `skill`; for `skill` on either forge.
- The comparison keeper, board and store are built as today. They find no comparisons for standalone runs.
- A daemon in a dry run, or without Telegram, runs no skill flow, as today. A repo on `skill` that cannot
  be served (no forge token, no chat, a repo id two projects share) gets its warning as today, **and its
  tickets are worked by no flow**: the staged poll skips it too. Each of the three cases prints a startup
  line that says so (`Skill flow: off for acme/app (…); its tickets are not worked`). Today only the
  no-chat case prints a line; the other two only log.

### What the operator sees

In Telegram, the PR message and the three reworded messages above; no new buttons. A ticket taken by the
scan first shows as the run's first message (a question, a stop, or the PR). `docs/skill-flow.md` gains the `skill` value: when a run is
created, the scan and its skip rule, the explicit take, the standalone publish, the GitLab notes, and that
such a ticket has no card on the dashboard until the board project.

### Rollout

1. Ship with the live repo still on `both`. Nothing changes for it.
2. When the operator says so, the live repo moves to `skill` and the daemon restarts. At the first scan the
   tickets with a staged workspace on disk get their skips; only tickets new since then are taken.
3. The open comparison is given its verdict first: `docs/skill-flow.md` already says a repo leaves `both`
   only when every comparison has one.

### Tests

Written first, each seen failing. Fixtures use `acme/app`, `ACME-1`, `octo`.

- Config: `skill` is accepted, with a `skill_flow` section, on GitHub and on GitLab; `both` on GitLab is
  still refused.
- Entrance: the order of its steps; nothing stored when the ticket cannot be fetched; the run fails when
  the rename fails; the scan's and the explicit take's rules about earlier runs; a skip stops the scan and
  not an explicit take; the in-progress move comes after the run is stored and its failure keeps the run.
- Scan: only tickets of repos on `skill`; the pause; the capacity rule; a ticket with a staged workspace
  directory gets a skip and no run, and still none after the directory is gone; a tracker that raises costs
  one cycle for that project only.
- Staged side: its poll and its analyze path leave a `skill` repo's tickets alone; on a repo moved back,
  its poll skips a ticket with a standalone run; the Jira poll reads past the first page.
- Publish: a standalone run's title, a ready PR, the tracker writes once across a retry and a restart, the
  message's lines for a failed write and for no tracker; a compared run publishes as before.
- GitLab: the clone URL rules and the refused host, the auth user and host, `open_prs_for_key`, a title
  of the limit's length.
- Messages: the three reworded messages for a standalone run, and unchanged for a compared one.

### Left to the builder

- Module and class names for the scan and the skip store, and where the scan's task is started in `main`.
- The exact wording of the new message lines and of the entrance's refusal reasons, in the style of
  `orchestrator/skillflow/messages.py`, with their Ukrainian translations.
- How the shared ticket-file writer is split out of `ticket_sync.py` and `create_workspace_for_ticket`.
- The migration that adds the skip table.
- How the run records that its tracker writes were tried.
