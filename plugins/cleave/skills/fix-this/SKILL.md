---
name: fix-this
description: Use when the user hands over one bug ticket to fix - "fix this", "fix this bug", "fix <TICKET-KEY>", "take this ticket", "investigate and fix", "розберись і полагодь", a bare tracker link or ticket key with no other instruction, or an orchestrator passing a ticket key with "unattended". Covers tracker bugs, crash reports and regression reports that need a root cause proven before any code is written.
argument-hint: <ticket-url-or-key> [unattended]
---

# Fix This

## Overview

One bug ticket, from a link to a change that is ready to commit:

**proven root cause → plan → ONE stop for approval → isolated worktree → test-first fix → code review → tests → report.**

Before the stop, everything is read-only. After the stop, run to the end without check-ins.
The user commits, pushes and opens the PR. The tracker is read-only: comment drafts go to files
and are offered, never posted.

**"The app" in this skill is whatever this repo builds**: a client app, a service, a library, a
command-line tool. The environment file says which, and what the app only talks to
(`environment.md` → What this repo owns).

**Read `environment.md` in this skill's directory before Phase 1.** It holds every
project-specific fact: how to read the tracker, build/test/linter commands, how to run the app,
worktree and branch conventions, known traps. SKILL.md holds the method; environment.md holds the
environment. Never guess an environment fact that belongs there. No `environment.md` → stop before
Phase 1 and tell the user to copy `environment.example.md` from this directory to `environment.md`
and fill it in; unattended, the status line is `stopped: no-environment`, `needs user: yes`.

**No guessing anywhere in this skill** — not a root cause, a path, a name, a config value or an
expected behaviour. Anything you cannot read from the ticket, the code, the logs or the repo is
reported as unknown (STOP 3 / STOP 4), never filled in. A hop written with the word `inferred` is not
a guess: it is labelled, and the confidence table prices it. An unlabelled inference is a guess.

## Modes

| | Interactive (default) | Unattended (`unattended` argument) |
|---|---|---|
| Phase 2 | Stop, send the message, wait for "ok" | No stop, an orchestrator pre-approved it — go straight to Phase 3 |
| Questions | Ask when the rules below say to | **Never ask.** A pending question blocks the session until a human appears |
| Refused tool call | Say so, work around it or ask | Skip that step, record `skipped — tool call refused`, continue |
| Undecided choice | Offer options, wait | Decide conservatively, implement the cheap reversible default, record it under "Open" |
| Report | Chat message (Phase 6) | Chat message **plus** `REPORT.md` **plus** the verbatim status line |

## STOP conditions

Hit one → stop where the table says. Write what you have to `ai_instructions/<KEY>/INVESTIGATION.md`
first; a stop with no written evidence is not a stop, it is a shrug.

| # | Condition | Interactive | Unattended |
|---|---|---|---|
| 1 | **Someone else owns it** — another assignee, status In Progress or later, or a branch/PR exists for the key | Stop before any further investigation. Report what you found (who, which branch/PR) and wait | Stop. Status line `stopped: owned-elsewhere`, `needs user: yes` |
| 2 | **Not an app bug** — the cause is outside what this repo owns (`environment.md` → What this repo owns): a service it only talks to, infrastructure, the machine it runs on, or configuration | Skip PLAN.md. Write `ai_instructions/<KEY>/TRACKER_COMMENT.md`, offer to post it, end | Same, plus REPORT.md. Status line `no app fix` |
| 3 | **Confidence stays below 75%** after every source is exhausted | Name the gap and what evidence would close it, then stop | Stop. Status line `stopped: low-confidence`, `needs user: yes` |
| 4 | **Expected behaviour is a product decision the ticket does not settle** | Offer 2–3 options with pros/cons and a proposal, wait | Do **not** stop. Implement the cheapest reversible default using existing strings/components, record it under "Open", set `needs user: yes` |
| 5 | **Fix needs a public API / DB schema / dependency-version change, or more than ~10 production files** | Stop, describe the shape of the real fix, wait | Stop. Status line `stopped: too-large`, `needs user: yes` |
| 6 | **Fix needs a shared base layer change** — any file on the shared base layer list (`environment.md` → Shared base layer), and this ticket is not that change alone. When that section says there is none, this STOP never applies | Stop, describe the base change and draft a separate ticket for it; create it only after the user says yes. This fix builds on it | Stop. Status line `stopped: base-layer`, `needs user: yes` |

