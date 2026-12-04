# Skills for any repo — Design

A project beside the seven of [The skill flow replaces the staged flow](2026-12-01-skill-flow-replaces-staged-design.md),
done between its projects 3 and 4. Status: written 2026-12-04, approved by the operator on 2026-12-04.

## Decisions (operator, 2026-12-04)

- Cleave's two skills are what a repo gets when it names none: the default, not a special case. A repo's own skill
  is a choice written in its config.
- A repo's own skill is described in the documentation: what it must do for Cleave to run it.
- Adding a repo says whether the repo has skills of its own, and that Cleave's will be used when it has none.
- `add-project` learns the skill flow: today it writes only the staged flow's config.
- Approach 2 below. Plan review for a repo's own skill is not part of this project.
- There is no second repo yet. The skills are tried on Cleave's own repo, a Python one, as the other technology.

## Intent

Cleave's skills, `cleave:fix-this` and `cleave:implement-this`, were moved from the one live repo, an Android
client app, byte for byte. Their method does not depend on a technology: a proven cause or a checked plan, one stop,
a worktree, test first, a review, a verification, a report. The facts of a repo are already kept apart, in the
repo's environment file. But the move left a few of that repo's facts in the method itself, and the tool that adds
a repo knows nothing of the skill flow.

The next repo will be on another technology. When it comes, it should take an environment file and a config, not
an edit of Cleave's skills or code, and the operator should learn at the add which skills will run its tickets.

## How it works today

- **The config names both skills.** `skill_flow.bug_skill` and `skill_flow.task_skill` are required. A name that
  starts with `cleave:` is Cleave's; any other is the repo's own (`.claude/skills/<name>/` in the checkout) or a
  host plugin's. Nothing looks into the repo to see which skills it has.
- **A Cleave skill reads the repo's environment file.** It sits beside the repo's YAML (`environment_file`) and is
  copied into each run's plugin copy as `skills/fix-this/environment.md`. The plugin carries a filled example,
  `environment.example.md`, whose values are an Android repo's on one host.
- **Facts of the first repo sit in the two `SKILL.md`:**
  - `implement-this` names the base branch `develop` on eight lines (`origin/develop`, `git fetch origin develop`,
    "committed on develop", "`git switch develop`");
  - both skills take the shared base layer list from `.github/copilot-instructions.md` → Reviewer Rules →
    Architecture Rules → Shared base layer (`fix-this` STOP 6, `implement-this` STOP 5);
  - `fix-this` STOP 2, "Not an app bug", lists the causes as a client app sees them (backend, infrastructure,
    device, configuration), and the text speaks of screens, a device and an OS;
  - `implement-this` words its gate rules in one test stack's terms (`goldens`, `@Ignore`, `instrumented`,
    `anchor suites`).
- **A test pins both `SKILL.md` by sha256** to the text that was moved.
- **What a repo's own skill must do is nowhere one list.** It is spread over `docs/skill-flow.md`: the arguments,
  the status line, the worktree, the commit turn, the PR description.
