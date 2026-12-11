# Cleave

Autonomous AI-driven software development pipeline.

Cleave is a daemon. Drop a Jira ticket with the right label and Cleave picks it up, a Claude Code session runs a skill on it in the repo's checkout, Cleave opens the PR, and the session's questions come to you on Telegram. A human reviews and merges the PR — there is no auto-merge.

## What it does

A typical ticket's life:

1. You create a Jira ticket and add the trigger label (default `ai-pipeline`) and the repo's label.
2. The label scan takes it: it gets a skill run, shown on the dashboard's Tickets view at [http://localhost:8080](http://localhost:8080), and moves to in progress in Jira.
3. One `claude` session runs the repo's skill for it (Cleave's own `cleave:fix-this` for bugs and `cleave:implement-this` for tasks, or the repo's own skills).
4. The session's questions and stops come to you in Telegram; your reply goes back to the same session. In manual mode a separate read-only session reviews the plan of Cleave's skills before you approve it.
5. Cleave checks the commit, runs the repo's test, lint and build gates (a failing gate goes back to the session), pushes the branch and opens a PR ready for review.
6. The ticket moves to in review in Jira, with a `PR opened: <url>` comment.

In auto mode the skill runs unattended; a question still waits for you.

## Features

### Skill flow
One `claude` session per ticket runs a skill, Cleave's own or the repo's, in a long-lived checkout of the repo; the session holds no forge, tracker or Telegram token, and Cleave makes every network write itself. Runs are taken by the label scan, by `analyze ACME-1` in Telegram, or from the dashboard's To do column. Per-ticket model selection via Jira label. ([skill flow](docs/skill-flow.md))