STOP 2 is about the *cause*, not the *path*. "The response arrives from a service this repo does not
own" is a hop in the chain, inferred or not — that is normal. "The service returns the wrong value
and the app behaves correctly given that value" is STOP 2.

## Phase 1 — Investigate (read-only)

**Goal: one root cause defended hop by hop, or proof it is not an app bug.** Do every network
step in this phase — after Phase 2 the session may run where nothing can be fetched.

Nothing is written outside `ai_instructions/<KEY>/` in this phase. No branch, no worktree, no edit
to a source file, not even a scratch one.

Delegate bulky reading to **at most 5 subagents with disjoint scopes**. Each returns *evidence* —
`file:line`, or a log line with its timestamp — not opinions. A subagent that returns "I think the
mapper is wrong" has returned nothing.

1. **Ticket** — description, every comment, attachments, links, status, assignee, changelog.
   Check STOP 1 immediately, before reading anything else.
2. **Logs and media** — find the failure moment first, then read around it. Note the app's
   version, the platform it ran on, and any restart in the log.
3. **Code at the version that failed** — `git show <ref>:<path>`, `git grep <pattern> <ref>`.
   Never the working tree of a shared checkout: it is some other branch's state, not the user's bug.
4. **Already changed?** — `git log <ref>..` on the touched paths, existing branches for the key,
   existing notes. **A reopened ticket already had a fix: find out why that fix failed** before
   proposing another.
5. **Origin** — `git log -S'<symbol>'`, `git blame` → the introducing commit → its ticket.
6. **Memory and notes** — grep project notes for the key, the feature and the symptom. An earlier
   verdict stands unless new evidence contradicts it; if it does, say which evidence and why.
7. **Reproduce when cheap** — a red unit test that hits the production error, or run the app.

### Rules of evidence

- **Causal chain** = an ordered list of hops, trigger → … → symptom. Each hop carries either a
  `file:line` **at the failing version** or a timestamped log line. A hop with neither is written
  with the literal word **`inferred`** next to it. Do not launder an inference into a fact by
  describing it confidently.
- **Consumer table.** For every contract the fix may touch (a field, a signature, a serialised
  shape), list **every** consumer: grep the member name *alone*, grep for the holder type, grep the
  DI/injection sites that construct or provide it, then **open every hit file**. One grep for
  `obj.field` is not a consumer list. The table goes in INVESTIGATION.md with a row per consumer:
  file, what it does with the value, whether the fix changes what it sees.
- **Source ranking**, strongest first: code at the failing ref → git history → plan/design docs →
  ticket text → inference. When two disagree, the stronger wins and you say so.
- **The cause must explain every symptom** in the ticket. One unexplained symptom means the cause is
  incomplete. Name the strongest alternative explanation and the specific evidence that rules it out.
- **Mask secrets** from logs and responses in every file you write — tokens, cookies, auth headers,
  emails that are not the reporter's. Never print them to chat either.

### Confidence comes from this table, not from feel

| Band | Requirement |
|---|---|
| **90–100%** | Reproduced, **or** every hop at `file:line` matching the logs with no surviving alternative |
| **75–89%** | Not reproduced; all hops consistent; **at most one** hop marked `inferred` |
| **50–74%** | Plausible, but a competing explanation is still open |
| **<50%** | A guess |

Pick the band by reading the rows, then report that number. Below 75%: name the gap, go back
through the sources in order, and only then STOP 3.

### Output

`ai_instructions/<KEY>/INVESTIGATION.md`, containing: symptom · evidence · causal chain ·
consumer table · alternatives ruled out and why · confidence with the row that justifies it.

## Phase 2 — Plan, then stop

**The fix is the smallest change that removes the reported symptom.** One field report is an edge
case: no redesign, no new shared helper, no public API change, no "while I'm here". Gaps nobody
reported go under **Open** in the final report — not into the plan, not into new tickets. A defect
*in the code path being fixed* is in scope; a defect in a sibling path is not.

Write `ai_instructions/<KEY>/PLAN.md`, prescriptive enough to execute without re-reading the ticket:

- **Branch** — base and name, per the naming rule in environment.md.
- **Changes per file** — function, what changes, why.
- **Normal path** — the sentence "without the trigger, behaviour is identical to base", with the
  evidence that makes it true.
- **Who is affected** — which users, which parts of the app, drawn from the consumer table.
- **Regression test** — the test class, the assertion, and *why it is red today*.
- **Test plan** — unit, build, linter, run-the-app scenario.
- **Out of scope / Open.**

