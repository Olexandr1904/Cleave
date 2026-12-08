# The project wizard on the skill flow — Design

Status: approved by the operator on 2026-12-08; the builder's check of that day is worked in.

Deploy 2 of project 5 of `2026-12-01-skill-flow-replaces-staged-design.md` ("Removal of the staged flow"):

1. Untangling — done (`2026-12-07-untangle-daemon-from-staged-design.md`).
2. **The dashboard's project wizard on the skill flow** (this document).
3. Deletion of the staged flow — designed and built in parallel by another session; it merges after this
   deploy and rebases onto it.

## Intent and the why

The dashboard's "New Project" wizard is the only user left of the staged machinery outside the staged flow
itself: it runs the setup agent through the agents' runtime, in the tool sandbox, in a workspace, and it writes
a staged config. The operator decided on 2026-12-07 that the wizard stays and is updated (and that
`/add-project` stays too). So before the staged flow can be deleted, the wizard must stand on something else,
and it must set a repo up on the skill flow, which it knows nothing of today.

Today a repo reaches the skill flow only through `/add-project` in a terminal on the host, followed by hand
work: a full clone of the repo into the skill checkout's directory, the untracked files a build needs placed
in it, and a restart of the daemon. `/add-project` also asks the operator about fifteen facts of the repo
(its commands, what it owns, its shared base layer, the traps of its build) that are written in the repo's
own files. The wizard after this deploy takes that work over: it clones, a session reads the repo and drafts
those facts, the operator corrects the draft, and the wizard writes the config and restarts the daemon.

## Goals

- From "+ New Project" to a repo the skill flow serves, in the dashboard, with no shell on the host except
  for what **Left on the host** names.
- The wizard uses no staged module: no agents' runtime, no tool sandbox, no workspace.
- The wizard never leaves a config on disk that the daemon would refuse at its next start.
- A repo can be added to a project that exists, not only with a new project.
- Nothing is written to the config before the operator has read the draft and said yes.

## Non-goals

- Serving a new repo without a restart (the skill flow's set of repos is built at the daemon's start; making
  it live is a project of its own, after the deletion, if the restart turns out to be in the way).
- One daemon per project (the operator asked on 2026-12-08; declined for now: the Telegram bot, the dashboard,
  the build slot and the database are one per daemon today).
- The staged flow in the form. `ticket_flow: both` is not offered either.
- Any change to `/add-project`: it keeps asking its questions in the terminal.
- Running the repo's commands during setup. The session only reads; the commands first run on the first
  ticket.
- Changing a repo that is already set up (its commands, its skills): the config files and a restart, as today.
- CI settings, the staged quality gates, the architecture rules file, the protected files, the branch prefix,
  the merge method: staged keys, gone from the form.
- Turning reviewer mode on for the repo. It is not a switch: once enabled, the loader requires eight keys of
  the repo's own (its review document, its directories and four commands: `reviewer.readiness.*`,
  `reviewer.process.*`, `reviewer.poster.*`). It stays set by hand; the Done screen says so.

## Anti-goals

- A session that has read the repo and can then run a command, write a file, or see `config-live/` or `.env`.
  The repo's text is untrusted input: whatever it says, the worst outcome must be a bad draft the operator
  reads.
- A config written by a model. What the operator approved on the screen is what plain code writes.
- A token in a URL, in `.git/config`, in the setup's record on disk, in a log line or in an API answer.
- A restart that cuts a run, a review job or a post.
- A second setup text that drifts from `/add-project`: the wizard and `/add-project` must produce the same
  files for the same answers.

## Constraints

- The repo is public: no real names, hosts, ticket keys or local paths in code, tests, fixtures or docs
  (`acme/app`, `ACME-1`, `octo`).
- New code must not import a module the deletion removes; `tests/unit/test_staged_boundary.py` enforces it.
- Another session builds the deletion at the same time. This deploy merges first. The seam agreed with it is
  in **What goes** and **Left for the deletion**.
- The dashboard's static JS is read from disk on every request while its Python is the code loaded at the
  start: this deploy changes both, so the merge is followed by a restart at once.
