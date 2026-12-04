---
name: implement-this
description: Use when the user hands over one feature, migration or technical task ticket to implement - "давай зробимо <ticket>", "implement <KEY>", "зроби цей тікет", "take this task", a bare tracker link or key for a non-bug ticket, or an orchestrator passing a task key with "unattended". Covers tickets with a written plan and tickets that still need one. Bugs, crashes and regressions go to fix-this.
argument-hint: <ticket-url-or-key> [unattended]
---

# Implement This

## Overview

One ticket, from a link to a change that is ready to commit:

**plan located and checked against the code → ONE stop → isolated worktree → plan tasks in order, each
closed by its own verification → code review → full verification → report.**

Before the stop everything is read-only. After it, run to the end. The user commits, pushes and opens
the PR. The tracker is read-only.

**"The app" in this skill is whatever this repo builds**: a client app, a service, a library, a
command-line tool. The environment file says which, and what the app only talks to
(`environment.md` → What this repo owns). **`<base>` in this skill is the base branch `environment.md`
names**; `origin/<base>` is its remote-tracking ref.
Where the base agreed at the stop differs from it (STOP 2's blocker branch), the stop's `Branch` line and Phase 3
use the agreed one.

**Read `../fix-this/environment.md` before Phase 1.** It holds every project fact this skill needs —
tracker access, build/test/linter commands, worktree and branch conventions, how to run the app, known
traps. A project fact is read from there or from the repo — never derived, remembered or invented.
No such file → stop before Phase 1 and tell the user to copy `../fix-this/environment.example.md` to
`../fix-this/environment.md` and fill it in; unattended, the status line is
`stopped: no-environment`, `needs user: yes`.

**No guessing anywhere in this skill** — not a fact, a path, a name, a config value or the meaning of
the ticket. A fact you could not find goes into the Phase 2 stop as a question (interactive) or takes
the cheapest reversible default under "Open" (unattended). If the ticket itself cannot be read, ask the
user to paste it.

A bug, crash or regression report is `fix-this`, not this skill: it needs a proven root cause, this
skill needs a plan.

## Modes

| | Interactive (default) | Unattended (`unattended` argument) |
|---|---|---|
| Phase 2 | Stop, send the message, wait for "ok" | No stop — go straight to Phase 3 |
| Decisions | Asked at the Phase 2 stop | Cheapest reversible default, recorded under "Open", `needs user: yes` |
| Refused tool call | Say so, work around it or ask | Skip the step, record `skipped — tool call refused`, continue |
| Report | Chat message | Chat message **plus** `REPORT.md` **plus** the status line |

## STOP conditions

Write what you have to `ai_instructions/<KEY>/PLAN_CHECK.md` first, then stop where the table says.

| # | Condition | Interactive | Unattended |
|---|---|---|---|
| 1 | **Owned elsewhere** — assignee is someone else, or a live branch or open PR for the key exists that the user did not create. Status alone (In Progress) is not ownership when the user is the assignee; a merged or closed PR is history | Report who/which branch, wait | `stopped: owned-elsewhere` |
| 2 | **A blocker is not in the base** — any ticket the plan or tracker lists under "Blocked by" whose change is not on `origin/<base>` | Say what is missing and what it provides; offer only: wait for it, or base on the blocker's branch **if that branch already contains what the plan's gates need** | `stopped: blocked` |
| 3 | **No usable plan** — no plan file, or Phase 1 shows a premise false in a way that changes the plan's shape | Write the plan with `superpowers:writing-plans` (`superpowers:brainstorming` first if requirements are unclear), saved as `ai_instructions/<KEY>/PLAN.md` instead of its default path; skip its execution hand-off — the Phase 2 message is the stop, on that plan | `stopped: no-plan` |
| 4 | **The work needs what the plan does not cover** — new public API, schema or dependency change, or another ticket's scope | Describe it, wait | `stopped: out-of-plan`, `needs user: yes` |
| 5 | **The work needs a shared base layer change** — any file on the shared base layer list (`environment.md` → Shared base layer), and this ticket is not that change alone. A plan that puts one inside a feature ticket counts too. When that section says there is none, this STOP never applies | Describe the base change and draft a separate ticket for it; create it only after the user says yes. This ticket builds on it | `stopped: base-layer`, `needs user: yes` |

STOP 2 has no "start the independent tasks meanwhile" variant. A blocker that supplies a verification
baseline (recorded outputs, a test harness, an API) is exactly the one you cannot work around: every task
verified against a missing baseline is unverified.

## Phase 1 — Locate and check the plan (read-only)

Nothing is written outside `ai_instructions/<KEY>/`. No branch, no worktree, no source edit.

0. **Fetch** — `git fetch origin <base>`, with the fallback environment.md gives when it fails. It
   moves only remote-tracking refs, so the phase stays read-only. Every `origin/<base>` below is this
   fetched ref, and Phase 3 branches from the same one; an unfetched ref can be days old and gives
   false STOP 2 results and missed deltas.
1. **Ticket** — description, comments, links (`Blocks` / `is blocked by`), assignee, status. Check
   STOP 1 and STOP 2 now.
2. **Plan** — the path the ticket names; otherwise search the plan locations listed in
   environment.md. Read it at `origin/<base>` and in the main checkout. If the copies differ, use the
   newer one and say which. A plan that exists only uncommitted in the main checkout is read from there
   by absolute path — it will not be in the worktree.
3. **Check every factual claim against the base** — files, signatures, "currently missing",
   "used only by", line references. Write a table: claim · still true / changed · evidence
   (`git show origin/<base>:<path>`, `git grep`). Shifted line numbers are noise; a renamed symbol, an
   already-implemented item or a changed behaviour is a **delta**.
4. **Collect every decision** — each "decision gate" / "ask the user" in the plan, each ambiguity the
   deltas create, and each project fact you could not establish.

Output: `ai_instructions/<KEY>/PLAN_CHECK.md` — blockers, claim table, deltas with proposed handling,
decisions with options and a recommendation.

## Phase 2 — One stop

Send exactly one message, these sections in this order:

```
<ticket link> — <title>
Plan          <path> · committed on <base> / only in the main checkout
Blockers      all in <base> / <what is missing>
Mismatches    N — one line each + how you will handle it
Decisions     each decision: options + recommendation
Branch        <base> → <branch> · worktree <path>
Checks        per plan task: the gate that closes it
Waiting for "ok"
```

Interactive: no code, no branch, no worktree before "ok". "ok" accepts your recommendations unless the
user overrides one; an override that changes a task → update PLAN_CHECK.md, confirm in one line, go on.

## Phase 3 — Implement

1. **Worktree** — the exact command in environment.md, with `--no-track`, from the agreed base; then
   confirm `@{u}` fails. Never create the branch in the main checkout: other work lives there.
   Copy the untracked files environment.md lists.
2. **Tasks in plan order.** **REQUIRED SUB-SKILL: superpowers:test-driven-development** for every task
   that adds or changes behaviour. A task is done only when **its own verification step passes**; the
   next task does not start before that. A failing gate is debugged
   (**superpowers:systematic-debugging**), never weakened:
   - no re-recording of a recorded baseline (snapshots, approved outputs) on the feature branch,
   - no tolerance or budget above what the plan allows,
   - no disabled or skipped test, no edited assertion in a test you did not write.
   `superpowers:subagent-driven-development` may run one subagent per task; the gates stay yours.
3. **Plan steps that say "Commit" are skipped.** They come from the planning template; commits happen
   only when the user asks. `git add` every new source file the moment it exists — an untracked file
   referenced by committed code leaves a `HEAD` that does not build.
4. **A delta found after the stop** — if it changes something the user would see or decide: interactive,
   ask; unattended, cheapest reversible default + "Open". Otherwise adapt minimally and list it in the
   report.
5. **Outside the plan → "Open"**, with `file:line`; never into the diff, even a two-minute fix.

## Phase 4 — Code review

1. `git add -N` every new file.
2. Run the code-review skill with the level passed explicitly: passes 1 and 2 are `xhigh`, pass 3 is
   `high`.
3. **Try to refute every finding** before acting on it — a separate step after the review; never tell
   the reviewer about it, so the search stays wide: write the single strongest sentence that kills
   it, then answer it from the code (`file:line`). Also build its Path (producer → consumer) and one
   concrete failure scenario. Each finding ends in exactly one state:
   - **refuted** — the killing sentence holds, shown at a `file:line` → rejected with that sentence;
   - **unproven** — not refuted, but no Path or no failure scenario can be built → not fixed; one line
     under "Open": the finding and what is missing;
   - **confirmed** — the refutation is answered from the code, Path and scenario are built → step 4.

   Neither a refuted nor an unproven finding is "fixed to be safe".
4. **REQUIRED SUB-SKILL: superpowers:receiving-code-review** — fix a confirmed finding that prevents a
   concrete failure in the plan's path or your change; reject the rest with a reason and `file:line`.
5. Logic changed → review again at the level of that pass, with the same refutation. Repeat until a
   pass changes no logic, at most three passes in total; findings still open after the third go to
   "Open". The report names the level of every pass and counts the findings by state.

## Phase 5 — Verify

**REQUIRED SUB-SKILL: superpowers:verification-before-completion.** On the final state, in order:
unit tests of touched modules · build · linter (plus the test-source linter when tests changed) ·
**every gate the plan defines** (quote the pass counts) ·
the plan's run-the-app scenario, evidence in `ai_instructions/<KEY>/evidence/` · each acceptance
criterion ticked against that evidence. Last: `git status --short` in the worktree; report any `??`
under source or CI paths.

"Pre-existing failure" only after running that test on the base and quoting the output; otherwise
write `not verified on base: <reason>`.

## Phase 6 — Report

```
<ticket link> — <title>
Ready to commit and push
What was done         product words
Deviations from plan  every delta and decision, with the reason
Acceptance criteria   each criterion: ✅ / ❌ + evidence
Checks                unit · build · linter · plan gates (N/M) · run-the-app
Code review           passes with their levels (xhigh, xhigh, high); N findings: fixed X,
                      rejected Y, refuted Z, unproven U
Open                  decisions made for the user, out-of-plan findings, unproven review
                      findings, unverified items
Branch                base · branch · worktree · upstream not set
Commits               proposed split into logical commits, messages ready to use
```

No commit, push or tracker write unless the user asks in that message. After a push, remove the
worktree as environment.md says.

**Unattended:** also write `ai_instructions/<KEY>/REPORT.md`, and make the first chat line exactly:

```
<KEY> | done / stopped: <condition> | gates: N/M | tested: full/partial/none | review: <levels of all passes>, <N> findings | needs user: yes/no
```

## Language

Chat in the language the user writes in — the conversation so far, or the request when it is the
first message — and keep it for the whole session. A trigger phrase sent mid-session does not
switch it. A first message with no prose of its own (a bare key or link, an orchestrator call)
gets English, never the ticket's language. The message headings above are in English; translate
them when the chat is in another language. Files, code, tests and commit messages in English.
Keys, branches, paths verbatim.

## Red flags

| Thought | Reality |
|---|---|
| "I'll do the tasks that don't need the blocker and verify later" | STOP 2. Later never re-verifies what was built without the baseline |
| "I'll just `git switch <base>` here" | The main checkout holds someone's work. Worktree, `--no-track` |
| "The user said don't wait, so I'll pick the option" | Interactive: decisions were due at the stop — ask. Unattended: reversible default + Open |
| "The plan says Commit" | Template text. No commit without the user's request in that message |
| "The baseline must be stale — re-record it" | The baseline is the spec. A diff is your regression until proven otherwise |
| "The plan is approved, so its facts are true" | Approval covers intent, not a two-day-old line reference. Check every claim |
| "Two-minute fix next door" | Open, with `file:line` |
