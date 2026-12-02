# The skills live in Cleave — Design

Project 2 of seven in [The skill flow replaces the staged flow](2026-12-01-skill-flow-replaces-staged-design.md).
Status: written 2026-12-02, approved by the operator on 2026-12-02.

## Decision (operator, 2026-12-02)

- The two skills the skill flow runs, `fix-this` and `implement-this`, live in the Cleave repo. Cleave works
  with its own copy; it no longer reads the copy a repo carries.
- Approach A below: the skills' text moves as it is, and a repo's environment file moves into its Cleave config.

## Intent

Today a repo can be worked by the skill flow only after someone has put three things inside it by hand: the two
skills committed in the repo, and an `environment.md` written into Cleave's skill checkout on the host (it is
git-ignored there, and both skills stop with `stopped: no-environment` without it). The skills are also half of
a contract whose other half is Cleave's code: the status line Cleave parses, the `unattended` argument its hook
refuses, the stops its prompts name. The two halves sit in two repositories and can change apart.

After this project a repo needs nothing of Cleave's inside it. The skills ship with Cleave, a repo's environment
file sits beside its YAML in the Cleave config, and the skill checkout holds only the repo's own files and what
its build needs.

## How it works today

- `skill_flow.bug_skill` and `task_skill` name a skill; the first prompt says ``Run this repo's skill `<name>`
  with the Skill tool`` (`orchestrator/skillflow/prompts.py`). The names are checked only for their shape
  (`plugin:skill` is already valid).
- The session's working directory is the skill checkout. The CLI finds the repo's skills in its
  `.claude/skills/`, and the plugins installed in the host user's `claude` profile.
- `fix-this` reads `environment.md` "in this skill's directory"; `implement-this` reads
  `../fix-this/environment.md`. On the live host that file is listed in `skill_flow.required_files`, so a run
  stops before its session when it is missing.
- Both skills call other skills by name: skills of the `superpowers` plugin (test-driven development, receiving
  code review, verification, writing plans) and the code review skill that comes with the CLI. On the live host
  `superpowers` is installed for the host user. No document names it as a prerequisite: `deploy/README.md` only
  says to install "the plugins that carry the repo's skills" and checks that the two configured names are listed.
- The session's Read tool is refused the Cleave config directory and `.env`: both are in `secret_paths`, and
  Cleave's settings file for the session carries a `Read` deny rule for each
  (`orchestrator/skillflow/session.py`). That binds the Read tool only: the session has no sandbox, and its Bash
  reads what the host user can (the live environment file has Gradle read an init script in the config
  directory). The skills read their environment file with the Read tool.
- A run's files are in `<runs_dir>/<run id>/`: `ticket/` (the fetched ticket) and `session/` (settings, logs).
  The session reads outside its working directory without `--add-dir`.

Checked on the host with a throwaway plugin and `claude -p` runs (CLI 2.1.332, the same flags Cleave passes): a
skill of a plugin loaded with `--plugin-dir` is called as `<plugin>:<skill>`; it reads a file in its own
directory, and one in a sibling skill's directory by `../`, both outside the working directory; a skill of the
same bare name in the repo's `.claude/skills/` stays callable by that bare name, and the two do not shadow each
other; a turn resumed with `--resume` and the same `--plugin-dir` calls a skill of the plugin that the session's
first turn never called; a plugin directory the CLI has not seen before loads without a prompt.

## Goals

1. Cleave's repo holds a plugin named `cleave` with the skills `fix-this` and `implement-this`.
2. A repo whose config names `cleave:fix-this` / `cleave:implement-this` is worked with Cleave's skills, and
   nothing of Cleave's has to exist inside the repo or its checkout for that.
3. A repo's environment file is a file of its Cleave config, named by the config, and reaches the skill at the
   place the skill already looks for it.
4. A config that names a repo's own skill (no `cleave:` prefix) behaves exactly as today.
5. A run keeps the skill text and the environment file it started with until it ends, across daemon restarts
   and Cleave upgrades.

## Non-goals

- Changing the method of either skill. Their text moves unchanged (plan review before the stop is project 3).
- Generating any part of the environment file from the config (approach B, a possible later step).
- Moving other host-only files of a checkout (`local.properties` and the like stay in `required_files`).
- Shipping or checking the plugins the skills depend on. They stay a documented host prerequisite.
- Removing the skills from any repo that carries them. That copy is its team's.

## Anti-goals

- The live repo's sessions getting a different skill text than they get today. `SKILL.md` of both skills is
  byte-identical to what the host runs on 2026-12-02; only the name the session calls and one line of the first
  prompt differ.