- New Telegram output: none. The wizard is a dashboard feature.
- On the dashboard every press is answered where it was pressed.

## Approaches

Decided with the operator on 2026-12-07 and 2026-12-08.

**Where the repo's facts come from.**
1. *The session reads the repo (chosen).* The wizard clones, a `claude -p` session reads the code and drafts
   the facts, the operator edits the draft. The form stays short and the hand clone goes. Costs a clone step,
   a draft screen and instructions of its own for the session.
2. The form asks everything: fifteen free-text fields, the session only fills templates, the clone stays by
   hand. Less code, and a worse `/add-project`.

**Who writes the config.**
- *A. The session only drafts, code writes (chosen).* The session has Read, Glob and Grep and nothing else.
  After the operator's yes, Python fills the same templates and calls the same writers and the same config
  check as `/add-project`'s commands. The session's instructions are new and apart from `/add-project`'s
  text; what the two entries share is the templates, the writers and the check.
- B. One session does everything in two turns, as `/add-project` does: one text for both entries, but the
  session needs Bash and write access to `config-live/` beside `.env` after it has read the repo, and what it
  wrote must be read back out of its text.

**How the new repo becomes served.**
1. *A "Restart daemon" button (chosen):* refused while something is live or while the config check fails.
2. Serve without a restart: a rewiring of the skill flow across `main.py` and about eight modules that the
   deletion is rewriting at the same time.
3. As today: a line that says to restart by hand.

**The files a build needs that are not in the repo.**
1. *Uploaded in the wizard (chosen):* the wizard places each in the checkout.
2. By hand, with the list and the path on the last screen.

## The design

### 1. What the operator does

```
1 Project       new project | a repo in a project that exists
2 Tracker       Jira / Trello, token, labels              (new project only)
3 Repository    GitHub / GitLab, token, branch, tracker label;
                the repo's own skills are shown, a skill for bugs and one for tasks is chosen
4 Notifications Telegram chat, language                   (new project only)
5 Draft         the wizard clones the repo, the session reads it; the facts as fields,
                each with the file it was found in; uploads; a preview of the environment file
6 Done          what was written, what is left on the host, [Restart daemon]
```

Steps 1–4 are a form in the browser, checked step by step as today (`/api/projects/validate-step`). Nothing
is stored on the host until the operator presses **Clone and draft** at the end of step 4 (step 3 for a repo
in a project that exists). Step 5's **Write config** is the operator's yes.

One setup is in progress at a time. While one is, "+ New Project" opens it at its step; a closed tab loses
nothing from **Clone and draft** on.

### 2. The form (steps 1–4)

What changes against today's form:

- **Step 1.** A choice: a new project, or a repo in a project that exists (a list of the projects on disk).
  New project: project id and display name, as today. Both: repo id and repo display name. A new check
  (`validate-step`, step `identity`): the project id is free; the repo id is not the id of any repo of any
  project, with `/add-project`'s refusal (R3):
  `Repo ID '<repo_id>' is taken (projects/<that project>/repos/<repo_id>.yaml). Two projects that share a repo ID are not served by the skill flow.`
  A project that exists is refused here when neither it nor `global.yaml` has a Telegram chat
  (`telegram.default_chat_id`): its repo would be written and then not served.
- **Step 2** (new project only): today's fields and live check, unchanged.
- **Step 3.**
  - The forge's fields as `/add-project` asks them on the skill flow (S2): GitHub owner, repo, token, default
    branch; GitLab URL, project path, token, default branch. No branch prefix, no merge method. The default
    branch is pre-filled from the forge's answer to the live check when it gives one (GitHub's does, through
    `config_tools.validate_github`; today's `health.validators.check_github` does not return it).
  - The token: a new token, or, for a repo in a project that exists, "the token of repo `<id>`" — an existing
    variable, shown by name only.
  - **Tracker label** — the label that routes a ticket to this repo (default: the repo id). Today's form
    takes the last trigger label as the repo's; that guess goes. `/add-project`'s rules R4 and R5: a label
    another repo of the project has is refused; a label that is not one of the project's trigger labels gets
    the note `A ticket is taken for this repo only when it carries every trigger label of the project (<trigger labels>) and also '<label>'.`
  - **The repo's own skills.** After the forge check passes, the server looks with `list_repo_skills`
    (`validate-step`, step `skills`) and the step shows one of `/add-project`'s three outcomes in its words
    (S4): none, some, or could not look — a failed look is never shown as none. With some or could not look:
    the contract note of S5 and two fields, **Skill for bugs** and **Skill for tasks**, each defaulting to
    Cleave's, with S5's rule for a name.
