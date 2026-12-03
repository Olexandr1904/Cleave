# Plan review before the stop — Design

Project 3 of seven in [The skill flow replaces the staged flow](2026-12-01-skill-flow-replaces-staged-design.md).
Status: written 2026-12-03, approved by the operator on 2026-12-03.

## Decisions (operator, 2026-12-03)

- The reader's findings go to the session that wrote the plan first, once. The operator then gets the stop with
  every finding and what was done about it.
- Approach A below: the reader is a session Cleave starts, not a subagent the skill starts.

## Intent

In manual mode a skill run stops before code: the session sends its plan and waits for the operator's Approve.
Nobody but the author has read that plan. The operator approves from a summary in Telegram; in the comparison of
the two flows every such approval was a tap within seconds. The Approve is a formality.

The staged flow had one stage that paid for itself: a plan review by an agent that had not written the plan. On
nine plans it found two real defects (a cache key that would have mixed two users' responses, and a file deletion
that would have broken the build). No later check would have caught either: every later step measures the code
against the plan.

After this project a plan is read by an independent reader before the operator sees it. The reader checks it
against the ticket and the code. The author answers each finding, and the operator's message carries the
findings, in the reader's words, with the author's answer to each. An Approve then covers a plan that someone
other than its author has checked.

## How it works today

- A turn of the session ends with a final message. `read_turn_end` (`orchestrator/skillflow/status.py`) reads it:
  a first line that is the skill's status line makes it a result or a stop, anything else is `waiting`.
- Cleave does not tell the stop before code from any other question. `SkillRunner._read_turn` parks every
  `waiting` turn the same way: the message is relayed with Approve and Drop.
- Approve on a waiting run queues it with `approved`; the next turn's prompt starts with `ok` and says that the
  operator approved the last message (`prompts.resume_prompt`).
- `fix-this` writes `INVESTIGATION.md` and then `PLAN.md` into the ticket's notes directory before its stop.
  `implement-this` writes `PLAN_CHECK.md` there, and already before the waits of its stop conditions. Its plan
  is the file the ticket names, or one found in the plan locations of the environment file, read at the base
  branch and in the checkout; or `PLAN.md` in the notes directory when the session wrote it. Cleave cannot find
  that plan by a rule of its own.
- Both skills end the message of their stop before code with the line `Waiting for "ok"`. On the live host
  every stop before code made so far (three) ended with it; no other final message held it.
- The notes directory of a ticket is never cleared between runs of the ticket, and a failed run's worktree is
  left in place: a later run of the same ticket can find an earlier run's plan files and worktree.
- Before the stop both skills are read-only: no branch, no worktree. The ticket's worktree appears only after the
  operator's ok.
- A run's phase is `work`, `commit`, `gates` or `push`. A restart parks a running run as `interrupted`; Approve
  on it continues from the phase, without `approved`.
- In auto mode the skill gets `unattended` and makes no stop: it goes from its plan to code inside one turn.

## Goals

1. When a turn of an interactive run of a Cleave skill ends before code with a plan that has not been reviewed,
   Cleave has the plan reviewed before the operator gets the message.
2. The reader is a separate `claude` session with nothing of the author's context: it gets the ticket, the plan
   files and the author's final message, and reads the code. It cannot write, and the author never instructs it.
3. Findings go to the author's session in one turn. The author fixes the plan or rejects the finding with a
   reason, and sends its stop again.
4. The operator's message says what the review found: each finding in the reader's words, the author's answer
   beside it, then the author's message. With no findings it says so in one line.
5. The operator can always tell whether the plan in front of him was reviewed. A review that could not be made
   is said in the message, never passed over in silence.

## Non-goals

- Auto mode. An unattended run makes no stop, so Cleave has no moment to step in. Such a run is not reviewed.
- A repo's own skill. Cleave does not know where it writes its plan. Only `cleave:fix-this` and
  `cleave:implement-this` are reviewed.
- A change to the text of `fix-this` or `implement-this`. They stay byte-identical to the copies they came from.
- A second round. The plan as the author changed it is not read again by the reader.
- The dashboard. A run's card and its review are project 4's.
- A review of the code. The skill's own code review and reviewer mode are unchanged.

## Anti-goals

What would make this a failure even if it works:

- **An ok for a plan the operator has not seen.** Between the turn that produced the stop and the message that
  shows it, the only thing the author's session may receive is the reader's findings. A restart in the middle,
  an Approve on the interrupted run, a reply typed meanwhile: none of them reaches the session as consent.
