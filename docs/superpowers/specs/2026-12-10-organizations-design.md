# Organizations: shared credentials, a label-free mode and a tree to navigate by — Design

Status: approved by the operator, 2026-12-10. Next: the implementation plan.

## Intent and the why

The operator wants to run Cleave for their work at Initech: 5 to 7 GitLab repos (`gitlab.example.com/team/...`), one
Jira (`initech.atlassian.net`, every ticket in the one project `SHOP`, no components), one GitLab, one Jenkins.
Today that is one Cleave project with several repos, but:

1. **The forge's credentials are per repo.** `project.yaml` holds the tracker and Telegram; every repo YAML holds its
   own `vcs` (GitLab URL and token) and `ci`. The wizard can borrow another repo's token (`token_from_repo`), but each
   repo is still set up as if it stood alone. The operator thinks of the project as an **organization**: credentials
   given once, repos added into it.
2. **Cleave writes labels to Jira.** A ticket enters by its trigger labels (the label scan), and the To do column's
   **Take** adds the trigger labels and the repo's label to the ticket before it takes it. At Initech no labels are to be
   written: the operator works only from the tickets assigned to them and hands each one over by hand on the dashboard.
   Status moves (In Progress, In Review) and the `PR opened: <url>` comment stay as they are.
3. **The dashboard has no way to look at one organization or one repo.** The operator wants a tree on the left,
   organizations then repos, and the Tickets board or the Reviews view of everything, of one organization or of one
   repo.

Cleave is already used by other people, on GitHub, with labels. Nothing they have may behave differently.

## Goals

- **G1. Organization-level forge and CI.** `project.yaml` may hold a `vcs` block (the forge, its host and its token)
  and a `ci` block (Jenkins credentials). Every repo of the project inherits them; a repo's own values win key by key.
- **G2. The wizard sets up an organization once and adds repos into it.** A new organization asks for the tracker,
  the forge and Telegram once. Adding a repo to an organization that has a shared forge asks for no credential: only
  the repo's path, its branch and its commands.
- **G3. A label-free organization.** An organization whose Jira trigger labels are left empty is label-free: Cleave
  never writes a label to its tickets, never runs the label scan on it, and takes its tickets only from the To do
  column, into the repo the operator picks on the card.
- **G4. A tree to navigate by.** The sidebar becomes a tree: **All**, each organization, its repos. Tickets and
  Reviews become tabs over the main area and show only the selected node.

## Non-goals

- **No new config level.** "Organization" is a Cleave project. `project.yaml`, `config-live/projects/<id>/`, the
  `project/repo` scopes of the switches, the runs and the reviewer database keep their names. Only the dashboard's text
  and the docs say "organization". (Approach A, chosen by the operator.)
- **No Jenkins integration.** Jenkins is "Planned" in Cleave and has no adapter. G1 gives its credentials a place at
  the organization level; nothing reads them yet.
- **No default model per organization.** The model stays the global one from Settings, or a ticket's `model-*` label.
- **No label-free mode for Trello.** The To do column is Jira-only; a Trello project keeps today's behaviour.
- **No migration of existing projects.** A project whose repos each hold their own `vcs` keeps working as it is; the
  wizard does not offer to move their credentials up.
- **`/add-project` (the CLI command) is not changed.** It keeps writing per-repo credentials and labels, which stay
  valid. Organizations with a shared forge and label-free organizations are made in the dashboard's wizard.
- **The Initech setup itself** (the `.env`, the checkouts, the host steps of `deploy/README.md`) is not part of this
  design; it follows once this is built.

## Anti-goals

- An existing `config-live/` loads into a different config, or a labelled project takes, labels or routes a ticket
  differently. That is a failure even if the new features work.
- A label is written to a ticket of a label-free organization, by any path (To do, `analyze`, the take field).
- A token is sent to a host other than the one it is configured for (the rule `borrowed_token_refusal` enforces today
  holds for an inherited token too).