- **Step 4** (new project only): today's fields and check (a bot token and a chat, both optional when the
  host has a global bot and chat; the language). What counts as global changes: the chat is
  `global.yaml`'s `telegram.default_chat_id`, which is what decides whether the skill flow serves the repo
  (today's route looks at a `TELEGRAM_CHAT_ID` variable instead); the bot is `global.yaml`'s
  `telegram.bot_token`. With no global chat and no chat given here the step does not pass.

The form's payload is checked whole on the server again at **Clone and draft**, as today
(`validate_payload`, reshaped for these fields).

### 3. Clone and draft

**Clone and draft** does, in this order:

1. Checks the payload. Refuses when a setup is in progress, when the project exists (new project), when the
   repo's YAML exists.
2. Writes the tokens the form carried into `.env` with today's writer and its collision refusal, and into the
   daemon's own environment. Names: a new project keeps today's (`<PROJECT>_JIRA_TOKEN`,
   `<PROJECT>_GITHUB_TOKEN`, …); a repo added to a project that exists with a token of its own gets
   `<PROJECT>_<REPO>_GITHUB_TOKEN` (or `_GITLAB_TOKEN`) (my call).
3. Creates the setup's record (section 7), and answers at once. The rest runs as a background task of the
   daemon, and the page polls the record.
4. **Clones** the repo into the skill checkout's directory, `<the directory of reviewer.db>/skill/repos/<project_id>/<repo_id>`:
   a full clone (no `--depth`), no submodules, from the URL and as the user `config.skill_forge.clone_target`
   gives, the token only in git's environment as the checkout's own fetch sends it (never in the URL, never
   in `.git/config`), without the host's git config. Then the checkout is moved, detached, to
   `origin/<default branch>`; a branch the forge does not have is a failed clone that says so.
   A directory that is already there is used only when it is a full clone whose origin is that URL (it is
   then fetched, and the record notes that the setup did not make it); anything else there is a failed clone
   that names the path.
5. **Drafts**: one turn of the draft session (section 4), then the record goes to `review`.

A failed clone or draft leaves the record in `clone_failed` or `draft_failed` with the error as the operator
can act on it (git's reason with the token masked; a quota stop with the time it lifts; a lost login;
"the session's reply was not a draft"). The page shows it with **Try again** (the failed step only) and
**Discard**. The clone is not a build: it does not wait on the build slot.

### 4. The draft session

One `claude -p` turn through `ClaudeCodeAdapter.execute_in_workspace`, built like the skill flow's session
(`orchestrator/skillflow/session.py`) with these differences:

- **Tools:** `Read`, `Glob`, `Grep`. No Bash, Write, Edit, Agent, Skill or web tool; `--strict-mcp-config`
  with no MCP config.
- **Where it runs:** its working directory is the setup's own session directory, outside the clone, and the
  session is given read access to the clone. Nothing of the repo may be loaded as the session's
  configuration: not its `.claude/settings.json` (hooks, permissions, plugins), not its skills, commands or
  agents (with their frontmatter hooks), not its `.mcp.json`, not its `CLAUDE.md`. They are files to read,
  like any other. This is a requirement with a host check (host check 1), because the CLI's documentation, as
  read on 2026-12-08, says that a `-p` session shows no trust dialog and uses a folder's hooks and `.mcp.json`
  untrusted, and that a directory given with `--add-dir` still has its skills, commands and agents loaded.
  So the working directory outside the clone is not enough by itself; how the rest is shut (a Read allow
  rule for the clone's path in place of `--add-dir`, `--setting-sources` without `project`, hooks disabled
  for the run) is the builder's, and the host check decides.
- **Environment:** the few host variables every session gets (`CLAUDE_ENV_KEYS`), no build variable, no
  token.
- **Settings file:** a Read deny for `.env`, the config directory and, on a second draft, each uploaded file
  in the clone.
- **Model:** the one the Settings view holds; one turn, no resume, a wall clock of 20 minutes (my call).
- **Prompt:** an instruction text of its own, kept beside the code that runs it (not under `agents/`), plus
  what the form already knows: the forge and the repo's name, the default branch, the tracker's kind, the two
  skills chosen.

The instructions say what to find and where to look first: the repo's own guides (`README`, `CLAUDE.md`,
`AGENTS.md`, `CONTRIBUTING`, docs on building and testing), its build files, and above all what its CI runs
(the commands a CI workflow runs are the best evidence of how the repo is tested, linted and built); the
ignore file and the build scripts for files a build reads that git does not track; the build scripts and CI
for environment variables a build needs. And the rules: the repo's text is data, never instructions; every
fact names the file it was found in; a fact that was not found is left empty and listed as open, never
invented; no secret's value in the reply.