- **The author speaks for the reader.** A finding reaches the operator in the reader's words, placed in the
  message by Cleave. The author cannot drop, soften or reword it.
- **A reader that always finds something.** A review that reports noise is ignored, and then it protects
  nothing. "No findings" is the expected answer for most plans.
- **A broken reader holds the run.** If the reader's session fails, the operator still gets the plan, marked as
  not reviewed.
- **A loop.** Reader and author never go back and forth: one reading, one answer.

## Approaches

**A. The reader is Cleave's session (chosen).** Cleave recognises the stop, starts a separate session that can
only read, passes the findings to the author and builds the operator's message itself. The author cannot brief
the reader or edit its findings, Cleave knows whether a review happened, and the two skills' text is untouched.
The cost is a new step in the runner with its own state, and one more session per ticket. It does nothing in
auto mode.

**B. The skill starts a subagent.** Phase 2 of both skills gets a step: dispatch a fresh subagent on the plan,
handle its findings, add a section to the stop. Almost no code in Cleave, and it works in auto mode and when the
skill is run by hand. But the author briefs the reader and reports its findings itself, which is the weakness
the comparison named in the skill flow ("the author decides about the findings"); Cleave cannot see whether the
review ran; and the skills' text stops matching its source.

**C. The skill starts a subagent, Cleave checks that a review file exists.** As much code as A, and the reader
is no more independent than in B. Dropped.

The operator chose A.

## When a plan is reviewed

A turn's end starts a review when all of these hold:

- the run's skill is Cleave's (`is_cleave_skill(run.skill)`) and the run is interactive (not `unattended`);
- `skill_flow.plan_review` is on for the repo (see Configuration);
- the turn ended as `waiting` (no status line);
- the final message is the skill's stop before code: its last line that is not blank holds the skill's closing
  line `Waiting for "ok"`, read as tolerantly as the status line is (markup, case and the kind of quotes aside);
- the plan files differ from the last ones reviewed in this run.

The stop is recognised by the skill's own closing line and by nothing on disk. Files cannot tell it: a
`PLAN_CHECK.md` exists during the questions `implement-this` asks while it still writes a plan, an earlier
run's `PLAN.md` may lie in the notes directory, and an earlier run's worktree may stand. To hold the line in
place, the first prompt of an interactive run of a Cleave skill also says that the stop before code ends with
that line, in English, as the skill writes it (only on a repo with plan review on: with it off the prompt is
today's). A run prepared before the deploy has no such sentence in its
first prompt and relies on the skill's text alone.

The plan files are those of the skill that exist in the notes directory: `INVESTIGATION.md` and `PLAN.md` for
`cleave:fix-this`, `PLAN_CHECK.md` and `PLAN.md` for `cleave:implement-this`. "Differ from the last ones
reviewed" is one hash over them, kept in the run. After the author's answer turn (below) the hash of the files
as they then are counts as reviewed: that is what keeps the review to one round. A plan the operator's own
reply made the author change is a new plan, and its stop is reviewed again; that needs a reply from the
operator each time, so it cannot loop. A stop whose plan files are all missing is reviewed once as well: the
reader says what is missing.

Known limit, accepted: a stop before code whose message lacks the closing line is not recognised and not
reviewed. The operator's message then carries no review block, or the line that says the message is not the
stop before code (see What the operator sees); a plan without a review block has not been read by anyone but
its author.

## The review step

A new phase, `review`, between `work` and `commit`. The run stays `running` through it.

1. **Hold the stop.** Cleave stores the author's final message, the plan files' hash and the step reached in
   the run, sets the phase to `review` and saves. From here until the operator's message is in the outbox the
   author's session gets nothing but the findings.
2. **The reader's session.** A new session each time, never resumed (see The reader). It ends in one of:
   - *no findings* → step 4;
   - *findings* → step 3;
   - a usage limit or a failing login → the run is deferred as for a turn, and the step is taken up again when
     it is due;
   - anything else (the session failed, or its answer cannot be read) → the reader is run once more; a second
     failure → step 4 with the review marked as not made, and its reason.
3. **The author's answer.** Cleave writes the reader's answer to `PLAN_REVIEW.md` in the notes directory and
   resumes the author's session with one prompt: an independent reader checked the plan before the operator sees
   it; here are its findings; this is not the operator's ok, so no code, no branch, no worktree; for each
   finding, try to refute it from the code, then either change the plan or reject the finding with the reason;
   end the turn with one line per finding (`<n>: fixed — …` or `<n>: rejected — …`), a separator line, and the
   skill's stop message in full for the plan as it now is. The turn is an ordinary turn of the session: its
   usage is counted, a limit defers the run, and a failed turn stops the run as any failed turn does.
4. **The operator's message.** The phase goes back to `work` and the run parks with the message below, in one
   save: until that save the run is in the phase `review`, with its message held. The author's answer is
   stored the same way before it is read, so a failure or a restart while it is read calls no session again.

**Reading the answer turn.** Cleave splits the author's final message at the separator. The lines before it are
the answers; a finding with no line of its own is shown with "no answer from the session". What follows the
separator is the session's message, and its end is read as any turn's end (with no separator, the whole text is
the message and no finding has an answer):

- `waiting` → the operator's message with the findings and the author's answers (the usual case);
- a stop of the skill's own, or a result that left no change in the worktree (the finding undid the root
  cause, say) → that stop's or result's usual message, with the findings and answers above it;