### Then send exactly one message, with these sections in this order

```
Problem          2–4 plain sentences, product words
Cause            the mechanism, no code, no file:line
Confidence       N% and the one-line reason from the confidence table
Fix              2–5 bullet points
Who is affected  who sees a difference
How I'll verify  unit / build / linter / run-the-app
Branch           <base> → <branch name>
Details          ai_instructions/<KEY>/INVESTIGATION.md, …/PLAN.md
Waiting for "ok"
```

**Interactive:** no code, no branch, no worktree before approval.

| User replies | You do |
|---|---|
| "ok" | Phase 3 |
| "ok" + a change that leaves the fix itself alone | Update PLAN.md, confirm in **one line**, go on |
| anything that changes the fix | Update PLAN.md, resend the message above, wait again |

**Not an app bug (STOP 2):** skip PLAN.md entirely. Write `TRACKER_COMMENT.md`, offer it, end.

## Phase 3 — Implement (after "ok")

Run to the end. Ask a question **only** for a user-visible change that is not in the plan — and in
unattended mode, not even then (decide, record). After the stop, avoid commands that raise
permission prompts nobody may answer: `mv`, `rm`, scripts that read tokens, anything outward-facing.

1. **Worktree.** Use the exact command in environment.md. It must carry `--no-track`:

   ```
   git worktree add --no-track -b <branch> <path> origin/<base>
   ```

   Without `--no-track` the new branch's upstream becomes the base, and the user's first push lands
   **on the base branch**. Then verify no upstream is set: `git rev-parse --abbrev-ref <branch>@{u}`
   must fail. Copy the untracked-but-needed files listed in environment.md into the worktree.

2. **Test first.** **REQUIRED SUB-SKILL: superpowers:test-driven-development.** Write the
   regression test, watch it fail *for the bug's reason* (not a compile error, not a typo), write
   the minimal fix, watch it pass. Fixture values are distinct from each other and use the
   production configuration — a fixture where every field is `"test"` proves nothing about field
   mix-ups. **Prove each new test** by temporarily mutating the fix and confirming that exact test
   goes red; revert the mutation.

3. **Self-check before review.** For each item, either the check passed or there is nothing of that
   kind in the diff:
   - every field the fix **writes** — how do other writers normalise it, how do readers compare it?
   - every new read of a **deserialised** field — a test with the field absent;
   - every **remote-then-local** sequence — a test with cancellation in the middle;
   - every factual line in PLAN.md and in any doc you touched — re-checked against the code as it
     now stands;
   - the **whole diff read once**, for stray hunks, unused imports, mocks relaxed wider than needed.

4. **Repo conventions.** Follow the repository's own CLAUDE.md / AGENTS.md / instruction files.
   They outrank this skill's style guidance.

## Phase 4 — Code review

1. `git add -N` every new file, or the review sees an empty diff where your new code is.
2. Run the code-review skill **always passing the level explicitly** — with no level it silently
   reuses whatever level ran last, which may be the weakest one. Passes 1 and 2 are `xhigh`, pass 3
   is `high`.
3. **Try to refute every finding** before acting on it — a separate step after the review; never tell
   the reviewer about it, so the search stays wide: write the single strongest sentence that kills
   it, then answer it from the code (`file:line`). Also build its Path (producer → consumer) and one
   concrete failure scenario. Each finding ends in exactly one state:
   - **refuted** — the killing sentence holds, shown at a `file:line` → rejected with that sentence;
   - **unproven** — not refuted, but no Path or no failure scenario can be built → not fixed; one line
     under "Open": the finding and what is missing;
   - **confirmed** — the refutation is answered from the code, Path and scenario are built → step 4.

   Neither a refuted nor an unproven finding is "fixed to be safe".
4. Each confirmed finding — **REQUIRED SUB-SKILL: superpowers:receiving-code-review** — verify it
   against the code, then:

   | Finding | Action |
   |---|---|
   | Prevents a concrete failure on the ticket's path, or in your own change | Fix it |
   | Anything else — style preference, hypothetical input, "more robust", a redesign | Reject it, with the reason and a `file:line` |

   A finding never becomes a redesign. "Rewrite this around a proper model" is a rejection with a
   reason, not a licence to widen the diff.
5. If the fixes touched logic, run the next pass on the new diff, with the same refutation. Three
   passes at most; findings still open after the third go under "Open".

## Phase 5 — Test

