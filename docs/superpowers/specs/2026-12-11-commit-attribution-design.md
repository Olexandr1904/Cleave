# Commit attribution switch — design

Status: approved by the operator, 2026-12-11 (one switch for both traces).

## Intent
Cleave leaves two traces of itself in a repo's history: the commit author (`Cleave Bot <cleave@pipeline.local>`,
from `git.commit_author_name` / `git.commit_author_email`) and the `Co-Authored-By: Claude …` trailer the Claude Code
session adds to the commits it makes. Some forges refuse a push whose committer email is not the pushing user's, and
some teams want commits that read as the operator's own. One optional switch turns both traces on or off.

## Goals
- G1 One boolean, `git.cleave_attribution`, default `true` = exactly today's behaviour.
- G2 Settable for the whole daemon (global.yaml), for an organization (project.yaml) and for one repo
  (repos/<repo>.yaml); the usual cascade, the lowest level that sets it wins.
- G3 `false`: commits made by the skill session and by the reviewer's address job carry the host's own git identity
  (Cleave sets no author/committer), and the session's Claude Code settings switch the commit and PR attribution off.
- G4 The operator can set it without editing YAML: the dashboard's Settings view (the daemon-wide default) and the
  wizard's Organization step (a new organization).

## Non-goals
Rewriting existing commits; per-ticket control; changing the PR body's or the tracker comment's wording; changing
`/add-project`.

## Anti-goals
- A config without the key must load and behave exactly as today.
- With the switch off, Cleave must never fall back silently to an empty identity: when the host has no
  `user.name`/`user.email`, the existing git-identity health check must say so before a commit fails.

## Design
- Schema: `GitConfig.cleave_attribution: bool = True`. project.yaml and global.yaml may carry `git.cleave_attribution`
  (and only that key of `git` if the loader restricts what an upper level may set); a non-boolean is a ConfigError
  naming file and field.
- Skill session (`orchestrator/skillflow/session.py` `skill_env`, `skill_settings_json`; caller
  `orchestrator/skillflow/runner.py` ~650): off → no GIT_AUTHOR_*/GIT_COMMITTER_* in the environment; the settings
  file gets Claude Code's attribution settings turned off (`"attribution": {"commit": "", "pr": ""}` and the older
  `"includeCoAuthoredBy": false` — confirm the exact keys against the Claude Code settings documentation). On → the
  settings file is byte-identical to today's.
- Reviewer (`main.py` ~186 `commit_author`, `orchestrator/reviewer/posting.py` ~880, the reviewer session's settings
  in `orchestrator/reviewer/session.py`): off → the address job's commit uses the host identity; the same settings
  keys.
- Settings view: a "Commit attribution" section with one checkbox, "Cleave signs its commits (author Cleave Bot and
  the Co-Authored-By line)", reading and writing the daemon-wide default the way the Telegram language setting is
  read and written; it says when it takes effect (the next run / restart, whichever the existing mechanism gives).
- Wizard, Organization step (new organization only): the same checkbox, checked by default; unchecked writes
  `git: {cleave_attribution: false}` into project.yaml; checked writes nothing.
- Docs: configuration-cascade.md, setup-guide.md, dashboard.md (Settings, wizard), skill-flow.md where the commit
  identity is described.

## Left to the builder
Where exactly the global default is stored and how Settings writes it (follow the existing settings mechanism);
test layout.
