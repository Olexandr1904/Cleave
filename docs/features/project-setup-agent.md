# Feature: Project Setup Agent (Atlas)

**Status:** Implemented
**Created:** 2026-04-08
**Updated:** 2026-12-08 (the dashboard's wizard runs without the agent)
**Author:** Oleksandr Brazhenko

## Description

A BMAD-style agent (`project-setup-agent`, codename Atlas) that onboards new projects into the Cleave pipeline through guided conversational setup. Atlas collects project details (Jira, VCS, CI/CD, quality gates, Telegram), validates credentials against live APIs, and writes the YAML config files to `config-live/`. The agent supports three operations: **add**, **list**, and **remove**.

## The skill flow in `/add-project`

The Add flow of `/add-project` (`.claude/project-setup-agent.md`, `.claude/commands/add-project.md`) sets a repo up on the [skill flow](../skill-flow.md), the only flow since 2026-12-08:

- **One more repo.** For a project id that exists, a fourth choice beside overwrite, another id and abort: add a repo to it. That path asks no tracker questions and writes no `project.yaml`. It refuses, before any other question, a repo id that this or any other project already has, and a tracker label another repo of the project routes by; when the label is not one of the project's trigger labels, it says what a ticket must then carry to be taken.
- **The skill path.** It looks for the repo's own skills (below) and says what it found before any question about skills: with none, `The repo has no skills of its own (.claude/skills/ on <branch>). Cleave's skills will be used: cleave:fix-this for bugs, cleave:implement-this for tasks.`; with some, their names; when it could not look, the reason, and never that there are none. With some, or after a failed look, it asks the skill for bugs and for tasks, Cleave's as the default, and says that a repo's own skill gets no plan review. It asks the repo's facts once, shows the summary and, on the operator's yes, writes `project.yaml` (a new project only), the environment file when a skill is Cleave's (filled from the plugin's template), then the repo's YAML with its `skill_flow` section and both skills written out by name. It ends with what is left on the host: the checkout to clone, the files to place in it, the host steps of `deploy/README.md`, and a restart. On GitLab it asks the project's path (`group/app`) and writes no clone URL.
- **The two tools**, functions of `integrations/config/config_tools.py`, not registered in the tool sandbox:
  - `list_repo_skills(provider, token, *, branch, owner, repo, project_id, url)`: the sorted names of the directories under `.claude/skills/` that hold a `SKILL.md` at `branch`, read through the forge's API (GitHub, GitLab). An empty list only when the forge showed that the branch is there and holds no `.claude/skills`; every look that failed is `{"success": False, "error": …}`.
  - `write_environment_file(config_dir, project_id, repo_id, content, overwrite=False)`: writes `projects/<project_id>/repos/<repo_id>.environment.md`. It refuses a bad id, a text that lacks one of the two headings or still holds a `<<FILL:` mark, and a file already there; with `overwrite`, which the agent passes only after the operator's yes to that file by name, it first copies the old file to `<name>.bak-<YYYY-MM-DD>` beside it.
- **The command.** The slash command's session runs them as `python -m integrations.config.setup_cli list-repo-skills …` and `… write-environment-file …` (the command lines are in the module's docstring), each printing one JSON object. `list-repo-skills` takes the token from the process environment variable `--token-var` names, else from that one name in `--env-file` (default `.env`), and never prints it; it refuses a GitLab `--url` that is not `https` or that holds a user or a password, before any request. The session never reads `.env`: with the tokens only there, the look for the repo's skills works, but the tracker check of a new project can only be skipped, as there is no tracker command.
- **The check.** The write ends with `python -m integrations.config.setup_cli check-config --config config-live [--env-file .env]`: it loads the whole config with `config.config_loader.load_config`, as the daemon does at its start. The daemon under launchd sees the job's own few variables (`HOME`, `USER`, `PATH`, `LANG`, `TMPDIR`, `PYTHONUNBUFFERED`, `CLEAVE_STDERR_LEVEL`) and the env file, exported whole; so the command sets the env file's `NAME=value` pairs over the caller's environment, in its own process only and for the load alone, and a variable the config reads as `${NAME}` that the caller's shell has but the env file lacks (and the job does not set) is a failure before any load: `GITHUB_TOKEN is set in this shell but not in .env: the daemon will not see it`. It prints `{"success": true, "projects": <count>, "repos": <count>}` or `{"success": false, "error": …, "field": …, "file": …}` with the loader's words. A value the config reads through `${NAME}` is printed as `${NAME}`, also where the loader quotes it escaped; one shorter than four characters is not hidden. On a failure the agent says not to restart the daemon until it is fixed: a config the loader refuses stops the daemon at its next start, for every project.
- **Not tried on GitLab.** The GitLab side of the skill path and of `list_repo_skills` is covered by tests on fakes only: there was no GitLab repo to try it on.

The dashboard's **+ New organization** wizard does not run this agent: `/add-project` does. The wizard sets a repo up on the skill flow with code of its own (`orchestrator/setup/`): it clones the repo, a read-only session drafts the repo's facts, and plain code writes, for the same answers, the files `/add-project` writes, through the same writers and the same `check-config` ([docs/dashboard.md](../dashboard.md#-new-organization-wizard)), but for two things `/add-project` does not do: a new organization's forge goes into a `vcs` block of its `project.yaml`, so its repos' YAML (and that of a repo added to it on that forge) carries no token and no GitLab URL; and Jira's trigger labels may be left empty (`trigger_labels: []`, a label-free organization, whose repos' YAML has no `tracker_label`). `/add-project` is unchanged: it keeps writing each repo's own token and a repo label.

## Requirements

- FR1: Config tools module (`integrations/config/config_tools.py`) providing CRUD operations against `config-live/projects/`
- FR2: `resolve_env_var` parses `${VAR_NAME}` references and resolves them from `os.environ`, raising a clear error if unset
- FR3: `list_projects` scans `{config_dir}/projects/` for subdirectories containing `project.yaml` and returns id/name/repo_count/enabled for each (removed 2026-12-08 with the tool sandbox: the `/add-project` session reads and moves the files itself)
- FR4: `read_project_config` returns the parsed `project.yaml` plus all repo YAMLs keyed by repo id
- FR5: `write_project_config` creates `{config_dir}/projects/{project_id}/project.yaml`, validates ID with `PROJECT_ID_PATTERN`, writes YAML, and returns `{success, path}` (or `{success: False, error}` on bad YAML)
- FR5b: `write_repo_config` creates `{config_dir}/projects/{project_id}/repos/{repo_id}.yaml` with the same ID validation for both project_id and repo_id
- FR5c: `remove_project` backs up `{config_dir}/projects/{project_id}/` to `{config_dir}/.backups/{project_id}-{YYYYMMDD-HHMMSS}/` via `shutil.copytree` then removes the project dir; backup failure leaves the project intact (removed 2026-12-08 with the tool sandbox: the `/add-project` session reads and moves the files itself)
- FR6-future: write/remove/validation tools for project and repo configs (remove, credential validation)
- FR6: validate credentials against live APIs (Jira, GitHub, GitLab, Jenkins) before writing config
  - [x] `validate_jira`: hits `/rest/api/3/project/{key}` with Basic auth; returns project name or specific error
  - [x] `validate_github`: hits `https://api.github.com/repos/{owner}/{repo}` with Bearer token; returns full_name and default_branch
  - [x] `validate_gitlab`: hits `{url}/api/v4/projects/{project_id}` with Private-Token header; returns project name
  - [x] `validate_jenkins`: hits `{url}/job/{job_key}/api/json` with Basic auth; returns job displayName (removed 2026-12-08 with the tool sandbox: the `/add-project` session reads and moves the files itself)
- FR7: Config tools registered as sandboxed tools in `orchestrator/tool_sandbox.py` with handlers, allowlist entries, and Claude API tool definitions (the tool sandbox is removed with the staged flow, 2026-12-08) (removed 2026-12-08 with the tool sandbox: the `/add-project` session reads and moves the files itself)
  - [x] All 9 config tools added to `ALL_TOOLS` allowlist
  - [x] Handler methods `_tool_*` implemented for all 9 tools
  - [x] Tool definitions with `input_schema` / `required` added to `get_tool_definitions`
  - [x] Config tools bypass workspace path confinement (operate on `config_dir` directly — by design)
- FR8: Future: Atlas agent prompt file (`.claude/project-setup-agent.md`) with persona, tools, and interactive flow
- FR9: Future: add/list/remove operations invoked from CLI or orchestrator

## Technical Approach

- New `integrations/config/` subpackage with `config_tools.py` exposing pure functions over the config directory
- Env var resolution via regex `^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$`; plain strings pass through unchanged
- YAML I/O via PyYAML `safe_load`/`safe_dump`
- Config tools are stateless, take `config_dir` as a parameter, and raise `ValueError`/`FileNotFoundError` on invalid input
- Agent built on the existing BMAD-style agent system; tools are registered with the Claude adapter and dispatched via `tool_use`

## Dependencies

- PyYAML for YAML parsing
- Environment variables for secrets
- Existing agent system (persona/tools/constraints loader)
- Live API clients (Jira, GitHub, GitLab, Jenkins) for credential validation

## Acceptance Criteria

- [x] `resolve_env_var` resolves `${VAR}` from environment; raises on missing var; passes plain strings through
- [x] `list_projects` returns all projects with id/name/repo_count/enabled; handles missing/empty projects dir (removed 2026-12-08 with the tool sandbox: the `/add-project` session reads and moves the files itself)
- [x] `read_project_config` returns project + repos dict; raises `FileNotFoundError` on unknown project
- [x] `read_project_config` rejects `project_id` values outside `[a-zA-Z0-9_-]+` to prevent path traversal from LLM-supplied input
- [x] `resolve_env_var` delegates to `config.config_loader.resolve_env_vars` so embedded references (e.g. `"Bearer ${TOKEN}"`) resolve consistently with the rest of the codebase
- [x] `write_project_config` writes `project.yaml`; rejects invalid project_id; validates YAML in memory before writing (no corrupt files left on disk); returns success/error dict
- [x] `write_repo_config` writes `repos/{repo_id}.yaml`; rejects invalid project_id and repo_id; validates YAML in memory before writing; returns success/error dict
- [x] `remove_project` backs up project to `.backups/` before removal; backup failure leaves project intact; rejects invalid project_id via `PROJECT_ID_PATTERN` (removed 2026-12-08 with the tool sandbox: the `/add-project` session reads and moves the files itself)
- [x] Remove project with user confirmation (wired via Atlas Operation: Remove and `/remove-project` slash command)
- [x] Credential validation against live APIs for Jira, GitHub, GitLab, Jenkins
- [x] Config tools registered in tool sandbox (FR7; removed with the staged flow, 2026-12-08)
- [x] Atlas agent prompt file with add/list/remove flows
- [x] CLI / orchestrator entry point to launch the agent (Claude Code slash commands: `/add-project`, `/list-projects`, `/remove-project`)
- [x] `AdminWorkspace` type for non-ticket agent operations (removed with the staged flow, 2026-12-08)

## Change Log

| Date | Description |
|------|-------------|
| 2026-04-08 | Initial draft — seeded from design spec `2026-04-08-project-setup-agent-design.md`. Task 1 implemented: config tools module with `resolve_env_var`, `list_projects`, `read_project_config` |
| 2026-04-08 | Task 1 review fixes: path traversal validation in `read_project_config`, `resolve_env_var` now delegates to `config.config_loader.resolve_env_vars` (supports embedded refs), removed unused imports |
| 2026-04-09 | Task 2 implemented: `write_project_config` and `write_repo_config` with path-traversal validation (PROJECT_ID_PATTERN) for all ID inputs; 21 new tests (42 total) |
| 2026-04-09 | Task 2 review fix: changed write-then-validate to validate-then-write so invalid YAML leaves no corrupt files or orphan directories on disk; strengthened tests to assert no side-effects on bad YAML |
| 2026-04-09 | Task 3 implemented: `remove_project` with timestamped backup to `.backups/`, OSError guard (no removal if backup fails), and `PROJECT_ID_PATTERN` validation; 8 new tests (52 total) |
| 2026-04-09 | Task 3 review fix: `rmtree` failure now returns an error dict (preserves return contract); added tests for backup-failure and rmtree-failure guards; microsecond timestamp avoids second-level collisions |
| 2026-04-09 | Task 4 implemented: four async validation functions (validate_jira/github/gitlab/jenkins) using httpx; 11 new tests (64 total) |
| 2026-04-09 | Task 4 review fix: broadened `httpx.ConnectError` catches to `httpx.RequestError` (preserves return contract on read/write/protocol errors); URL-encode path segments (project_key, owner, repo, gitlab project_id, jenkins job_key) to prevent path injection; 5 new tests (69 total) |
| 2026-04-09 | Task 5 implemented: registered 9 config tools in orchestrator/tool_sandbox.py with handlers, tool definitions, and allowlist entries; new test file tests/unit/test_tool_sandbox_config.py |
| 2026-04-09 | Task 5 review fix: validator handlers now fast-fail with `ToolError` on missing required params (consistent with CRUD handlers); tightened test assertions (exact string match instead of `lower()` substring); added tests for validator missing-param and write-handler invalid-id paths (135 total) |
| 2026-04-09 | Task 6 implemented: `AdminWorkspace` and `AdminWorkspaceState` in `workspace/workspace.py` for non-ticket agent operations (no source/ dir, simple pending/in_progress/completed/failed lifecycle); 8 new tests |
| 2026-04-09 | Task 7 implemented: Atlas agent definition in `agents/project-setup-agent.md` (BMAD-style frontmatter + conversational add/list/remove flows); verified discoverable via `config.resource_registry` |
| 2026-04-09 | Task 8 implemented: Three Claude Code slash commands (`add-project`, `list-projects`, `remove-project`) in `.claude/commands/` — entry points that delegate to the Atlas agent prompt |
| 2026-04-09 | Task 9 verification: full unit suite 425/425 passing; agent registry discovers `project-setup-agent` with 9 tools; tool definitions complete (9/9); feature complete |
| 2026-04-09 | Example-update: replaced real deployment identifiers in the Atlas prompt's example project ID and display name with generic placeholders (part of repo public-release scrub) |
| 2026-04-15 | Task 13: added `validate_git_identity` to Atlas tool list; added "Mandatory health checks" and "Output contract" sections to agent prompt |
| 2026-04-15 | Task 10 implemented: Atlas orchestrator-mode flow in prompt; added new section "Operation: Add (orchestrator mode)" with non-interactive dashboard-driven setup; updated trigger_label references to trigger_labels (plural) in CLI-mode and YAML skeleton |
| 2026-04-15 | Task 10 follow-up: restored `{trigger_labels}` placeholder in project.yaml skeleton (was inadvertently hardcoded to `["ai-pipeline"]`) |
| 2026-04-15 | Task 23: production `_production_atlas_fn` wired in `main.py`; wraps `SetupWorkspace` in a `Workspace` shim and dispatches to `AgentRuntime.execute("project-setup-agent", ...)`. `create_app` now accepts `atlas_fn` as a direct kwarg. |
| 2026-12-04 | The skill flow in `/add-project`: one more repo in a project that exists, the flow question (`skill` default, or `staged`), the skill path; `list_repo_skills` and `write_environment_file` in `config_tools.py`, run through `integrations/config/setup_cli.py`; `check-config`, the last step of the write on both flows |
| 2026-12-05 | The id checks of `read_project_config`, `write_project_config`, `write_repo_config` and `remove_project` (and the New Project wizard's slug check in `dashboard/project_create_payload.py`) use `fullmatch`, so an id that ends with a line break is refused |
| 2026-12-08 | The dashboard's wizard runs without the agent; the section "Operation: Add (orchestrator mode)" and the `meta/input.md` input leave `agents/project-setup-agent.md`, and `_production_atlas_fn` leaves `main.py`. `/add-project` is unchanged |
| 2026-12-08 | The staged flow is deleted: `/add-project` sets every repo up on the skill flow; the tool sandbox's config-tool handlers and `AdminWorkspace` go with the staged flow |
| 2026-12-08 | The prompt moves to `.claude/project-setup-agent.md` (`agents/` leaves); its flow question, the staged path and its health checks go; `orchestrator/tool_sandbox.py`, `orchestrator/agent_runtime.py` and `config/resource_registry.py` are deleted, and with them `config_tools`' `list_projects`, `remove_project` and `validate_jenkins`: the prompt lists and removes projects by reading and moving the files |