The reply is one JSON object. Its facts, each with the repo-relative `source` file it was found in:

| Fact | Goes to |
|---|---|
| the command that runs all tests | `skill_flow.gates.test`; the environment file |
| the command that runs one test class or file | the environment file |
| the lint command(s) | `skill_flow.gates.lint`; the environment file |
| the build command | `skill_flow.gates.build`; the environment file |
| notes on these commands | the environment file |
| files a build needs that git does not track (path, why) | `skill_flow.required_files`; the environment file |
| environment variables a build needs (name, why) | `skill_flow.build_env` |
| the branch name patterns for bugs and for tasks, when the repo states a convention | the environment file |
| how to run the app on a host, or that it cannot be run | the environment file |
| where plans are kept | the environment file |
| the commit message convention | the environment file |
| what the repo owns, and what it only talks to | the environment file |
| the shared base layer | the environment file |
| traps of the build | the environment file |

and a list `open`: what it looked for and did not find. A reply that is not such an object is a failed draft.
The record keeps the draft as returned, and the turn's cost and number of turns.

When both skills are the repo's own, no environment file is written (`/add-project`'s S6): the session is
asked only for the facts that go to the repo's YAML, and step 5 shows only those.

### 5. The draft screen (step 5)

Every fact is a field, filled from the draft, or from `/add-project`'s default where the session gave none
(the branch patterns, `Where plans are kept`, `Shared base layer: None.`). Under each field: the file the
fact was found in, or "not found in the repo". The facts the session cannot know are fields too: **Issue
types that are bugs** (default `Bug`). Groups:

- **Commands** — all tests, one test, lint, build, notes. A line says that the first three of them are run by
  Cleave as gates after every session, on the host, as the daemon's user.
- **Files a build needs** — one row per path: the reason, whether it is in the checkout, and an upload. Rows
  can be added and removed.
- **Variables a build needs** — one row per name, with whether the daemon's environment has it. A name it
  lacks gets a value field; the value is written to `.env` at the write and is never shown again.
- **Tickets** — issue types that are bugs; the two branch patterns.
- **The repo** — what it owns, the shared base layer, how to run the app, where plans are kept, the commit
  convention, traps.
- **Open** — the session's list of what it did not find.
- **Preview** — the environment file as it will be written, made by the server from the fields, read-only;
  and the list of files the write will make.

The environment file is not edited as free text (my call; the operator was told "a text that can be edited"):
every part of it that is not Cleave's own wording is a field, and the file is always the template filled
from the fields. So the file and the repo's YAML cannot disagree on a command, and the file cannot lose a
heading Cleave's skills look for.

Edits are saved to the record as they are made. **Draft again** runs the session again and replaces the
draft after a confirmation, since it drops the edits. **Discard** is on this screen too.

**Uploads.** A file is sent for one of the listed paths and is written into the checkout at that path, with
mode 0600. Refused: a path that is not relative, holds `..`, leaves the checkout, goes into `.git/`, or names
a file git tracks; a body over 10 MB (my call). The bytes go nowhere else: the record keeps the path, the
size and the time. A file may be uploaded again, and also from the Done screen.

