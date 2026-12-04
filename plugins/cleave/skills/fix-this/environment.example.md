# Environment — <<FILL: the repo's name, e.g. acme/app>> on the Cleave host

The template of a repo's environment file. Copy it beside the repo's YAML in the Cleave config, name the copy
in `skill_flow.environment_file`, replace every `<<FILL: …>>` mark below with the repo's and the host's own
value, and drop this paragraph; `add-project` fills the file for you. Cleave refuses a file with a mark left
in it. Cleave places the copy as `environment.md` beside this skill for each run, and the session is given
the file whole: it must hold no secret.

This checkout is Cleave's skill checkout. Every session here is started by Cleave, an orchestrator, and
Cleave's host notes in the first prompt outrank anything below that disagrees with them.

## Network

The session has **no network credentials**: Cleave's settings deny `gh`, `curl`, `wget`,
`git fetch/pull/push/ls-remote/remote/config/credential`. A refused command is a step to skip and record,
not a failure.

## Tracker

<<FILL: the tracker's kind and host, e.g. Jira at tracker.example.com>>. Read-only, and not reachable from
here. Cleave saved the ticket (description, comments, attachments, parent) under
`ai_instructions/<KEY>/ticket/`: read it there. Never fetch it. There is no fallback: what is not in the
saved copy is a gap to name.

## Git host

<<FILL: the forge and the repo's name on it, e.g. GitHub, acme/app>>.

- No token in this session. Cleave pushes the branch and opens the PR after its own checks.
- STOP 1 search: local only. `git branch -a --list '*<KEY>*'` in this checkout, plus the branches and
  PRs Cleave lists in its host notes. The branch Cleave names as its own attempt is not someone
  else's work: ignore it and do not read it.
- `gh` is denied here; do not try it.

## Branch, base and worktree

- **Base branch:** <<FILL: the base branch, e.g. main>>.
- **Branch name:** <<FILL: the branch name pattern for fix-this, e.g. bugfix/<KEY>-<summary>, kebab case>>
  for `fix-this`, <<FILL: the branch name pattern for implement-this, e.g. task/<KEY>-<summary>, kebab case>>
  for `implement-this` (the summary in lower-case English words).
- **Worktree path:** <<FILL: the worktree directory inside this checkout, e.g. .claude/worktrees>>/<KEY>.
- **When `git fetch origin <base>` fails:** it always does here (denied). Cleave fetched
  `origin/<base>` just before the session: use it as it is.
- **After the work:** do not push and do not remove the worktree. Cleave pushes, and removes the
  worktree itself once it no longer needs it.

```
git worktree add --no-track -b <branch> <<FILL: the worktree directory, as above>>/<KEY> origin/<<FILL: the base branch, as above>>
git rev-parse --abbrev-ref '<branch>@{u}'
```

The second command must fail with "no upstream configured".

**Copy into the worktree before building:** <<FILL: the untracked files a build needs, or "nothing">>.

## Build, test, linter

- One test class or file: <<FILL: the command that runs one test class or file>>
- All tests: <<FILL: the command that runs every test>>
- Build: <<FILL: the build command>>
- Linter: <<FILL: the linter command(s), one call each>>
- <<FILL: free notes on these commands: how long they take, what the host needs; or drop this line>>
- Iterate on one test class or file; run the full suite once at the end.
- After the session, Cleave runs the same test, lint and build commands as its own gates.

## Running the app

<<FILL: how to run the app on this host; or that it cannot be run here, so the step is skipped and reported as not run (tested: partial)>>

## Plans (used by `implement-this`)

In this order: <<FILL: where plans are kept, e.g. the path the ticket names, then ai_instructions/<KEY>/>>.

## Commit message (only when the user asks)

<<FILL: the file of the repo that holds the commit convention, or the convention in a line>>. Cleave asks
for the commit after the work.

## What this repo owns

<<FILL: what is built from this repo, and what it only talks to: the services, the back ends, the hardware>>

## Shared base layer

<<FILL: the list of files whose change is a ticket of its own; or where in the repo that list is kept; or None.>>

## Traps

<<FILL: the traps of this host or this build, one per line>>

Drop this section when there are none.
