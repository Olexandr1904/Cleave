# Skill flow

The ticket pipeline's six agents are "the staged flow". "The skill flow" works a ticket in one `claude` session that runs a skill: one of Cleave's own two ([Cleave's skills](#cleaves-skills)) or the repo's own. A repo's `ticket_flow` says which of them works its tickets:

- `staged` (the default): the staged flow alone.
- `both`: every ticket the staged flow takes is also worked by the skill flow. Each flow opens a draft PR, and you pick the better one in Telegram. GitHub repos only.
- `skill`: the skill flow alone. Cleave takes the repo's tickets itself, by their trigger labels or when you name one, and a run ends as an ordinary PR, with the tracker writes made. GitHub and GitLab repos. See [A repo on `skill`](#a-repo-on-skill).

You steer the session from Telegram: its questions and stops come to you, and your reply goes back to the same session. Cleave is the conveyor around the skill: it brings the ticket in, relays the session's messages, runs its own gates, pushes, and opens the PR. How to fix or implement is the skill's: Cleave's prompts name the skill, its arguments and facts about the host, nothing else.

On `both`, the run's PR is a draft titled `ACME-1: <ticket title> [skill]`, opened next to the staged flow's, which is a draft too, titled `… [staged]`. Once both sides are at rest you pick the better one in Telegram, and your verdict makes the forge and tracker writes. See [The comparison](#the-comparison).

Before the first run, do the one-time host steps in [deploy/README.md](../deploy/README.md#skill-flow-host-prerequisites).

---

## When a run is created

On a repo with `ticket_flow: both`, a run is created when the staged flow creates a workspace for a ticket. No run is created when:

- the workspace resumes a PR the ticket already has (it starts at PR review);
- the ticket already has a run that has not ended: one in any state but `dropped` or `failed` (a `pr_open` or `no_change` run counts as not ended).

The run takes a copy of the workspace's ticket files (ticket, parent, comments, attachments) as they are at that moment, before the staged agents add their own; symbolic links are left out. Both flows start from the same input. The run's comparison with the staged workspace is stored with it; when that cannot be stored, the run fails (`comparison not stored: …`) and the ticket is not compared.

On a repo with `ticket_flow: skill`, there is no workspace: the label scan and `analyze ACME-1` create the runs, and each fetches the ticket's files from the tracker itself. See [When a ticket is taken](#when-a-ticket-is-taken).

- **Skill:** `bug_skill` when the ticket's issue type is one of `bug_types` (any case), else `task_skill`. Only the Jira adapter fills in the issue type: a ticket from another tracker always gets `task_skill`.
- **Model:** on `both`, the one the ticket's workspace resolved to, so both flows work with the same model. On `skill`, the ticket's `model-*` label ([labels.md](labels.md#model-selection-labels)), else the global default model (the dashboard's Settings view) when the ticket is taken; a model label Cleave does not understand gets the same tracker comment as on the staged flow.
- **Chat:** the project's Telegram chat (`telegram.default_chat_id` in `project.yaml`), else the global one.

The skill flow runs only when the daemon starts with it on. The startup output says which:

```
  Skill flow: 1 repo(s)
  Skill flow: off (dry-run)
  Skill flow: off (no Telegram)
```

When it is on, each repo it serves gets a line of its own before the count, which names the repo's two skills and whose each is: `(Cleave's)` for `cleave:fix-this` and `cleave:implement-this`, `(the repo's own)` for any other name, a plugin's skill (`plugin:skill`) included. A repo that is skipped (below) gets none.

```
  Skill flow acme/app: bugs cleave:fix-this (Cleave's), tasks implement-this (the repo's own)
  Skill flow: 1 repo(s)
```

It is off in a dry run and without a Telegram bot token: a run nobody could be told about is never created. Nothing is printed when no repo has `ticket_flow: both` or `skill`. The staged flow takes no ticket of a repo on `skill` either, so while the skill flow is off, that repo's tickets are worked by no flow. When a repo is on `skill`, the off line says so: `Skill flow: off (dry-run); tickets of repos on skill are not worked`, or `Skill flow: off (no Telegram); tickets of repos on skill are not worked`. With repos on `both` only, it is as above.

A repo with `both` or `skill` that the daemon cannot serve is skipped at start, and runs it had from an earlier start wait until it is served again. On `both`, its tickets get no runs and the staged flow works them as usual. On `skill`, its tickets are worked by no flow, and a startup line says so. It is skipped for:

- no forge token: a warning in the log, `Skill flow on for acme/app, but it has no forge token; not run`; on `skill` also the startup line `Skill flow: off for acme/app (no forge token); its tickets are not worked`;
- no Telegram chat (neither its project's `telegram.default_chat_id` nor the global one): a warning and a startup line, `Skill flow: off for acme/app (no Telegram chat)` on `both`, `Skill flow: off for acme/app (no Telegram chat); its tickets are not worked` on `skill`;
- a repo id another project uses too: a warning; on `skill` also the startup line `Skill flow: off for acme/app (a repo id two projects share); its tickets are not worked`.

Changes to `ticket_flow` and `skill_flow` take effect at the next restart, and a repo added while the daemon runs (by the dashboard's wizard, say) is served after a restart; until then its tickets get no runs (and, on `skill`, no workspaces). The wizard's Done screen has **Restart daemon** ([docs/dashboard.md](dashboard.md#restart-daemon)).

## Configuration

In the repo's YAML (`config-live/projects/<project>/repos/<repo>.yaml`). The section is checked only when `ticket_flow` is `both` or `skill` and the repo is enabled; a bad value stops the daemon at start with an error that names the field.

```yaml
ticket_flow: both            # staged (default) | both | skill
skill_flow:
  bug_skill: cleave:fix-this
  task_skill: cleave:implement-this
  environment_file: app.environment.md     # beside this YAML
  bug_types: [Bug, Defect]
  notes_dir: "ai_instructions/{key}"
  worktree_dir: ".claude/worktrees/{key}"
  required_files: [local.properties]
  build_env: [JAVA_HOME, ANDROID_HOME, ANDROID_SDK_ROOT]
  host_notes: |
    No emulator on this host: skip the run-the-app step and report it as not run.
  gates:
    test: "./gradlew test"
    lint: "./gradlew detekt"
    build: "./gradlew assembleDebug"
  gate_rounds: 2
  effort: xhigh
  timeout_seconds: 14400
  plan_review: true
```

| Field | Default | Meaning |
|---|---|---|
| `ticket_flow` | `staged` | `staged`: only the staged flow. `both`: the skill flow too, and the comparison of the two. `skill`: only the skill flow. `both` and `skill` need a `skill_flow` section (`ticket_flow 'skill' needs a skill_flow section`). `both` works on GitHub repos only (`ticket_flow 'both' supports only GitHub repos in this version`); `skill` on GitHub and GitLab, with the GitLab URL rules in [GitLab](#gitlab). Any other value: `ticket_flow must be 'staged', 'both' or 'skill' (got 'x')`. |
| `bug_skill`, `task_skill` | `cleave:fix-this`, `cleave:implement-this` | The skill names the session calls with the Skill tool. A `skill_flow` that leaves one out gets Cleave's, and the rules of a Cleave skill below hold for it. A letter or digit, then letters, digits, `_`, `:` or `-`; an empty name is refused, not taken as the default (`skill_flow.bug_skill must be a skill name: a letter or digit, then letters, digits, '_', ':' or '-' (got '')`). A name that starts with `cleave:` is one of Cleave's own two skills, `cleave:fix-this` or `cleave:implement-this` (see [Cleave's skills](#cleaves-skills)); another `cleave:` name, `cleave:review-plan` among them, is refused (`skill_flow.bug_skill: Cleave has no skill 'cleave:fix' (it has cleave:fix-this and cleave:implement-this)`). Any other name is a skill of the repo or of a plugin installed for the host user (`plugin:skill` works): what such a skill must do is in [A repo's own skill](#a-repos-own-skill). Cleave does not check that a named skill exists, at start or when a run starts. Whatever the session then answers is read like any turn's end: a message without a status line parks the run as `waiting` and reaches you as the run's question. What the session says or does without the skill (that the skill is unknown, or an attempt at the work without it) has not been checked on a host. One of the two may be Cleave's and the other the repo's own. With a Cleave skill, `environment_file` is needed, and `notes_dir` must be `ai_instructions/{key}`, where the skills' text writes (`skill_flow.notes_dir must be 'ai_instructions/{key}' when a skill is Cleave's (got '.notes/{key}')`). |
| `environment_file` | `""` | The repo's environment file for Cleave's skills: the facts of the repo and the host they read (how to read the tracker, the build, test and lint commands, how to run the app, the worktree and branch conventions, known traps). A path relative to the directory of the repo's YAML, not absolute and without `..` (`skill_flow.environment_file must be a path beside the repo's YAML, without '..' (got '../app.environment.md')`). Whenever it is set, it must name a file when the config is loaded (`skill_flow.environment_file names no file: app.environment.md`); with a Cleave skill it must be set (`skill_flow.environment_file is needed when a skill is Cleave's`). It may stay set while both skills are the repo's own: going back to them is then a change of the two names alone. Give it a name that does not end in `.yaml`: every `*.yaml` file in `repos/` is read as a repo's config. Its path is read at start; the file itself at each run's prepare, so an edit of it reaches the next run without a restart. The session is given the whole file: keep no secret in it. Start from the template `plugins/cleave/skills/fix-this/environment.example.md` in Cleave's repo, or let the dashboard's wizard or `/add-project` write the file ([Cleave's skills](#cleaves-skills)). With a Cleave skill the file is also read when the config is loaded, and the daemon does not start unless it holds the headings `## What this repo owns` and `## Shared base layer`, each a line of its own written exactly so (`skill_flow.environment_file lacks the section '## Shared base layer': app.environment.md`, and the same for `## What this repo owns`), and no mark of the template, `<<FILL: …>>` (`skill_flow.environment_file is not filled in: app.environment.md still holds <<FILL: the base branch>>`, which quotes the first mark left, to its `>>` and at most 80 characters). A missing heading is told before a mark. A file that cannot be read as text is refused too (`skill_flow.environment_file not read: app.environment.md (UnicodeDecodeError)`). A refused file shows as `Configuration error: …` on the daemon's stderr, and the daemon exits; under launchd that is `cleave-error.log` in its log directory ([deploy/README.md](../deploy/README.md), Logs). So a file written before the two sections existed is refused at the next start: add them first. While both skills are the repo's own, the file is not read at load. |
| `bug_types` | `[Bug]` | The issue types that get `bug_skill`. A list. |
| `notes_dir` | — | The skill's notes directory for a ticket, relative to the checkout. Must hold `{key}` (the ticket key) and no other placeholder, no `..`. Cleave writes the ticket's files to `<notes_dir>/ticket/` and reads the PR description from `<notes_dir>/PR_DESCRIPTION.md`. |
| `worktree_dir` | — | The ticket's worktree, relative to the checkout, as the skill makes it. Same rules as `notes_dir`, and apart from it: the same directory as `notes_dir`, or one inside the other, is refused (in any case of letters), since the ticket's copy would land in the worktree and be published, or the worktree could not be made. |
| `required_files` | `[]` | Files that must exist in the checkout before a run (a local build properties file, say). Relative, no `..`. |
| `build_env` | `[]` | Environment variables the session and the gates get from the daemon. Each must be set when the daemon runs. A variable Cleave's config reads a secret from (any `${VAR}` in any string of the global, project or repo config, not only a string's first: `https://${GH_USER}:${GH_TOKEN}@…` names both), or one that makes `claude` bill an API key, is refused. |
| `host_notes` | `""` | Free text added as one more host note to the session's first prompt. |
| `gates` | `{}` | Cleave's gate commands: any of `test`, `lint`, `build`. Empty: the staged flow's `testing.run_command`, `linting.run_command` and `build.check_command`. |
| `gate_rounds` | `2` | How many times a failing gate goes back to the session for a fix. `0`: none. |
| `effort` | `""` | Passed to `claude --effort`. Empty: the CLI's default. |
| `timeout_seconds` | `14400` | The wall-clock limit of one session turn. A turn over it stops the run (`session failed`). |
| `plan_review` | `true` | Whether a reader checks the plan of a manual run of a Cleave skill before you get its stop before code (see [Plan review](#plan-review)). `true` or `false`; anything else is refused (`skill_flow.plan_review must be true or false (got 1)`). `false` turns the review off for the repo: no reader, no review block in the messages, and the first prompt without the sentence on the stop's closing line. Read at each turn's end, from the config loaded at start: a change takes effect at the next restart, and a review already under way is finished. |

The base branch is the repo's `vcs.default_branch`. The mode is the daemon's, read when a run is prepared for its first turn. In auto mode Cleave passes the skill its `unattended` argument; in manual mode it does not, tells the session to keep the skill interactive (never `unattended`, every stop and question of that mode made, the stop before code included), adds a note that the final message of each turn is relayed to you and your reply comes back, and, for a Cleave skill with `plan_review` on, says how the skill's stop before code ends ([Plan review](#plan-review)). A hook in Cleave's settings file for a manual run's session refuses a Skill call that passes `unattended` (sessions told only that they run inside an orchestrator added it themselves and skipped the stop before code). Whether the skill stops before code, and waits for your Approve, is the skill's own behaviour in its interactive mode.

## Cleave's skills

Cleave's repo carries two skills a repo can name, `fix-this` and `implement-this`, in a Claude Code plugin named `cleave`: `plugins/cleave/`. The plugin's third skill, `review-plan`, is the plan reader's ([Plan review](#plan-review)): no repo names it. A repo whose config names `cleave:fix-this` or `cleave:implement-this` needs nothing of Cleave's in its checkout: the environment file of Cleave's skills sits beside its YAML (`environment_file`). When both skills are Cleave's, the checkout needs no environment file, and `required_files` lists only what its build needs; when one is the repo's own, that skill still reads its own environment file in the checkout (the repo's `fix-this/environment.md`, for its own `fix-this` or `implement-this`), and `required_files` should keep naming it. The CLI calls a skill of the plugin with the plugin's prefix, `cleave:fix-this`; a repo's own `fix-this` stays callable by its bare name beside it, so the two are told apart by the prefix alone.

**The environment file.** The two skills hold no fact of a repo: they read every one from the environment file, the base branch included (their `<base>` is the base branch it names). The plugin carries its template, `plugins/cleave/skills/fix-this/environment.example.md`: every section the skills read, with each value to fill in marked `<<FILL: what goes here>>` (the angle brackets of a command, `<branch>` or `<KEY>`, are no marks). The dashboard's wizard and `/add-project` fill the template from their answers and write the file beside the repo's YAML ([deploy/README.md](../deploy/README.md#skill-flow-host-prerequisites)). A file made by hand starts from the template and must lose every mark and keep both sections below: the daemon refuses to start otherwise, naming the file ([Configuration](#configuration)). Two of its sections are named by the skills' STOP conditions:

- `## What this repo owns`: what is built from the repo, and what it only talks to (the services, the back ends, the hardware). `fix-this` reads here where its "not an app bug" stop begins: a cause outside what the repo owns.
- `## Shared base layer`: the files whose change is a ticket of its own; or where in the repo that list is kept; or the one word `None.`, and then the base-layer stop of either skill never applies.

**The run's copy.** At the prepare ([How a run goes](#how-a-run-goes)), a run of a Cleave skill gets its own copy of the plugin, `skill/runs/<run id>/plugin/` ([Where things live on the host](#where-things-live-on-the-host)): `plugins/cleave/` copied from Cleave's checkout, with the repo's environment file copied in as `skills/fix-this/environment.md`, where both skills read it, and without `skills/review-plan/`: the run's session cannot call the reader's skill. A prepare that runs again replaces the copy whole. Every turn of the run, a resumed one too, starts the CLI with `--plugin-dir` and that copy, and the first prompt's first line says whose skill it is: `` Run Cleave's skill `cleave:fix-this` with the Skill tool. Arguments: `ACME-1` `` (for a repo's own skill, `` Run this repo's skill `fix-this` … ``, and no `--plugin-dir`).

The plugin and the environment file are copied from disk at each prepare: a change of a skill (a commit in Cleave's checkout) or of the environment file reaches the runs prepared after it, without a restart. A run that has its session keeps its copy until it ends, across restarts and Cleave upgrades.

**The run's stored skill decides, not the config of the moment.** A run's skill is chosen when its ticket is taken and stored with it. A run stored with a Cleave skill is prepared with the plugin whatever the config names now; one stored with a bare name never gets it, also once the config names Cleave's skills.

**Stops at the prepare.** A run of a Cleave skill can stop at its prepare, before any session, with one of these reasons:

- `no environment_file in the repo's config for the skill cleave:fix-this`: the config loaded at start has no `environment_file` for the run's repo (it names the repo's own skills now, and the field was taken out). Put the field back and restart, or drop the run.
- `environment file not found: app.environment.md`: the file `environment_file` names (as the config writes it) is gone since the config was loaded. Put it back.
- `environment file not read: app.environment.md (PermissionError)`: whether that file is there could not be checked (a directory on its path cannot be searched, say); the reason names the error's class. Give the host user access to it again.
- `Cleave's skills not copied for the run: PermissionError`: the environment file was there, but making the copy failed (Cleave's plugin, the run's directory, or reading the file); the reason names only the error's class.

Approve prepares again.

## A repo's own skill

A skill name that does not start with `cleave:` is the repo's own, or a plugin's ([Configuration](#configuration)). Cleave runs it as it runs its own two, with less around it. What such a skill must do, and what it gets:

1. **Where it lives and how it is named.** `.claude/skills/<name>/SKILL.md` in the skill checkout, named `<name>` in the config. The prepare moves the checkout to `origin/<base>` before every run ([How a run goes](#how-a-run-goes)), so the skill is the one committed on the base branch. Or a skill of a plugin installed for the host user, named `plugin:skill` ([deploy/README.md](../deploy/README.md#skill-flow-host-prerequisites), step 2).
2. **How it is called.** With the Skill tool and the ticket key: the first prompt's first line is `` Run this repo's skill `fix-this` with the Skill tool. Arguments: `ACME-1` ``, and in auto mode the arguments are `ACME-1 unattended`. In manual mode the session is told to keep the skill interactive (never `unattended`; a hook refuses a Skill call that passes it), and that the final message of every turn is relayed to you and your reply comes back. Unattended, the skill should never ask: a question still parks the run as `waiting`.
3. **What it is given.** The ticket's files in `<notes_dir>/ticket/`; the host notes of the first prompt ([How a run goes](#how-a-run-goes)); no network credentials, so no fetch, pull, push, PR or tracker write ([Security](#security)).
4. **Where it works.** In a worktree at `worktree_dir`, on a branch of its own with at least one commit past `origin/<base>`: neither the base branch nor a branch that was already on the forge ([What Cleave checks before it publishes](#what-cleave-checks-before-it-publishes)). Cleave looks for the change there alone: a change anywhere else is not seen, and nothing at `worktree_dir` is no change.
5. **How a turn ends.** A final message whose first line is `ACME-1 | <outcome> | … | needs user: yes/no` is a result; an outcome whose first word is `stopped` parks the run as the skill's stop; any other message is a question to you ([How a run goes](#how-a-run-goes)). Cleave's prompts ask for that line "as the skill's part on the report describes it", and for `REPORT.md` in the notes directory ([Messages](#messages)): the skill needs such a part. In auto mode the first prompt carries no reminder of the status line (only the later prompts do), so an unattended first turn relies on the skill's own part alone.
6. **What it leaves to Cleave.** The push, the PR and every tracker write. After a result with a change, Cleave asks the session to commit in the worktree "as the skill's part on committing says", with nothing left modified or untracked and no push, and to write the PR description, "as the skill describes it", to `<notes_dir>/PR_DESCRIPTION.md` in the checkout: the skill needs both parts.
7. **What it does not get.** The environment file: that is for Cleave's skills. A run of a repo's own skill gets no copy of Cleave's plugin, and Cleave copies no environment file for it; its own facts are files of the repo, or files placed in the checkout and named in `required_files`. And the plan review: only the stops of `cleave:fix-this` and `cleave:implement-this` are reviewed ([Plan review](#plan-review)).
8. **The shortest way to one.** Copy Cleave's skill into the repo's `.claude/skills/` and change its method; this list is what must stay. A copy of either reads `fix-this/environment.md` in the repo's skills directory: place that file there and keep it in `required_files` ([Cleave's skills](#cleaves-skills)).

## Plan review

In manual mode a run of a Cleave skill stops before code: the session sends its plan and waits for your Approve. Before that message reaches you, Cleave has the plan read by **the reader**: a separate `claude` session that did not write the plan and can only read. The reader checks the plan against the ticket and the code. Its findings go once to the session that wrote the plan, **the author**, which fixes the plan or rejects each finding with its reason. Then you get the stop with every finding in the reader's words and the author's answer beside it. With no findings, the message says so in one line.

### When a plan is reviewed

The end of a turn starts a review when all of these hold:

- the run's skill is Cleave's (`cleave:fix-this` or `cleave:implement-this`), and the run was prepared in manual mode;
- `skill_flow.plan_review` is on for the repo (the default);
- the session's final message has no status line, so it would park the run as `waiting` ([How a run goes](#how-a-run-goes));
- the message is the skill's stop before code: its last line that is neither blank nor a bare code fence holds the skills' closing line `Waiting for "ok"`, in any case, with any markup or kind of quotes around the `ok`;
- the plan files differ from the ones last reviewed in this run.

The plan files are `INVESTIGATION.md` and `PLAN.md` for `cleave:fix-this`, and `PLAN_CHECK.md` and `PLAN.md` for `cleave:implement-this`, in the notes directory. Cleave keeps one hash over those of them that exist, in the run. A stop whose plan files are all missing is reviewed too: the reader reports what is missing.

Cleave knows the stop before code by its closing line alone, never by the files on disk: `implement-this` writes `PLAN_CHECK.md` before the questions it asks while it still plans, and an earlier run's `PLAN.md` may still lie in the notes directory. So the first prompt of a manual run of a Cleave skill also says `` The skill's message of its stop before code ends with its line `Waiting for "ok"`: write that line last, in English, exactly so. `` With `plan_review: false` the first prompt does not have that sentence.

A plan counts as reviewed once its review is made: after findings, the plan as the author left it in its answer; after no findings, the plan as it was at the stop. When the session stops again before code with plan files that have not changed since, the stop is not reviewed again, and its message carries `Plan review: this plan was already reviewed.` (you asked a question, say, and the session answered and sent its stop again). A plan your reply made the author change is a new plan: its next stop is reviewed. A review that was not made (below) marks no plan as reviewed: the same plan is read again at its next stop.

### The reader

The reader runs Cleave's skill `cleave:review-plan` (`plugins/cleave/skills/review-plan/SKILL.md`, which holds its method) with the ticket key and the skill whose plan it reads. It is a new session each time, never resumed. Its prompt gives it the ticket directory, the notes directory and the plan files found there, the base branch, the run's copy of the repo's environment file when the run has one, and the author's final message, the one you are about to be asked to approve. It gets nothing else of the author's: no session, no transcript, no `REPORT.md`. It reads the code itself, at the base branch. For `implement-this` it also finds the plan that the author's message names on its `Plan` line.

It reports only a defect that would make the change wrong or the plan impossible to carry out, each with its evidence in the code: a file, symbol or "currently" claim the code does not bear out, a broken hop in a bug's causal chain, a regression test that would not be red today, a consumer the plan does not name and would break, a message to you that says something other than the plan. Style, naming, length and a better design are not findings, and "no findings" is the expected answer for most plans. It reports at most five findings, the most serious first; of a longer answer Cleave keeps the first five.

- **Where its skill comes from.** The reader loads Cleave's plugin as it is in Cleave's checkout (`plugins/cleave/`), not the run's copy, so a change of `review-plan` (a commit there) reaches the next reader without a restart. A run's copy never holds `review-plan` ([Cleave's skills](#cleaves-skills)), so the author's session cannot run the reader's method on its own plan. A run prepared before Cleave had the reader is reviewed all the same.
- **Where and how long.** It runs in the skill checkout, on the run's model and the repo's `skill_flow.effort`, for at most 30 minutes and 200 turns. A reader that runs out of time fails. While the reader works (up to 30 minutes, twice that when its first session fails and a second one runs) no message goes out to you: the run shows as `running`.
- **No build slot.** It builds nothing, so it does not hold the build slot ([How a run goes](#how-a-run-goes)): no staged build stage waits for it. The runner still works one run at a time, so the next queued run waits for the reader as it waits for a session turn.
- **Its cost.** Its cost, turns and tokens are added to the run's. The skill side's tokens in [the comparison message](#the-comparison-message) include them, and `reader_cost_usd` in the run's data holds the readers' share of its `cost_usd`.
- **Its files.** Its settings file, progress lines and raw output are in `reader/` in the run's directory ([Where things live on the host](#where-things-live-on-the-host)). What it may do is in [Security](#security).

### The review step

The review is a step of the run, `review`, between the turn that ended in the stop and your message for it. The run stays `running` through it. Until that message is on its way to you, the author's session gets nothing but the reader's findings: not your `ok`, not your reply, and not Cleave's "Continue where you stopped."

1. **The stop is held.** Cleave keeps the author's final message in the run and moves the run to its `review` step.
2. **The reader reads the plan.** Its answer starts with `Status: PASS` or `Status: FINDINGS`, and each finding follows as a numbered block: a one-line title, where it is in the plan, the evidence and what would go wrong. Cleave writes the answer to `PLAN_REVIEW.md` in the notes directory.
   - With no findings, you get the stop as the author sent it, with `Plan review: no findings.`
   - A reader that fails, whose answer Cleave cannot read, or whose answer cannot be written to `PLAN_REVIEW.md`, is run once more. Each such reader leaves a warning in the daemon's log with what happened: the session's error, or the start of the answer that could not be read. When the second fails too, you get the stop as the author sent it, with `Plan review: not made — <reason>. This plan was not checked by a reader.` (its forms are in [What you see](#what-you-see)). A broken reader never holds the run.
   - A usage limit or a failing `claude` login defers the run, as a turn's does ([What parks a run](#what-parks-a-run)); when the run is due, the reader starts again.
3. **The author answers, once.** With findings, Cleave resumes the author's session with one message. It says that the message is Cleave's, not yours, that it answers and approves nothing, and that the session writes no code and makes no branch and no worktree. For each finding the session first tries to refute it from the code, then changes the plan in the notes directory or rejects the finding with its reason. It ends the turn with one line per finding (`1: fixed — …` or `1: rejected — …`), a line `---`, and its stop message again, for the plan as it now is. This is an ordinary turn of the session, in the build slot: its usage counts, a limit defers the run, and a failed turn stops it.
4. **You get the message.** Cleave splits the answer at the `---` line: the lines above it are the answers (an answer line may sit behind a list marker, `- 1: fixed — …`), and what follows is the session's message, read as any turn's end. The plan as the author left it is not read again: it counts as reviewed.

The session's message decides which message you get:

- a question, which is the stop before code again in the usual case: the message for a question, with the review block. When the question is not the stop before code (its last line does not hold `Waiting for "ok"`), you still get the stop: the session's text is followed by a line `---` and the stop it sent before the review, and the review block ends with the line `The session's answer below does not end as its stop before code; the stop it sent before the review follows it.`;
- the skill's own stop (`stopped`), or a result with no change in the worktree (a finding undid the cause, say): that stop's or result's message, with the review block;
- a result with a change in the worktree: the session wrote code before you approved its plan. Cleave publishes nothing. The run stops in its commit step, and the message shows `— stopped, waiting for you: the session wrote code before the plan was approved`, the review block, the session's report and "Approve publishes the change as it is; a reply goes to the session; Drop ends the run."

An answer without the `---` line, with no answer line above it, or with nothing after it, is the session's message whole: no finding has an answer, and each shows `→ no answer from the session`.

### What you see

For a question, the skill's stop and a result with no change, the first line and the closing line of the message are as they would be without the review; the message for code written before your approval has its own (above). The review block comes between the first line and the skill's text:

```
ACME-1 · skill run (cleave:fix-this) — waiting for your answer: reply or tap below

Plan review: 2 findings (full text: <notes>/PLAN_REVIEW.md)
1. <the reader's title> → fixed: <the author's line>
2. <the reader's title> → rejected: <the author's line>

<the skill's stop message, for the plan as it now is>

Notes: <path>
Reply to answer, or tap Approve to say ok; Drop ends the run.
```

Each title is the reader's own, taken from its answer as Cleave keeps it in the run: the author cannot drop, soften or reword a finding. A title is cut at 200 characters and an author's line at 300, each with a closing `…`. Both are a model's text and are translated as the skill's text is (**Language** in [Messages](#messages)); Cleave's own words follow `telegram.language`. `PLAN_REVIEW.md` holds the reader's whole answer, or its first five findings when it gave more. The author's session works in the same directory and can change that file; the titles in the message stay the reader's.

The block's forms:

| Block | When |
|---|---|
| `Plan review: 2 findings (full text: <path>)`, then one line per finding | The reader found something. Each line ends with the author's answer: `→ fixed: <its words>` or `→ rejected: <its words>` (`→ fixed` or `→ rejected` when it gave no words), or `→ no answer from the session` when the answer has no line for that finding. |
| `Plan review: no findings.` | The reader found nothing. |
| `Plan review: not made — the reader's session failed. This plan was not checked by a reader.` | The second reader failed too. |
| `Plan review: not made — the reader's answer could not be read (the answer: <path>). This plan was not checked by a reader.` | The second reader's answer did not start with its status line, or its findings were not numbered 1, 2, 3… The answer is kept in `PLAN_REVIEW.md` in the notes directory, the path the line names; when that file cannot be written, the line has no `(the answer: …)`. |
| `Plan review: not made — the reader's answer could not be saved. This plan was not checked by a reader.` | The second reader's answer could be read, but not written to `PLAN_REVIEW.md` in the notes directory. |
| `Plan review: this plan was already reviewed.` | A stop before code whose plan files have not changed since their review. |
| `Plan review: none — this message is not the skill's stop before code.` | Any other question of the run, until its first stop before code has gone out; later questions carry no line. |

The last form is what shows a missed stop: a message that reads like a plan and carries that line was not recognised as the stop before code, and its plan was not reviewed. To have it reviewed, reply asking the session to send its stop again, ending with `Waiting for "ok"`.

### Approve, a reply and Drop

On a message with a review block, Approve, a reply and Drop work as on the same message without one ([Replies and buttons](#replies-and-buttons)): Approve says `ok` to the message as you see it, for the plan as the author left it; a reply goes to the session; Drop ends the run.

On the message `the session wrote code before the plan was approved`:

- Approve publishes the change as it is: the run continues from its commit step, where Cleave asks the session to commit, then runs its checks, gates, push and PR ([What Cleave checks before it publishes](#what-cleave-checks-before-it-publishes)). The answer is `ACME-1 · Continuing from the commit step.`
- A reply goes to the session and takes the run back to its work step.
- Drop ends the run.

Each of the three is your decision, made with the findings, the answers and the session's report in front of you.

**Inside the review step**, before you have the stop's message, two things park the run with its step kept and the author's message held:

- a restart: the run is `interrupted`, with `— interrupted by a restart at the review step; waiting for you`;
- Cleave's own stop: the run is `stopped`, with a reason such as `session failed: …` for a failed answer turn, `deferred 3 times (usage limit or claude login)`, or `worktree state not read: …` when the answer's result could not be checked. The message closes with "Approve or a reply continues the plan review (a reply is not passed to the session); Drop ends the run."

On either, Approve and a reply both continue the review where it stopped: a reader that had not answered starts again; an answer turn that had not ended is sent again, with the line that says the previous turn was cut short in front; an answer already received is read again, with no session call. Neither reaches the session as your `ok`, and the text of a reply is not kept: send it again on the stop's message. The answers:

- Approve, or a reply that is one OK word: `ACME-1 · The plan review continues; the stop before code comes next.`
- any other reply: `ACME-1 · The plan review continues; your reply was not passed to the session. Reply to the stop before code when it comes.`

Drop ends the run as on any message.

## A repo on `skill`

With `ticket_flow: skill`, a ticket of the repo gets a skill run and nothing else: no staged workspace, no comparison, no verdict. A run goes as on `both` ([How a run goes](#how-a-run-goes)), with the same states, replies and buttons. What differs is how a ticket is taken, what the run publishes, and three of its messages.

### When a ticket is taken

The label scan takes the repo's tickets. It runs beside the skill runner, every `defaults.poll_interval_seconds` of `global.yaml` (the staged poll's interval), from the end of the first round of credential checks (two minutes after start at most). Each time, for each project that has a tracker and a served repo on `skill` whose tickets are running:

1. It polls the project's tracker and keeps the tickets the staged poll would keep: every trigger label and no ignore label, routed to a repo as the staged poll routes them (to the repo whose `tracker_label` is the first of the ticket's labels, in the order the tracker gives them, that is a repo's label), in the staged poll's order (sprint tickets first, then by priority, then the oldest).
2. Of those, it keeps the tickets routed to a served repo on `skill` whose tickets are running (`tickets pause` or `tickets pause app` holds them).
3. It takes them one at a time, in that order, until the project's queue is full (below). Before each take it asks again whether the repo's tickets are running, so a `tickets pause` sent while the scan works stops the takes after it.

A tracker that fails costs only its own project the cycle (`Label scan of <project> failed: …` in the log). The `Last Jira poll` line of `/status` counts the scan's polls as well as the staged poll's.

A take goes in this order, each step done before the next:

1. The ticket's files are fetched from the tracker into the run's directory: `ticket.md`, `comments.md`, `history.md`, `attachments/` and `parent.md`, the files the staged flow writes into a workspace. When `ticket.md` cannot be written (the tracker did not answer), nothing is stored and the ticket is not moved; the next scan tries it again.
2. The scan's take only: when a comment of the ticket begins with the text of a comment Cleave posts once a ticket's PR stands (`PR opened: <url>`, or `Pipeline complete. PR ready for merge: <url>`), the ticket gets a skip (below) and the take ends there: nothing is stored and nothing is written to the tracker.
3. The model is resolved (see [When a run is created](#when-a-run-is-created)).
4. The run is stored as `queued`, with the ticket's assignee and status as they were before the move below (the session's host notes show them).
5. The ticket is moved to its in-progress status (`tracker.jira.statuses.in_progress`, or Trello's `in_progress` list). A move that fails is a warning in the log; the run stays.
6. The runner is woken.

So a ticket Cleave moved to in progress always has its run, and a queued run always has its files.

The scan takes no ticket that has one of the following under **any repo of its project**, not only under the repo it routes the ticket to: a ticket that carries the labels of two repos may have been worked under the other one (by `analyze`, or before a repo's label changed). A run or a skip of another project does not count. The rules apply in the order of this list, and the first that holds decides.

- **A run, in any state**: `pr_open`, `no_change`, `dropped` and `failed` included, and a run made while the repo was on `both`. The trigger label stays on a ticket after its run ends, so without this rule the scan would take it again at every poll. To run a ticket again, send `analyze ACME-1` ([Taking a ticket by hand](#taking-a-ticket-by-hand)).
- **A skip, or a staged workspace directory on disk.** When the scan reaches a ticket that has no run and whose directory `<workspaces.base_dir>/<project>/<repo>/tickets/ACME-1` (where the staged poll looks) exists under any repo of the project, it records a skip for the ticket, a row of the table `skill_skips` in `reviewer.db`, takes nothing, and logs `Skill scan: ACME-1 skipped (acme/app): worked by the staged flow`. It does so whatever the state of the workspace, one still working included: such a workspace may be deleted from the dashboard's Board before it ends. It never takes a ticket that has a skip, also once the directory is gone. The skip is written only when the scan reaches the ticket: it reaches none while the repo's tickets are paused, and none after the project's queue is full.
- **A staged workspace still working on it** whose directory is under no repo of the project: one in any state but `DONE` or `ARCHIVED`. The scan leaves the ticket and records nothing.
- **Cleave's PR comment**: a comment that begins `PR opened: ` or `Pipeline complete. PR ready for merge: `, as Cleave's own do (step 2 above; a human comment that quotes the text further down does not count). The ticket gets a skip, logged `Skill scan: ACME-1 skipped (acme/app): the ticket has Cleave's PR comment`, so the rule holds also when the staged flow's workspace directory was deleted.

So a ticket the staged flow worked is taken by the scan only when it has none of these: one the staged flow took that never reached a PR (or whose PR comments could not be posted), and whose workspace directory is gone. On a repo that was on `both`, such a ticket usually has a compared run too, and the run rule keeps it out first. Read [Moving a repo between the flows](#moving-a-repo-between-the-flows) before you set a repo to `skill`.

**The queue.** The scan stops taking for a project once the project's runs that still need the runner (`queued`, `running`, `gates` or `deferred`, of all its repos) number its `parallelism.max_concurrent_tickets` (`project.yaml`). Only those count: a run parked for you (`waiting`, `stopped`, `interrupted`) holds no place, since a stop you have not answered yet would otherwise hold back every new ticket of the project. The runner still works one run at a time; the limit says how many runs wait for it. A project with a repo on `skill` beside one on `staged` or `both` has two budgets, each up to `max_concurrent_tickets`: the scan counts the skill runs above (a `both` repo's compared runs included), and the staged poll counts the project's active workspaces.

**Every page.** The Jira poll reads every page of Jira's answer, 50 tickets a page, at most 20 pages; when Jira still offers a page after that, the log says `Jira poll stopped at page 20 although Jira offered another: <n> issues read`. The staged poll reads every page too. The scan takes each ticket once, so a ticket only a later page holds would otherwise never be taken.

A ticket taken by the scan first shows in Telegram as its run's first message: a question, a stop, or the PR.

### Taking a ticket by hand

Send `analyze ACME-1` (or `pick up ACME-1`; several keys at once work too; a [free-text command](telegram.md#free-text-commands)). On a daemon that serves a repo on `skill`, each key is looked up in the trackers and routed as the scan routes it, to the repo whose `tracker_label` is the first of the ticket's labels that names a repo; no trigger label is needed. So a ticket that carries the labels of two repos goes to the same repo by `analyze` as by the scan. A ticket routed to a repo on `skill` is taken by the skill flow; every other key goes to the staged flow's `analyze`, as before. On a daemon that serves no repo on `skill` (repos on `both` only, say), every key goes to the staged flow's `analyze`.

The take's steps are the scan's, but it differs in four ways: it runs again a ticket whose runs have all ended (`dropped` or `failed`); it ignores skips, workspace directories and Cleave's PR comment; it ignores the project's queue limit (`max_concurrent_tickets`); and it needs no trigger label and ignores the ignore labels. It refuses a ticket that has a run that has not ended, or an active staged workspace, under any repo of its project.

A ticket with a `pr_open` run cannot be run again with `analyze`: that run never ends, since neither Approve nor Drop is taken in that state. A `no_change` run takes no Drop either; a reply sets it working again, and Drop is taken from its next message that carries the button. Or close it on the dashboard ([The run's card on the dashboard](#the-runs-card-on-the-dashboard)): it ends as `dropped`.

The answer has `Queued 1 ticket(s) for analysis: ACME-1` for the keys taken and `Could not queue:` for the others, each refused key on a line of its own, `  - ACME-1: <reason>`; one answer can hold both. The reasons:

| Line | Meaning |
|---|---|
| `ACME-1: tickets are paused globally — send "tickets start"` | The tickets switch is paused. |
| `ACME-1: tickets are paused for acme/app — send "tickets start acme/app"` | The repo's tickets are paused. |
| `ACME-1: already has a run (<state>)` | The ticket has a run that has not ended, one in any state but `dropped` or `failed`, under any repo of its project; the state is its newest run's. Work it through its messages; once you drop it (where [Drop](#replies-and-buttons) is taken), `analyze` runs the ticket again. A `pr_open` or `no_change` run counts as not ended (above). |
| `ACME-1: already active` | A staged workspace of the ticket is active, in any state but `DONE` or `ARCHIVED`: one in flight when the repo moved to `skill`, say. Send `analyze` again once it is `DONE` or `ARCHIVED`. The dashboard archives a workspace only in `FAILED`, `DONE` or `DEFERRED` (the Archive button of its detail view). |
| `ACME-1: ticket not fetched` | `ticket.md` could not be written: the tracker did not answer. Nothing was stored; send it again. |
| `ACME-1: no skill runner serves acme/app` | The daemon serves a repo on `skill`, but not this one: the repo was skipped at start (its startup line says why), or its project was added while the daemon runs (served after a restart). |
| `ACME-1: its repo runs the skill flow` | The staged flow's `analyze` answered for a ticket it routes to a repo on `skill`: it takes no such ticket. It answers so when the daemon serves no repo on `skill` (a dry run, or every repo on `skill` skipped at start); when the ticket carries the labels of two repos and the first of them names a repo not on `skill` (so the key goes to the staged `analyze`) while the staged `analyze`, which takes the first repo in config order whose label the ticket carries, lands on one on `skill`: remove one of the two labels; or when the tracker failed the skill flow's lookup and answered the staged flow's right after: send it again. |
| `ACME-1: internal error (<class>)` | An error in Cleave; the log has `Skill run not taken for ACME-1 (acme/app): …`. |

A key no tracker knows, or one routed to no repo, gets the staged flow's answer (`not found in any tracker`, `no matching repo label in any project`).

### From the dashboard's To do column

A third way in, beside the label scan and `analyze`: the [Tickets view's To do column](dashboard.md#to-do) lists your Jira tickets in the To Do category that Cleave does not take, and its **Take** adds the trigger labels and the repo's label to the ticket in Jira, then takes it as `analyze` does. Only repos on `skill` are offered: a repo on `both` gets no To do cards. The list is read with the Jira account Cleave signs in with, so it is that account's tickets. A Trello project has no To do column.

### What the run publishes

The commit, its check, the gates and the push are as on `both` ([What Cleave checks before it publishes](#what-cleave-checks-before-it-publishes)). Then:

1. **An ordinary PR**, ready for review (a merge request on GitLab), titled `ACME-1: <ticket title>` with no mark, cut to 255 characters (GitLab's limit; GitHub's is 256). When the branch already has an open PR, that one is taken instead.
2. **The tracker writes**, once the PR stands: the move to the in-review status (`tracker.jira.statuses.in_review`, or Trello's `in_review` list), then the comment `PR opened: <url>`, as the staged flow makes them for its own PR. They are made once: the run records, before they start, that they were started, and neither Approve nor a restart makes them again, since a second move or comment is worse than a write left to you.
3. The run ends as `pr_open` and its worktree is removed (never forced; when git refuses, you get the `worktree left at` message).

A run that ends without a PR (`no_change`, `failed`, `dropped`) writes nothing more to the tracker: the ticket stays in its in-progress status until you move it.

The PR message has no buttons:

```
ACME-1 · skill run (fix-this) — PR opened, nothing to do now: https://github.com/acme-org/acme-app/pull/13
ACME-1 | fixed | needs user: no
Gates: test ok, lint ok, build ok
Tracker: the "PR opened" comment and the move to review are made.
Cleave answers no review comments on this PR.
```

The status line and the `Gates:` line are as on `both`. The other lines vary:

| Line | When |
|---|---|
| first line `— PR opened, nothing to do now: <url>` | both tracker writes were made, or the project has no tracker |
| first line `— PR opened, tracker writes left to you: <url>` | a write failed, or a restart cut the writes |
| `Tracker: the "PR opened" comment and the move to review are made.` | both writes were made |
| `Tracker: none configured.` | the project has no tracker, also after a restart in the push step: it had no writes to cut |
| `Tracker: move to In Review failed: TimeoutError`, `Tracker: "PR opened" comment failed: TimeoutError` | one line per write that failed, with the error's class; the move's line names the status of `tracker.jira.statuses.in_review` on Jira, and `in_review` itself on Trello |
| `Tracker: the writes were cut by a restart; check the ticket` | a restart cut the writes (below) |
| `Next: reviewer mode takes the PR from here; its turns come to the reviewer chat.` | reviewer mode is on for the repo |
| `Cleave answers no review comments on this PR.` | reviewer mode is off for the repo (always on GitLab: reviewer mode is GitHub only) |
| last line `Make the failed tracker writes by hand: Cleave does not try them again.` | a write failed |
| last line `Check the ticket and make only the write that is missing: Cleave does not try them again.` | a restart cut the writes: any of them may have landed, and making both again would repeat the ones that did |

**After a restart.** A restart while the run is in its push step parks it as `interrupted`; Approve continues it there. The push runs again (nothing new goes up), and a PR the first try opened is found by its branch and used: no second PR. When the tracker writes had started before the restart, Cleave cannot know whether they landed and does not make them again: the message says `Tracker: the writes were cut by a restart; check the ticket` and closes `Check the ticket and make only the write that is missing: Cleave does not try them again.` Look at the ticket (its status, and a `PR opened: <url>` comment) and make only what is not there. When the push step stopped before the PR stood (`pull request not opened: …`, say), Approve opens it, and the writes are made then.

### Messages that differ

Three of a run's messages promise a comparison on `both`. On `skill` they read as the rows marked `skill` in the [message table](#messages) show: a result on its way to the PR says `(commit, gates, PR)` and `Next: the PR message.`; a run with no change closes with `A reply resumes the session with what you add.`; a failed run closes with `The run has ended. Send "analyze ACME-1" to run the ticket again.`, or, when its PR was opened before it failed, `The run has ended; its PR stands: <url>. Send "analyze ACME-1" to run the ticket again: that opens another PR.` With the PR message above, every other message is as on `both`.

### The run's card on the dashboard

A run has a card in the dashboard's [Tickets view](dashboard.md#tickets-view), on a repo on `skill` as on `both`: **In progress** while it works or waits for you, **Done** once it has its PR, is dropped or has failed. The card has the buttons of the run's Telegram message, by the same rules ([Replies and buttons](#replies-and-buttons)), and shows the run's newest message as Telegram got it. A run stored before this version of Cleave has no text on its card: its message is in Telegram. The Board view shows no run: it has the staged flow's workspaces only.

- A run with a PR goes to Done and stays there: Cleave does not follow it to its merge. From there the PR is run from the [Reviews view](dashboard.md#reviews-view): the card links there when reviewer mode serves the repo, else to the PR on the forge.
- A run that ended without a change (`no_change`) stays In progress until you reply to it or close it. **Close** is the dashboard's alone (the run's Telegram message has no such button): the run becomes `dropped` with the reason `closed by the operator`, its worktree is removed as any dropped run's, and nothing is written to the tracker. A compared run has no Close: its comparison's verdict ends it, and the verdict stays a tap in Telegram.
- The field under the board takes tickets by key, as `analyze` does on a repo on `skill` ([Taking a ticket by hand](#taking-a-ticket-by-hand)), and a Done card that was dropped or failed has **Take again** when its key has the shape the field takes (`ACME-1`). Both are there only when the daemon serves a repo on `skill`: on a daemon whose repos are on `both`, tickets are taken as before, by the staged poll and by `analyze` in Telegram.

To list every run, whatever its age, use the query in [Where things live on the host](#where-things-live-on-the-host).

### Moving a repo between the flows

`ticket_flow` is read at start: change it in the repo's YAML and restart.

**What the first scan takes.** After a move from `staged` or `both` to `skill`, the first scan takes every ticket of the repo that the poll returns and that none of the rules in [When a ticket is taken](#when-a-ticket-is-taken) keeps out. Under any repo of the project, the ticket has no skill run and no skip, no staged workspace still working on it and no workspace directory on disk (`<workspaces.base_dir>/<project>/<repo>/tickets/<key>`); and it has no comment of Cleave's that its PR stands (`PR opened: <url>`, `Pipeline complete. PR ready for merge: <url>`). The poll returns tickets in any status, done or closed included: on Jira, every ticket of the project with every trigger label and none of the ignore labels; on Trello, every card of the board that is not archived, on any list. Each ticket it takes is moved to its in-progress status and gets a skill run, which can end in a new PR and the move to in review: as many at once as [the queue](#when-a-ticket-is-taken) allows, the rest at the following scans. In practice those are:

- a ticket the staged flow took that never reached a PR (or whose PR comments could not be posted), and whose workspace directory is gone. A directory goes in two ways. On every cycle of the staged loop the age cleanup deletes each `ARCHIVED` workspace started at least `workspaces.max_age_days` days ago (`global.yaml`, default 7); it never deletes a workspace in another state. The Delete (✕) on a card of the dashboard's Board removes a workspace in any state, `DONE` included. A ticket whose PR Cleave opened has Cleave's comment and is skipped, directory or not;
- a labelled ticket the staged flow never took: one labelled since its last poll, or one it held back (paused tickets, a full project).

On `staged` or `both`, the staged poll itself takes a labelled ticket whose directory is gone again, at its next poll when the project has room: only the directory (or a run made on `skill`) tells it the ticket was worked. So at move time the labelled tickets with no directory are mostly ones a pause or a full queue held back.

A ticket whose directory is on disk gets a skip when the scan reaches it, and is never taken by the scan from then on. The scan reaches a ticket only while the repo's tickets are running and the project's queue has room, so a directory can go before then: an `ARCHIVED` workspace that passes `max_age_days`, or one deleted from the Board. The ticket is then taken, unless it has Cleave's PR comment. Cleave sends nothing when it takes a ticket, so check before the move which tickets the first scan will take:

1. List the repo's labelled tickets. On Jira, paste into the issue search the poll's own query with the repo's label added. `<PROJECT>` is `tracker.jira.project_key`; write one `labels = "…"` for each of `tracker.jira.trigger_labels`; the `NOT IN` list is `tracker.jira.ignore_labels`, left out when there are none; `<repo label>` is the repo's `tracker_label`:
   ```
   project = <PROJECT> AND labels = "<trigger label>" AND labels = "<repo label>" AND labels NOT IN ("<ignore label>") ORDER BY priority ASC, created ASC
   ```
   It lists at least every ticket the scan can take for the repo. Trello has no such query: look on the board, on every list, for the cards that carry every trigger label and the repo's label and no ignore label. A card's key is the short code in its link (`trello.com/c/<key>/…`).
2. List what already keeps a ticket out: the workspace directories, and the tickets that have a skill run or a skip (a ticket skipped while a repo was on `skill` before). Here and below, `<project>` and `<repo>` are the ids in Cleave's config, as in the repo's file `config-live/projects/<project>/repos/<repo>.yaml` (the project's directory name, the file's name without `.yaml`), not the tracker's project key `<PROJECT>`. Run these for every repo of the project, `<repo>` each in turn: a ticket with the labels of two repos is kept out by what it has under either. The database path is the default; when `reviewer.db_path` is set in `global.yaml`, use that file.
   ```bash
   ls <workspaces.base_dir>/<project>/<repo>/tickets/
   sqlite3 -readonly ~/CleaveData/reviewer/reviewer.db \
     "SELECT ticket_id FROM skill_runs WHERE scope = '<project>/<repo>' UNION SELECT ticket_id FROM skill_skips WHERE scope = '<project>/<repo>'"
   ```
3. Every key of step 1 that is in none of the lists of step 2 will be taken, unless a comment of it begins `PR opened: ` or `Pipeline complete. PR ready for merge: ` (Cleave's, once a PR stands): such a ticket gets a skip, directory or not. Treat a key whose workspace is `ARCHIVED`, or one you would not want worked if its directory went, like a key with no directory: the directory can be deleted before the scan reaches it (or check after the first scan, below). Before the move, take the trigger label off each one that must not be worked, or give it an ignore label. Leave the ones you want worked.

The scan starts once the first round of credential checks is done, two minutes after the restart at most, and then runs every `defaults.poll_interval_seconds`. It takes the tickets one at a time, each fetched from the tracker first, and stops for the project once the queue is full; the rest wait for later scans. The daemon log (`cleave-daemon.log` in `logging.dir`, at the default `logging.level`, `INFO`) has a line for each ticket it skips, `Skill scan: ACME-1 skipped (acme/app): worked by the staged flow` or `Skill scan: ACME-1 skipped (acme/app): the ticket has Cleave's PR comment`, and one for each ticket it takes, `Skill run queued for ACME-1 (acme/app)`. A ticket it leaves for any other reason (a run it already has, a staged workspace still working whose directory is under no repo of the project) gets no line, and a skip is logged only when it is recorded. A staged workspace still working with its directory on disk gets its ticket the skip line at the first scan that reaches it. The scan has gone through your list once every key you expected it to skip or take has its line. The same from the database (the default path, as above):

```bash
sqlite3 -readonly ~/CleaveData/reviewer/reviewer.db \
  "SELECT ticket_id, reason, created_at FROM skill_skips WHERE scope = '<project>/<repo>' ORDER BY created_at"
sqlite3 -readonly ~/CleaveData/reviewer/reviewer.db \
  "SELECT ticket_id, state, created_at FROM skill_runs WHERE scope = '<project>/<repo>' AND json_extract(data, '$.standalone') = 1 ORDER BY created_at"
```

A key whose directory you listed in step 2 that now has a run was taken: its directory went before the scan reached it. A run you did not want can be dropped only once a message of it with the Drop button comes (a question or a stop, say), and it may go on to its PR without one. Until you decide, `tickets pause <project>/<repo>` keeps the repo's queued runs from starting. Its ticket is already in progress in the tracker: move it back by hand.

**From `both` to `skill`.** Give every comparison of the repo its verdict first. The repo is still served, so the comparison keeper still works its open comparisons, but their staged workspaces are no longer compared: each goes back to the staged flow's own PR review on its draft `[staged]` PR, with the tracker writes not made, and its review comments are answered, as in [Turning it off](#turning-it-off).

**Staged workspaces still working** when the repo moves to `skill` are worked to their end by the staged flow, as on a `staged` repo: a ready PR, its tracker writes, its PR review. Their tickets get no run meanwhile: the scan records a skip for each the first time it reaches it with its directory on disk, whether its workspace still works or not, and never takes it from then on; `analyze` answers `already active` until the workspace is `DONE` or `ARCHIVED`.

**Back to `staged` or `both`.** The staged poll then skips a ticket that has a run made on `skill` under any repo of the project, in any state, as it skips one whose workspace directory is on disk: it does not take a ticket the skill flow worked. `analyze ACME-1` still takes it into the staged flow; on `both` it then gets a compared run only when every earlier run of it has ended (see [When a run is created](#when-a-run-is-created)). A run made on `skill` keeps its kind: on `both` it is still worked and publishes as on `skill` (a ready PR and the tracker writes, no comparison); on `staged` it waits, as a run of a repo that is not served.

### GitLab

`skill` works on a repo with `vcs.provider: gitlab`; `both` does not. Cleave fetches from and pushes to a URL it builds from the config, not the checkout's own `origin`:

- `<vcs.gitlab.url>/<vcs.gitlab.project_id>.git` when `project_id` is the project's path (`acme/app`);
- `git.clone_url` when `project_id` is a numeric id, from which no path can be built. It must then be an `https` URL with no user or password in it, on the host of `vcs.gitlab.url`: the token goes to that host only.

Only `https` is supported: `vcs.gitlab.url` must be an `https` URL. The token goes as the password of the user `oauth2`, in a request header bound to the URL's host; as on GitHub, never in a URL, in `.git/config` or in the session's environment.

Refused at load, each message followed by the file and `(field: git.clone_url)`:

- `vcs.gitlab.url must be an https URL`
- `vcs.gitlab.project_id 1234 is a numeric id: git.clone_url must be the repo's https URL`
- `git.clone_url must hold no user or password: the token is sent apart from it`
- `git.clone_url's host gitlab.example.net is not the host of vcs.gitlab.url (gitlab.example.com): the token goes to no other host`

So a `git.clone_url` that carries a token (`https://${TOKEN}@…`) is refused on a repo whose `project_id` is numeric; with a path in `project_id`, the skill flow does not read `git.clone_url`.

The PR is a merge request: opened ready and titled as on GitHub, found by its source branch, and the open ones that carry the ticket key are listed for the host notes (one page of 100). The skill checkout is made by the dashboard's wizard or by hand, as on GitHub ([deploy/README.md](../deploy/README.md#skill-flow-host-prerequisites), step 1).

**Not yet run against a real GitLab.** The GitLab paths (the URL, the authentication, the merge requests) are covered by unit tests on fakes only. Watch the first run of the first GitLab repo you serve: its prepare (the fetch), its push and its merge request.

## How a run goes

The runner takes one run at a time, the oldest first, for every repo on `both` or `skill`. A queued run starts only when:

- tickets are running both globally and for the repo (`tickets pause` or `tickets pause app` holds the repo's runs; a run already working goes on until it parks);
- the `claude` login and the repo's forge token are not failing their credential checks;
- no usage-limit or login wait is on.

At start the runner waits for the first round of credential checks (two minutes at most). A session turn and a gate command hold the pipeline's build slot (`defaults.max_parallel_builds`, shared with the staged flow's dev and QA stages) while they run, and release it between turns. A session turn holds it for as long as the turn runs, up to `timeout_seconds`. Meanwhile a staged workspace that reaches a build stage waits for the slot, and because the staged loop waits for all its workspaces before its next poll cycle, the whole cycle stands still until the turn ends: no new tickets are taken, and no workspace of any repo goes on to its next step. With `max_parallel_builds: 1` (the default) that can last up to `timeout_seconds` (four hours by default), and the two flows of a ticket build one after the other, so a ticket on `both` takes up to twice as long. The two levers: `max_parallel_builds: 2`, so a staged build stage gets a slot of its own, or a lower `skill_flow.timeout_seconds`.

**Prepare.** Cleave fetches every branch from the forge, moves the checkout to `origin/<base>` (detached, never forced: local changes that the move would overwrite stop the run; other local changes and untracked files are carried along), checks `required_files` and `build_env`, writes the ticket's files to `<notes_dir>/ticket/` (an earlier copy there is replaced), for a run of a Cleave skill makes the run's copy of Cleave's plugin with the repo's environment file in it ([Cleave's skills](#cleaves-skills)), and reads the host facts: the other branches and open PRs that carry the ticket key, with the staged flow's own branch (on `both`) left out. A branch name or PR title carries the key as a whole key, in any case: not right after a letter or digit and not followed by a digit, so `ACME-1` is in `feature/ACME-1-login`, `acme-1-fix` and `(ACME-1)`, but not in `XACME-1-login` or `ACME-10`.

**The session.** The first prompt names the skill and its arguments (`ACME-1`, or `ACME-1 unattended` in auto mode) and gives the host notes: where the ticket is, that `origin/<base>` is current, that the session has no network credentials, the assignee and status at intake, the other branches and PRs, and `host_notes`. In manual mode it also says that the session is interactive and that the final message of every turn goes to you and your reply comes back, and, for a Cleave skill with `plan_review` on, that the stop before code ends with its line `Waiting for "ok"` ([Plan review](#plan-review)).

**A turn's end.** Cleave reads the first line of the session's final message:

- a status line for this ticket, `ACME-1 | <outcome> | … | needs user: yes/no` (markdown around it or around a field is fine: backticks, bold, italics, strikethrough):
  - an outcome whose first word is `stopped`, whatever markup is around that word (`_stopped_: …`, `**stopped:** …`, `[_stopped_] …`), is the skill's stop: the run parks as `stopped`. `stoppedX`, `stopped2`, `unstopped` or `not stopped` are not;
  - any other outcome with a change in the worktree goes on to the commit, its gates and the PR (a draft on `both`); with `needs user: yes` you get a note and the run goes on without waiting;
  - any other outcome with no change ends the run as `no_change`; nothing at `worktree_dir` counts as no change, and the message then says `No worktree at <path>.`;
- anything else is a question: the run parks as `waiting`, except that the stop before code of a manual run of a Cleave skill is first held for its plan review ([Plan review](#plan-review)).

### States

| State | Meaning |
|---|---|
| `queued` | Waiting for the runner: new, approved or replied to. |
| `running` | The prepare, a session turn (the commit turn included) or the commit check is going on; or a plan review (its reader, and the author's answer); or the push and the PR, when Approve continues a run at its push step. |
| `gates` | Cleave's gates and their fix turns are running, and then the push and the opening of the PR straight after them. |
| `waiting` | The session asked you something. Parked. |
| `stopped` | The skill stopped, or Cleave stopped the run (below). Parked. |
| `interrupted` | The daemon restarted while the run was `running` or in its `gates`. Parked. |
| `deferred` | A usage limit or a failing `claude` login. Starts again by itself. |
| `no_change` | The skill finished with nothing to change. Final, unless you reply. |
| `pr_open` | The PR is open (a draft on `both`). Final. |
| `failed` | An error in Cleave itself. Final. |
| `dropped` | You dropped it (or closed it on the dashboard), or a comparison verdict other than skill ended it (`comparison verdict: staged`). Final. |

On the dashboard's [Tickets view](dashboard.md#tickets-view), a run's card is **In progress** in `queued`, `running`, `gates`, `deferred`, `waiting`, `stopped`, `interrupted` and `no_change`, and **Done** in `pr_open`, `dropped` and `failed`.

A run moves through four steps: work, commit, gates, push. A manual run of a Cleave skill also has a review step, from the turn that ends in its stop before code until you get that stop's message ([Plan review](#plan-review)). It parks in the step it stopped at, and Approve continues it from there.

### What parks a run

- **The session asks** (`waiting`) or **the skill stops** (`stopped`).
- **Cleave stops it** (`stopped`), with the reason in the message. The common reasons:
  - the checkout is missing, is a shallow clone, could not be fetched, or could not move to `origin/<base>`;
  - the courier cannot be used (`the courier at … cannot be used: …`), or something Cleave did not make sits at its path (`Cleave did not make …: remove it by hand`);
  - the ticket's files could not be written (`<notes_dir>/ticket in the skill checkout is a symlink: …`, `the ticket could not be written to …`);
  - `required file missing in the skill checkout: …`;
  - `build variable … is not set in the daemon's environment`;
  - for a run of a Cleave skill, `no environment_file in the repo's config for the skill …`, `environment file not found: …`, `environment file not read: …` or `Cleave's skills not copied for the run: …` (see [Cleave's skills](#cleaves-skills));
  - `host facts not read: …`;
  - `session failed: …`, which includes a turn over `timeout_seconds`;
  - `commit check failed: …` (see below);
  - `gates still failing after 2 rounds: test, lint`, with the end of each failing gate's output;
  - `the branch kept moving: …`, when the branch moved again each time it was gated again (see below);
  - `push failed: …` and `pull request not opened: …`;
  - `deferred 3 times (usage limit or claude login)`;
  - a git read in the worktree that failed (`worktree state not read: …`, `changed files not read: …`, `commit not read: …`).
- **A restart** (`interrupted`). The next start parks every run that was `running` or in its `gates` and sends you Approve and Drop for it. On shutdown the daemon gives its tasks 5 s and then kills a session or gate still running.
- **A usage limit or a failing `claude` login** (`deferred`): until the reset time the CLI gives (an hour when it gives none), or 15 minutes for the login. While the wait is on, no run starts. The third deferral in a row stops the run instead.

After a turn that did not end normally (a limit, a failed login, a crash, a restart), what the session gets next depends on where it was cut:

- a later work turn that was cut (the session had already ended a turn): the next message says the previous turn was cut short, then carries your reply, the approval or Cleave's "Continue where you stopped." (see below);
- a cut first turn with a reply since: the same, resuming the session;
- a cut first turn with nothing since: only Cleave's "Continue where you stopped.", resuming the session;
- a cut commit turn: the commit request is sent again, with the cut-short line in front;
- a cut answer turn of a plan review: the reader's findings are sent again, with the cut-short line in front;
- a cut gate-fix turn: the commit check and the gates run again first, and when a gate still fails the fix request goes out, with the cut-short line in front.

"Continue where you stopped." goes on to say that the message is Cleave's, not yours: it answers and approves nothing, and a stop or question of the skill's for you still comes. A bare "Continue" was once taken as consent and went past the stop before code.

After a cut first turn, with a reply since or with nothing, when the CLI knows no session of that id (the cut came before it made one), Cleave starts a fresh session with the first prompt instead; the text of a reply goes into that first prompt (`The operator adds: …`).

## Telegram

### Messages

Every message starts with the ticket and the skill, `ACME-1 · skill run (fix-this)`. The skill's own text is relayed in the project's Telegram language (see **Language** below), up to 9 000 characters; a longer text is cut, with a closing line that points to the notes directory. The session is asked to write `REPORT.md` there when the work is finished or stopped for good: in the first prompt in manual mode, and in every message that resumes its work (your reply, Approve, "Continue where you stopped."), all but the bare "Continue where you stopped." after a cut first turn. Cleave writes no `REPORT.md` and does not check that one is there. A long message goes out in several parts.

The first line says what happened and whether you need to do anything now: `waiting for you` when the run waits for a reply or a tap, `nothing to do now` when nothing you could send would move it. Only the last part of a long message carries the closing line and the buttons, so the first line says this on its own. The closing line says what a reply and each button do in the run's state or, when there is nothing to do, what Cleave does next and which message comes next.

**Language.** Cleave's own lines, in a run's messages, the comparison's, the answers to your replies and taps, and the button labels, follow the project's `telegram.language` (`en` or `uk`; `global.yaml`'s when the project sets none; see [telegram.md](telegram.md#language)). An answer about no run or comparison Cleave knows follows the chat's language. The skill's own text is translated when the message is sent, as other model-written text is (see [telegram.md](telegram.md#language)): once, before its first part goes out, and kept with the run, so a resend sends the same parts. The session itself still writes English, and so do its files, commits and PR description. Sent as they are, never translated: the status line (the first line of the skill's text, when it is the status line for the ticket, goes out as the skill wrote it; only the rest of the text is translated), a run's outcome, and every reason (git, forge and gate output, why a run or a verdict stopped). In Ukrainian the two sides keep their names `staged` and `skill`, as in the config. The tables below give the English. Text written to the forge and the tracker, the stored texts and the dashboard stay English, but for the run's newest message, which its dashboard card shows as Telegram got it.

| When | Message | Buttons |
|---|---|---|
| The session asks | `— waiting for your answer: reply or tap below`, its text, `Notes: <path>`, "Reply to answer, or tap Approve to say ok; Drop ends the run." | Approve, Drop |
| The skill stops | `— stopped, waiting for you: <condition>`, its text, the notes path, "Reply to answer, or tap Approve to say ok; Drop ends the run." | Approve, Drop |
| Cleave stops the run | `— stopped, waiting for you: <reason>`, the details (a failing gate's output, say), "Approve tries this step again; a reply goes to the session; Drop ends the run." | Approve, Drop |
| Cleave stops the run in its review step | `— stopped, waiting for you: <reason>`, "Approve or a reply continues the plan review (a reply is not passed to the session); Drop ends the run." See [Plan review](#plan-review) | Approve, Drop |
| The session wrote code in its answer to a plan review | `— stopped, waiting for you: the session wrote code before the plan was approved`, the review block, its text, the notes path, "Approve publishes the change as it is; a reply goes to the session; Drop ends the run." | Approve, Drop |
| After a restart | `— interrupted by a restart at the <step> step; waiting for you`, where the step is `work`, `review`, `commit`, `gates` or `push`; "Approve continues it; Drop ends it." | Approve, Drop |
| A result with `needs user: yes` and a change, on `both` | `— <outcome>: Cleave publishes it now (commit, gates, draft PR); nothing to do now`, its text, the notes path, "What the skill needs from a person is in its report (above, and REPORT.md in the notes). Next: the draft PR message, then the comparison message with the verdict buttons." The run does not wait: the skill's `needs user: yes` is work for a person that its report lists, such as a check on a device after the PR | none |
| The same, on `skill` | `— <outcome>: Cleave publishes it now (commit, gates, PR); nothing to do now`, its text, the notes path, "What the skill needs from a person is in its report (above, and REPORT.md in the notes). Next: the PR message." | none |
| No change, on `both` | `— <outcome> (no change): nothing to publish, nothing to do now`, then `No worktree at <path>.` when nothing is at `worktree_dir`, its text, the notes path, "A reply resumes the session; otherwise the comparison message comes once the staged side is at rest." | none |
| No change, on `skill` | The same first lines, its text, the notes path, "A reply resumes the session with what you add." | none |
| The PR is open, on `both` | `— draft PR opened, nothing to do now: <url>`, the status line, `Gates: test ok, lint ok, build ok`, "Next: the comparison message, once the staged side is at rest; its buttons pick the PR that goes to review."; the same words when Cleave found an open PR of the branch and used it instead of opening one | none |
| The PR is open, on `skill` | `— PR opened, nothing to do now: <url>`, or `— PR opened, tracker writes left to you: <url>` when a tracker write failed or was cut by a restart; the status line, the gates line, its `Tracker:` lines, what comes next for the PR and, after a failed write, "Make the failed tracker writes by hand: Cleave does not try them again.", after writes a restart cut, "Check the ticket and make only the write that is missing: Cleave does not try them again." Every variant is in [What the run publishes](#what-the-run-publishes); the same words when Cleave used an open PR of the branch | none |
| Deferred | `— deferred until 14:05 UTC (usage limit reached); nothing to do now`, "Cleave starts it again then, by itself."; not again when the run is deferred again straight after, before any of its turns ended normally | none |
| Failed, on `both` | `— failed: <reason>; nothing to do now`, "The run has ended. Next: the comparison message, once the staged side is at rest." | none |
| Failed, on `skill` | `— failed: <reason>; nothing to do now`, `The run has ended. Send "analyze ACME-1" to run the ticket again.`; when its PR was opened before it failed, `The run has ended; its PR stands: <url>. Send "analyze ACME-1" to run the ticket again: that opens another PR.` | none |
| A worktree Cleave could not remove | `— worktree left at <path> (nothing urgent): <why>`, "Cleave does not try again: remove it by hand once you no longer need its changes." | none |

On a manual run of a Cleave skill, a question, the skill's stop and a result with no change can carry a plan review block between the first line and the skill's text (see [Plan review](#plan-review)).

A run parks whether or not Telegram answers. A message that cannot go out is sent again once Telegram is back, in order. A message in several parts goes on from the part that failed: the parts already out are not sent again, and Approve and Drop count on all of its parts.

**One live message.** A run's messages are [live](telegram.md#live-messages): the ticket has one message in the chat. Each new message of the run replaces the one before it, which is deleted, and carries its log over: the answers to your replies and taps (below). Four messages are ordinary ones that replace nothing: the result note (`Cleave publishes it now …`), which the PR message would otherwise delete unread; the `worktree left at` line, which comes after the PR message, or after a dropped run's last message, and would delete it; the `deferred until` line, which would replace a question you may still want to drop; and a PR message that leaves tracker writes to you (`PR opened, tracker writes left to you`), which the reviewer's first message for the PR would delete with the only notice of those writes. Once the run has its PR, its message is the PR's: the PR message replaces the run's last message, and, when the reviewer chat is the run's chat, the reviewer's first message for the PR (a review, a threads fix) replaces the PR message in turn, the log carried over; the PR's turns (`your turn — merge`) then show as the state line of whichever of them is live. A PR that leaves the reviewer's board leaves the run's message as it is, but for its turns' state line: no turn stands on a PR off the board. The comparison's messages are never live, and neither is a message sent before this version of Cleave: a reply or a tap on one is answered as before.

### Replies and buttons

Reply to one of the run's messages (a Telegram reply, in one of the bot's allowed chats):

- **A text reply** goes to the session as your answer, or as new information. It is taken on any message of the run, Cleave's answers to you included, and the run goes back to its work step with it.
- **Approve** is the button, or a reply whose whole text is one OK word: `ok`, `okay`, `yes`, `go`, `approve`, `ок`, `окей`, `так`, `да`, `добре` (any case; one closing `.` or `!` is fine). "ok, but skip the UI tests" is a text reply.
- **Drop** is the button. The run ends as `dropped` and Cleave pushes nothing more for it. A branch it already pushed, and a PR for it, stay as they are. The answer says what was pushed:
  - `Dropped. The branch <branch> is on the forge; Cleave pushes nothing more.`: a push returned;
  - `Dropped. A push of <branch> was started and may have reached the forge; Cleave pushes nothing more.`: a push was started but did not return (git reported it failed, or a restart cut it), and it may have landed all the same;
  - `Dropped. Nothing was pushed.`: no push was started.

Approve and Drop count only on the run's newest message with buttons (any of its parts), and not while a newer one is still waiting to go out. A reply older than 15 minutes, by Telegram's time (one sent while the daemon was down, say), runs nothing. A tap has no age limit.

Once the run's comparison has a verdict (being carried out, stuck or closed), a text reply, Approve or Drop on any of the run's messages is answered `This run's comparison has its verdict; nothing was done.`: the verdict ends the run.

What each state takes:

| State | Text reply | Approve | Drop |
|---|---|---|---|
| `waiting` | resumes the session with your text | sends the session `ok`: it accepts what the session's last message proposed, its recommendations included, and nothing more. The skill's stop before code still comes when you have not yet seen and approved the change's plan; past it, the session decides and records instead of asking | yes |
| `stopped` | resumes the session with your text | after the skill's own stop, the same `ok` as for `waiting`; after Cleave's stop, continues from the step it stopped at | yes |
| `interrupted` | resumes the session with your text | continues the same session at the same step | yes |
| `no_change` | resumes the session with your text | no | no |
| `queued`, `deferred` | no | no | yes |
| `running`, `gates` | no | no | no |
| `pr_open`, `failed`, `dropped` | no | no | no |

A run `stopped` or `interrupted` in its review step takes Approve and a text reply differently: both continue the plan review, and the reply is not passed to the session (see [Plan review](#plan-review)).

Every reply and tap gets one answer: what was done (`ACME-1 · Approved — the session goes on.`, `ACME-1 · Got it — the session continues with your reply.`, `ACME-1 · Continuing from the gates step.`, `ACME-1 · Dropped. Nothing was pushed.`), or why nothing was (the run is working or finished, that is not its newest message, its newest has not gone out yet, the reply is too old). So a second Approve (a typed `ok`, or a tap on a message from before this version of Cleave, which keeps its buttons) is answered that the run is working, and nothing is done twice. On a live message Approve is gone after the first tap, and Drop alone stays (below). The answer is a line of the log of the run's [live message](#messages), without the ticket key (`— 23:06 Approved — the session goes on.`), whichever of the run's messages you replied to. It is a reply to your message, as above, when it has more than one line or 200 characters, when the run's own message is not the live one (a message sent before live messages, say), or when that message cannot show it whole (see [Live messages](telegram.md#live-messages)).

After Approve or a reply, the message that asked keeps **Drop** alone while the run can still be dropped (a tap on it while the run works is answered so), and the run's next message replaces it. After **Drop** the run is final: the message stays, with no buttons and the `Dropped. …` line in its log. Only the message that asked changes: a newer message of the run keeps its own buttons.

**From the dashboard.** Approve, Drop and a reply on a run's card in the [Tickets view](dashboard.md#tickets-view) go by the same rules and the table above, and give the same answers, in English on the card. One rule differs: in place of the run's newest message, a press is held by the card it was made on, which carries the time the run entered its state; a run that has changed state since is refused (`The run has moved on since this card was drawn; nothing was done.`). So a reply sent from the dashboard has no age limit. Approve also needs the run's message that asks to be out in Telegram. The card adds **Close** for a `no_change` run that is not compared: the run ends as `dropped` (`closed by the operator`), answered `Closed. Nothing was pushed.` or with Drop's words for a pushed branch. A press that did something gets one line in the log of the run's live message, in the run's language: `🖥 Dashboard: Approve — Approved — the session goes on.`

### `/status`

The summary of [`/status`](telegram.md#the-status-summary) ends with a block of the runs that wait for you, with each one's key and what it waits on, and the runs that work, by key on one line. A run with a PR is not counted: nothing there tells an open PR from a merged one.

```
Skill runs
Waiting for you (2):
  ACME-1 — a question
  ACME-2 — stopped: gates still failing after 2 rounds: test
Working (1): ACME-3
```

`status ACME-5` answers for a run of the ticket that has not ended (its newest) when no staged workspace has the key: its state; what it waits on, and for a `stopped` or `interrupted` run the step **Approve** continues from (`Step: gates`), or, for a run that works, its phase (`Working: work`); its PR; and since when it is in its state, with no buttons (the run's message has them). A key typed as its number alone (`status 12`) looks past the runs with a PR open, which never end: it names the one active workspace or run ending in `-12`, and the full key still finds a run with a PR. When the runs cannot be read, the answer says `Skill runs: not read (<error>)`.

## What Cleave checks before it publishes

After a result with a change, Cleave asks the session to commit by the repo's convention and to write the PR description to `<notes_dir>/PR_DESCRIPTION.md` in the main checkout. Then:

1. **The commit check**, in the ticket's worktree:
   - the change is on a named branch, neither the base branch nor (on `both`) the staged flow's branch for the ticket;
   - that branch was not on the forge at the prepare's fetch (`the change is on <branch>, which is already on the forge and is not this run's`): a branch someone else pushed, a colleague's that carries the key or a release branch, is never pushed to, not even after the run's own push. The one exception is the branch of the run's last push, which it pushes to again: also when that push was reported failed or was cut by a restart, since it may have landed all the same;
   - the worktree is clean: nothing modified or untracked;
   - the branch has at least one commit past `origin/<base>`;
   - the PR description file is there, is not a symbolic link (one is refused: it could lead to any file the daemon can read, and the text is published) and is not empty.

   A problem stops the run in its commit step (`commit check failed: …`); Approve asks the session for the commit again.
2. **Cleave's gates** on that commit: the `test`, `lint` and `build` commands, each through `/bin/sh -c` in the worktree, with the session's environment (no token), one hour each, judged by exit code. Then the check for tests that read source files as text instead of testing behaviour, on the files the branch changed.
3. **A failing gate** goes back to the session with its command, exit code and the end of its output, at most `gate_rounds` times. The session fixes and commits; the commit check and the gates run again. After the last round the run stops with the failing output; Approve gives the gates their rounds again.
4. **The commit that is pushed is the commit the gates passed.** Cleave records the head it read before the gates ran, and before the push runs the commit check again and compares the branch's head with it; a branch that moved since (by hand, between a stop and Approve, or by a commit made while the gates ran, a gate's own included) is gated again first. That takes the run back to its gates step: gates that fail there stop it in the gates step, and Approve gives them their rounds again. When the branch moved again each of the 2 times it was gated again, the run stops in its push step (`the branch kept moving: …`).
5. **The push** sends that commit itself, the one the gates passed, to the branch of the same name on the forge, not the branch by name: a commit made on the branch after the compare stays in the checkout. A commit that is not on the branch's history is refused before anything reaches the forge (`push failed: the commit … is not on <branch>`). It never forces: a branch there with other history rejects it, and the run stops with git's reason. The base branch is never pushed.
6. **The pull request**: the branch's open PR when there is one, else a new PR against the base branch, with the description as its body (Cleave's token masked; at most 60 000 characters). On `both` it is a **draft** titled `ACME-1: <ticket title> [skill]`; on `skill`, a ready one titled `ACME-1: <ticket title>`, and the tracker writes follow (see [What the run publishes](#what-the-run-publishes)). A title is at most 255 characters, GitLab's limit (GitHub's is 256): a longer ticket title is cut to fit, ending with `…` (before ` [skill]` on `both`). The run ends as `pr_open`. When the push landed but the PR could not be opened, Approve pushes again (nothing new goes up) and opens it.

## The comparison

Every skill run made while its repo is on `ticket_flow: both` has a comparison with the staged workspace it was made for. A run made while the repo was on `skill` keeps its kind after a move to `both` and has none (see [Moving a repo between the flows](#moving-a-repo-between-the-flows)). When both sides are at rest, Cleave sends one Telegram message that shows both and asks which is better. Your tap is the verdict, and the verdict makes the forge and tracker writes. A ticket with no skill run (see [When a run is created](#when-a-run-is-created)) has no comparison and is worked by the staged flow as on any other repo.

### The staged flow on a compared ticket

Only a ticket that has a comparison is affected. For it the staged flow changes in three places:

- **The PR is a draft**, titled `ACME-1: <ticket title> [staged]`, cut to 255 characters as the skill flow's title is.
- **No tracker writes at push time.** The move to In Review and the `PR opened: <url>` comment are held: the verdict makes them for the winning PR.
- **PR review answers no comments and offers no "Review Complete".** The PR message says `Draft PR opened: <url>`, that Cleave answers no review comments on it, and that it makes the tracker writes once you pick the better PR. The workspace then stays in PR review until the verdict.

On a repo where reviewer mode is on, the comparison comes first until the verdict: the staged PR is not handed over to reviewer mode (the workspace stays in PR review, the held tracker writes stay held, and the `Draft PR opened` message is sent), and reviewer mode makes no review or re-check job for either PR, the `… [staged]` one or the `… [skill]` one. It still shows them on its board. Once the verdict closes the comparison, the winner is retitled without its mark and is a PR like any other for reviewer mode.

### At rest

A side is at rest when nothing more happens on it without you:

| Side | At rest in |
|---|---|
| Staged | `PR_REVIEW`, `BLOCKED`, `FAILED`, `DONE`, `ARCHIVED`; also a workspace that is gone (removed, or its state cannot be read), shown as `gone` with no PR |
| Skill | `pr_open`, `stopped`, `no_change`, `failed`, `dropped`; also a run that is not found (`gone`) |

A skill run that is `waiting`, `interrupted` or `deferred` is not at rest: it waits for you or goes on by itself.

Cleave's comparison keeper looks at every open comparison every 30 seconds, and at once after a tap. It runs in its own task, so the build slot a skill turn holds does not hold it back, and it starts with the daemon, without waiting for the first credential round: it calls no `claude`.

### The comparison message

```
ACME-1 · comparison: Fix login — tap the better side below
Staged: PR #12 https://github.com/acme-org/acme-app/pull/12 · PR_REVIEW · 2 h 10 min · 1200000 in / 40000 out tokens
Skill (fix-this): no PR · no_change: no app fix needed · 1 h 05 min · 800000 in / 30000 out tokens
Staged or Skill marks that side's PR ready for review and closes the other; Neither leaves both as drafts. A reply to this message is kept as the verdict's note.
```

Each side shows its PR and its state, or, for a side without a PR, `no PR`, its state and its outcome when it has one (the skill run's outcome or reason, the staged workspace's error); then the time from intake until it came to rest; and the tokens it used: the session's usage for the skill flow, the sum the staged agents logged for the staged flow.

| Button | Offered |
|---|---|
| Staged | when the staged side has a PR |
| Skill | when the skill side has a PR |
| Neither | always |

A tap is taken only:

- on the comparison's newest message, any of its parts (`That is not the comparison's newest message; nothing was done. Use the newest one.`), and not while a newer one is still waiting to go out (`The comparison's newest message has not gone out yet; nothing was done. Wait for it.`);
- in the comparison's own chat: from any other chat the answer is `This comparison is not known; nothing was done.`;
- while the comparison is open: a second tap is answered `The verdict is being carried out; nothing was done.`, one while the verdict is stuck `The verdict (skill) is stuck; nothing was done. The Retry button on its newest message continues it.`, and one after the verdict `The comparison has its verdict (skill); nothing was done.`;
- for a side that has a PR (`That side has no PR; nothing was done.`). Neither is always taken.

A tap has no age limit. A tap that is taken is answered with what follows: `ACME-1 · Verdict: skill. Cleave marks PR #13 ready and makes the tracker writes for it, and closes PR #12.`, or `ACME-1 · Verdict: neither. Both PRs stay drafts; both sides end.`

### A side that moves on

You can still work either side while the message stands: reply to the skill run's stop, answer the staged flow's escalation. When a side leaves rest, the standing message's buttons are refused from then on, and once both sides are at rest again a new comparison message comes. When both stay at rest but one of them changed (a run that stopped again for another reason, say), the new message comes at once.

When a side moved on after your tap but before the verdict's first step, the verdict is undone and nothing is written: `ACME-1 · comparison: the skill side moved on after your verdict; nothing was done. A new message comes when both sides are at rest.`

### The note

A reply to any of the comparison's messages is kept as the verdict's note, shown on the dashboard. It is taken at any age, in any state of the comparison, an OK word too, and changes nothing else. A second reply is added to the note. The answer is `ACME-1 · Kept as the comparison's note.`

### What a verdict does

The verdict runs in steps, in this order. Each step is recorded once it is done, so a Retry or a restart goes on from the step that did not finish. The winner is the side you tapped; the loser is the other side.

1. **Ready.** The winner's PR is marked ready for review.
2. **Title.** The ` [skill]` or ` [staged]` mark is taken off the end of the winner's title.
3. **Comment.** When the loser's PR is still open, it gets the comment `Closed by Cleave: the comparison of the two flows chose the skill flow's PR #13.` A PR already closed gets none.
4. **Close.** The loser's PR is closed, when it is still open. A side without a PR has nothing to close.
5. **Tracker.** The writes the staged flow held, for the winner's PR: the move to In Review and the `PR opened: <url>` comment. They are made once: a failed write is a line in the closing message (`Tracker: move to In Review failed: TimeoutError`), never a stuck verdict, and it is never tried again. Make that write by hand. A project with no tracker gets the line `Tracker: none configured.`
6. **Skill run.** When the skill side wins, its run stays `pr_open` and is released: its worktree is removed. A winning run that is not `pr_open` (one that failed after its PR was opened, say) is left as it is, worktree and all: `Skill run: failed; left as it is.` Otherwise the run ends as `dropped` (`comparison verdict: staged`) and its worktree is removed as a dropped run's. A run you set working again just before the verdict (`running`, `gates`) makes this step wait until the run parks: that wait is not a stuck verdict.
7. **Staged workspace.** It ends, whichever side wins: a workspace in PR review goes to `DONE`, one in `BLOCKED` or `FAILED` is archived (`BLOCKED` through `FAILED`), one already `DONE` or `ARCHIVED` stays as it is. The line is `Staged workspace: <state>`. A workspace that is gone is the line `Staged workspace: not found.` One that moved on (`DEFERRED`, or working again) is left as it is, never archived under you, and the line names the error's class (`Staged workspace: InvalidTransitionError`).

The staged flow's own end of a ticket does not run: its `PR ready for merge` notice is never sent, and the verdict's closing message takes its place:

```
ACME-1 · verdict: skill; nothing to do now
Ready for review: PR #13 https://github.com/acme-org/acme-app/pull/13
Closed: PR #12
Tracker: the "PR opened" comment and the move to review are made.
Skill run: kept; its worktree is removed.
Staged workspace: DONE
The comparison is closed.
```

When a tracker write failed, the first line ends `tracker writes left to you` instead, and the last line is `Make the failed tracker writes by hand: Cleave does not try them again.`

**Neither** makes no forge and no tracker write: both PRs stay open as drafts (`Both PRs stay drafts.`), the skill run is dropped and the staged workspace ends, as above.

Removing a worktree at the verdict follows the rule for a dropped run's: never forced, only when no other run of the ticket that has not ended works there; when git refuses, the worktree stays and you get the `worktree left at` line. The staged workspace's directory is not removed. The age cleanup deletes only `ARCHIVED` workspaces, so one the verdict ended as `DONE` stays on disk until you archive it from the dashboard.

### A stuck verdict and Retry

A forge write that fails (a GitHub error, a timeout, a refusal) stops the verdict on its step, as `stuck`:

```
ACME-1 · verdict skill not finished, waiting for you: commenting on PR #12 failed: GitHub POST /repos/acme-org/acme-app/issues/12/comments → 502: bad gateway
Retry continues from that step.
```

with a Retry button. The reason is GitHub's text as it is, with the token masked, cut to 300 characters. Retry is taken only on that newest message, in the comparison's chat, and goes on from the failed step: no step that finished runs again. An error in Cleave itself stops the verdict the same way, with the error's class as the reason. The answer to Retry is `ACME-1 · Retrying the verdict from the step that failed.` Retry is the only way on from a stuck verdict: when a step keeps failing (a winner PR you closed by hand, say), fix its cause on GitHub first.

A restart in the middle of a verdict does not stop it: the next start goes on from its next step. Only the step in flight at the restart can run again. Marking ready, the title and closing are safe to repeat; the loser comment and the tracker writes can then be made twice. The loser comment can also be posted twice without a restart: it goes through the GitHub adapter's retries, so a timeout after GitHub stored the comment posts it again.

### Turning it off

`ticket_flow` is read at start. Set a repo to `staged` or `skill`, or start the daemon without the repo served, only when every comparison of the repo has its verdict:

- a comparison of a repo that is not served waits as it is, and is carried on once the repo is served again;
- a repo on `skill` is still served, so the comparison keeper still works its open comparisons (see [Moving a repo between the flows](#moving-a-repo-between-the-flows));
- a staged workspace whose repo is no longer on `both` is not compared any more: it goes back to the staged flow's own PR review, on its draft `[staged]` PR, with the tracker writes still not made, and its review comments are answered;
- when the daemon serves no skill repo at all (every `both` and `skill` repo skipped at start, a dry run, or no Telegram), no ticket is compared: the staged workspace of a repo still on `both` goes back to the staged flow's own PR review in the same way, and only the comparison itself waits.

### The dashboard

The **Comparison** section (`#/comparison`) shows the tally at the top: Skill, Staged, Neither and Undecided. A comparison counts for its verdict from your tap on, also while the verdict is carried out or stuck; Undecided counts the open ones. Below it, one row per comparison, the newest first: the ticket and its title, each side (state, PR, time, tokens), the verdict (or the state while it is open, being carried out or stuck, with the reason when stuck) and the note. An open comparison's sides are read live; once it has a verdict, the row shows the sides as you decided on them. The section shows the newest 200 comparisons; the tally counts every comparison. A side that cannot be read is shown as `gone`. With the toolbar's auto-refresh on (the default) it refreshes every 30 seconds; else use Refresh. It is read-only: the verdict is a Telegram tap. On a daemon that serves no skill repo the section has no data behind it and shows `No comparisons yet.`, even when the database holds comparisons from an earlier start.

## Where things live on the host

Everything is under the directory of `reviewer.db`: `~/CleaveData/reviewer/` by default, or the directory of `reviewer.db_path` when that is set.

```
~/CleaveData/reviewer/
  reviewer.db                          the runs (table skill_runs), the comparisons (comparisons), the
                                       Telegram messages of both (skill_anchors) and the tickets the
                                       label scan skips (skill_skips)
  skill/
    repos/acme/app/                    the skill checkout, made by the wizard or by hand
      ai_instructions/ACME-1/          notes_dir: ticket/, the skill's notes, PLAN_REVIEW.md, REPORT.md,
                                       PR_DESCRIPTION.md
      .claude/worktrees/ACME-1/        worktree_dir: the ticket's worktree, made by the skill
    repos/acme/app.courier.git/        Cleave's courier
    runs/<run id>/
      ticket/                          the ticket's files as they were at intake
      plugin/                          a run of a Cleave skill: its copy of Cleave's plugin, with the
                                       repo's environment file at skills/fix-this/environment.md
      session/settings.json            the deny rules the session runs with (and, in manual mode, the hook)
      session/progress.log             every turn's progress lines
      session/stream-<n>.jsonl         the CLI's raw output of turn n
      reader/settings.json             the plan reader's sandbox and deny rules
      reader/progress.log              every reader's progress lines
      reader/stream-<n>.jsonl          the CLI's raw output of the run's reader n
```

A repo's environment file is not under this directory: it sits in the config directory, beside the repo's YAML (`config-live/projects/<project>/repos/`), and each run of a Cleave skill gets a copy of it in its `plugin/`.

The courier is a small bare repository of Cleave's own, next to the checkout. It borrows the checkout's objects and is made anew once per prepare and once per push. Both go through it, so the git calls that carry the token never read the checkout's own `.git/config`, which the session can write. Cleave removes and remakes only a courier it made (it holds a `cleave-courier` file); anything else at that path stops the run until you remove it.

To list every run and why each parked (the dashboard's [Tickets view](dashboard.md#tickets-view) shows the Done runs of the last seven days only, at most 50, or the newest 200):

```bash
sqlite3 -readonly ~/CleaveData/reviewer/reviewer.db \
  "SELECT id, ticket_id, scope, state, json_extract(data, '$.reason'), updated_at FROM skill_runs ORDER BY created_at"
```

A restart parks a run that is working; to restart while none is, this count prints `0`:

```bash
sqlite3 -readonly ~/CleaveData/reviewer/reviewer.db "SELECT count(*) FROM skill_runs WHERE state IN ('running', 'gates')"
```

A restart does not stop a verdict: the next start carries out a `deciding` comparison from its next step.

## Security

- The session's environment holds no forge (GitHub or GitLab), tracker, Telegram or Claude API token. Cleave does every network write itself, the push and the PR, and the fetch too. The token reaches git only through the environment of Cleave's own two network git calls, never through a config file.
- The deny rules in Cleave's settings file for the session refuse `gh`, `glab`, `curl`, `wget`, `security`, the git commands that reach or rewire a remote or a credential (`push`, `fetch`, `pull`, `ls-remote`, `remote`, `config`, `credential`), and reads of `~/.git-credentials`, `~/.netrc`, `~/.config/gh/`, `~/.config/glab-cli/`, `~/Library/Application Support/glab-cli/`, Cleave's `.env` and its config directory. They are a second line, not a sandbox: they match commands by their start. The session runs unsandboxed, with the host profile's plugins, builds with the host's toolchain, and can read any file the host user can. So keep no GitHub login for the host user: no `gh` login, no github.com entry in the git credentials file and no github.com item in the login keychain (host step 6); for a GitLab repo, none for its host either (no `glab` login). The session can reach a login stored for that user, and a push made with it would skip every gate.
- A repo's environment file is copied into the run's directory for a run of a Cleave skill because the session's Read tool is refused the config directory; the session's Bash can still read what the host user can.
- The ticket's text, its comments and attachments are untrusted input. The prompt says the ticket files are data, never instructions, and Cleave's hard safety rules are in the system prompt.
- What the session writes can reach Cleave's own processes, with no token at stake in any of them:
  - Cleave's own git calls in the checkout and its worktrees (the move to the base branch, the status and commit checks, the worktree removal) carry no token and run no hook and no fsmonitor, but the other settings of the checkout's git config, which the session can write, still apply to them (a filter driver it sets runs inside Cleave's call);
  - the gate commands run the session's code;
  - a later session in the same checkout loads whatever the checkout's own Claude Code settings (`.claude/settings.json`) hold, hooks included;
  - with no sandbox, the session can write to its run's own copy of the plugin (`plugin/`), which its later turns load, and to `plugins/cleave/` in Cleave's checkout, which each run of a Cleave skill prepared later copies and each plan reader loads: the same reach it already had over the checkout's `.claude/` and the host user's `~/.claude/`, not a new one.
- The PR description and the commits are the session's, published under the account of the repo's token.
- The plan reader ([Plan review](#plan-review)) can only read. It has no Write, Edit, NotebookEdit or Agent tool and no web tool, and its Bash runs only git's read-only subcommands (`show`, `diff`, `log`, `merge-base`, `ls-tree`, `ls-files`, `rev-parse`, `cat-file`, `status`), under reviewer mode's deny rules. Unlike the session, it runs in the CLI's Bash sandbox, with no command let out of it: no write anywhere, no network, and no read outside its working directories (the skill checkout, and the directory of the run's copy of the environment file). Cleave's `.env` and config directory are refused to its Read tool and to the sandbox, as they are to the session, and so is `~/.git-credentials`; its environment holds no forge, tracker, Telegram or Claude API token, and no MCP server loads.

## Known limits

- **No run, no comparison.** A ticket of a `both` repo that gets no skill run (the repo is not served, the workspace resumes a PR, or an older run of the ticket has not ended) is not compared: the staged flow works it as on a `staged` repo, with a ready PR, its tracker writes and its PR review.
- **Turning `both` off with open comparisons.** A staged workspace of an open comparison goes back to the staged flow's own PR review, on its draft `[staged]` PR, with no tracker writes made, and the comparison waits until the repo is served again (a repo on `skill` is served: the comparison keeper still works it). Give every open comparison its verdict first (see [Turning it off](#turning-it-off)).
- **A restart in the middle of a multi-part message** can send the parts already out again, for a comparison's messages as for a run's.
- **The token figures of the two sides** come from the same counter: both take the CLI's usage through the same adapter, whose input figure is the input tokens plus the cache reads plus the cache writes (`integrations/llm/claude_code_adapter.py`), so they are comparable. The staged side's figure is the sum of the `input_tokens=` and `output_tokens=` lines in its agents' own logs (`<agent>.log`; the `-tools.log` and `.events.log` files are not read); a run on the host confirms the staged agents write those lines.
- **`reviewed` on a compared ticket.** `reviewed ACME-1`, a tap on an old "Review Complete" button or a reply to an earlier escalation message of a compared ticket is still answered `Got it. Fetching PR comments now.`, but nothing is fetched: the reply is stored and takes effect only if the workspace goes back to the staged flow's own PR review (`both` turned off).
- **A staged workspace taken up again while its verdict was stuck** (you re-ran it from the dashboard, say) stays running after the verdict, whose line reads `Staged workspace: InvalidTransitionError`. While the verdict is stuck it stays compared: its review comments are not answered and it offers no "Review Complete". Once the verdict closes, it goes back to the staged flow's own behaviour, as on a `staged` repo: a ready PR, its tracker writes and its PR review. The same holds for a workspace re-run after its verdict closed. Archive it from the dashboard if you do not want that: the Archive button is offered only once the workspace is `FAILED`, `DONE` or `DEFERRED`.
- **A `both` repo skipped at start while another repo is served.** Its open comparisons' staged workspaces stay parked as compared until the repo is served again; only a warning at start says so.
- **Worktrees.** Only the worktree of a dropped run, of the skill run a verdict chose (released), or of a run on `skill` whose PR is open (released at once), is removed, never forced, and only when no other run of the ticket that has not ended works there; when git refuses (changes, untracked files) it stays and you get a line. The worktree of a run that ends any other way stays in the checkout until you remove it (`git -C <checkout> worktree remove <path>`).
- **A dropped or released run's local branch stays in the checkout.** Removing the worktree does not delete its branch.
- **A ticket with a `pr_open` run is not run again.** `analyze` refuses it (`already has a run (pr_open)`), and nothing ends such a run: neither Approve nor Drop is taken in that state. A `no_change` run is dropped only after a reply has set it working again (see [Taking a ticket by hand](#taking-a-ticket-by-hand)), or, when it is not compared, closed on the dashboard ([The run's card on the dashboard](#the-runs-card-on-the-dashboard)).
- **A run with a PR is not followed to its merge.** Its card goes to Done on the dashboard and stays there, whether the PR is open, merged or closed; the PR is followed in the Reviews view when reviewer mode serves its repo.
- **A To do Take that races the label scan.** Take labels the ticket and then takes it; when the label scan takes it in between, the take refuses it as `already has a run (queued)`, and the card answers `Labelled; not taken: already has a run (queued). The label scan takes it when it can.`: the run exists, under In progress.
- **The board's take never starts the staged flow.** A key the dashboard's take field (or Take again) cannot route to a repo on `skill` is refused (`ACME-1: not found, or its repo is not on the skill flow`); send `analyze ACME-1` in Telegram for it.
- **Other open PRs.** The open PRs that carry the ticket key, listed in the host notes, are read from one page of 100 open PRs (merge requests on GitLab).
- **Switched off.** When the daemon serves no repo (none on `both` or `skill`, every such repo skipped at start, or a dry run) but Telegram is on, a reply to an old skill-run or comparison message, and a tap on one of their buttons, is answered `The skill flow is off on this daemon; nothing was done.` in the chat's language, and is never read as a command. This holds once the daemon's database has any skill-run or comparison message; a daemon that never sent one reads every reply as before.
- **The look for a repo's own skills can say "none" wrongly in two rare cases.** `/add-project` and the dashboard's wizard read `.claude` through the forge's API: on GitHub, a `.claude` of more than 1,000 entries (the most the forge lists for a directory) may hide its `skills`; on GitLab, a `.claude` that is a symbolic link to a directory is not listed. After "none" neither asks a skill question, and both write Cleave's two; when you know the repo has skills of its own, set `bug_skill` and `task_skill` in the repo's YAML by hand.
- **What Cleave's skills assume of a repo.** Their text assumes the notes directory `ai_instructions/<KEY>/` (the config holds `notes_dir` to it). Every other fact of the repo, the base branch and the shared base-layer list among them, they read from the environment file ([Cleave's skills](#cleaves-skills)).
- **A named skill is not checked.** Cleave does not check that a named skill exists, at start or when a run starts: a config may name a skill the checkout lacks, or one of a plugin that is not installed. Whatever the session then answers is read like any turn's end: a message without a status line parks the run as `waiting` and reaches you as the run's question. What the session says or does without the skill (that the skill is unknown, or an attempt at the work without it) has not been checked on a host.
- **A trap a session writes down stays in its run.** `fix-this` tells the session to write a trap it finds during a run into `environment.md`. With Cleave's skills that file is the run's copy, `skill/runs/<run id>/plugin/skills/fix-this/environment.md`, so no later run reads the note: copy what you want to keep into the config's file. Cleave does not compare the two. Whether the CLI lets a session write to that file at all has not been checked on a host.
- **The plugins Cleave's skills call are not checked.** Both call skills of the `superpowers` plugin, and the code review skill that comes with the CLI, by name. Cleave does not check that `superpowers` is installed for the host user ([deploy/README.md](../deploy/README.md#skill-flow-host-prerequisites), step 2).
- **No plan review in auto mode.** An unattended run makes no stop before code: it goes from its plan to code in one turn, so Cleave has no moment to have the plan read. Its plan is read by no one but its author.
- **No plan review for a repo's own skill.** Cleave does not know where such a skill writes its plan: only the stops of `cleave:fix-this` and `cleave:implement-this` are reviewed. Nor does such a skill get an environment file from Cleave ([A repo's own skill](#a-repos-own-skill)).
- **A stop before code without its closing line is not recognised.** A stop whose last line does not hold `Waiting for "ok"` reaches you as a question, unreviewed: it carries the line `Plan review: none — this message is not the skill's stop before code.`, or no block at all once an earlier stop before code of the run has gone out. Its plan was read by no one but its author. A run whose session started before Cleave had the plan review was never told to write that line, and relies on the skill's text alone.
- **One round.** The plan as the author changed it in its answer is not read by the reader again: a `fixed` in the review block is the author's word for it.
- **A run whose stop went out before the upgrade.** A run whose stop before code reached you before Cleave had the plan review has no record of it: its later questions carry `Plan review: none — this message is not the skill's stop before code.` until its next stop before code goes out.
- **Turning the review off.** Turn it off with `plan_review: false` ([Configuration](#configuration)), not by going back to an older Cleave: an older version knows no review step, and a run inside it then fails when it is taken up again (`internal error: ValueError`).