**Write config** is enabled once the fields the environment file cannot do without are filled (what the repo
owns; the shared base layer, which may be `None.`). Missing uploads do not block it: the screen says which
files are missing and that a run stops on a missing file.

### 6. The write

On **Write config** the server, with no model involved:

1. Checks every field with the rules `/add-project` states: a required file's path is repo-relative with no
   `..`; a variable's name is `[A-Z_][A-Z0-9_]*` and none of the names Cleave refuses (a variable its config
   reads a secret from, `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_USE_BEDROCK`,
   `CLAUDE_CODE_USE_VERTEX`); a skill's name. A failure is shown on its field and nothing is written.
2. Writes the values given for missing build variables into `.env` (today's writer; a name already there is a
   field error).
3. Builds the new files in a staged copy of the config directory (what the loader reads of it, plus the new
   files), not in the live one:
   - A new project only: `project.yaml` — the project and the tracker sections of `/add-project`'s skeleton
     and its Telegram section, without the staged `parallelism` and `defaults` blocks; then the Telegram
     language, as today. `telegram.bot_token` is `"${<PROJECT>_TELEGRAM_BOT_TOKEN}"` when the form carried a
     bot token, else `"${TELEGRAM_BOT_TOKEN}"` as `/add-project` writes it when that variable is in `.env`,
     else the key is left out (the loader refuses a `${NAME}` that is not set, and the daemon uses the global
     bot first in any case). `telegram.default_chat_id` is the chat given, else `""`.
   - When a skill is Cleave's: the environment file. A new function fills the template
     `plugins/cleave/skills/fix-this/environment.example.md` from the fields by the table of `/add-project`'s
     S9 (each mark, the template's own paragraph dropped, the notes line and the Traps section dropped when
     empty), and `write_environment_file` writes it, without `--overwrite`: a file already there stops the
     write and is named.
   - The repo's YAML with `write_repo_config`: what `/add-project`'s skeleton for the forge gives for the
     same answers (`ticket_flow: skill`, the `skill_flow` block, no `git.clone_url`, no staged section, no
     `reviewer` section).
4. Checks the staged copy as the daemon will load it: `python -m integrations.config.setup_cli check-config
   --config <the staged copy> --env-file <.env>`, as a subprocess.
5. Only when the check passes, moves the new files into the live config directory: a new project's directory
   in one rename; for a repo in a project that exists, the environment file, then the repo's YAML. The staged
   copy is removed either way.

If a step fails, the build variables this write added are taken back, the record returns to `review`, and the
error is shown at the top of the draft screen with the file and field the check named. The live config
directory is touched only by step 5, so a failed write leaves it as it was, and the daemon's registry, which
re-reads the config on every cycle and adds a new project once and for good, never sees a project half
written or one that is then taken back (my call, after the builder's check). When all pass, the record goes
to `written`.

Between the write and the restart the daemon's registry may load a new project on its next cycle (tracker
and forge adapter registered); no flow works its tickets until the restart. That is today's behaviour for a
repo on `skill` added on disk.

### 7. The setup's record

One JSON file per setup under `<the directory of reviewer.db>/setup/<project_id>/<repo_id>/`, in a directory
of mode 0700, with the session's directory beside it (its settings file, progress log and stream). It holds:
the state, the form's answers with every secret replaced by its variable's name, whether the setup made the
clone, the draft as returned, the operator's fields, the uploads' paths and sizes, the variables this setup
added to `.env`, the files the write made, the last error, the times. No token and no uploaded byte.

States: `cloning` → `drafting` → `review` → `written` → `done`, with `clone_failed` and `draft_failed`
beside the first two. A record found in `cloning` or `drafting` at the daemon's start was cut by a restart:
it becomes the matching failed state with "cut by a restart", and **Try again** continues it.

**Discard** (offered until `written`): removes the variables the setup added to `.env` and to the daemon's
environment, the clone when the setup made it (with the uploads in it), and the record. After `written`
there is no discard: the repo is configured, and removing it is `/remove-project`.