- Loosening the session's deny rules. The environment file is copied to the run's directory, where the Read
  tool reaches it; the rules for the config directory stay as they are.
- Anything a session writes reaching a later session. Today a session may edit the checkout's environment file
  (the skills say a trap found during a run goes there) and every later run reads the edit; after this work it
  edits its own run's copy, and nothing carries over.
- A repo's own `fix-this` being shadowed or called by mistake. The two are told apart by the prefix alone.
- A private name (company, repo, ticket key, tracker host, local path) reaching the public repo with the moved
  files.

## Approaches

- **A — move as is (chosen).** The skills' text is copied unchanged. The environment file is one file per repo
  in the Cleave config. At a run's start Cleave assembles the plugin in the run's directory (its skills plus that
  repo's environment file, placed where the skill reads it) and passes it with `--plugin-dir`. Lowest risk: the
  session reads the same text as today. Cost: for a new repo the operator still writes the whole environment
  file, including the facts about Cleave itself (no network, the ticket in files, Cleave pushes).
- **B — A, with the environment split.** Cleave writes the half about itself from the config; the operator
  writes only the repo's build facts. Shorter setup and no way for the Cleave facts to drift from the code, but
  the session reads a new text, which needs a real run on a ticket copy before it is deployed. It can be added
  later at the same assembly step without rework.
- **C — rewrite the skills for Cleave** (no trigger phrases, no "the user commits", one mode). A rewrite of the
  prompt that just won the comparison; changes of method belong to project 3.

The operator chose A.

## The plugin in the repo

```
plugins/cleave/
  .claude-plugin/plugin.json          name "cleave"
  skills/fix-this/SKILL.md
  skills/fix-this/environment.example.md
  skills/implement-this/SKILL.md
```

- Both `SKILL.md` files are copied from the skill checkout of the live host without any change (frontmatter
  included: the skills keep the names `fix-this` and `implement-this`; the prefix comes from the plugin).
  Neither holds a private name (checked).
- `environment.example.md` is written new: the live host's environment file with every private name replaced
  and every local path replaced by the fixtures' (`acme/app`, `ACME-1`, a neutral tracker host and package, a
  placeholder for a path on the host), written for a Cleave host. It is what an operator copies for a new repo.
  The repo's present example file names private hosts and is not copied.
- The skills' text assumes three things of a repo. They hold on the live repo and are known limits elsewhere:
  the notes directory is `ai_instructions/<KEY>/`; `implement-this` names the base branch as `develop` (ten times); both
  point at `.github/copilot-instructions.md` for the list of shared base-layer files.

## Configuration

```yaml
skill_flow:
  bug_skill: cleave:fix-this
  task_skill: cleave:implement-this
  environment_file: app.environment.md      # beside this YAML
```

- **A Cleave skill** is a `bug_skill` or `task_skill` value that starts with `cleave:`. The only two valid ones
  are `cleave:fix-this` and `cleave:implement-this`; another `cleave:` name is refused at load. One of the two
  fields may name a Cleave skill and the other a repo's own.
- **`environment_file`** (new, default empty): a path relative to the directory of the repo's YAML, without
  `..`, not absolute. Required when either skill is a Cleave skill; whenever it is set, the file must exist and
  be a regular file when the config is loaded. It may stay set while no Cleave skill is named: going back to a
  repo's own skills is then a change of the two names alone.
- With a Cleave skill, `notes_dir` must be `ai_instructions/{key}`: the skills' text writes there.
- Each refusal is a config error of the existing kind: it names the field and stops the daemon at start, as the
  other `skill_flow` errors do.
- The file is given to the session whole. The documentation says so: no secret in it.

## At a run's start

In the runner's `_prepare`, which runs before a run's session exists (and again when a run stopped there is
approved):

1. When the run's skill is a Cleave skill, assemble `<runs_dir>/<run id>/plugin/`: a copy of `plugins/cleave/`
   from Cleave's own checkout, and the repo's environment file copied to `skills/fix-this/environment.md` in it.
   An earlier assembly of the same run is replaced whole.
2. A missing environment file stops the run like the other prepare failures, with a reason that names the file
   by its config path; a copy that fails for another cause stops it with a reason of its own, so the operator is
   not sent to the wrong file. Approve prepares again.

The environment file's content is read here, at each run's start: an edit takes effect for the next run without
a restart. Its path comes from the loaded config, which changes only at a restart.

