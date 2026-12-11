# Troubleshooting

What to do when Cleave isn't doing what you expect.

This doc is a user-facing reference for diagnosing common problems. For implementation/spec content, see [docs/features/](features/).

---

## First: ask an AI

Cleave's codebase is opinionated and the error messages are usually specific. Before diving into logs, try this:

1. Copy the relevant error log lines (from `/var/log/cleave/cleave-daemon.log`, or a skill run's `session/progress.log`).
2. Copy the command you ran and the run's Telegram message (its reason).
3. Paste it into Claude (or your AI assistant of choice) along with: "I'm running Cleave, a daemon that works tickets with a Claude Code skill session. Here's what happened: …"

AI assistants are particularly good at the following common categories of failure:

- Jira label / status / project-key mismatches
- GitHub PAT scope issues, or token expired
- Missing JDK on the host (Android/Kotlin projects fail their gates otherwise)
- Claude Code CLI auth not done (browser flow never completed)
- Gradle / AAPT2 cache corruption
- Git identity not set on the host
- A token in `.env` that cannot push or open PRs on the repo
- YAML schema mismatches in `config-live/`
- Telegram chat-id format (negative numbers for groups, positive for personal)

If the AI can't help, the rest of this doc covers the structured diagnostics.

---

## Diagnostic order (most useful first)

### 1. Dashboard health strip

If the dashboard is reachable, the **credential strip** on the Tickets view is the fastest signal — one chip per credential that needs attention (red / yellow / grey), with the env var name and the fix. It is hidden when everything is ok. See [docs/dashboard.md](dashboard.md#credential-strip) for what each check covers.

### 2. Pre-flight health check (CLI)

If the dashboard isn't reachable, run the same validators from the CLI without starting the daemon:

```bash
python -m health.runner --config config-live
```

It prints each project's check results. Use this in CI or when smoke-testing a new VPS.

### 3. Daemon log

```
/var/log/cleave/cleave-daemon.log
```

- Configurable via `global.yaml` → `logging.dir`
- If the configured dir isn't writable, the daemon falls back to `./data/`
- Rotating, 10 MB × 5 backups
- All `logger.warning` / `error` / `info` calls land here

Tail it during a poll cycle:

```bash
tail -f /var/log/cleave/cleave-daemon.log
```

### 4. A skill run's files

Every skill run keeps its ticket files, its session's settings, progress lines and raw output under `~/CleaveData/reviewer/skill/runs/<run id>/`, and the skill's notes (`REPORT.md`, the plan, `PR_DESCRIPTION.md`) in the notes directory of the skill checkout. The run's card on the dashboard's Tickets view shows its newest message and where its notes are. See [Where things live on the host](skill-flow.md#where-things-live-on-the-host).

### 5. Dry-run the daemon

```bash
source .env && python main.py --config config-live --dry-run
```

Loads the config and starts the dashboard with the skill flow and reviewer mode off: nothing is taken, written or pushed. Good for "does the config load at all?" questions.

### 6. Single-project / single-repo run

If a daemon serving many projects is misbehaving, narrow the blast radius:

```bash
source .env && python main.py --config config-live --project <project-id> --repo <repo-id>
```

Only that combination is processed.

### 7. Event Log on the dashboard

The Event Log view is a record of the daemon's activity. Filter by `skill_run_state`, `reviewer_job` or `switch_changed` to spot patterns. Useful when something *looks* wrong but a run's card alone isn't enough context.

---

## Common symptoms and where to start

| Symptom | First thing to check |
|---|---|
| Daemon won't start | `python -m health.runner --config config-live` then daemon log |
| Dashboard isn't reachable | Daemon log for "Dashboard:" line, then `dashboard.host`/`dashboard.port` in `global.yaml` |
| Jira tickets aren't being picked up | The tickets switch (`Tickets: paused`), the repo's `skill_flow` section and its startup line (`Skill flow: off for …`), Jira labels (trigger AND ignore, and the repo's label — see [docs/labels.md](labels.md)), `project_key`, and [When a ticket is taken](skill-flow.md#when-a-ticket-is-taken) |
| A run stopped (`stopped, waiting for you: <reason>`) | The reason in its message; [What parks a run](skill-flow.md#what-parks-a-run) lists them |
| Telegram messages don't arrive | `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` set, chat is on the allowlist (see [docs/telegram.md](telegram.md)) |
| Bot ignores my messages | Allowlist (chat id mismatch — `/status` from a different chat won't work). Daemon log shows `tg_message_received` events from allowed chats only |
| A run deferred (`deferred until …`) | A usage limit or a failing `claude` login; it starts again by itself, and the third deferral in a row stops it |
| Wizard validation fails | Live API check failed before writing config — credentials, scope, or unreachable host. The wizard tells you which |
| Wizard setup step fails (SETUP_FAILED) | `.claude/settings.json` present? Stale daemon? See [Project-creation problems](#project-creation--daemon-restart-problems) |
| A code/prompt edit didn't take effect | Restart the daemon — `pkill -f "main.py --config" && ./run.sh`. Watch for stale daemons on macOS |
| Removed project still on the dashboard | Restart the daemon — see [Project-creation problems](#project-creation--daemon-restart-problems) |
| Daemon was running but ran out of disk | Reviewer job clones under `~/CleaveData/reviewer/work/` and worktrees left in the skill checkouts; directories of the staged flow's old workspaces under `<workspaces.base_dir>` are no longer read and can be removed |

---

## Common environment fixes

Most environment issues — git identity, git remote auth, JDK installation, Claude Code CLI auth — are covered in the host-configuration section of [docs/setup-guide.md §1](setup-guide.md#host-configuration). Don't duplicate the recipes here; the setup guide is the source of truth.

The four most common host-config root causes:

- **Git identity not set** — `git config --global user.{name,email}` (otherwise the session's `git commit` refuses)
- **A GitHub login stored for the host user** — remove it: the session could push with it past every gate (see [deploy/README.md](../deploy/README.md#skill-flow-host-prerequisites), step 6)
- **Missing JDK** — Android/Kotlin projects fail their gates without `openjdk-17-jdk`
- **Claude Code CLI never authenticated** — run `claude` once interactively, complete the browser flow

---

## Project-creation & daemon-restart problems

### "+ New organization" wizard fails at the setup step

**Symptom:** The wizard reaches setup and Atlas reports `SETUP_FAILED` — e.g.
"Agent did not produce project.yaml" or "validator tools not available / blocked
pending shell approval".

- **Missing permissions file.** The setup agent runs as `claude -p` and needs
  `.claude/settings.json` to pre-approve file writes. It ships in the repo — if
  it's absent (old clone), Atlas stalls waiting for write approval that never
  comes. Confirm `ls .claude/settings.json`. On a dedicated host the agent's
  working directory is *outside* the repo, so the same allow-rules must also
  exist in the user-level `~/.claude/settings.json`, and the workspace base
  (`<workspaces.base_dir>`) must be listed in `permissions.additionalDirectories`.
- **Validators unavailable on the CLI path.** `validate_jira`/`validate_github`
  are in-process tools that exist only on the API adapter (`CLAUDE_API_KEY` set).
  On the CLI path the wizard validates credentials itself before submit, and
  `meta/input.md` carries `pre_validated: true` so the agent skips re-validation.
  If the agent still demands validation, you're almost certainly running a
  **stale daemon** — see below.

### A code change didn't take effect

Python modules and the setup agent's prompt are read at **startup**; Cleave's skills (`plugins/cleave/`) are copied at each run's prepare. Restart the daemon:
`pkill -f "main.py --config" && ./run.sh`.

**macOS pkill gotcha:** the Homebrew interpreter shows as `Python` (capital P),
so `pkill -f "python main.py"` matches nothing and stale daemons accumulate —
the oldest keeps port 8080 and serves outdated behavior. Always match on
`main.py --config`. Verify exactly one daemon: `pgrep -fl "main.py --config"`.

### Removed project still shows on the dashboard

- Hot-reload is **add-only**; it does not drop already-loaded projects from
  memory. Restart the daemon after a removal.

---

## When to file a bug

If you've gone through the above and the failure is in the skill flow, reviewer mode, the dashboard, or an integration adapter — and the AI assistant agrees it isn't a config issue — open a GitHub issue with:

- Cleave version (`./run.sh` prints it on startup, or `python main.py --config config-live --help` after install)
- The run's Telegram message or card (redact tokens)
- The daemon log lines around the failure
- The run's `session/progress.log`, if the failure is in a session

---

## See also

- [docs/dashboard.md](dashboard.md) — credential strip details
- [docs/telegram.md](telegram.md) — Telegram-side diagnostics (`/status`, intent classification)
- [docs/labels.md](labels.md) — Jira label semantics
- [docs/setup-guide.md](setup-guide.md) — full installation reference, including pre-flight checks
- [deploy/README.md](../deploy/README.md) — production-only concerns (systemd, log rotation)