- A ticket of a label-free organization falls through to the staged path or is silently ignored by `analyze`.
- The dashboard loses something it has today: the tickets switches, the To do column, the Reviews panel, the
  wizard's existing modes.

## Constraints

- Secrets stay in `.env`, referenced as `${NAME}` in YAML; the wizard never writes a token into a YAML file.
- The config loader's errors stop the daemon at start (`check-config` runs the same loader); every new rule is a
  `ConfigError` naming the file and the field.
- A hand-written `trigger_labels: []` loads today and makes the label scan take nothing (`filter_tickets` returns
  `[]`), while To do and Take still use repo labels. After this design such a project is label-free. That is the only
  existing config whose behaviour changes, and it is the behaviour its author asked for by emptying the list. The wizard
  has always refused an empty list, and the loader's default for an absent key stays `["ai-pipeline"]`.
- The GitLab path of the skill flow has never run against a real GitLab (`deploy/README.md`). This design does not
  change the GitLab adapter; Initech will be its first real run.

## Approaches

**The organization level.**
- **A. The organization is the existing project (chosen).** Add optional `vcs` and `ci` blocks to `project.yaml`,
  merged under each repo's own. Old configs load byte-for-byte the same. Cost: the YAML still says `project`.
- **B. A new `orgs/<org>/org.yaml` level above projects.** Literal to the operator's words, but at Initech the middle
  level would be empty (one Jira project), and the loader, the wizard, the dashboard, the switches and the reviewer's
  scopes would all change: more risk for current users for no gain here. Rejected.

**The dashboard layout** (three mockups shown to the operator):
- **A.** The tree as a sidebar section below today's view links. Fewest changes.
- **B. The tree is the sidebar; Tickets and Reviews are tabs over the main area (chosen).** Where first, then what;
  Event Log and Settings at the bottom; "+ repo" on an organization's row.
- **C.** An icon rail for the views and a tree that also carries the running/paused switches. Densest, most change.

**The label-free signal.** One sensible way, the operator's: an empty trigger-label list at creation means "write no
labels". A separate flag was not needed: an empty list already means "the scan takes nothing".

## The design

### 1. Words

The dashboard and the docs call a project an **organization** and keep calling a repo a **repo**. Code, YAML keys,
API fields and hashes keep `project`. The README's cascade line becomes `global.yaml` → organization (`project.yaml`)
→ repo.

### 2. Organization-level `vcs` and `ci` — `config/config_loader.py`, `config/schemas.py`

`project.yaml` may hold:

```yaml
vcs:
  provider: gitlab                  # github | gitlab
  gitlab:
    url: "https://gitlab.example.com"
    token: "${INITECH_GITLAB_TOKEN}"
  default_branch: "develop"         # optional
  branch_prefix: "feature"          # optional
ci:
  provider: jenkins
  jenkins:
    url: "https://jenkins.example"
    username: "${INITECH_JENKINS_USER}"
    token: "${INITECH_JENKINS_TOKEN}"
```

- **Allowed keys.** In `project.yaml`, `vcs` takes only `provider`, `github.token`, `gitlab.url`, `gitlab.token`,
  `default_branch`, `branch_prefix`; `ci` takes only `provider` and `jenkins.url`, `jenkins.username`,
  `jenkins.token`. Repo-specific keys (`github.owner`, `github.repo`, `gitlab.project_id`, `jenkins.job_key`,
  `skip_pre_push_hook`, …) there are a `ConfigError` naming the field: they would silently apply to every repo.
- **The merge.** `_load_project_config` keeps the two raw blocks on `ProjectConfig` (new fields, empty by default).
  `_load_repo_config` parses `merge_dicts(project_vcs, repo_vcs)` and `merge_dicts(project_ci, repo_ci)` instead of the
  repo's own blocks, so every consumer (the skill flow's checkout and publish, the reviewer, the credential checks)
  sees the merged config and none of them changes. A project without the blocks merges `{}`: the repo's config is what
  it is today.
