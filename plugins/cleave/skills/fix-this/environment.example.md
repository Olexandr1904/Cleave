# Environment — acme/app on the Cleave host

The example of a repo's environment file. Copy it beside the repo's YAML in the Cleave config, name the copy
in `skill_flow.environment_file`, replace every value below with the repo's and the host's own (`acme/app`,
`tracker.example.com`, `com.acme.app`, `<path on the host>`), and drop this paragraph. Cleave places the copy
as `environment.md` beside this skill for each run, and the session is given the file whole: it must hold
no secret.

This checkout is Cleave's skill checkout. Every session here is started by Cleave, an orchestrator, and
Cleave's host notes in the first prompt outrank anything below that disagrees with them.

## Network / VPN

No VPN is needed. The session has **no network credentials**: Cleave's settings deny `gh`, `curl`,
`wget`, `git fetch/pull/push/ls-remote/remote/config/credential`. A refused command is a step to skip
and record, not a failure. Gradle still reaches its Maven repositories.

## Tracker — Jira (`tracker.example.com`)

Read-only, and not reachable from here. Cleave saved the ticket (description, comments, attachments,
parent) under `ai_instructions/<KEY>/ticket/`: read it there. Never fetch it. There is no fallback:
what is not in the saved copy is a gap to name.

## Git host — GitHub (`acme/app`)

- No token in this session. Cleave pushes the branch and opens the PR after its own checks.
- STOP 1 search: local only. `git branch -a --list '*<KEY>*'` in this checkout, plus the branches and
  PRs Cleave lists in its host notes. The branch Cleave names as its own attempt is not someone
  else's work: ignore it and do not read it.
- `gh` is denied here; do not try it.

## Branch, base and worktree

- **Base branch:** `develop`.
- **Branch name:** `bugfix/<KEY>-<short-kebab-summary>` for `fix-this`,
  `task/<KEY>-<short-kebab-summary>` for `implement-this` (the summary in lower-case English words).
- **Worktree path:** `.claude/worktrees/<KEY>` inside this checkout.
- **When `git fetch origin develop` fails:** it always does here (denied). Cleave fetched
  `origin/develop` just before the session: use it as it is.
- **After the work:** do not push and do not remove the worktree. Cleave pushes, and removes the
  worktree itself after the operator's verdict.

```
git worktree add --no-track -b <branch> .claude/worktrees/<KEY> origin/develop
git rev-parse --abbrev-ref '<branch>@{u}'
```

The second command must fail with "no upstream configured".

**Copy into the worktree before building:** `local.properties`.

## Build, test, linter

Tasks are in `CLAUDE.md` → Build & Development Commands. In a worktree every Gradle task needs
`-x installGitHook`. This example host has 16 GB shared with a CI runner that builds the same repo:
always pass `--no-daemon`, and never build two things at once (drop or replace this sentence for a
host without such a neighbour). Gradle dependencies come from the host's shared `~/.gradle` cache.

- One test class:
  `./gradlew :app:testDebugUnitTest --tests "com.acme.app.ClassName" -x installGitHook --no-daemon --init-script <path on the host>/app.test-heap.init.gradle`
- All unit tests: the same without `--tests`. The `--init-script` is this example host's own: it gives
  the test JVM a 2 GB heap, without which the suite fails with OutOfMemoryError on any branch (drop
  the argument, or put the repo's own script in its place, for a repo that has no such script).
- Build: `./gradlew :app:assembleDebug -x installGitHook --no-daemon`
- Linter (what the repo's pre-push hook and CI run):
  `./gradlew detekt -x installGitHook --no-daemon`, then
  `./gradlew :app:detektDebug -x installGitHook --no-daemon`, one call each.
- The full suite and the build take many minutes each: iterate on one class, run the full suite once
  at the end. After the session, Cleave runs the same test, lint and build commands as its own gates.

## Running the app

No emulator and no device on this host. Skip the run-the-app step and report it as not run
(`tested: partial`).

## Plans (used by `implement-this`)

In this order: the path the ticket names; `ai_instructions/<KEY>/`; `docs/superpowers/plans/`
(plans of an epic live under the epic's key, e.g. `docs/superpowers/plans/<EPIC-KEY>/`); `ai_tasks/`.

## Commit message (only when the user asks)

Convention in `.github/git-commit-instructions.md`. Cleave asks for the commit after the work.

## Shell traps

- macOS: BSD `sed` (`sed -i ''`), no GNU `timeout`.
- Gradle without `--no-daemon` leaves a daemon holding gigabytes of RAM on a shared host.