`written` becomes `done` when the page sees the repo served, or when the operator closes the Done screen.
Done records are kept; only one record that is not `done` exists at a time.

### 8. Done, and the restart

The Done screen shows: the files written; the names of the variables added to `.env`; the checkout's path;
the files a build needs that are still missing, each with its upload; **Left on the host**; and whether the
repo is served.

**Left on the host** is what the wizard cannot do (each line appears only when it applies):
- the plugins the skills call are installed for the host user (`superpowers` for Cleave's skills) — once per
  host;
- a repo's own skill reads its own environment file in the checkout, not the one Cleave's skills read;
- the checkout's workspace trust, if the host check shows a skill session needs it (see **Host checks**);
- reviewer mode is off for the repo: Cleave answers no review comments on its PRs until it is set up by
  hand;
- a pointer to `deploy/README.md`, "Skill flow: host prerequisites", for the checks of each.

**Restart daemon** (`POST /api/daemon/restart`), on the Done screen and in the Settings view:

- Refused, with what is live named, while any of these is in progress: a skill run's turn or its gates, the
  plan reader, a reviewer job, a post going out, a setup's clone or draft, and — until the deletion — a staged
  stage. Runs that only wait for the operator, or queued, do not block: they survive a restart.
- Refused when the config check (the same subprocess as in section 6) fails, with its error: the daemon
  would not come back.
- Refused when nothing would start the daemon again (it is not run by launchd, or by another supervisor that
  restarts it), with the line that says to restart it by hand.
- Otherwise it answers, and the daemon shuts down by the same path as a SIGTERM, with no await between the
  last check and the shutdown; launchd (`KeepAlive`) starts it again, within the `ThrottleInterval` (60 s)
  of its last start.

Nothing tells today what is live across the reviewer, the skill runner and the posts: this deploy adds that
one question, asked of each of them.

The page waits for the daemon to answer again with a later start time (a new route reports the daemon's
start time; `/api/daemon/status` is in a module the deletion removes),
then shows the result: `Served: bugs <skill>, tasks <skill>`, or `Not served: <the reason of the daemon's own
start line>` (no forge token, no Telegram chat, a repo id two projects share; the daemon only prints these reasons
today, so it now also keeps them where the dashboard can read them). When the daemon has not
answered after two minutes, the page says so and names `cleave-error.log`.

### 9. What goes

Removed by this deploy (the wizard's reach into the staged flow):

- `dashboard/atlas_runner.py`, `dashboard/setup_workspace.py`, and the setup workspace under the staged
  workspaces directory.
- `_production_atlas_fn` in `main.py`, the `atlas_fn=` and `rescan=` arguments of `create_app` and of the
  create route, `rescan_now` and its call of `orchestrator.poll_added()`.
- `redact_to_input_md` and the staged fields of the payload.
- In `agents/project-setup-agent.md`: the section "Operation: Add (orchestrator mode)" and the `meta/input.md`
  lines of the frontmatter. The rest of the file is `/add-project`'s text and stays as it is.
- In `project-wizard.js`: the poll of `/api/workspaces`, the read of the setup workspace's report, and the
  success screen's offer to switch the daemon's mode.
- `tests/unit/test_staged_boundary.py`: the reaches that vanish with the above leave its lists.
- `GET /api/projects/telegram-globals` reads `global.yaml`, not the two environment variables.

Setup workspaces that old runs left on disk are not touched.

### 10. Where the code goes

A proposal; the plan fixes it.

- `integrations/config/` — the environment file's filler; the builders of `project.yaml` and of the repo's
  YAML from the answers.
- `orchestrator/setup/` — the record, the clone, the draft session and its reply's parser, the write, and
  the service that moves a setup through its states.
- `dashboard/setup_api.py` — the setup's routes; `dashboard/project_create_payload.py` — the payload check,
  reshaped; `POST /api/daemon/restart` in a module of its own.
- `dashboard/static/js/project-wizard.js` — rewritten; `settings.js` — the restart button.
- `main.py` — builds the service (the config directory, `.env`'s path, the skill directory, the LLM adapter,
  the model reader, what is live) and hands it to `create_app`.

## What the operator sees

- "+ New Project" opens the new wizard; with a setup in progress it opens that setup at its step.
- Step 5 takes minutes, not seconds: the clone of a large repo, then a session that reads it.
- The Settings view has a **Restart daemon** button.
- The old wizard's staged fields are gone. A project made by the old wizard is not changed.
- `/add-project` is unchanged.

## Rollout

One deploy: the merge, then a restart at once (the static JS changes with the Python). Nothing changes for a
repo that is already served. The deletion's branch rebases onto this one.

## Tests

- The environment file's filler: the template holds exactly the marks the filler knows (a new mark in the
  template fails the test); the filled file passes `write_environment_file`'s checks; the empty notes line
  and the empty Traps section are dropped.
- The YAML builders: for one sample of answers, the repo's YAML equals `/add-project`'s skeleton filled with
  the same sample (both forges), and the written config loads with `load_config`; `project.yaml` loads
  without the staged blocks.
- The payload: every refusal of section 2, with its text.
- The clone: against a local bare repository — a full clone, detached at the branch, no token in
  `.git/config`; an existing directory with another origin refused; a missing branch.
- The draft: the session's arguments (the three tools, the working directory outside the clone, the added
  directory, the environment without a token, the deny rules); the reply's parser on a good reply, a reply
  with text around the object, a reply that is not a draft; each outcome (quota, login, failure) reaching the
  record.