**REQUIRED SUB-SKILL: superpowers:verification-before-completion.**

In this order:

1. Unit tests of the touched modules **plus** the regression class.
2. Build.
3. Linter.
4. Stop your own build daemons and check host load before the app run — a machine still compiling
   makes the app run look broken.
5. **Run-the-app scenario covering every consumer in the table.** Evidence (screenshots, log
   excerpts) saved to `ai_instructions/<KEY>/evidence/`.
6. **Spec check.** Re-read the ticket. Does the fix do exactly what it asks, and no more?

| Phrase | Only allowed when |
|---|---|
| "pre-existing failure" | You ran that same class on the base branch and quoted the output. Otherwise write `not verified on base: <reason>` |
| "tested" | You saw that step's output in this session |
| "not testable" | You checked what the environment can actually reach and say what blocks it |

## Phase 6 — Report

Chat message, these sections in this order:

```
<ticket link> — <title>
Ready to commit and push

Problem           plain sentences
Cause             + confidence N%
Fix               what changes for the user
"100%?"           what is fully closed, and what is not
"Minimal?"        prod +A/−D, tests +A/−D, N files; any line not strictly
                  needed and why it is there
Regression        who is affected; why the normal path is unchanged
Code review       passes with their levels; N findings: fixed X, rejected Y, refuted Z,
                  unproven U — each with origin, example, decision
Tests             unit · build · linter · run-the-app — what was checked, or why not
Open              your own decisions, unproven review findings, unverified items
Branch / base / worktree
Commit message (ready to use)
```

No commit, no push, no tracker write unless the user asks in that message.

**Unattended additionally:** write `ai_instructions/<KEY>/REPORT.md` with the same content, and
make the **first line of the chat message** exactly this, one line, pipes included:

```
<KEY> | fixed / no app fix / stopped: <condition> | tested: full/partial/none | review: <levels of all passes>, <N> findings | needs user: yes/no
```

Fill every field. `tested: full` means unit, build, linter **and** run-the-app all ran. If
run-the-app was skipped, it is `partial`. Prose instead of this line — "FIX DONE, the app not
run…" — is a defect: the orchestrator parses it.

## Language

Chat in the language the user writes in — the conversation so far, or the request when it is the
first message — and keep it for the whole session. A trigger phrase sent mid-session does not
switch it. A first message with no prose of its own (a bare key or link, an orchestrator call)
gets English, never the ticket's language. The message headings above are in English; translate
them when the chat is in another language. Files, code, tests and commit messages in English.
Ticket keys, branch names, paths and log lines verbatim in both. Chat summaries use product
words — no `file:line` unless the user asks for it.

## When the user then asks to commit / push / open a PR

- Commit with the project's commit skill or convention (see environment.md).
- Push: `git push -u origin <branch>` — this binds the upstream to the branch's own remote name.
- After the push, remove the worktree as environment.md says.
- PR targets the base branch, no assignee, description = **Summary / Root Cause / Fix**.

## Red flags — stop and re-read the phase

| Thought | Reality |
|---|---|
| "The stack trace shows the cause" | A stack trace is a symptom. The cause is the hop that put the bad value there. Keep walking back |
| "I'm about 90% sure" (not reproduced) | Read the confidence table and take the number from the row you actually satisfy |
| "It's a one-liner, the stop is overkill" | One stop, always, in interactive mode. Size is not the criterion; approval is |
| "While I'm here, let me make it robust" | Smallest change that removes the reported symptom. The rest goes under Open |
| "Only one consumer" (from one grep) | Grep the member name alone and the injection holders, and open every hit file |
| "The worktree command is fine without `--no-track`" | Then the branch tracks the base and the user's push lands on the base |
| "I'll just run the code-review skill" | With no level it reuses the last one. Pass it explicitly: `xhigh`, `xhigh`, `high` |
| "That test failure is unrelated" | Run it on the base and quote the output, or write "not verified on base" |
| "Unit tests pass, so it's tested" | Unit tests do not show the app works. Run the app, or say which step you skipped |
| "I'll ask the user how to proceed" (unattended) | The question blocks the session. Decide conservatively, record it under Open |
| "I'll post the findings to the tracker" | Draft to a file, offer, wait. The tracker is read-only |
| "The deadline means skip the process" | The deadline is why the process is short, not why it is absent |

## New traps

A trap discovered during a run goes into **environment.md**, not into this file. SKILL.md is the
method and does not change per project.