- **The branch is the repo's.** The organization's `default_branch` and `branch_prefix` are fallbacks only. A repo
  that sets either, at `vcs.default_branch` or at `vcs.<provider>.default_branch` (where the wizard and `/add-project`
  write it), keeps its own: the merge must not let the organization's top-level value beat the repo's provider-block
  value through `_parse_vcs_section`'s hoisting. (Builder's check; settled by the designer.)
- **Provider mismatch.** A repo whose `vcs.provider` differs from the organization's ignores the organization's
  provider block (the merged dict carries it, the parser reads only the repo's provider), as a repo on another forge
  must be able to live in the organization.
- **The host rule.** An inherited GitLab token goes only to the organization's `gitlab.url` host. A repo that
  overrides `gitlab.url` with another host but not `gitlab.token` is a `ConfigError` ("the organization's token is for
  <host>, not for <other host>"), the same rule `borrowed_token_refusal` applies in the wizard.
- **`${VAR}` checks.** The project's `env_vars` already join each repo's `config_vars`; the inherited token's variable
  is checked by the skill flow as today.
- **`config-live.example/projects/example-project/project.yaml`** gets the two blocks, commented out, with one line
  each on what they do.

### 3. The wizard — `dashboard/project_create_payload.py`, `integrations/config/setup_files.py`, `orchestrator/setup/write.py`, `dashboard/static/js/project-wizard*.js`

- **New organization** (today's `new_project` mode). Same steps; the forge step now writes its provider, URL (GitLab)
  and token variable into the organization's `vcs` block in `project.yaml`, and the first repo's YAML carries only its
  own keys (`github.owner`/`repo` or `gitlab.project_id`, `default_branch`). The token variable keeps today's name
  (`<ORG>_GITLAB_TOKEN` / `<ORG>_GITHUB_TOKEN`).
- **Add a repo to an organization** (today's `add_repo` mode).
  - Organization **with** a shared forge: no token field and no "token of a repo" choice; GitLab's URL is shown, not
    asked; the live forge check runs with the organization's token, read from `.env` by its variable name as the
    `token_from_repo` path does today. The repo YAML carries no token and no URL.
  - Organization **without** one (every project made before this): today's flow, unchanged.
- **Trigger labels are optional.** Left empty, the field writes `trigger_labels: []` and the wizard says, under the
  field: "No labels: Cleave writes none to your tickets and takes them only from To do." The repo label
  (`tracker_label`) is then not asked, for the first repo and for every repo added later, and the repo YAML writes
  none. `check_against_config` skips the label checks (uniqueness, the R5 note) for a label-free organization.
- **Entry points.** The wizard opens from the tree (§5): "+ New organization", or "+ repo" on an organization's row,
  which opens it in add-repo mode with that organization already chosen.

### 4. The label-free organization

**The signal.** A project is label-free when its tracker is Jira and `tracker.jira.trigger_labels` is empty after
loading. Since an absent key loads as `["ai-pipeline"]`, only an explicit `[]` gives it. One helper,
`is_label_free(project)`, is the only place that reads it.

In a label-free organization:

- **The label scan** (`orchestrator/skillflow/scan.py`) skips the project: no `poll_tickets` call (today it would
  build a JQL with an empty label clause).
- **The To do column** (`orchestrator/skillflow/assigned.py`):
  - lists the assigned To Do tickets as today (`list_assigned_todo`, the ignore labels, `todo_hidden_statuses`, a
    ticket with an unended run left out);
  - every served repo of the organization is offered on every card; `tracker_label` is not needed;
  - no card is left out as "taken by the label scan", and none is `blocked`.
  - The poll reports "the tracker answered" (`on_polled`) as the scan does for a labelled project, so the daemon's
    last-poll time stays true when the scan no longer reads Jira.
- **Take on a To do card** writes no label. It takes the ticket straight into the repo chosen on the card: a take
  with an explicit repo (a new entry on `ManualTake`, say `take_into(ticket, project_id, repo_id)`), with the same
  pause checks and answers as the label path, then `SkillIntake.take(explicit=True)`. A labelled organization's Take
  is unchanged: labels first, then the take by key.
- **Which organization a ticket belongs to** (for `analyze` and the take field, which name only a key). Labelled
  projects come first and are routed exactly as today: a ticket that carries a repo label of a labelled project goes
  where `ManualTake._route` sends it now. Otherwise the ticket belongs to the label-free organization whose Jira host
  (`tracker.jira.url`) is the host of the tracker that returned it and whose `project_key` is the key's prefix
  (`SHOP-1` → `SHOP`). The first tracker to answer no longer decides. Two label-free organizations matching the same
  ticket refuse it with the To do hint below. The loader does not refuse two organizations on one Jira project (an
  existing config may have that); the wizard notes it when a new organization names a Jira project another one uses:
  `Organization <other> also reads SHOP: your assigned tickets will be listed in both To do columns.`
  (Builder's check; settled by the designer.)
- **`analyze SHOP-1` in Telegram and the dashboard's take field**, for a ticket of a label-free organization: it is
  not routed by labels and never goes to the staged path:
  - the ticket had a run before in this organization: it is taken into the repo of its latest run;
  - otherwise, the organization has one served repo: the ticket is taken into it;
  - otherwise it is refused with `SHOP-1: <organization> works without labels — take it from To do, where you pick
    the repo.`
- **Take again** on a dropped or failed run's card takes the ticket into that run's repo. The card already knows its
  `scope`; for a label-free organization the board's take sends it with the key and uses `take_into`. A labelled
  project's Take again is unchanged (by key). Without this, a ticket of a several-repo label-free organization could
  be taken again only by moving it back to To Do in Jira. (Builder's check; settled by the designer.)
- **Unchanged:** the move to In Progress on take, to In Review with the `PR opened: <url>` comment, the model-label
  warning comment, and a `model-*` label someone put on the ticket by hand still choosing its model.

### 5. The tree — `dashboard/static/index.html`, `js/app.js`, `js/routes.js`, `js/runs.js`, `js/reviews.js`, `js/switches.js`, `style.css`, `dashboard/web.py`

**Layout** (mockup B):

```
┌ Cleave ─────────────────┐┌──────────────────────────────────────────────┐
│ All                   6 ││ Initech › android-app                      │
│ ▾ Initech      + repo   5 ││ [Tickets 3]  Reviews 2                       │
│     android-app   3 ││ Tickets: running ▶   android-app ▶       │
│     kds-app           1 ││ ┌ To do ─────┐┌ In progress ┐┌ Done ───────┐ │
│ ▸ Personal            1 ││ │ SHOP-1234   ││ SHOP-1188    ││ SHOP-1150    │ │
│ + New organization      ││ └────────────┘└─────────────┘└─────────────┘ │
│ ─────────────────────── ││                                              │
│ Event Log · Settings    ││                                              │
│ Daemon: manual · 2 active││                                              │
└─────────────────────────┘└──────────────────────────────────────────────┘
```

- **The sidebar** holds, top to bottom: the logo; **All**; each organization (its `project.name`, else its id), with
  a ▾/▸ toggle remembered in `localStorage`, and on hover **+ repo**; its repos (repo `name`, else id); **+ New
  organization**; then Event Log, Settings and today's Daemon block. Today's view links and "Projects" section go.
- **The main area** opens with a header naming the node (`All`, `Initech`, `Initech › android-app`) and two tabs,
  **Tickets** and **Reviews**, each with its count for that node. Event Log and Settings show no tabs and no header
  node: they are not filtered.
- **The toolbar's "+ New Project"** goes; the Tickets empty state's button reads **+ New organization**.

**What a node shows.**
- *Tickets:* the run cards whose `scope` is in the node (`<org>/` prefix, or the exact `<org>/<repo>`); the To do
  lists of the node's organization (All: every list, under each organization's name as today). On a repo node, the
  organization's To do cards are shown with that repo already chosen in the card's picker.
- *Reviews:* the reviewer repos in the node; the tiles count the shown PRs only. Today's repo chips go: the tree
  replaces them. A repo node whose reviews are off shows `Reviews are off for this repo.`
- *The tickets switches:* the global pill always, and the pills of the repos in the node.

**Counts** (the number on each tree row is the active tab's; the tabs show both for the selected node):
- Tickets: the node's runs whose move is the operator's (`waits_for == "you"`: waiting, stopped, interrupted,
  no_change; not the runs Cleave is working on), plus, on an organization or All, its To do cards. A repo's count has no To do cards: they belong to the organization until a repo is picked.
- Reviews: the node's PRs that need the operator, the same number as the Reviews view's **Need you** tile on that
  node, from one shared rule: the PRs where it is the operator's turn (`my_turns` not empty), plus the operator's PRs
  with a fix ready to push (done, with a patch, not pushed); a PR the operator has no role on is not counted.
  (Operator's decision, 2026-12-11.)
- No number is shown for 0.

**Routes.** `#/tickets[/<org>[/<repo>]]` and `#/reviews[/<org>[/<repo>]]`; `#/eventlog`, `#/settings` as today.
Switching tabs keeps the node. Old links keep working: `#/reviews/<project>/<repo>` is already this shape, and a hash
naming an unknown organization or repo shows All, as Reviews does today.

**Data.** One new read-only route, `GET /api/tree`, built from the loaded config (so a hot-reloaded project appears):
`{"orgs": [{"id", "name", "label_free": bool, "repos": [{"id", "name", "tickets": bool, "reviews": bool}]}]}`, where
`tickets` says the skill flow serves the repo and `reviews` that the reviewer works the repo (one of the repos
`/api/reviews` lists). The counts come from the
`/api/runs` and `/api/reviews` data the page already reads; both are read on each refresh so the inactive tab's count
is current too.

### 6. Documentation

`README.md` (the cascade line, the wizard paragraph), `docs/dashboard.md` (the sidebar, the tabs, the routes, To do on
a repo node, the wizard's entry points), `docs/labels.md` and `docs/skill-flow.md` (the label-free organization),
`docs/features/configuration-cascade.md` (organization-level `vcs` and `ci`), `docs/setup-guide.md` (the wizard's
optional trigger labels), and `config-live.example/`.

## Calls made by the designer

The operator decided: the organization is the existing project (A), the tree layout (B), "empty trigger labels mean
write no labels", status moves and the PR comment stay. Everything else in this document is the designer's call, the
ones the operator should check first being:

1. The dashboard says "organization"; YAML, API and hashes keep `project`.
2. An organization-level token goes only to its own host; repo-specific keys are refused in `project.yaml`.
3. In a label-free organization `analyze` and the take field take into the latest run's repo, else the only repo,
   else refuse with a pointer to To do; Take again takes into its run's repo.
4. Two organizations on one Jira project are allowed, with a note in the wizard.
5. A repo node shows its organization's To do cards with the repo preselected; a repo's count has no To do cards.
6. Jenkins credentials get a place but nothing reads them; `/add-project` is not changed.

## Left to the builder

- The names and shapes of new helpers, payload fields and the `/api/tree` response beyond what §5 fixes.
- How the wizard's JS is split between the two entry points, and the tree's styling within today's palette
  (`style.css`).
- Whether the credential checks (`/api/health/credentials`) check an inherited token once per organization or once
  per repo; once is preferred if it is simple.
- Test layout: unit tests next to today's (`tests/unit/test_config_loader*`, `test_skillflow_*`,
  `test_project_create_payload*`, the dashboard JS tests if any), test-first. The anti-goals are the regression tests
  to write first: an unchanged `config-live.example` loads to the same config; a labelled project's To do Take still
  labels then takes; a label-free Take writes no label.