- **`add-project`** (the slash command, run in Cleave's checkout) follows `agents/project-setup-agent.md`. Its Add
  flow asks for the tracker, the forge, CI and the three commands, and writes `project.yaml` and the repo's YAML
  for the staged flow: no `ticket_flow`, no `skill_flow`, no environment file. It makes a new project with one
  repo; for a project id that exists it offers to write over it, to take another id, or to stop. It cannot add a
  repo to a project. The dashboard's New Project wizard runs the same agent without questions, from the wizard's
  own five steps.
- **The agent's write tools write over what is there.** `write_project_config` and `write_repo_config` refuse a
  bad id and nothing else; "never overwrite without confirmation" is a rule of the prompt alone.
- **The slash command's session has no token.** The forge and tracker tokens are in Cleave's `.env`, which only
  the daemon's start script reads; the prompt offers to skip a check whose variable is not set.
- **The same facts are written twice** for a repo on Cleave's skills: the base branch, the worktree path and the
  commands are in the YAML and, as prose, in the environment file. Nothing checks that they agree.

## Goals

1. Cleave's two skills hold no fact of a repo: every one is read from the environment file.
2. The live Android repo's runs behave as before.
3. A repo that names no skill gets Cleave's.
4. One section of the documentation says what a repo's own skill must do.
5. `add-project` sets a repo up on the skill flow, in a new project or as one more repo of a project that
   exists: it reports the repo's own skills, or that there are none and Cleave's will be used, and writes the
   config and the environment file from one set of answers.
6. An environment file that is not filled in is refused by name, not found out by a session.

## Non-goals

- Plan review for a repo's own skill. It stays a known limit; the contract says so.
- The dashboard's New Project wizard. It keeps writing the staged flow's config. It runs on the staged flow's agent
  runtime, which project 5 removes; what replaces the wizard is decided there.
- Looking for a skill when a run starts. A config that names a skill the checkout lacks is not caught by Cleave:
  the session says the skill is unknown, and that message reaches the operator as the run's question.
- A second example environment file per technology.
- One source for the facts written twice, for a repo already set up. `add-project` writes both files from the same
  answers; a hand-made pair is still the operator's to keep in step.
- The staged flow's own ties to one build tool (`docs/multi-stack-readiness.md`). They go with the staged flow.
- The Android repo's copies of the two skills, in its own `.claude/skills/`. They are that repo's.

## Anti-goals

- **A change of the method.** The phases, the STOP conditions' numbers and outcomes, the status lines, the file
  names in the notes directory, the closing line `Waiting for "ok"` and the sub-skills stay as they are. Only where
  a fact is read from changes, and the words that fit one technology alone.
- **The Android repo loses a stop.** Its base-layer STOP and its "not an app bug" STOP must fire as before.
- **Cleave guessing which skill runs.** The run's skill is what the config said when the ticket was taken, never
  what a look into the checkout finds.
- **`add-project` writing or printing a secret, cloning, pushing, or writing over a file without the operator's
  yes.** For the two YAML tools that last rule stays the prompt's, as today; the new tool keeps it in code.

## Approaches

1. **Neutral skills, the contract, the default, a start line.** `add-project` untouched: a repo on the skill flow
   is still set up by hand from the documentation. Smallest. The operator's wish, to be told at the add, is not met.
2. **The same, and `add-project` for the skill flow.** Chosen. It meets the wish, and the two files of a new repo
   come from one set of answers. The cost: the agent's prompt is partly rewritten again in project 5, when the
   staged questions go.
3. **The same, and plan review for a repo's own skill** (the plan files' names in the config, the closing line in
   the contract). Not chosen: the reader's method is written for the shape of Cleave's plans, and there is no
   skill of another repo to try a wider one on.

## The skills without a repo's facts

Changes to `plugins/cleave/skills/fix-this/SKILL.md` and `implement-this/SKILL.md`, and nothing else in them:

| Today | After |
|---|---|
| `develop` as the base branch (`implement-this`, the two lines of the stop's message included) | `<base>`, defined once: the base branch the environment file names. `origin/<base>`, `git fetch origin <base>`, "committed on `<base>`", "all in `<base>`" |
| The base-layer list at a path in the repo (`fix-this` STOP 6, `implement-this` STOP 5) | "any file on the shared base layer list (environment.md → Shared base layer)". When that section says there is none, the STOP never applies |
| STOP 2 "Not an app bug — backend, infrastructure, device or configuration is the cause" | "Not an app bug — the cause is outside what this repo owns (environment.md → What this repo owns): a service it only talks to, infrastructure, the machine it runs on, configuration". The paragraph under the table (cause, not path) keeps its sense with "a backend the app does not own" worded as "a service this repo does not own" |
| "the app" | Kept, and defined once in each Overview: "the app" is whatever this repo builds (a client app, a service, a library, a command-line tool); the environment file says which. `no app fix`, "run the app" and `tested: full/partial/none` stay |
| "app version, device, OS"; "which users, which screens"; "do not show the screen opens"; the example "FIX DONE, not run on device…" | Words that fit any app: its version and the platform it ran on; which users and which parts of the app; "do not show the app works"; "FIX DONE, the app not run…" |
| `goldens`, `@Ignore`, `instrumented, golden, anchor suites`, "The golden must be stale" (`implement-this`) | A recorded baseline (snapshots, approved outputs); no disabled or skipped test; "every gate the plan defines"; "The baseline must be stale" |

The table names the kinds of change, not every line: a line of either skill that holds one of the guarded words
below is changed in the same way. `review-plan/SKILL.md` has no fact of a repo; it is read once more for the same
words and changed only where one is found.

**The environment file gains two sections**, named by the skills with exactly these headings:

- `## What this repo owns`: what is built from the repo, and what it only talks to (the services, the back ends,
  the hardware). STOP 2 of `fix-this` reads its boundary here.
- `## Shared base layer`: the list of files whose change is a ticket of its own; or where in the repo that list
  is kept; or the one word `None.`

**The example becomes a template.** `environment.example.md` keeps every section the skills read, the two new ones
included. The values of one host and one build tool (a Git hook to skip, a test heap script, a CI runner sharing
the memory) go: they belong to that host's own file. What is to be filled in is marked `<<FILL: what goes here>>`;
the angle brackets of a command (`<branch>`, `<KEY>`) are not marks. Its sections, and where each one's text comes
from when `add-project` fills it:

| Section | Text |
|---|---|
| The opening lines (Cleave's skill checkout; the host notes outrank the file) | Fixed |
| Network | Fixed: no network credentials, the denied commands, a refused command is a step to skip |
| Tracker | Fixed (read-only, the ticket saved under `ai_instructions/<KEY>/ticket/`, never fetched), with the tracker's kind and host from the answers |
| Git host | Fixed (no token, STOP 1 searched locally, Cleave pushes), with the forge and the repo's name from the answers |
| Branch, base and worktree | The base branch and the branch name patterns from the answers; the worktree path the YAML's `worktree_dir`; the worktree commands built from them; the fetch that always fails here and "do not push, do not remove the worktree", fixed; the files to copy into the worktree, `required_files` |
| Build, test, linter | Asked: all tests, one test class or file, the build, the linter; and free notes on them |
| Running the app | Asked: how, or that it cannot be done on this host and the step is reported as not run |
| Plans (for `implement-this`) | A default the operator confirms or replaces: the path the ticket names, then `ai_instructions/<KEY>/` |
| Commit message | Asked: the file of the repo that holds the convention, or the convention in a line |
| What this repo owns | Asked |
| Shared base layer | Asked; the default answer is `None.` |
| Traps of the host or the build | Asked, optional; left out when there are none |

**A file with a mark left in it is not an environment file.** The config loader refuses it beside the heading
check below (`skill_flow.environment_file is not filled in: app.environment.md still holds <<FILL: …>>`, with the
first mark's words), and the tool that writes the file refuses it too.

**The sha256 pin goes**, and these take its place:

- neither `SKILL.md` holds `develop` as a word of its own (the sub-skills' names hold `development`),
  `copilot-instructions`, `golden`, `@Ignore`, `instrumented`, `gradle`, `android`, `emulator` or `device`, in any
  case of letters;
- each still holds what Cleave's code reads or sends back to: the status line of its unattended mode, word for
  word; `Waiting for "ok"`; `stopped: no-environment`; `REPORT.md`; and its own plan files under
  `ai_instructions/<KEY>/`, the ones the plan review reads for it (`INVESTIGATION.md` and `PLAN.md` for
  `fix-this`, `PLAN_CHECK.md` and `PLAN.md` for `implement-this`);
- every `## ` section the two skills name in the environment file is a heading of the template.

## Configuration

- **`bug_skill` and `task_skill` default** to `cleave:fix-this` and `cleave:implement-this`. A config that leaves
  one out gets Cleave's. One that sets it to an empty string is refused as today: that is a slip, not a choice.
  The rules that follow from a Cleave skill hold for the default too (`environment_file` is needed, `notes_dir` is
  `ai_instructions/{key}`).
- **The environment file of a Cleave skill must hold the two new headings.** Checked when the config is loaded,
  with the other checks of `environment_file`: `skill_flow.environment_file lacks the section '## Shared base
  layer': app.environment.md` (and the same for `## What this repo owns`). Without it, a file from before this
  project would turn the base-layer STOP off without a word. The same check refuses a `<<FILL:` mark (above).
- **A start line per served repo** says whose skill runs which tickets, on stdout beside `Skill flow: 1 repo(s)`:
  `  Skill flow acme/app: bugs cleave:fix-this (Cleave's), tasks implement-this (the repo's own)`.

## A repo's own skill

A section of `docs/skill-flow.md`, "A repo's own skill", linked from the `bug_skill` row and from the deploy
guide. It is one list, and each line of it is checked against the code when it is written; where the code and
this design differ, the documentation says what the code does. Its lines:

1. **Where it lives and how it is named.** `.claude/skills/<name>/SKILL.md` on the base branch (the checkout is
   moved to `origin/<base>` before every run), or a plugin installed for the host user (`plugin:skill`).
2. **How it is called.** With the Skill tool, with the ticket key, and in auto mode `<KEY> unattended`. In manual
   mode the session is told to keep it interactive, and each final message is relayed to the operator.
3. **What it is given.** The ticket under `<notes_dir>/ticket/`; the host notes of the first prompt; no network
   credentials (no fetch, push, PR or tracker call).
4. **Where it works.** In a worktree at `worktree_dir`, on a new branch from `origin/<base>` that is neither the
   base branch nor a branch already on the forge. A change anywhere else is not seen: nothing at `worktree_dir` is
   "no change".
5. **How a turn ends.** A first line `<KEY> | <outcome> | … | needs user: yes/no` is a result; an outcome that
   begins with `stopped` parks the run; anything else is a question to the operator. Unattended, it never asks.
6. **What it leaves to Cleave.** The push, the PR and every tracker write. Cleave asks the session for the commit
   and for the PR description afterwards, "as the skill's part on committing says": the skill needs such a part.
7. **What it does not get.** The environment file (that is for Cleave's skills; its own facts are files of the
   repo or `required_files`), and the plan review.
8. **The shortest way to one**: copy Cleave's skill into the repo and change the method; this list is what must
   stay.

## add-project for the skill flow

The slash command `/add-project` and the Add flow of `agents/project-setup-agent.md`, asked one question at a
time as today.

**A new project, or one more repo.** The first question stays the project id. For an id that exists the agent
shows the project and offers one more choice beside today's three: add a repo to it. That path skips the tracker
questions and writes no `project.yaml`. It asks the repo's id and its `tracker_label`, and refuses, before any
other question, a repo id that the project or any other project already has (two projects that share a repo id
are not served by the skill flow), and a label another repo of the project routes by. When the label is not among
the project's trigger labels, it says what the ticket must then carry to be taken, and goes on.

**The flow.** After the forge questions, a new one: which flow, `skill` (the default) or `staged`. `staged` goes
on as today. `both` is not offered: it exists for the comparison and is set by hand.

**For `skill`:**

1. **The repo's own skills are looked for**, with a new config tool, `list_repo_skills`: the directories under
   `.claude/skills/` at the default branch that hold a `SKILL.md`, read through the forge's API with the repo's
   token (GitHub and GitLab). It returns the names, or why it could not look.
2. **The agent says what it found**, before any question about skills:
   - none: `The repo has no skills of its own (.claude/skills/ on <branch>). Cleave's skills will be used:
     cleave:fix-this for bugs, cleave:implement-this for tasks.`
   - some: their names, then for bugs and for tasks one question each, Cleave's skill as the default answer, with
     a pointer to "A repo's own skill" and the line that a repo's own skill gets no plan review;
   - could not look (the token is nowhere, the forge refused): it says so with the reason and asks the same two
     questions, without a list. It never reports "none" for a look that failed.
3. **The facts are asked once** and go to both files: the bug issue types; the branch name patterns; the test,
   lint and build commands (the three already asked; for `skill` they are written as `skill_flow.gates`, and the
   hard-gate questions are not asked) and the command for one test class or file; the files a build needs that
   are not in the repo (`required_files`); the build's environment variables (`build_env`); and the rows of the
   template's table marked asked or confirmed. Questions of the staged flow alone (CI, the architecture rules
   file, the protected files) are not asked.
4. **It writes**, after the summary and the operator's yes: `project.yaml` (a new project only); the repo's YAML
   with `ticket_flow: skill` and a `skill_flow` section; and, when a skill is Cleave's, the environment file
   `<repo_id>.environment.md` beside the YAML. The agent fills the template itself and hands the text to a second
   new tool, `write_environment_file(config_dir, project_id, repo_id, content, overwrite=False)`. The tool refuses
   a bad id, a text that lacks one of the two headings or still holds a `<<FILL:` mark, and a file that is already
   there; with `overwrite=True`, which the agent passes only after the operator's yes to that file by name, it
   first copies the old one to `<name>.bak-<date>` beside it. A skill left at Cleave's default is written out by
   name, so the YAML shows what runs.
5. **It ends with what is left on the host**: the path where the skill checkout must be cloned, the files to
   place in it, the checks of the deploy guide's "Skill flow: host prerequisites", and that the repo is served
   after a restart of the daemon.

**The tools.** Both are functions of `integrations/config/config_tools.py`, beside the validators, tested like
them (the forge's answers faked). The slash command's session calls them as one shell command that prints JSON.

**The token.** That command takes the token of the variable the operator named from its own environment and,
when it is not set there, from Cleave's `.env`, read by the command itself for that one name. It prints the names
it found or the reason it could not look, never the token, the variable's value or a line of `.env`. The prompt
tells the session not to read `.env` itself. Today's validators stay as they are.

**GitLab on `skill`.** The staged questions ask a numeric project id and build a clone URL with the token in it,
which the skill flow's loader refuses. On `skill` the agent asks the project's path (`group/app`) and writes a
clone URL without a user or a password, as `config/skill_forge.py` needs. There is no GitLab repo to try this on:
it is covered by the fakes and the skeleton test, and the documentation says so, as for project 1.

**The YAML skeletons are tested.** The prompt carries a skeleton of a `skill` repo's YAML for each forge, as it
carries the staged one. A test fills their placeholders and loads each with the config loader, with the filled
template as its environment file: a skeleton the loader refuses fails the test. Which of the staged sections a
`skill` repo's YAML must still carry is found out with that test, and the skeletons carry only those.

**Without questions** (`meta/input.md`, the dashboard's wizard): unchanged. An input that names no flow is written
as the staged flow's, as today.

## Rollout on the live host

The skills are read from disk at each prepare: a merge into the live checkout changes them for the next run, before
any restart. So, in this order, each at the operator's word:

1. The live repo's environment file gains the two sections (a dated backup beside it first): what the repo owns,
   and where its base-layer list is. The old skills ignore them.
2. The merge, then the restart. The loader's new check passes because of step 1.
3. Runs under way keep their plugin copy and the old skills until they end.

Back: revert the merge and restart. The environment file's two sections harm nothing.

## Checks on the host before the merge

Real sessions, on copies, as for projects 2 and 3. None writes to a tracker or a forge.

1. **The Android repo, unchanged behaviour.** On copies of the skill checkout moved back to the start of past
   runs: the changed skills run to their stop before code on one bug and one task whose plans are kept, with the
   live environment file plus its two sections. Compared with the kept runs: the same cause or the same plan
   shape, the same base branch, and no question the old run did not ask. If the history holds a run that ended in
   the base-layer STOP or as `no app fix`, it is run too and must end the same way.
2. **Another technology.** A copy of Cleave's own repo with an environment file written for it (Python, its test
   and lint commands, `Shared base layer: None.`), and two hand-written tickets from its real backlog, one bug and
   one task. Both skills run to the stop before code. Passed when both reach it and nothing in their notes or
   messages asks for, or speaks of, a thing the repo lacks.
3. **add-project.** The Add flow run twice into a scratch config directory: a new project for a repo with no
   skills of its own, and one more repo, one that has skills, added to it. The two messages of step 2 above are
   seen, each written config loads, and each environment file holds no mark.

## Tests

- The three guards that replace the sha256 pin.
- The defaults: a `skill_flow` without the two names loads with Cleave's; an empty name is refused; the default
  brings the `environment_file` rule with it.
- The environment file's headings: each missing one is refused by name; a file with both loads; a file with a
  `<<FILL:` mark is refused with the mark's words; the template itself is refused (it holds marks) and holds both
  headings.
- The start line, for Cleave's skills, the repo's own, and one of each.
- `list_repo_skills`: none, some, a directory without `SKILL.md` left out, a missing `.claude/skills`, a refused
  token, an unreachable forge; GitHub and GitLab.
- `list_repo_skills`'s command: the token from the environment, from `.env` when the environment has none, and
  neither; its output never holds the token.
- `write_environment_file`: written beside the YAML; a bad id refused; a text without a heading or with a mark
  refused; an existing file not written over; with `overwrite`, the old file kept as a dated copy.
- The prompt's `skill` skeletons load, GitHub's and GitLab's.

## Documentation

`docs/skill-flow.md` (the defaults, the two headings, "A repo's own skill", the start line, the known limits),
`deploy/README.md` (the add as the first step of a repo on the skill flow), `docs/features/project-setup-agent.md`,
`docs/dashboard.md` (the wizard writes the staged flow's config only), the example config.

## Left to the builder

- The exact wording of each changed line of the skills, within the table above.
- The forge calls behind `list_repo_skills`, and the form of the shell command the slash command's session runs.
- Whether the two new tools are also registered in the staged flow's tool sandbox (only if a test of the agent's
  tool list demands it).
- The order and wording of the new questions, and the summary table's rows.