**The run's stored skill decides, not the config of the moment.** A run's skill is chosen once, at intake, and
stored with it. A run stored with a Cleave skill is prepared with the plugin whatever the config names now; when
the loaded config has no `environment_file` for its repo any more, it stops at prepare with a reason that says
so, and the operator restores the field or drops the run. A run stored with a bare name is never given the
plugin.

**A trap the session writes down** (the skills end with "a trap discovered during a run goes into
environment.md") can land only in the run's copy, `<runs_dir>/<run id>/plugin/skills/fix-this/environment.md`,
and stays there. The operator copies what he wants to keep into the config's file. This is a known limit and is
documented; Cleave shows no diff of it. Whether the CLI lets a session write to that file has not been checked
on the host; either way no later run reads it.

## The session

- Every turn of a run whose skill is a Cleave skill gets `--plugin-dir <runs_dir>/<run id>/plugin` among the
  CLI's extra arguments, resumed turns included (each turn is a new CLI process). A run of a repo's own skill
  gets no such argument.
- The first prompt's first line says ``Run Cleave's skill `cleave:fix-this` with the Skill tool.`` for a Cleave
  skill and stays ``Run this repo's skill `<name>` …`` otherwise. Nothing else of the prompts changes.
- The hook that refuses `unattended` on a manual run matches the Skill call's input, whatever the skill's name:
  unchanged.
- A run stored before this work has a bare skill name and no plugin directory: it goes on as a run of the
  repo's own skill.
- The run's header in Telegram shows the skill's name as configured (`skill run (cleave:fix-this)`).

## What the operator sees

- Setting up a repo: write `<repo>.environment.md` beside the YAML (from the example), name it and the two
  Cleave skills in `skill_flow`. No file of Cleave's goes into the checkout; `required_files` lists only what the
  build needs.
- A config mistake is an error at start that names the field. A file that disappears later stops the next run
  before its session, with the file's name, and Approve retries.
- Changing a skill is a commit in Cleave. It reaches runs that start after the commit is in the daemon's
  checkout; runs under way keep their copy.

## Rollout on the live host

Each step at the operator's word.

1. Deploy. Nothing changes: the live config names the repo's own skills.
2. Copy the checkout's environment file to the config directory, name it and the two Cleave skills in the repo's
   YAML, drop the environment file from `required_files`, restart.
3. Watch the first run: its session calls `cleave:fix-this` (or `cleave:implement-this`), reads the environment
   file from the run's directory, and does not stop with `no-environment`.

The checkout's own environment file is left where it is: a run stored before step 2 has a bare skill name and
still reads it, and after step 2 `required_files` no longer checks for it.

Going back is the two skill names changed back and a restart; `environment_file` may stay. Runs stored with a
Cleave skill meanwhile finish with it.

## Tests

- Config: each refusal above with its message; the two valid Cleave names; a mixed pair; a config without a
  Cleave skill loads as today, with and without `environment_file`.
- Assembly: the assembled directory holds the plugin's files and the environment file at
  `skills/fix-this/environment.md`; a second prepare replaces it; a missing environment file stops the run with
  its name and leaves no half-made directory that a later turn would load; a run stored with a Cleave skill
  whose repo config has lost `environment_file` stops with its reason; a run stored with a bare name on a repo
  whose config now names Cleave skills gets no plugin.
- Session: a Cleave-skill run's turns carry `--plugin-dir` with the run's directory, first and resumed; a
  repo-skill run's turns carry none.
- Prompt: the first line for a Cleave skill and for a repo's own.
- The live check is rollout step 3; the mechanism itself was checked on the host (above).

## Documentation

- `docs/skill-flow.md`: the configuration table and example, where things live on the host, known limits (the
  three assumptions of the skills' text, the trap note above). Its security section keeps saying what is true:
  the session can read any file the host user can; the environment file is copied because the Read tool is
  refused the config directory.
- `deploy/README.md`: the checkout needs no environment file. A new prerequisite, written for the first time:
  the `superpowers` plugin installed for the host user when a repo uses Cleave's skills (the code review skill
  comes with the CLI). The step that lists the callable skills is reworded for Cleave's skills: it shows
  `cleave:…` only when the command is given `--plugin-dir` with Cleave's plugin.
- The example repo config.

## Left to the builder

- Where the code that assembles the plugin lives, and how the runner learns the plugin's source directory and
  the environment file's absolute path (the loader may resolve the path once).
- The exact wording of the new config errors and stop reasons, in the style of their neighbours.
- Whether `environment.example.md` is also linked from the example repo config or only from the docs.