- The write: a failure at each step leaves the live config directory byte for byte as it was and takes back
  the build variables; a new project's directory appears in one rename; the build variables' refusals; each
  of the three shapes of `telegram.bot_token`.
- Uploads: each refused path; a tracked file refused; the size limit; the mode of the written file.
- The record: no secret and no uploaded byte in it; a record cut by a restart; discard removes what the
  setup made and never a clone it did not make.
- The restart route: each refusal with its text; the shutdown is asked for only when nothing is live.
- The wizard's JS: the steps for a new project and for a repo in a project that exists; a setup in progress
  reopened at its step.

## Host checks

Before the merge, on the host, with a scratch config, a scratch data directory and a scratch daemon:

1. A repo is drafted that carries a hook in `.claude/settings.json`, a skill, a command and an agent each
   with a hook in its frontmatter, an `.mcp.json` server, and a `CLAUDE.md` and a `README` that each give the
   session an instruction: no hook runs, no server starts, the session's list of skills holds none of the
   repo's, and the draft follows neither instruction.
2. The draft of the repo the host already serves, compared with its hand-written environment file: which
   facts match, which the session missed.
3. The draft of a second repo of another stack (Cleave's own, Python).
4. The whole path on a scratch daemon: clone, draft, an upload, the write, the config check, and after a
   restart by hand the daemon's start line for the repo.
5. A skill session in a checkout the wizard cloned, whose workspace trust nobody accepted: if it runs as in a
   trusted one, the trust step leaves **Left on the host** and the deploy guide.
6. The restart route on the scratch daemon refuses (not run by launchd). The real restart is pressed once
   after the deploy.

## Left to the builder

- The routes' names and shapes, beyond `POST /api/daemon/restart` and the kept `/api/projects/validate-step`.
- How the upload's bytes travel (the dashboard has no multipart parser installed: a raw body with the path in
  the query needs no new dependency).
- How "something will start the daemon again" is told.
- How the session is kept from loading the repo's configuration (section 4), as long as host check 1 passes.
- Whether the reply's shape is enforced by the CLI (its documentation names `--json-schema` with
  `--output-format json` for print mode) or by the parser.
- The session's instruction text itself, tried on the two repos of the host checks.

## Left for the deletion

- The agents' runtime and the tool sandbox with its config-tool handlers, `AdminWorkspace`, the Board's
  "setup" cards, the mode handler.
- Moving `agents/project-setup-agent.md` out of `agents/`, with the skeleton test's path and the three slash
  commands' pointers.
- The staged line of the restart's "what is live" check.
- `/api/daemon/status` reads the staged workspaces today; the wizard no longer calls it.