### Integrations
- **Anthropic Claude** — Claude Max/Pro subscription via the [Claude Code CLI](https://docs.claude.com/en/docs/claude-code) (no API key needed) or Anthropic API key — auto-detected.
- **Jira Cloud** — label-triggered polling with AND semantics, status moves when a ticket is taken and when its PR opens. ([labels reference](docs/labels.md))
- **GitHub** — push, PR open, and reviewer mode's reviews and replies (no auto-merge). ([docs](docs/features/github-integration.md))
- **Telegram** — one live message per ticket and PR, reply-to-answer, free-text intent classification, inline action buttons. ([commands reference](docs/telegram.md))

### Reviewer mode
On repos with `reviewer.enabled`, reviews and re-checks of the PRs where it is your turn now run unattended (the repo's own review process, in an isolated Claude Code session on your claude.ai login) and the result comes to Telegram; you post it by replying to the message (`post 1 2 4 approve`). Cleave posts only the numbers you name, through the repo's own poster tool (a dry run first), only at the head that was reviewed, and checks on GitHub afterwards that it landed. ([Telegram](docs/telegram.md#replying-to-reviewer-messages), [dashboard](docs/dashboard.md#reviews-view))

### Dashboard
Embedded web UI at [http://localhost:8080](http://localhost:8080) — a sidebar tree of your organizations and their repos, and for the one selected (or All) two tabs: Tickets (the skill runs, their buttons and the To do column, with the tickets switch panel and the credential strip) and Reviews (the PRs that involve you on repos with reviewer mode on); Event Log, Settings (model picker, Telegram language, quiet hours), and a wizard (**+ New organization**, or **+ repo** on an organization) that checks credentials live, clones the repo, drafts its facts for you to correct, writes the skill flow's config and restarts the daemon. ([dashboard reference](docs/dashboard.md))

### Operations
Auto / manual mode, Approve / Drop / a reply from the dashboard or Telegram, a run deferred on a usage limit starts again by itself, running/paused switches for tickets and reviews, project hot-reload (a project added on disk is loaded by the running daemon, its tracker and forge registered; the skill flow serves its repos after a restart). 3-level config cascade — `global.yaml` → organization (`project.yaml`) → repo; an organization's forge and CI credentials are given once, in `project.yaml`, and every repo inherits them. ([config docs](docs/features/configuration-cascade.md))

### Planned
Jenkins. See [docs/features/index.md](docs/features/index.md).

---

## Quick Start

The happy path uses the dashboard wizard — no manual YAML editing on first run.

```bash
# 1. Clone and install
git clone <repo-url> && cd cleave
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# 2. Secrets — copy the template and fill in your tokens
cp environment.template .env
$EDITOR .env

# 3. Verify the Claude Code permissions file is present (used by /add-project in this checkout)
ls .claude/settings.json   # must exist — it's committed to the repo

# 4. Start the daemon (auto-detects Claude Code CLI auth or CLAUDE_API_KEY)
./run.sh
```

Then open [http://localhost:8080](http://localhost:8080) → click **+ New organization** in the sidebar → the wizard checks your Jira, GitHub (or GitLab), and Telegram credentials against live APIs, clones the repo, has a read-only `claude` session draft the repo's commands and facts for you to correct, and writes `config-live/projects/<id>/project.yaml` (the organization: its tracker, Telegram and forge) and `repos/<repo>.yaml` (with `repos/<repo>.environment.md` when the repo uses Cleave's skills). Leave Jira's trigger labels empty and the organization is label-free: Cleave writes no label to its tickets and takes them only from the To do column. **+ repo** on the organization's row adds another repo to it, asking for no credential again. The repo is served after a restart: **Restart daemon** on the wizard's last screen does it when launchd or systemd runs the daemon; under `./run.sh`, stop it and start it again. The last screen also lists what is left on the host ([dashboard](docs/dashboard.md#-new-organization-wizard), [host prerequisites](deploy/README.md#skill-flow-host-prerequisites)).

**Tickets start paused.** The first daemon start creates `~/CleaveData/reviewer/reviewer.db` with the **tickets** switch paused and reviews running, so Cleave takes no ticket until you send `tickets start` in Telegram or click the `Tickets: paused ⏸` pill on the Tickets view to switch it to running. The switches survive restarts. ([dashboard](docs/dashboard.md#tickets-switch-panel), [Telegram](docs/telegram.md#switch-commands))

For a dry run, which loads the config and starts the dashboard with the skill flow and reviewer mode off (nothing is taken, written or pushed):

```bash
source .env && python main.py --config config-live --dry-run
```

### Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Python | 3.10+ | Daemon runtime |
| Node.js | 18+ | Required to install Claude Code CLI via npm |
| Git | 2.x+ | The skill checkout, the review clones, commits and pushes |
| JDK | 17+ | Only for Android/Kotlin projects (the gates and the session run `./gradlew`) |

Cleave runs on **Linux and macOS**. On macOS, use the launchd plist in `deploy/` instead of the systemd unit — see [deploy/README.md](deploy/README.md) and [docs/setup-guide.md](docs/setup-guide.md).

### Required env vars

| Var | Where to get it |
|---|---|
| `CLAUDE_API_KEY` | [console.anthropic.com](https://console.anthropic.com) — leave empty if using Claude Code CLI auth |
| `JIRA_URL`, `JIRA_EMAIL`, `JIRA_TOKEN` | [id.atlassian.com/manage/api-tokens](https://id.atlassian.com/manage/api-tokens) |
| `GITHUB_TOKEN` | [github.com/settings/tokens](https://github.com/settings/tokens) — `repo` scope |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Bot via [@BotFather](https://t.me/BotFather), chat id via [@userinfobot](https://t.me/userinfobot) |

For the full setup walkthrough including manual YAML editing, see [docs/setup-guide.md](docs/setup-guide.md).

---

## A skill run's states

```
queued ──► running (prepare, session turns, commit) ──► gates ──► pr_open
              │
              ├─► waiting       the session asked you; a reply or Approve resumes it
              ├─► stopped       the skill stopped, or Cleave stopped the run; Approve continues it
              ├─► interrupted   a restart cut it; Approve continues it
              ├─► deferred      usage limit or claude login; starts again by itself
              ├─► no_change     nothing to publish; a reply resumes the session
              └─► failed / dropped
```

The states and what each takes are in [docs/skill-flow.md](docs/skill-flow.md#states).

---

## Documentation

User-facing references:

- [Setup guide](docs/setup-guide.md) — full install walkthrough, prerequisites, manual YAML config
- [Dashboard](docs/dashboard.md) — every view and button
- [Telegram bot](docs/telegram.md) — every command, free-text intent, inline button
- [Skill flow](docs/skill-flow.md) — how a ticket is taken, worked and published
- [Jira labels](docs/labels.md) — trigger, ignore, model selection, repo routing
- [Troubleshooting](docs/troubleshooting.md) — diagnostics + the "ask an AI" tip
- [Production deployment](deploy/README.md) — systemd, launchd, the skill flow's host steps, rollback

Implementer/spec docs:

- [Project reference](docs/README.md) — the architecture in one read
- [Feature tracker](docs/features/index.md) — every shipped and planned feature, by area
- [Contributing](CONTRIBUTING.md)