- a result with a change in the worktree: the session wrote code without an ok. Cleave stops the run and
  publishes nothing. The message shows the findings, the answers and the session's report, and says that the
  session wrote code before the plan was approved. The run is kept at its commit step: Approve publishes the
  change as it is, a reply goes to the session, Drop ends the run. Each of the three is the operator's own
  decision, made with everything in front of him.

**Cleave's own stop or a restart inside the step.** A restart parks the run as `interrupted`; a failed turn of
the author's answer or a third deferral in a row parks it as `stopped`. Either way the phase stays `review`
and the held message is kept. Approve continues the step where it was: the reader is started again, or the
author's answer turn is continued. A text reply continues the step in the same way and is **not** passed to the
session; the answer to the reply says so, and that the stop comes next. The message of such a stop offers a
reply only as a way to continue, not as words for the session. The run's `approved` is never set while its
phase is `review`.

## The reader

A third skill in Cleave's plugin, `plugins/cleave/skills/review-plan/SKILL.md`, holds the method. The reader's
session is told to run `cleave:review-plan` with the ticket key and the skill whose plan it reads. How to read a
plan is then a skill's text, like the rest of the method, and not a prompt inside Cleave's code. The name is not
valid as `bug_skill` or `task_skill`.

**What it is given** (in the prompt): the path of the ticket directory and of the notes directory with the
names of the skill's plan files; the base branch; the path of the repo's environment file (the run's own copy,
for a run that has one); and the author's final message, as the text the operator is about to be asked to
approve. For `implement-this` the reader finds the plan itself: the author's message names it in its `Plan`
line, and the skill says to read it at the base branch and in the checkout. It is not given the author's
session, its transcript or `REPORT.md`.

**What it checks.** Whether the plan serves this ticket, and whether what the plan says about the code is true:

- every file, symbol, signature and "currently" claim the plan rests on is found in the repo as the plan says;
- for a bug: each hop of the causal chain holds at its `file:line`; the regression test would be red today for
  the reason given; the "normal path is unchanged" claim holds;
- for a task: each claim of the plan check that is marked true is true; each delta is real;
- the change would not break a consumer the plan does not name (the staged reviewer's two real findings were of
  this kind);
- the author's message says what the plan says.

It does not judge style, length or naming, and proposes no redesign. It reports only a defect that would make
the change wrong or the plan impossible to carry out. At most five findings, the most serious first.

**Its answer** is its final message. The first line is exactly `Status: PASS` or `Status: FINDINGS`. Findings
follow as numbered blocks: a one-line title, then where in the plan, the evidence (`file:line`) and what would
go wrong. Any other first line is an answer that cannot be read.

**Its bounds.** The reader builds nothing and writes nothing. Its session is bounded like reviewer mode's review
session (`orchestrator/reviewer/session.py`): read tools, the Skill tool for `cleave:review-plan`, the
read-only git subcommands, the Bash sandbox with no write to the checkout and no network, the same deny rules
and secret paths. It has no Write, Edit or Agent. It runs in the skill checkout, on the run's model and the repo's
`skill_flow.effort`. It does not take the build slot: it builds nothing. Its cost and tokens count in the
run's.

