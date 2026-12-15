# A base branch per ticket

Status: approved by the operator on 2026-12-15, in chat.

## Why

A skill-flow repo has one base branch today: `vcs.default_branch`. The skill checkout moves to it, the session
starts the ticket's worktree from it, the gates diff against it, and the PR targets it. Some repos
need a different base for some tickets, for example:

- **Feature-test tickets** (label `feature-test`, or a branch `feature/<KEY>` already on the forge) are built
  on `feature/<KEY>`; their own branch is the bare key `<KEY>`, and the PR goes into `feature/<KEY>`.
- **A bug found on an MR build**: the ticket's description or comments name `MR-<n>` (as CI jobs often name MR
  `!<n>`) or link the MR. The fix is built on that MR's source branch and its PR goes into it.
- **Urgent or Blocker bugs** are built on a release branch such as `stage`.
- **Everything else** stays on the default branch.

Nothing in Jira says "found on an MR build" except the ticket's own text.

## Goals

- Rules in the repo's YAML pick a base for each run: first rule that matches wins; no rule matches → the default
  branch. A repo without rules behaves exactly as today.
- The chosen base and the reason are told to the operator: in the run's Telegram/dashboard message when the run
  starts, and in the PR description.
- Every place that uses the base uses the run's base: the checkout's fetch and move, the session's prompt, the
  diff of changed files, commits-ahead, the push guard, the PR target, and the gate commands.
- A rule may also fix the run's branch name (`{key}` for feature-test tickets); the session is told to use it.

## Non-goals

- No UI to edit rules; the YAML only (the dashboard may show the chosen base as text if that is cheap).
- No guessing beyond the rules: no LLM decides the base.
- Reviewer mode (answering PR comments) is unchanged: it works on the PR, whose target is already right.

## Anti-goals

- A run must never silently build on the wrong base. When a rule matched but its base does not exist on the
  forge (label `feature-test`, no `feature/<KEY>`), the run stops with a clear reason instead of falling back.
- Existing repos and stored runs keep working: a stored run without a base fact uses the default branch.

## Config

In `repos/<repo>.yaml`, under `skill_flow`:

```yaml
skill_flow:
  base_rules:
    - labels: [feature-test]          # any of these labels on the ticket
      base: "feature/{key}"
      branch: "{key}"                # optional: the run's branch name
    - branch_exists: "feature/{key}" # this branch is on the forge
      base: "feature/{key}"
      branch: "{key}"
    - mr_in_ticket: true             # the ticket text names an open MR of this repo
      base: "{mr_branch}"            # that MR's source branch
    - types: [Bug, Sub-bug]          # issue type is one of these
      priorities: [Urgent, Blocker]  # and priority is one of these
      base: stage
```

- Conditions in one rule are ANDed. A rule needs at least one condition and a `base`.
- Placeholders: `{key}` (the ticket key), `{mr_branch}` (only with `mr_in_ticket`).
- `mr_in_ticket`: search the description and the comments, newest comment first, then the description, for
  `MR-<digits>` (case-insensitive, word boundary) and for a link to this repo's merge request
  (`.../-/merge_requests/<n>` on GitLab, `.../pull/<n>` on GitHub). The first mention found whose MR/PR is open
  on the forge gives `{mr_branch}`. None open → the rule does not match.
- Gate commands may hold `{base}`; it is replaced (plain string replace, not `str.format`) with the run's base.
  E.g. `git diff origin/{base}...HEAD` or `TARGET_BRANCH={base} ./lint.sh`.
- The config loader refuses a malformed rule with a clear message (unknown key, no condition, no base,
  `{mr_branch}` without `mr_in_ticket`).

## Where it happens

- The base is chosen once per run, in the runner's prepare step, before the checkout is fetched/moved, and stored
  in `run.facts` (`base_branch`, `base_reason`, and `branch_name` when a rule fixes it). A run that already has a
  base keeps it (Approve re-prepares; the base must not change under a run).
- The ticket's labels, type, priority, description and comments come from the tracker; the MR's source branch and
  state from the VCS adapter (a new method on the VCS interface, implemented for GitLab and GitHub).
- A tracker or forge error while choosing stops the run with the error class (as the other host facts do).

## Left to the builder

- Exact names of the new functions and the new VCS method, and where the rule matcher lives (a small module of its
  own under `orchestrator/skillflow/` is expected).
- The wording of the messages, in the style of the existing ones (English; the Telegram texts follow the existing
  localisation mechanism if the start message is localised).
- Docs: `docs/skill-flow.md` (or the doc that describes the skill-flow YAML) gets a section on `base_rules`.
