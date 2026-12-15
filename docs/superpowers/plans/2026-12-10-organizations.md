# Organizations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Cleave project becomes an "organization": forge and CI credentials given once in `project.yaml`, an
optional label-free mode for Jira, and a dashboard tree (All → organizations → repos) that filters the Tickets and
Reviews tabs.

**Architecture:** No new config level. `project.yaml` gains optional `vcs`/`ci` blocks the loader merges under each
repo's own, so every consumer sees a merged `RepoConfig`. Label-free is read by one helper
(`orchestrator/skillflow/labelfree.py`) that the label scan, the To do column and `ManualTake` consult. The tree is a
pure JS module (`tree.js`) fed by one new read-only route, `GET /api/tree`.

**Tech Stack:** Python 3.10+ (Starlette, aiosqlite, pytest, pytest-asyncio), vanilla ES modules tested with
`node --test`.

**Spec:** `docs/superpowers/specs/2026-12-10-organizations-design.md` — read it before any task; this plan argues from
it and does not repeat its reasons.

## Global Constraints

- Every existing `config-live/` loads into the same config; a labelled project takes, labels and routes tickets
  exactly as today. These are regression tests, written first in their tasks.
- A label-free organization: Jira tracker and `tracker.jira.trigger_labels` explicitly `[]`. An absent key still loads
  as `["ai-pipeline"]`. `is_label_free` is the only reader of the loaded signal.
- Cleave never writes a label to a ticket of a label-free organization, by any path.
- A token goes only to the host it is configured for.
- Secrets stay in `.env`, referenced as `${NAME}`; nothing writes a token into YAML.
- YAML keys, API fields, scopes (`project/repo`) and hashes keep `project`; only dashboard text and docs say
  "organization".
- Every new config rule is a `ConfigError` naming the file and the field.
- Not in scope: Jenkins integration, per-organization model, Trello label-free, migrating existing projects,
  `/add-project`.
- Repo rules (`CONTRIBUTING.md`): a change under `orchestrator/`, `integrations/` or `main.py` updates a doc in
  `docs/features/` and `docs/features/index.md`. All repo content in English.
- Operator's git rules: no commit and no push unless the operator asks in that message; no per-task commits (group
  logical commits at the end); no AI attribution trailer in commit messages; never `git reset/rebase/clean/restore`.

## Review Focus

1. **Jira URL spelling.** `https://Initech.atlassian.net/` (case, trailing slash) must still match
   `https://initech.atlassian.net` when deciding a ticket's organization — test in Task 2 (`jira_host`).
2. **Lower-case keys from Telegram.** `analyze shop-12` must be owned by the organization with `project_key: SHOP` —
   test in Task 3.
3. **A GitLab URL with a different spelling of the same host** (`https://gitlab.example.com/`) in a repo of a
   shared-forge organization is the same host, not a refused one — test in Task 1.
4. **An organization added by hot reload** shows in the tree with its repos not served until a restart, and nothing
   breaks on the Tickets tab — test in Task 7.
5. **A bookmarked hash naming a repo or organization that no longer exists** (`#/tickets/initech/gone`) shows All, not
   an empty board — test in Task 8.

---

### Task 0: Workspace

**Files:** none.

- [ ] **Step 1: Branch off master.** In `~/Documents/Cleave-repo`: `git branch --show-current` prints `master`, then
  `git switch -c feat/organizations`. The upstream stays unset until the operator asks for a push
  (`git push -u origin feat/organizations`); say so in the report.