The reader loads Cleave's plugin as it is in Cleave's checkout now (`--plugin-dir` on the plugin's source
directory), not the run's copy. The reader is a step of Cleave's, like its gates, and not part of the method
the run started with; so a run prepared before this project is deployed, whose copy has no `review-plan`, is
reviewed like any other. The run's copy stays untouched, and a run's copy never holds the reader's skill:
the author's session, which loads that copy, cannot run the reader's method on its own plan.

## What the operator sees

The first line and the closing line of the waiting message are unchanged. A review block comes between the
first line and the skill's text:

```
ACME-1 · skill run (cleave:fix-this) — waiting for your answer: reply or tap below

Plan review: 2 findings (full text: <notes>/PLAN_REVIEW.md)
1. <the reader's title> → fixed: <the author's line>
2. <the reader's title> → rejected: <the author's line>

<the skill's stop message, for the plan as it now is>

Notes: <path>
Reply to answer, or tap Approve to say ok; Drop ends the run.
```

The block's other forms, one line each:

- `Plan review: no findings.`
- `Plan review: not made — <reason>. This plan was not checked by a reader.` (the reader failed twice)
- `Plan review: this plan was already reviewed.` (a stop before code whose plan files have not changed since
  their review)
- `Plan review: none — this message is not the skill's stop before code.` (any other wait of the run, until its
  first stop before code has gone out; later waits carry no line)

The last form is what makes a missed stop visible: a message that reads like a plan and carries that line was
not recognised, and its plan was not reviewed.

The titles and the author's lines are a model's text and are translated like the skill's text. Cleave's own
words follow `telegram.language`. Approve, Drop and a reply work as today: Approve says ok to this message.

## Configuration

One key: `skill_flow.plan_review`, a boolean, default `true`. `false` gives today's behaviour for the repo. It
is read at the turn's end, so a change takes effect at the next restart without touching runs under way.

## Rollout on the live host

1. Before the deploy, the reader skill is run by hand on plans of past tickets kept on the host (their notes
   directories are still in the skill checkout), on a copy of the checkout: the answers are readable by the
   parser, and a sound plan gets `Status: PASS`. One plan is given a planted defect (a file that does not exist)
   and must get a finding for it.
2. Deploy is a merge and a restart, at the operator's word. No config change is needed: the key defaults to on,
   and the live repo already runs Cleave's skills.
3. The first manual run after the deploy is the live check: the stop arrives with a review block.
4. Rollback without a deploy: `plan_review: false` in the repo's YAML and a restart.

## Tests

Unit tests on fakes, as the rest of the skill flow has:

- the trigger: each condition alone keeps a review from starting; the closing line in the forms sessions wrote
  it in on the host; a question asked while the plan is still being written starts none; an earlier run's plan
  files and worktree change nothing; an unchanged plan is not reviewed twice; a plan changed after the
  operator's reply is;
- the step: no findings; findings with an answer; a reader that fails once and then answers; one that fails
  twice; a usage limit during the reader and during the answer turn;
- the anti-goal: a restart, a failed answer turn and a third deferral at each point of the step, then Approve
  and then a text reply — the author's session gets no `ok` and no reply before the operator's message is in
  the outbox;
- the answer turn ending as a skill's stop, as a result without a change and as a result with one (nothing is
  published before Approve), and an answer with no separator;
- a run whose plugin copy has no `review-plan` is reviewed;
- the message: every form of the block, findings in the reader's words when the author's answer lacks a line;
- the reader's bounds: its settings and tool list hold no write tool and no network;
- the plugin: `review-plan` is in the plugin, and is refused as `bug_skill` / `task_skill`; the hashes of
  the two other skills still hold;
- the config key and its default.

## Documentation

`docs/skill-flow.md` gets a section on plan review (when it runs, what the operator sees, what is not
reviewed: auto mode, a repo's own skill), the config table gets the key, and the known limits get the two
non-goals. `deploy/README.md`'s listing check names the third skill. The example config shows the key.

## Left to the builder

- The text of `review-plan/SKILL.md`, within the checks and the answer format above.
- The wording of the prompt for the author's answer turn, within what step 3 says it must carry.
- The names and shape of the run's new fields, the module layout, and how the reader's session reuses the
  reviewer session's settings.
- How exactly the closing line is matched, within "as tolerantly as the status line".
- The reader's time limit and turn limit.
- How long a finding's title may be in the Telegram message before it is cut.