- [ ] **Step 2: Install.** `python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"`. The host's `python3` is
  3.14; if a pinned dependency fails to build there, stop and ask the operator before installing another Python
  (the launchd docs name Homebrew's 3.12).
- [ ] **Step 3: Baseline.** `.venv/bin/pytest -q` and `node --test tests/js/`. Expected: all pass. Write down any test
  that already fails, with its output, before changing anything.

---

### Task 1: Organization-level `vcs` and `ci` in the loader

**Files:**
- Modify: `config/schemas.py` (`ProjectConfig`)
- Modify: `config/config_loader.py` (`_load_project_config`, `_load_repo_config`, new helpers next to `_parse_vcs_section`)
- Modify: `config-live.example/projects/example-project/project.yaml` (the two blocks, commented out, one line each)
- Modify: `docs/features/configuration-cascade.md` (a section and a change-log row)
- Test: `tests/unit/test_config_organization.py` (new)

**Interfaces:**
- Produces: `ProjectConfig.vcs_defaults: dict` and `ProjectConfig.ci_defaults: dict` (raw, `${VAR}` resolved, `{}`
  by default). Every `RepoConfig.vcs` / `.ci` is the merged result; no consumer changes.
- Produces (loader-private): `_org_section(data: dict, name: str, allowed: dict, file_path: str) -> dict`,
  `_merged_vcs(org: dict, repo: dict, file_path: str) -> dict`, `_merged_ci(org: dict, repo: dict) -> dict`.
- Allowed keys: `vcs`: `provider`, `default_branch`, `branch_prefix`, `github.token`, `gitlab.url`, `gitlab.token`;
  `ci`: `provider`, `jenkins.url`, `jenkins.username`, `jenkins.token`.

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_config_organization.py`, with a helper
  `load(tmp_path, project: dict, repo: dict) -> RepoConfig` that writes `global.yaml` (`os: mac`), `project.yaml`
  (`project: {id: initech}` plus `project`'s keys) and `repos/app.yaml` with `yaml.safe_dump`, as
  `tests/unit/test_config_skill_flow.py::load_repo` does. Env (monkeypatch): `INITECH_GITLAB_TOKEN=org-tok`,
  `OTHER_TOKEN=own-tok`, `INITECH_JENKINS_TOKEN=j-tok`. `ORG = {"vcs": {"provider": "gitlab", "gitlab": {"url":
  "https://gitlab.example.com", "token": "${INITECH_GITLAB_TOKEN}"}}}`.
  - `test_a_project_without_blocks_leaves_the_repo_as_it_was`: repo `{"vcs": {"provider": "gitlab", "gitlab":
    {"url": "https://gitlab.example.com", "token": "${OTHER_TOKEN}", "project_id": "a/b"}}}`, project `{}` →
    `repo.vcs == _parse_vcs_section(<the repo's dict>, "x")` and `repo.ci == CIConfig()`; also, for every repo of
    `tests/fixtures/config` (env as in `test_config_cascade.py`), `repo.vcs` equals `_parse_vcs_section` of that
    repo YAML read alone.
  - `test_a_repo_inherits_the_org_forge`: project `ORG`, repo `{"vcs": {"gitlab": {"project_id": "team/app",
    "default_branch": "develop"}}}` → `provider == "gitlab"`, `gitlab.url == "https://gitlab.example.com"`,
    `gitlab.token == "org-tok"`, `gitlab.project_id == "team/app"`, `default_branch == "develop"`.
  - `test_a_repo_value_wins_key_by_key`: repo also sets `gitlab.token: ${OTHER_TOKEN}` → `"own-tok"`, url still the
    organization's.
  - `test_the_repo_branch_beats_the_org_branch_in_either_place`: project `ORG` + `vcs.default_branch: main`; repo
    `gitlab.default_branch: develop` → `"develop"`; repo top-level `vcs.default_branch: release` → `"release"`; repo
    with neither → `"main"`. Same three cases for `branch_prefix`.
  - `test_a_repo_on_another_forge_ignores_the_org_block`: project `ORG`, repo `{"vcs": {"provider": "github",
    "github": {"token": "${OTHER_TOKEN}", "owner": "acme", "repo": "app"}}}` → `provider == "github"`,
    `github.owner == "acme"`, no error.
  - `test_an_org_token_goes_to_no_other_host`: repo `gitlab.url: https://gitlab.other.net` without its own token →
    `ConfigError` with `field == "vcs.gitlab.url"` and `"gitlab.example.com"` in the message. Same repo with its own
    `gitlab.token` → loads.
  - `test_the_same_host_spelled_differently_is_the_same_host`: repo `gitlab.url: "https://gitlab.example.com/"`
    without a token → loads (Review Focus 3).
  - `test_repo_keys_are_refused_in_project_yaml` (parametrized): project `vcs.gitlab.project_id`,
    `vcs.github.owner`, `vcs.skip_pre_push_hook`, `ci.jenkins.job_key` → `ConfigError` whose `field` is that dotted
    path and whose `file_path` ends with `project.yaml`.
  - `test_ci_is_inherited`: project `{"ci": {"provider": "jenkins", "jenkins": {"url": "https://jenkins.example.com",
    "username": "bot", "token": "${INITECH_JENKINS_TOKEN}"}}}`, repo `{"ci": {"jenkins": {"job_key": "pos"}}}` →
    `ci.provider == "jenkins"`, `ci.jenkins.url == "https://jenkins.example.com"`, `ci.jenkins.token == "j-tok"`,
    `ci.jenkins.job_key == "pos"`.
  - `test_the_inherited_token_keeps_its_variable_name`: project `ORG`, repo without a token →
    `repo.env_refs["vcs.gitlab.token"] == "INITECH_GITLAB_TOKEN"` (`health/credentials.py` names a repo's forge token
    by `repo.env_refs`); a repo with its own `${OTHER_TOKEN}` → `"OTHER_TOKEN"`; a project without blocks → the
    repo's `env_refs` are exactly its own file's.

- [ ] **Step 2: Run them to see them fail.** `.venv/bin/pytest tests/unit/test_config_organization.py -q` →
  failures (no inheritance, no refusals); the first test passes already.

- [ ] **Step 3: Implement.** `_load_project_config` validates the two blocks with `_org_section` and stores them as
  `vcs_defaults` / `ci_defaults`. `_load_repo_config` parses `_merged_vcs(project_config.vcs_defaults, data["vcs"]
  or {}, file_str)` and `_merged_ci(...)` in place of the repo's own blocks (`_parse_vcs_section({"vcs": merged},
  file_str)`). `_merged_vcs`: `merge_dicts(org, repo)`, except that the organization's top-level `default_branch` /
  `branch_prefix` are dropped when the repo sets that key at the top level or in its provider block (the provider is
  the repo's `provider`, else the organization's, else `"github"`); then the host rule: the merged provider is
  `gitlab`, the organization gave `gitlab.token`, the repo gave `gitlab.url` but not `gitlab.token`, and the two
  hosts differ after lower-casing and dropping a trailing `/` → `ConfigError(f"the organization's token is for
  {org_host}, not for {repo_host}", file_path=..., field="vcs.gitlab.url")`. The repo's `env_refs` are the
  project's refs under `vcs.` and `ci.` overlaid by the repo's own.

- [ ] **Step 4: Run them to see them pass,** then the whole suite: `.venv/bin/pytest -q` → all pass.

- [ ] **Step 5: Example and doc.** Add the commented blocks to the example `project.yaml`; add the section and
  change-log row to `docs/features/configuration-cascade.md`. Check: `.venv/bin/pytest -q` still passes.

---

### Task 2: The label-free signal and the label scan

**Files:**
- Create: `orchestrator/skillflow/labelfree.py`
- Modify: `orchestrator/skillflow/scan.py` (`TicketScan._scan`)
- Create: `docs/features/organizations.md` (the CONTRIBUTING template; status In Progress) and a row in
  `docs/features/index.md`
- Modify: `docs/labels.md` (a section "A label-free organization")
- Test: `tests/unit/test_skillflow_labelfree.py` (new), `tests/unit/test_skillflow_scan.py`

**Interfaces:**
- Produces, in `orchestrator/skillflow/labelfree.py`:
  - `is_label_free(project: LoadedProject) -> bool` — `tracker.provider == "jira"` and `not tracker.jira.trigger_labels`.
  - `jira_host(url: str) -> str` — lower-cased hostname, with `:port` when one is given; `""` for `""`.
  - `key_prefix(key: str) -> str` — upper-cased text before the last `-`.
  - `owners(projects: Mapping[str, LoadedProject], key: str, host: str) -> list[str]` — ids, in `projects` order, of
    the label-free projects whose `jira_host(tracker.jira.url) == host` and whose `project_key.upper() ==
    key_prefix(key)`.
  - `served_repo_ids(project: LoadedProject, project_id: str, served: Collection[str]) -> list[str]` — repo ids, in
    `project.repos` order, whose `scope_of(project_id, repo_id)` is in `served`.

- [ ] **Step 1: Write the failing tests.**
  - `test_skillflow_labelfree.py`: `is_label_free` is `True` for jira + `[]`, `False` for jira + `["ai-pipeline"]`,
    `False` for trello + `[]`; loaded through `load_config` from a tmp dir, a `project.yaml` with no
    `trigger_labels` key is not label-free and one with `trigger_labels: []` is. `jira_host("https://Initech-Cloud.
    atlassian.net/") == "initech.atlassian.net"` (Review Focus 1); `jira_host("https://jira.local:8443") ==
    "jira.local:8443"`. `key_prefix("shop-12") == "SHOP"`. `owners`: two label-free projects on the same host, keys
    `SHOP` and `POS`, and one labelled `SHOP` project → `owners(p, "SHOP-1", "initech.atlassian.net") ==
    ["initech"]`; another host → `[]`. `served_repo_ids` keeps order and drops unserved repos.
  - `test_skillflow_scan.py`: `test_a_label_free_project_is_not_polled` — the rig's project with
    `trigger_labels = []` → after `cycle()` the tracker's poll count is 0 and nothing was taken; a labelled project
    beside it is still polled (count 1).
- [ ] **Step 2: Run to see them fail.** `.venv/bin/pytest tests/unit/test_skillflow_labelfree.py
  tests/unit/test_skillflow_scan.py -q` → import error / poll count 1.
- [ ] **Step 3: Implement** the module and, in `_scan`, `return` before `tracker.poll_tickets()` when
  `is_label_free(project)`. Leave `JiraAdapter` alone: it turns an empty list into `["ai-pipeline"]` for its own
  JQL, which a label-free organization never runs.
- [ ] **Step 4: Run to see them pass,** then `.venv/bin/pytest -q`.
- [ ] **Step 5: Docs.** `docs/features/organizations.md` (description, requirements FR1–FR4 = the spec's G1–G4,
  acceptance criteria unchecked), the index row, the `docs/labels.md` section.

---

### Task 3: `ManualTake` — whose ticket it is, and a take into a named repo

**Files:**
- Modify: `orchestrator/skillflow/manual.py`
- Modify: `docs/skill-flow.md` (the label-free organization: `analyze`, the take field, Take again),
  `docs/features/organizations.md`
- Test: `tests/unit/test_skillflow_manual.py`

**Interfaces:**
- Consumes: Task 2's `is_label_free`, `jira_host`, `owners`, `served_repo_ids`.
- Produces on `ManualTake`:
  - constructor kwargs `runs: SkillStore | None = None, served: frozenset[str] = frozenset()` (existing callers
    keep working);
  - `async __call__(self, ticket_ids: list[str], *, scope: str | None = None) -> dict[str, list[str]]`;
  - `async take_into(self, key: str, project_id: str, repo_id: str) -> dict[str, list[str]]` — same answer shape.
- Copy (exact): refusal `f"{KEY}: {names} works without labels — take it from To do, where you pick the repo."`,
  `names` = the owning organizations' `project.name` (else id) joined with `", "`.

- [ ] **Step 1: Write the failing tests.** Extend the rig with a label-free project `initech` (name `Initech`, Jira url
  `https://initech.atlassian.net`, `project_key` `SHOP`, `trigger_labels = []`, repos `pos` and `kds` served, no
  `tracker_label`), its own `FakeTracker` knowing `SHOP-1` (labels `[]`), and the `ManualTake` built with
  `runs=store, served=<served scopes>`.
  - `test_a_label_free_ticket_with_one_served_repo_is_taken_into_it` (make `kds` unserved) → intake called with
    `("SHOP-1", "initech", "pos", ..., explicit=True)`; answer `valid == ["SHOP-1"]`.
  - `test_a_label_free_ticket_with_several_repos_is_refused` → `invalid == ["SHOP-1: Initech works without labels —
    take it from To do, where you pick the repo."]`, no intake call.
  - `test_a_label_free_ticket_goes_to_the_repo_of_its_latest_run` — an ended run of `SHOP-1` in `initech/kds` in the
    store → taken into `kds`.
  - `test_a_label_free_ticket_never_reaches_the_staged_path` → `rig.staged_calls == []` in both cases above.
  - `test_a_lower_case_key_is_owned` — `["shop-1"]` → taken or refused as above, never staged (Review Focus 2).
  - `test_a_labelled_projects_repo_label_still_wins` — a ticket of the label-free tracker carrying `ai-pipeline` and
    `repo-app` (acme's label) goes to `acme/app`, as today.
  - `test_take_into_refuses_another_projects_key` — `take_into("ACME-1", "initech", "pos")` →
    `invalid == ["ACME-1: not a ticket of Initech"]`, no intake call.
  - `test_a_latest_run_in_a_repo_no_longer_served_falls_back` — the run's repo unserved, one other served → taken
    into the served one.
  - `test_the_owners_tracker_makes_the_take` — `SHOP-1` found first by acme's tracker (same Jira site) → the intake
    is called with initech's tracker.
  - `test_two_label_free_owners_refuse` — a second label-free project on the same host and key → refused, names
    `"Initech, Initech Two"`.
  - `test_take_into_takes_into_the_named_repo` and `test_take_into_keeps_the_pause_refusals` (paused `initech/kds` →
    the same text `_take` gives today).
  - `test_a_scope_takes_a_label_free_ticket_into_its_repo` — `rig.take(["SHOP-1"], scope="initech/kds")` → taken into
    `kds`; `test_a_scope_on_a_labelled_ticket_is_ignored` — `scope="acme/web"` with `ACME-1` → routed by label to
    `acme/app` as today.
  - Every existing test in the file stays as it is and passes (labelled regression).
- [ ] **Step 2: Run to see them fail.** `.venv/bin/pytest tests/unit/test_skillflow_manual.py -q`.
- [ ] **Step 3: Implement.** `_find` returns `(ticket, tracker, project_id)` (the `trackers` mapping is keyed by
  project id). `_route` looks only at projects that are not label-free. A ticket `_route` does not place: `owners(...)`
  with the host of the finding project's Jira URL; one owner → the repo of its latest run (from `runs`, newest
  `created_at`) when that repo is still served, else its only served repo, else the refusal; several owners → the
  refusal; none → the staged path as today. The take is made with the owner's tracker (`trackers[owner]`), not the
  one that found the ticket: the status move uses the owner's workflow. `scope` is used only for exactly one key whose scope's project is label-free and whose repo is
  served; then `take_into`. `take_into` refuses a project that is not label-free, a repo that is
  not served, and a key whose `key_prefix` is not the project's `project_key` (`f"{KEY}: not a ticket of {name}"`);
  it reads the ticket from `trackers[project_id]` (a failure answers `f"{KEY}: not found"`) and goes through `_take`.
- [ ] **Step 4: Run to see them pass,** then `.venv/bin/pytest -q`.
- [ ] **Step 5: Docs** as listed.

---

### Task 4: The To do column, Take again, and the wiring

**Files:**
- Modify: `orchestrator/skillflow/assigned.py`
- Modify: `main.py` (`_analyze_callback`, `_board_take`, the `AssignedTake` / `AssignedPoll` construction near the
  "To do column" comment)
- Modify: `dashboard/runs_api.py` (`take_keys`)
- Modify: `dashboard/static/js/api.js` (`takeTickets`), `dashboard/static/js/runs.js` (`takeAgain`)
- Modify: `docs/dashboard.md` (To do and Take again in a label-free organization), `docs/features/organizations.md`
- Test: `tests/unit/test_skillflow_assigned.py`, `tests/unit/test_dashboard_runs.py`, `tests/unit/test_main_skillflow.py`

**Interfaces:**
- Consumes: Task 2's helpers; Task 3's `ManualTake.take_into` and `__call__(..., scope=)`.
- Produces in `assigned.py`: `offered_repos(project: LoadedProject, project_id: str, served: frozenset[str]) ->
  list[str]` (label-free: `served_repo_ids`; else `list(eligible_repos(...).values())`); `AssignedPoll(...,
  on_polled: Callable[[], None] = lambda: None)`; `AssignedTake(..., take_into: Callable[[str, str, str],
  Awaitable[dict[str, list[str]]]] | None = None)`.
- Produces in the API: `POST /api/runs/take` body `{"keys": [...], "scope": "<project>/<repo>"}`, `scope` optional
  and allowed only with exactly one key; else `400 {"error": "scope goes with one key"}`. JS: `takeTickets(keys,
  scope = null)`.
- Copy (exact): a label-free Take answers `TakeAnswer("done", "Taken.")` or `TakeAnswer("refused", f"Not taken:
  {refusal}.")`, `refusal` without the `KEY: ` prefix.

- [ ] **Step 1: Write the failing tests.** In `test_skillflow_assigned.py`, a `free` fixture: project `initech` with
  `trigger_labels = []`, repos `pos`, `kds` served and `web` not; a `FakeTakeInto` recording `(key, project, repo)`.
  - `test_label_free_lists_every_assigned_ticket_offering_every_served_repo` — tickets `SHOP-1` (no labels) and
    `SHOP-2` (labels `ai-pipeline`, `repo-pos`) are both listed with `offers == ("pos", "kds")` and `blocked == ""`.
  - `test_label_free_take_writes_no_label` — Take `SHOP-1` into `kds` → `tracker.labelled == []`,
    `take_into.calls == [("SHOP-1", "initech", "kds")]`, answer `TakeAnswer("done", "Taken.")`, the card gone.
  - `test_label_free_refused_take` — `take_into` answers `{"valid": [], "invalid": ["SHOP-1: tickets are paused for
    initech/kds — send \"tickets start initech/kds\""]}` → `TakeAnswer("refused", "Not taken: tickets are paused for
    initech/kds — send \"tickets start initech/kds\".")`, the card restored.
  - `test_label_free_unserved_repo_is_refused` — Take into `web` → `None`, nothing labelled, card stays.
  - `test_the_poll_reports_the_tracker_answered` — a successful `cycle()` calls `on_polled` once; a failed read does
    not.
  - The labelled tests (`test_take_labels_then_takes` and the rest) are untouched and pass.
  - `test_dashboard_runs.py`: `test_take_passes_one_scope` (the route calls `take(["SHOP-1"], scope="initech/kds")`)
    and `test_a_scope_with_two_keys_is_refused` (400, the exact error).
  - `test_main_skillflow.py`: the built `AssignedTake` has `take_into` bound to the board take's `take_into`, and the
    board `ManualTake` has `served` equal to the served skill scopes (follow the file's existing wiring tests).
- [ ] **Step 2: Run to see them fail.** `.venv/bin/pytest tests/unit/test_skillflow_assigned.py
  tests/unit/test_dashboard_runs.py tests/unit/test_main_skillflow.py -q`.
- [ ] **Step 3: Implement.** `ticket_of` returns, for a label-free project and after the ignore-label check, an
  `AssignedTicket` offering `offered_repos(...)` with `blocked=""`. `_poll` and `AssignedTake` use `offered_repos` in
  place of `eligible_repos(...).values()`. `AssignedTake.__call__` for a label-free project skips `add_labels` and
  calls `take_into`. In `main.py`, both `ManualTake`s get `runs=skill_store` and the served scopes; `AssignedTake`
  gets `take_into=board_take.take_into`; `AssignedPoll` gets the same `on_polled` callable the label scan gets (the
  wiring order is yours). `take_keys` reads and checks `scope` and passes `scope=` to `take` only when one was sent (today's callers
  and test fakes take one argument); `takeAgain` sends the card's `scope`.
- [ ] **Step 4: Run to see them pass,** then `.venv/bin/pytest -q` and `node --test tests/js/`.
- [ ] **Step 5: Docs** as listed.

---

### Task 5: The wizard's server side — shared forge and optional labels

**Files:**
- Modify: `dashboard/project_create_payload.py`, `integrations/config/setup_files.py`, `orchestrator/setup/write.py`,
  `dashboard/setup_validate.py`
- Modify: `docs/setup-guide.md` (optional trigger labels), `docs/features/organizations.md`
- Test: `tests/unit/test_project_create_payload.py`, `tests/unit/test_setup_files.py`, `tests/unit/test_setup_write.py`,
  `tests/unit/test_setup_validate.py`

**Interfaces:**
- Produces in `project_create_payload.py`: `org_forge(project_raw: dict) -> dict | None` (`{"provider", "url",
  "token_var"}` from `project.yaml`'s `vcs` when its token is one `${NAME}`; `url` `""` for GitHub);
  `raw_label_free(project_raw: dict) -> bool` (jira and `trigger_labels == []`); `_existing_project(...)` adds
  `"label_free": bool` and `"forge": org_forge(...)`.
- Produces in `setup_files.py`: `RepoAnswers.shared_forge: bool = False` (repo YAML without token, and without URL on
  GitLab); `tracker_label == ""` writes no `tracker_label:` line; `ProjectAnswers.forge: dict | None = None`
  (`{"provider", "url", "token_var"}`) writes a `vcs:` block after `tracker`.
- The live `vcs` step accepts `token_from: {"project_id": X}` without `repo_id`: the organization's shared token.
- Copy (exact): `"the organization's token is used"` (a token given for a shared-forge organization);
  `"a label-free organization takes no repo label"`; `f"organization '{id}' has its token for {host}, not for
  {other}"`; `f"organization '{id}' has no shared token"`; the note `f"Organization {other} also reads {key}: your
  assigned tickets will be listed in both To do columns."` under `tracker.jira.project_key`.

- [ ] **Step 1: Write the failing tests.**
  - Payload: `test_jira_trigger_labels_may_be_empty_trello_ones_may_not`; `test_a_label_free_new_org_takes_no_repo_label`
    (a label → the copy above) and `test_a_labelled_new_org_needs_one` (`"required"`);
    `test_add_repo_to_a_shared_forge_org_takes_no_token` (on disk: `projects/initech/project.yaml` with
    `vcs: {provider: gitlab, gitlab: {url: https://gitlab.example.com, token: "${INITECH_GITLAB_TOKEN}"}}`; payload with
    `token` → `vcs.token` error; without → passes, and `forge_token_var(payload, dir) == "INITECH_GITLAB_TOKEN"`);
    `test_add_repo_to_a_shared_forge_org_on_another_host_is_refused`; `test_add_repo_to_an_old_project_still_needs_a_token`
    (regression: no `vcs` block, neither token nor `token_from_repo` → `"required"`);
    `test_a_second_org_on_the_same_jira_project_gets_a_note`; `test_a_label_free_org_skips_the_label_checks`;
    `test_existing_projects_report_forge_and_label_free`.
  - Files: `test_repo_yaml_with_a_shared_forge_has_no_token_or_url` (`"token" not in text`, `"url:" not in text`,
    `'project_id: "team/app"' in text`); `test_repo_yaml_without_a_label_has_no_tracker_label_line`;
    `test_project_yaml_writes_the_org_forge_and_empty_labels` (`'trigger_labels: []' in text` and the block
    `'vcs:\n  provider: gitlab\n  gitlab:\n    url: "https://gitlab.example.com"\n    token: "${INITECH_GITLAB_TOKEN}"\n'`).
  - Write: `test_a_new_org_writes_a_config_that_loads_with_the_inherited_forge` — a GitLab new-organization record
    written to a tmp `config-live` loads with `load_config` into a repo whose `vcs.gitlab.url` and `.token` come from
    `project.yaml`; and an add-repo record for that organization writes a repo YAML with neither.
  - Validate: `test_the_vcs_check_uses_the_org_token` — `environ={"INITECH_GITLAB_TOKEN": "t"}`, data `{provider:
    gitlab, url: https://gitlab.example.com, project_path: team/app, token_from: {project_id: initech}}` → the GitLab
    check is called with `token="t"` (stub it as the file's other tests do); another host → the host refusal.
- [ ] **Step 2: Run to see them fail.** `.venv/bin/pytest tests/unit/test_project_create_payload.py
  tests/unit/test_setup_files.py tests/unit/test_setup_write.py tests/unit/test_setup_validate.py -q`.
- [ ] **Step 3: Implement.** `_check_tracker`: `trigger_labels` not required for Jira, still required for Trello.
  `_check_vcs`: `tracker_label` not required; new_project needs a token; add_repo allows neither token nor
  `token_from_repo` (never both). `validate_payload` (new_project) and `check_against_config` (add_repo, from the
  project on disk) decide the label (`raw_label_free`) and the token (`org_forge`) rules with the copy above; the
  label uniqueness check and the R5 note run only for a labelled organization. `forge_token_var` returns the
  organization's variable for an add_repo into a shared-forge organization. `write.py`: a new organization always
  writes its forge into `project.yaml` (`ProjectAnswers.forge` from the payload's provider, GitLab URL and
  `record.token_var`) and its first repo with `shared_forge=True`; an add_repo into a shared-forge organization
  writes `shared_forge=True`; `tracker_label` is `vcs.get("tracker_label", "")`. `setup_validate.forge_token` serves
  `token_from` without `repo_id` from `org_forge` with the host check.
- [ ] **Step 4: Run to see them pass,** then `.venv/bin/pytest -q`.
- [ ] **Step 5: Docs** as listed.

---

### Task 6: The wizard's page — organization wording, shared forge, optional labels

**Files:**
- Modify: `dashboard/static/js/project-wizard-model.js`, `dashboard/static/js/project-wizard.js`
- Test: `tests/js/project-wizard.test.mjs`

**Interfaces:**
- Consumes: Task 5's `existing projects` entries (`label_free`, `forge`) and payload rules.
- Produces in the model: `buildPayload(form, projects = [])`; `sharedForge(form, projects) -> {provider, url,
  token_var} | null`; `isLabelFree(form, projects) -> boolean` (new organization: Jira with no trigger label; add
  repo: the chosen project's `label_free`); `vcsCheckToken(form, projects) -> object` (`{token}`, `{token_from:
  {project_id, repo_id}}` or, shared forge, `{token_from: {project_id}}`).
- Produces in the page: `openWizard(opts = {})`, `opts = {mode: 'add_repo', projectId}` preselects when no setup is
  under way.
- Copy (exact): step title `'Organization'` (was `'Project'`); hint under an empty Jira labels field `No labels:
  Cleave writes none to your tickets and takes them only from To do.`; shared-forge line `Uses <name>'s <GitLab|GitHub>
  token (<VAR>) at <host>.` (`github.com` for GitHub).

- [ ] **Step 1: Write the failing tests:** `buildPayload: an added repo of a shared-forge organization sends its URL
  and no token`; `buildPayload: a label-free organization sends no tracker_label`; `buildPayload: an organization
  without a shared forge still sends token or token_from_repo` (today's two cases, with `projects` given);
  `vcsCheckToken: the three cases`; `isLabelFree: new and added`; update `STEPS: the six steps of the wizard` to the
  new first title.
- [ ] **Step 2: Run to see them fail.** `node --test tests/js/project-wizard.test.mjs`.
- [ ] **Step 3: Implement** the model functions; in the page, pass `state.projects` to `buildPayload` and
  `vcsCheckToken` (replacing the inline token choice near the `validateStep('vcs', ...)` call), hide the token inputs
  and fix the provider for a shared forge, hide the repo-label field and skip the `repo_label` step's validation and
  its default-to-repo-id for a label-free organization, show the hint, and accept `openWizard(opts)`.
- [ ] **Step 4: Run to see them pass,** then `node --test tests/js/`.

---

### Task 7: `GET /api/tree`

**Files:**
- Create: `dashboard/tree_api.py`
- Modify: `dashboard/web.py` (`create_app(..., tree: Callable[[], dict] | None = None)` → routes), `main.py` (pass it)
- Test: `tests/unit/test_dashboard_tree.py` (new)

**Interfaces:**
- Consumes: Task 2's `is_label_free`.
- Produces: `build_tree(projects: Mapping[str, LoadedProject], served: Collection[str], reviewed: Collection[str]) ->
  dict` returning `{"orgs": [{"id", "name", "label_free", "repos": [{"id", "name", "tickets", "reviews"}]}]}` in
  `projects` / `repos` order, names falling back to ids; `build_tree_routes(tree: Callable[[], dict]) -> list[Route]`
  with `GET /api/tree`. `main.py` passes `tree=lambda: build_tree(projects, <served skill scopes, or empty>,
  <reviewed scopes>)` over the live `projects` dict.

- [ ] **Step 1: Write the failing tests:** `test_the_tree_lists_orgs_and_repos_with_their_flags` (a labelled and a
  label-free project; served/reviewed sets give the booleans); `test_a_hot_added_org_appears_with_repos_not_served`
  (a project added to the dict after `build_tree`'s callable is made shows on the next call with `tickets: False`;
  Review Focus 4); `test_an_org_without_repos_has_an_empty_list`; `test_the_route_answers_json` (Starlette
  `TestClient`, as `test_dashboard_web.py` builds apps).
- [ ] **Step 2: Run to see them fail.** `.venv/bin/pytest tests/unit/test_dashboard_tree.py -q`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to see them pass,** then `.venv/bin/pytest -q`.

---

### Task 8: `tree.js` — the tree's pure model

**Files:**
- Create: `dashboard/static/js/tree.js`
- Test: `tests/js/tree.test.mjs` (new)

**Interfaces:**
- Consumes: the `/api/tree` shape (Task 7), run cards (`scope`, `waits_for`), To do lists (`project`, `cards`),
  review repos (`scope`, PRs with `my_turns`).
- Produces (all pure, no DOM):
  - `nodeOf(arg: string|null, tree) -> {org: string|null, repo: string|null}` — unknown org or repo → All.
  - `nodeHash(view: 'tickets'|'reviews', node) -> string` — `#/tickets`, `#/tickets/initech`, `#/reviews/initech/pos`.
  - `inNode(scope: string, node) -> boolean`.
  - `ticketCounts(tree, runs, todo) -> Map<string, number>` and `reviewCounts(tree, reviewRepos) -> Map<string,
    number>`, keyed `''` (All), `'<org>'`, `'<org>/<repo>'`.
  - `nodeTitle(tree, node) -> string` — `All`, `Initech`, `Initech › android-app`.
  - `treeHtml(tree, {node, tab, counts, collapsed: Set<string>}) -> string`.

- [ ] **Step 1: Write the failing tests:**
  - `nodeOf`: `null` → All; `'initech'` → org; `'initech/pos'` → repo; `'gone'` → All; `'initech/gone'` → All (Review
    Focus 5); an old `#/reviews/<project>/<repo>` argument resolves the same.
  - `nodeHash`, `inNode` (`'initech/pos'` is in `{org:'initech'}`, not in `{org:'nay'}`), `nodeTitle`.
  - `ticketCounts`: runs with `waits_for: 'you'` count, `'cleave'` and `''` do not; To do cards count on the org and
    All, not on a repo.
  - `reviewCounts`: PRs with a non-empty `my_turns` only.
  - `treeHtml`: names escaped; no number for 0; a collapsed org hides its repos; each org row carries
    `data-add-repo="<id>"`; the selected node has `aria-current="page"`; `+ New organization` is present.
- [ ] **Step 2: Run to see them fail.** `node --test tests/js/tree.test.mjs`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to see them pass,** then `node --test tests/js/`.

---

### Task 9: The page — sidebar tree, tabs, filtered views

**Files:**
- Modify: `dashboard/static/index.html`, `dashboard/static/js/app.js`, `dashboard/static/js/api.js` (`loadTree()`),
  `dashboard/static/js/runs.js`, `dashboard/static/js/reviews.js`, `dashboard/static/js/switches.js`,
  `dashboard/static/style.css`
- Modify: `docs/dashboard.md` (sidebar, tabs, routes, To do on a repo node, the wizard's entry points), `README.md`
  (the cascade line `global.yaml` → organization (`project.yaml`) → repo; the wizard paragraph),
  `docs/features/organizations.md` (status Implemented, criteria checked), `docs/features/index.md`
- Test: `tests/js/routes.test.mjs` (the tickets hash with a node), manual check below

**Interfaces:**
- Consumes: Task 8's functions, Task 7's route, Task 6's `openWizard(opts)`.
- Produces: `setTicketsNode(node)` in `runs.js`, `setReviewsNode(node)` in `reviews.js` (replaces
  `setReviewsRepo`), `renderSwitchPanel(container, mode, node = null)` in `switches.js`.

- [ ] **Step 1: Failing test:** in `routes.test.mjs`, `routeOf('#/tickets/initech/pos')` → `{view: 'tickets', arg:
  'initech/pos'}`. Run `node --test tests/js/routes.test.mjs`; it passes already if the regex allows it — then keep it
  as a guard and move on.
- [ ] **Step 2: Implement** the layout of spec §5: sidebar = tree (`treeHtml`), `+ New organization`
  (`openWizard()`), `+ repo` (`openWizard({mode: 'add_repo', projectId})`), Event Log, Settings and the Daemon
  block at the bottom; toolbar = node title + Tickets/Reviews tabs with counts (hidden on Event Log and Settings); no
  `+ New Project` button; the Tickets empty state's button reads `+ New organization`. The node rides in the hash and
  survives a tab switch. Counts: each refresh also reads `loadRuns()` and `loadReviews()` (a failed read counts 0).
  Tickets shows the node's cards and its organization's To do lists, with the repo preselected on a repo node when the
  card offers it. Reviews drops its repo chips, filters repos by the node, computes tiles over what it shows, and on a
  repo node with reviews off shows `Reviews are off for this repo.` Switch pills: the global pill and the node's repos.
- [ ] **Step 3: Run** `node --test tests/js/` and `.venv/bin/pytest -q` → all pass.
- [ ] **Step 4: See it.** Start the dashboard on a scratch config (copy `tests/fixtures/config` to the scratchpad,
  add a second project and a label-free one, fake tokens in a scratch `.env`) with `--dry-run`, open
  `http://localhost:8080` in the browser and check: the tree, a click on an org and on a repo (board and switches
  filtered, hash updated), the tabs keep the node, `#/reviews/<project>/<repo>` from before still opens that repo,
  `#/tickets/initech/gone` shows All, `+ repo` opens the wizard on that organization. Take screenshots. If the dry run
  will not start on fake Telegram credentials, say so and do this check at the Initech setup instead.
- [ ] **Step 5: Docs** as listed.

---

### Execution (the operator's choice, 2026-12-10)

Subagent-driven: each task by a fresh subagent on Opus at effort xhigh, each reviewed before the next starts; then a
code review of the whole branch.

### Finish

- [ ] `.venv/bin/pytest -q`, `node --test tests/js/`, `.venv/bin/ruff check .` → clean; report the output.
- [ ] Propose these commits to the operator and make them only when asked (no AI trailer):
  1. `feat(config): organization-level vcs and ci in project.yaml` — Task 1.
  2. `feat(skillflow): label-free organizations` — Tasks 2–4 (with `docs/features/organizations.md`).
  3. `feat(setup): the wizard sets up an organization once and adds repos into it` — Tasks 5–6.
  4. `feat(dashboard): the organization tree with Tickets and Reviews tabs` — Tasks 7–9.
- [ ] A push goes to `origin/feat/organizations` with `-u`, only when the operator asks; name the target first.
