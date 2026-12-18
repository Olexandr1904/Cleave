# Reviewer Mode on GitLab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reviewer mode (board, review, re-check, address and findings fixes, board moves) works on a self-hosted GitLab repo, and a repo's process document may live in the repo or beside its YAML.

**Architecture:** The reviewer core already calls three parts per repo through duck-typed seams (`RepoContext.forge`, `.readiness`, `.poster`). Phase 1 makes those seams forge-neutral without changing anything a GitHub user sees (errors carry a status, the poster returns parsed runs, the post check moves behind the reader, texts take the forge's name). Phase 2 adds built-in GitLab implementations of the three parts, the process-document file, the clone on GitLab, the moves, the dashboard and the wiring.

**Tech Stack:** Python 3.10+ asyncio, httpx, pytest + pytest-asyncio + respx, Starlette dashboard, vanilla JS with `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-17-gitlab-reviewer-design.md`

## Global Constraints

- **GitHub behavior is unchanged.** Every existing test keeps asserting the same GitHub behavior; test doubles and constructors may be updated to new seams, an assertion about what the operator or GitHub sees may not.
- **Known failures before this work** (on master, not ours): `tests/integration/test_jira_adapter.py::test_build_jql_ands_multiple_trigger_labels`, `tests/unit/test_reviewer_poster_output.py::test_deep_nesting_is_not_understood`, `tests/unit/test_skillflow_checkout.py::test_unusable_paths_are_checkout_errors`, `tests/unit/test_skillflow_checkout.py::test_remove_worktree_tells_a_path_it_cannot_resolve`. Any other failure is ours.
- **No commits, no pushes.** The operator commits. Work stays uncommitted on branch `feat/gitlab-reviewer`.
- **No employer names** anywhere in the repo: examples use `Initech`, `gitlab.example.com`, `team/example-repo`.
- All repo content in English. Match the surrounding code's style (docstrings that say what, comments that say why, line length as the file has it).
- The forge token never reaches a disk, a URL, a git config or the model's session.
- GitLab REST v4 only, endpoints that exist in GitLab 15.x; a write is one request, never retried (as `GitHubForgeReader._write`).
- Telegram texts go through `tr()` and get a Ukrainian entry in `orchestrator/tg_uk/reviewer.py` when they are new or their English template changes.
- Run Python tests with `.venv/bin/python -m pytest`; JS tests with `node --test tests/js/<file>.test.mjs`.

## Review Focus

1. **A GitLab MR whose head moves between the dry run and the post** — nothing posts, the operator gets the head-moved line (Task 11 test `test_gitlab_post_refuses_moved_head`).
2. **A partial GitLab post** (the 3rd of 5 discussions fails) — Telegram names the numbers that landed and the rest, a second post skips the landed ones through the ledger (Task 11 tests `test_gitlab_partial_post_names_landed` and `test_gitlab_repost_skips_ledger`).
3. **GitLab answers 401/403** on a poll, a job or a move — the repo pauses exactly like a GitHub repo with a failing token, and the text names GitLab (Task 9 test `test_gitlab_move_refused_when_token_failing`, Task 14 test `test_gitlab_context_token_failing_pauses`).
4. **A GitLab nested group path** (`team/sub/example-repo`) — clone, links, allowed links and the body checks accept it (Task 6 test `test_gitlab_clone_nested_group`, Task 12 test `test_gitlab_allowed_links_nested_group`).
5. **A GitHub repo after all of this** — the same Telegram text byte for byte (Task 3 test `test_github_texts_unchanged`).

---

## File Map

| File | Responsibility |
|---|---|
| `orchestrator/reviewer/forge.py` (new) | `ForgeError` (moved from `forge_github.py`, re-exported there), the `ForgeReader` Protocol, `ReviewCheck` |
| `orchestrator/reviewer/forge_words.py` (new) | the current forge's name and PR sign, a ContextVar like the Telegram language |
| `orchestrator/reviewer/forge_github.py` | gains `check_review`, `pr_url`, `commit_url`; error statuses |
| `orchestrator/reviewer/forge_gitlab.py` (new) | `GitLabForgeReader`: reads, writes, `check_review` |
| `orchestrator/reviewer/readiness_gitlab.py` (new) | `GitLabReadiness` and the pure turn rules |
| `orchestrator/reviewer/anchors.py` (new) | anchor map from a diff; where an item posts |
| `orchestrator/reviewer/poster.py` | `PosterRun`; `CommandPoster` parses its tool's output |
| `orchestrator/reviewer/poster_gitlab.py` (new) | `GitLabPoster`: review and replies, ledger |
| `orchestrator/reviewer/posting.py` | reads `PosterRun`, calls `forge.check_review`, forge URLs |
| `orchestrator/reviewer/clone.py` | `ReviewClone` takes git user, host and the PR ref pattern |
| `orchestrator/reviewer/prepare.py` | process doc file copy, anchors, GitLab FILES/CHANGED |
| `orchestrator/reviewer/session.py` | prompts name the copied document and the forge |
| `orchestrator/reviewer/service.py` | status matching, forge-aware moves, GitLab Re-run CI, doc_file |
| `orchestrator/reviewer/messages.py`, `grammar.py`/`actions.py` | no Request changes on GitLab |
| `orchestrator/reviewer/report_edit.py` | GitLab body checks |
| `orchestrator/reviewer/lines.py`, `merge_block.py`, `orchestrator/tg_uk/reviewer.py` | texts take `{forge}` / `{ref}` |
| `config/schemas.py`, `config/config_loader.py` | GitLab accepted, kinds, `doc_file`, `address_doc_file`, per-forge defaults |
| `main.py` | GitLab contexts, allowed links |
| `dashboard/reviews_api.py`, `dashboard/static/js/reviews*.js` | forge, avatars, links, labels |
| `config-live.example/projects/example-project/repos/` | GitLab repo example and the process document templates |
| `docs/dashboard.md`, `docs/telegram.md`, `docs/features/gitlab-integration.md` | the user docs |

---

## Phase 1 — Forge-neutral seams (GitHub unchanged)

### Task 1: Forge errors with a status, the reader Protocol, the post check behind the reader

**Files:**
- Create: `orchestrator/reviewer/forge.py`
- Modify: `orchestrator/reviewer/forge_github.py`, `orchestrator/reviewer/posting.py` (`_verify`, `_differs`, the partial block of `_post_review`, `_approve`, `_replies_dry_run` URL, `push_fix` commit URL), `orchestrator/reviewer/service.py:749,755,799`, `orchestrator/reviewer/prepare.py:29,227`
- Test: `tests/unit/test_reviewer_forge.py` (new), `tests/unit/test_reviewer_forge_github.py`, `tests/unit/test_reviewer_posting.py`

**Interfaces:**
- Produces:
  - `forge.ForgeError(text: str, unavailable: bool = False, *, status: int | None = None)`; property `status: int | None` = the explicit one, else parsed from a text `"<Forge> <3 digits>"`. `forge_github.ForgeError` is the same class (re-export).
  - `forge.ReviewCheck` frozen dataclass: `why: str | None` (None: the post-condition holds), `landed: tuple[tuple[int, str], ...]` ((1-based unit index, url) of each planned unit the forge shows, in order, a prefix of the plan), `ids: tuple[int, ...]` (ids recorded as `Post.review_ids`), `new: bool` (the forge shows something new by the operator).
  - `forge.ForgeReader` Protocol with today's methods plus `async check_review(number: int, me: str, before: set[int], plan: DryRunPlan, event: str, head: str) -> ReviewCheck` (one read; posting loops), `pr_url(number: int) -> str`, `commit_url(sha: str) -> str`, and `name: str` ("GitHub").
  - `GitHubForgeReader.check_review` = today's `_verify` one read + `_differs` + the `shown` computation of the partial block; `pr_url` = `https://github.com/{owner}/{repo}/pull/{n}`; `commit_url` = `https://github.com/{owner}/{repo}/commit/{sha}`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/unit/test_reviewer_forge.py
def test_status_parsed_from_text():
    assert ForgeError("GitHub 405").status == 405
    assert ForgeError("GitLab 409").status == 409
    assert ForgeError("branch moved").status is None
    assert ForgeError("x", status=422).status == 422

def test_text_is_unchanged():
    assert str(ForgeError("GitHub 502", unavailable=True)) == "GitHub 502"
```
In `test_reviewer_forge_github.py`: `test_check_review_holds`, `test_check_review_counts_comments`, `test_check_review_wrong_state`, `test_check_review_partial_prefix` — the same cases `test_reviewer_posting.py` covers today for `_verify`/partial, against `GitHubForgeReader.check_review` with respx.

- [ ] **Step 2: Run them to see them fail** — `.venv/bin/python -m pytest tests/unit/test_reviewer_forge.py tests/unit/test_reviewer_forge_github.py -q`; expected: ImportError / AttributeError.

- [ ] **Step 3: Implement.** Move `ForgeError` into `forge.py` with `status`; `_forge_error` passes `status=`. Callers compare `e.status` (405, 409, 422) and `e.status in (401, 403)` instead of strings; `"branch moved"` stays a text compare. `posting._verify` keeps its read loop (`verify_reads`, `verify_wait`) and calls `ctx.forge.check_review` each read; the partial block uses `check.landed`/`check.ids`/`check.new` instead of filtering reviews; `_shown_text`/`_check_steps` take `ctx.forge.pr_url(number)`; the pushed-fix link uses `ctx.forge.commit_url(sha)`. `RepoContext.forge` is annotated `ForgeReader`. Fake forges in the posting tests gain `check_review` (delegating to the same logic over their fake reviews), `pr_url`, `commit_url`, `name`.

- [ ] **Step 4: Run the whole reviewer suite** — `.venv/bin/python -m pytest tests/unit -q -k "reviewer or dashboard_reviews or main_reviewer"`; expected: all pass but the known `test_deep_nesting_is_not_understood`.

### Task 2: The poster returns a parsed run

**Files:**
- Modify: `orchestrator/reviewer/poster.py`, `orchestrator/reviewer/posting.py` (`_dry_run`, the confirm parse in `_post_review`, `_replies_dry_run`, the replies confirm, `_tool_failure`, `_dry_run_failure`, `_held_anyway`, `_replies_verified`'s use of `result`)
- Test: `tests/unit/test_reviewer_poster.py`, `tests/unit/test_reviewer_posting.py`, `tests/unit/test_reviewer_posting_replies.py`

**Interfaces:**
- Produces: `poster.PosterRun` frozen dataclass: `timed_out: bool`, `returncode: int`, `failure: str` (`_tool_failure`'s text, "" when it ended well), `dry_failure: str` (`_dry_run_failure`'s text), `parsed: Any` (`ReviewDryRun` | `list[tuple[int, int, str]]` | `list[dict]` steps | `list[dict]` results | `None`), `unknown: str` (why the output was not understood; "" otherwise). `CommandPoster.review(clone_dir, values, *, confirm) -> PosterRun` and `.replies(...) -> PosterRun` run the tool and parse with today's `poster_output` parsers. The poster Protocol: `review`, `replies`, `repo: str`.
- The payload dicts of a `ReviewDryRun` keep `poster_output`'s shape (`commit_id`, `event`, `comments[{path, line, side, body}]`, `body`); a non-command poster fills `commit_id` with the head and `side` with `"RIGHT"`.

- [ ] **Step 1: Write the failing tests** — in `test_reviewer_poster.py`: `test_review_dry_run_is_parsed` (a fake tool printing a valid dry run → `run.parsed` is a `ReviewDryRun`, `run.unknown == ""`), `test_review_output_not_understood` (garbage stdout → `parsed is None`, `unknown` names it), `test_timed_out_run_texts` (`failure == "the tool timed out"`, `dry_failure == "timed out after 300 s"`).
- [ ] **Step 2: Run** — expected FAIL (no `PosterRun`).
- [ ] **Step 3: Implement** `PosterRun` and the parse in `CommandPoster`; `posting.py` reads `run.parsed`/`run.unknown`/`run.failure`/`run.dry_failure`/`run.returncode`/`run.timed_out` and no longer imports the parsers. Fake posters in the posting tests return `PosterRun`s built from the stdout they print today (a helper `fake_run(stdout, returncode=0, timed_out=False)` in a shared test helper module parses it with `poster_output`).
- [ ] **Step 4: Run** the reviewer suite as in Task 1; expected: all pass but the known one.

### Task 3: Texts take the forge's name and PR sign

**Files:**
- Create: `orchestrator/reviewer/forge_words.py`
- Modify: `orchestrator/reviewer/lines.py`, `posting.py`, `service.py`, `merge_block.py`, `prepare.py`, `session.py:268`, `actions.py`, `replies.py`, `runner.py`, `chat.py`, `messages.py`, `orchestrator/tg_uk/reviewer.py`
- Test: `tests/unit/test_reviewer_forge_words.py` (new), existing line tests

**Interfaces:**
- Produces:
  - `forge_words.forge_name() -> str` ("GitHub" unless set), `forge_words.pr_ref(number: int) -> str` (`#12` / `!12`), contextmanager `forge_words.forge_texts(name: str)` that sets them for its block ("GitLab" → sign `!`; anything else → `#`).
  - `RepoContext.forge` has `name`; wherever reviewer code enters `telegram_language(...)` for a scope, it also enters `forge_texts(<that repo's forge name>)` (one helper `reviewer_texts(language, forge)` combining both is fine). Texts built for the dashboard (`pr_move`, `merge_options` refusals) use `ctx.forge.name` directly.
- Every user-facing English template that says `GitHub` takes `{forge}`; every PR reference `#{number}` becomes `{ref}` filled with `pr_ref(number)`. The Ukrainian catalogue keys change with them; its values say `{forge}` / `{ref}` where they said GitHub / `#{number}`. Words that are GitHub-only by nature and stay: "GitHub token" in credential health hints for GitHub repos, "(GitHub gets the English text.)" → "({forge} gets the English text.)".

- [ ] **Step 1: Write the failing tests**

```python
def test_default_is_github():
    assert forge_name() == "GitHub" and pr_ref(7) == "#7"

def test_gitlab_block():
    with forge_texts("GitLab"):
        assert forge_name() == "GitLab" and pr_ref(7) == "!7"
    assert pr_ref(7) == "#7"

def test_github_texts_unchanged():
    # a sample of lines.py outputs with fixed inputs, compared to their literal strings before this task
    assert github_unreadable_line(12, "x") == "GitHub could not be read for #12 (x): nothing posted."
    with forge_texts("GitLab"):
        assert github_unreadable_line(12, "x") == "GitLab could not be read for !12 (x): nothing posted."
```
(Rename `github_unreadable_line` → `forge_unreadable_line` and `github_note` → `forge_note`; keep the test on the new names.) Add a Ukrainian case: `with telegram_language("uk"), forge_texts("GitLab")` a line contains `GitLab` and `!12`.

- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement** the module and replace the strings. Before replacing, capture the GitHub outputs of every `lines.py` function with fixed inputs in `test_github_texts_unchanged` (generate once, paste as literals) so a GitHub byte difference fails.
- [ ] **Step 4: Run** the reviewer suite + `tests/unit/test_reviewer_language.py`; expected: all pass but the known one. Also `grep -n '"GitHub\| GitHub' orchestrator/reviewer/*.py` lists only comments, docstrings and GitHub-only code.

---

## Phase 2 — GitLab

### Task 4: Config: GitLab accepted, built-in kinds, the process document file

**Files:**
- Modify: `config/schemas.py:432-477`, `config/config_loader.py:799-972`, `config-live.example/projects/example-project/repos/example-repo.yaml`
- Test: `tests/unit/test_config_reviewer.py`

**Interfaces:**
- Produces:
  - `ProcessPartConfig.doc_file: str = ""`, `address_doc_file: str = ""`, and loader-set `doc_path: str = field(default="", init=False)`, `address_doc_path: str = field(default="", init=False)` (absolute paths of the files beside the YAML; "" when the document is in the repo).
  - Readiness and poster `kind` values: `command`, `gitlab`. When the YAML omits `kind`, it is `gitlab` on a GitLab repo and `command` on GitHub. `gitlab` is refused on GitHub and `command` on GitLab (`reviewer.readiness.kind 'command' is not available on GitLab`).
  - `address_protected` when the YAML omits it: `[".github/**"]` on GitHub, `[".gitlab-ci.yml", ".gitlab/**"]` on GitLab.
  - Exactly one of `doc`/`doc_file` (`reviewer.process needs exactly one of doc and doc_file`); at most one of `address_doc`/`address_doc_file`. A `*_file` is validated like `skill_flow.environment_file` (relative, no `..`, exists beside the YAML).
  - `run_dir`, `replies_plan`, `worktree_dir` stay required on both forges; `prepare_steps` and `helper_scripts` may be empty; the command fields are required only for `command`.

- [ ] **Step 1: Write the failing tests** — `test_gitlab_reviewer_loads` (GitLab repo, `doc_file` beside the YAML → loads; `readiness.kind == "gitlab"`; `process.doc_path` absolute and existing; `address_protected == [".gitlab-ci.yml", ".gitlab/**"]`), `test_gitlab_refuses_command_kind`, `test_github_refuses_gitlab_kind`, `test_doc_and_doc_file_both_refused`, `test_neither_doc_refused`, `test_doc_file_missing_refused`, `test_doc_file_dotdot_refused`, `test_github_doc_file_loads` (G6 works on GitHub).
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/unit/test_config_reviewer.py -q` — FAIL.
- [ ] **Step 3: Implement** in `_parse_reviewer_section`; read the raw dicts for omitted `kind` / `address_protected` before building the dataclasses. Extend the example YAML with a commented GitLab variant (example names only).
- [ ] **Step 4: Run** `tests/unit/test_config_reviewer.py tests/unit/test_config_loader.py` — PASS.

### Task 5: The process document file in Prepare, the session and the poll

**Files:**
- Modify: `orchestrator/reviewer/prepare.py` (doc read and drift hash at :240, :263-266), `orchestrator/reviewer/session.py` (prompts at :200, :242, :267), `orchestrator/reviewer/service.py:515-524` (`doc_missing`), `orchestrator/reviewer/fix.py`/`small_jobs.py` wherever `address_doc` is read
- Test: `tests/unit/test_reviewer_prepare.py`, `tests/unit/test_reviewer_session.py`, `tests/unit/test_reviewer_service.py`

**Interfaces:**
- Consumes: Task 4's `doc_path`, `address_doc_path`.
- Produces: with `doc_path` set, Prepare copies it to `<run_dir>/process_doc.md` (address: `<run_dir>/address_doc.md`), hashes its preparation section from that file, and the prompt names that relative path; with `doc` (repo) everything is as today. The poll's `doc_missing` applies to `doc` only.

- [ ] **Step 1: Write the failing tests** — `test_prepare_copies_doc_file` (file content lands in run_dir; drift hash computed from it), `test_session_prompt_names_doc_copy` (prompt contains `process_doc.md`, not the repo path), `test_poll_doc_file_never_doc_missing`, `test_address_doc_file_copied`.
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement.** A `doc_file` read fails the job with `the process document file is missing: <name>` (it can be deleted after load).
- [ ] **Step 4: Run** the reviewer suite — PASS (known one excepted).

### Task 6: The review clone on GitLab

**Files:**
- Modify: `orchestrator/reviewer/clone.py` (`git_env`, `github_clone_url`, `ReviewClone.__init__`, `fetch_pr_head`, `push_patch`, `_sync_origin_url`, `_git`)
- Test: `tests/unit/test_reviewer_clone.py`

**Interfaces:**
- Consumes: `config.skill_forge.clone_target` (GitLab: https URL and user `oauth2`).
- Produces: `ReviewClone(path, url, base_branch, token, timeout=300.0, *, git_user: str = "x-access-token", pr_ref: str = "refs/pull/{number}/head")`; the auth header binds to the URL's own `scheme://host/` (as `skillflow/checkout.py:_network_env`); `fetch_pr_head(number)` fetches `+{pr_ref}:refs/heads/pr-review/{number}`. `clone.gitlab_pr_ref = "refs/merge-requests/{number}/head"`.

- [ ] **Step 1: Write the failing tests** — `test_gitlab_clone_auth_host` (env header bound to `https://gitlab.example.com/`, user `oauth2`, no token in argv or `.git/config`), `test_gitlab_fetch_pr_head_ref` (refspec `+refs/merge-requests/12/head:refs/heads/pr-review/12`), `test_gitlab_clone_nested_group` (`https://gitlab.example.com/team/sub/example-repo.git` works end to end against a local bare repo served as file URL where the test suite does so today), `test_github_defaults_unchanged`.
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/unit/test_reviewer_clone.py tests/unit/test_reviewer_push.py` — PASS.

### Task 7: GitLab reader — reads

**Files:**
- Create: `orchestrator/reviewer/forge_gitlab.py`
- Test: `tests/unit/test_reviewer_forge_gitlab.py` (new; respx, as `tests/unit/test_gitlab_adapter_mr.py`)

**Interfaces:**
- Consumes: `integrations.gitlab.gitlab_adapter.GitLabAdapter` (`_request` with retries for reads, `_client` for one-shot writes, `_project_path` URL-encoded id, `_url`).
- Produces: `GitLabForgeReader(adapter: GitLabAdapter, *, project: str, web_url: str)` — `project` the path with namespace (`team/example-repo`), `web_url` its `https://<host>/<path>`. `name = "GitLab"`; `repo` = `project`. Reads, mapped per the spec's §1 table:
  - `open_prs() -> dict[int, str]` — `state=opened`, fork MRs (`source_project_id != target_project_id`) dropped.
  - `details(number, updated_at) -> PRDetails` — cached by `updated_at`; `state` `opened`→`open`, `merged`/`closed`/`locked`→`closed`; `requested_reviewers` = reviewers' usernames; `changed_files` = `int(changes_count.rstrip("+"))`, 0 when null.
  - `reviewed_by(number, login, updated_at) -> bool` — approved (`GET …/approvals`) or wrote a non-system note.
  - `pr_full(number) -> PRFull` — `base` = `target_branch`, `head_ref` = `source_branch`, `head_repo` = `project` when same project else `""`, `closed_at` = `closed_at or merged_at or ""`, `additions`/`deletions` 0 (Prepare counts them, Task 10).
  - `comments(number) -> PRComments` — from `GET …/discussions` (paged); approvals as reviews `{"login", "state": "APPROVED", "body": ""}` are not listed (reviews with a body only, as GitHub).
  - `pr_files(number)`, `prior_review_comments(number, paths)` — per spec.
  - `reviews(number) -> list[ForgeReview]` — for the posting guards: each non-system note by anyone (`id` = note id, `state` `"COMMENTED"`, `commit_id` = its position's `head_sha` or `""`, `submitted_at` = `created_at`, `url` = `{mr web_url}#note_{id}`) plus one `APPROVED` review per approver (`id` = `-user_id`, `commit_id` = the MR's current `sha`, `submitted_at` = `""`).
  - `discussions(number) -> list[dict]`, `reviewers_state(number) -> list[dict]` (`GET …/reviewers`; `[]` on 404), `commits(number) -> list[dict]` with `parent_ids` (per commit `GET /repository/commits/:sha` when the list lacks them; cached by sha), `approvals(number) -> list[str]`, `user_avatar(login) -> str` — raw reads for Tasks 8 and 11, each paged, cached where noted.
  - `pr_url(n)` = `{web_url}/-/merge_requests/{n}`, `commit_url(sha)` = `{web_url}/-/commit/{sha}`.
  - Errors: `ForgeError("GitLab <status>", status=…, unavailable=status >= 500)`; unreached → class name, unavailable.

- [ ] **Step 1: Write the failing tests** — one per read above with recorded-shape JSON (minimal fields), plus `test_open_prs_drops_forks`, `test_details_cached_by_updated_at`, `test_changes_count_plus`, `test_merged_closed_at`, `test_reviews_synthesized_for_guards`, `test_401_is_forge_error_status`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/unit/test_reviewer_forge_gitlab.py -q` — FAIL.
- [ ] **Step 3: Implement.** Pagination via `X-Next-Page` or `len(batch) < per_page`, capped like GitHub's `_MAX_PAGES`.
- [ ] **Step 4: Run** — PASS.

### Task 8: GitLab readiness

**Files:**
- Create: `orchestrator/reviewer/readiness_gitlab.py`
- Test: `tests/unit/test_reviewer_readiness_gitlab.py` (new)

**Interfaces:**
- Consumes: Task 7's reader.
- Produces: `GitLabReadiness(reader: GitLabForgeReader)`; `repo` = `reader.repo`; `async board(clone_dir: Path) -> BoardSnapshot`; `async threads(clone_dir: Path, pr: int) -> dict` (the threads snapshot, valid for `parse_threads_snapshot`). Pure functions, tested without HTTP:
  - `turns_for(mr: dict, discussions: list[dict], reviewers: list[dict], commits: list[dict], approvals: list[str], me: str) -> tuple[Turn, ...]` — every person's turns per the spec's §2 table, read for any person; plus `fix_checks` when the head has no pipeline and `detailed_merge_status == "ci_must_pass"`.
  - `thread_entry(discussion: dict, mr_head: str) -> dict | None` — None for a resolved or non-resolvable discussion; system notes dropped from `comments` and ignored for `turn`/`awaits_answer`.
  - `involves(mr: dict, me: str, discussions: list[dict], approvals: list[str]) -> bool`.
- `me` = `GET /user` username, read once per board. Each listed MR's discussions/reviewers/commits/approvals are cached by its `updated_at`. `SnapshotPR.extra["avatars"]` = `{login: avatar_url}` for its author, reviewers and assignees (from the MR objects; no extra reads).

- [ ] **Step 1: Write the failing tests** — one per turn row of the spec table (`test_review_turn`, `test_review_turn_not_after_my_note`, `test_merge_only_commit_ignored`, `test_recheck_turn`, `test_answer_threads_turn`, `test_system_note_ignored`, `test_address_review_turn`, `test_request_review_no_reviewer`, `test_request_review_after_changes`, `test_finish_draft`, `test_resolve_conflicts`, `test_fix_checks_failed_pipeline`, `test_fix_checks_no_pipeline_ci_must_pass`, `test_merge_turn`, `test_other_peoples_turns`, `test_uninvolved_mr_not_listed`, `test_threads_snapshot_valid`).
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS.

### Task 9: GitLab moves and Re-run CI

**Files:**
- Modify: `orchestrator/reviewer/forge_gitlab.py`, `orchestrator/reviewer/service.py` (`pr_move`, `_rerun_ci`, the `no_checks` loop at :420, `merge_options`, `_reviewers_refusal`'s login rule), `orchestrator/reviewer/merge_block.py` (`refusal_text` for GitLab statuses), `dashboard/static/js/reviews-board.js:200,326` (Re-run CI shown when `pr.no_checks`, whatever the turn)
- Test: `tests/unit/test_reviewer_forge_gitlab.py`, `tests/unit/test_reviewer_service.py`, `tests/js/reviews-board.test.mjs`

**Interfaces:**
- Produces on `GitLabForgeReader`:
  - `approve(number, head) -> ForgeReview` (`POST …/approve` `{"sha": head}`, one request).
  - `request_reviewers(number, logins) -> list[str]` — ids by `GET /users?username=`; `PUT` `reviewer_ids` = current + new; a login already a reviewer (the Re-request case) is asked again through GitLab's re-request endpoint where the instance has it (check the REST docs of the version Task 17 reads; until then, and on a 404 from it, remove that reviewer with one `PUT` and add them back with another); returns the reviewers GitLab shows after (read back). GitHub's returns `None` as today; the service words the answer from the list when one is returned ("GitLab shows reviewers: a, b" when it differs from the asked set).
  - `merge(number, head, method)` — `PUT …/merge` `{"sha": head, "squash": method == "squash"}`.
  - `merge_methods() -> list[str]` — `squash_option` `never` → `["merge"]`, `always` → `["squash"]`, else `["merge", "squash"]`.
  - `mark_ready(number)` — title less `Draft:` / `[Draft]` / `(Draft)` (case-insensitive, leading only).
  - `merge_state(number) -> MergeState` — `detailed_merge_status` mapped per spec §6 onto `CLEAN`/`BLOCKED`/`BEHIND`/`DIRTY`/`DRAFT`/`UNKNOWN`; `review` = `"REVIEW_REQUIRED"` for `not_approved`; `checks` from the head pipeline's jobs (`GET /pipelines/:id/jobs`), None when no pipeline.
  - `review_candidates(number, author) -> list[dict]` — reviewers and approvers of the author's 20 newest MRs, counts, never the author or one asked already, at most 10, reason `reviewed {n} of the author's recent PRs`.
  - `rerun_ci(number, head) -> str` — refuses (`ForgeError("head moved")`) when the MR's sha is not `head`; a failed head pipeline → `POST /projects/:id/pipelines/:pid/retry` → "Retried the failed jobs of pipeline <pid>."; none → `POST …/merge_requests/:iid/pipelines`, on 400/403/405 `POST /projects/:id/pipeline?ref=<source_branch>` → "Started pipeline <pid>.".
- Service: for a GitLab repo, `row.no_checks` = `"fix_checks" in row.my_actions` and the head pipeline is failed or missing (from `merge_state`); `pr_move("rerun_ci")` needs `row.no_checks` and calls `forge.rerun_ci`; GitHub keeps `_rerun_ci` (branch on `ctx.forge.name`). Login validation on GitLab allows `.`, `_`, `-` (GitLab usernames). Token-failing refusal text: `The {forge} token of {scope} is failing (see the dashboard): nothing was done.`

- [ ] **Step 1: Write the failing tests** — reader: `test_approve_sends_sha`, `test_request_reviewers_reads_back`, `test_merge_squash_flag`, `test_merge_methods_from_squash_option` (3 cases), `test_mark_ready_strips_prefix` (3 prefixes), `test_merge_state_mapping` (each status of spec §6), `test_rerun_retries_failed_pipeline`, `test_rerun_creates_mr_pipeline`, `test_rerun_falls_back_to_branch_pipeline`, `test_rerun_refuses_moved_head`. Service: `test_gitlab_rerun_ci_offered_on_fix_checks`, `test_gitlab_move_refused_when_token_failing` (text names GitLab), `test_gitlab_request_review_reports_readback`. JS: `rerun shown when no_checks on a fix_checks turn`.
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the reviewer suite and `node --test tests/js/reviews-board.test.mjs` — PASS.

### Task 10: Anchors and GitLab sizes in Prepare

**Files:**
- Create: `orchestrator/reviewer/anchors.py`
- Modify: `orchestrator/reviewer/prepare.py` (meta.env FILES/CHANGED at :321; write anchors)
- Test: `tests/unit/test_reviewer_anchors.py` (new), `tests/unit/test_reviewer_prepare.py`

**Interfaces:**
- Produces:
  - `anchors.anchor_map(diff_text: str) -> dict[str, dict[int, str]]` — per new path, new-side line → `"added"` | `"context"`, from `git diff -U3` output (renames keyed by the new path; deleted files absent).
  - `anchors.place(path: str, line: int | None, amap: dict) -> tuple[str, int | None]` — `("inline", line)` when the line is in the map, `("moved", L)` for the nearest mapped line within 5 of it (ties: the lower), else `("body", None)`.
  - `anchors.old_line(diff_text: str, path: str, new_line: int) -> int | None` — the old-side line of a context line (GitLab needs both for a context position).
- Prepare (all forges): writes `anchors.json` (the map) into the run directory and into `<job_dir>/posting/` from `git diff -U3 {MB}..{HEAD}` in the job clone; on a GitLab repo (`ctx.forge.name == "GitLab"`) `FILES` and `CHANGED` come from `git diff --numstat {MB}..{HEAD}` (binary `-` counts as 0).

- [ ] **Step 1: Write the failing tests** — `test_anchor_map_added_and_context`, `test_anchor_map_rename`, `test_place_inline`, `test_place_moved_within_5`, `test_place_body_far`, `test_old_line_of_context`, `test_prepare_writes_anchors_both_places`, `test_gitlab_meta_env_from_numstat`.
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS.

### Task 11: GitLab poster and the GitLab post check

**Files:**
- Create: `orchestrator/reviewer/poster_gitlab.py`
- Modify: `orchestrator/reviewer/forge_gitlab.py` (`check_review`, writes for notes)
- Test: `tests/unit/test_reviewer_poster_gitlab.py` (new), `tests/unit/test_reviewer_posting_gitlab.py` (new: `Posting` driven with a GitLab context over respx)

**Interfaces:**
- Consumes: Task 2's `PosterRun`, `ReviewDryRun`/`DryItem`/payload shape; Task 10's `anchors.json` in `<job_dir>/posting/`; `report.parse_report`; Task 7's reader.
- Produces:
  - `GitLabPoster(reader: GitLabForgeReader)`, `repo` = `reader.repo`; `async review(clone_dir, values, *, confirm) -> PosterRun`; `async replies(clone_dir, values, *, confirm) -> PosterRun`. `values` as `posting.py` builds them (`report`, `ledger`, `event`, `plan`, `job_dir`, `pr`).
  - Review dry run: reads the ticked report and the ledger; plans **units**: unit 1 = the body note (summary and `### Findings without a diff anchor` items), when there is one; then one unit per inline item; skipped = items in the ledger. `parsed` = `ReviewDryRun` with one payload per unit: `{"commit_id": head, "event": event, "comments": [], "body": <note>}` for the body unit, `{"commit_id": head, "event": event, "comments": [{"path", "line", "side": "RIGHT", "body"}]}` for an inline unit; titles and moved-anchor notes exactly as the GitHub tool writes them (`**<title>**`, the item's text without `**File:**`/`**Ticket:**`, `_(anchor moves to line L)_`). An APPROVE with no unit plans no review (the core's event-only approve path handles it).
  - Review confirm: posts the units in order (body note `POST …/notes`; inline `POST …/discussions` with a `text` position from the MR's `diff_refs` and `anchors.old_line` for a context line), stops at the first failure; then, for APPROVE, `approve(number, head)`. Each landed unit is written to the ledger at once (`{"number"|"body": …, "note_id": …}`). `parsed` = `[(i, M, url), …]` for the landed units; `returncode` 1 and `failure` = `GitLab <status> on unit i` when one failed.
  - Replies dry run: steps from the plan (`reply` / `resolve`; a `review_id` entry is refused with `GitLab has no review bodies`), leaving out replies the thread already holds (same text by me) and threads already resolved. Confirm: `POST …/discussions/:id/notes`, `PUT …/discussions/:id?resolved=true`; results `{"n", "replied": url}` / `{"n", "resolved": true}`.
  - `GitLabForgeReader.check_review(number, me, before, plan, event, head) -> ReviewCheck` — one read of discussions, notes and approvals; a unit is shown when: body unit → a non-positioned note by `me`, id not in `before`, body equal to the planned body (`posting._body` normalisation); inline unit → a discussion whose first note is by `me`, id not in `before`, `position.head_sha == head`, path and line equal to the payload's, body starting with the payload's `**<title>**`. `landed` = the longest shown prefix of the plan's units with urls `…#note_<id>`; `ids` = their note ids; for APPROVE `why` is set unless `me` is among the approvers; `why` names the first missing unit (`GitLab shows no note for #<n>`); `new` = any note by me not in `before`.
  - `before` for GitLab = the note ids from `reviews()` (Task 7), so `posting.py` needs no GitLab branch.

- [ ] **Step 1: Write the failing tests** — poster: `test_dry_run_units_body_first`, `test_dry_run_moved_anchor_note`, `test_dry_run_far_item_goes_to_body`, `test_dry_run_skips_ledger`, `test_confirm_posts_in_order_and_ledgers`, `test_confirm_stops_at_failure`, `test_confirm_approves_last`, `test_context_line_position_has_old_line`, `test_replies_steps_and_results`, `test_replies_refuse_review_id`. Posting end to end (respx GitLab): `test_gitlab_post_review_posted` (Telegram text names `!12`, links `#note_`), `test_gitlab_post_refuses_moved_head`, `test_gitlab_partial_post_names_landed`, `test_gitlab_repost_skips_ledger`, `test_gitlab_approve_only`, `test_gitlab_second_approve_refused`, `test_gitlab_replies_posted_and_resolved`.
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests and the reviewer suite — PASS.

### Task 12: Body checks and allowed links on GitLab

**Files:**
- Modify: `orchestrator/reviewer/report_edit.py` (`body_problems`, `_allowed_links` use at :453), `main.py:111-122` (`_allowed_links`)
- Test: `tests/unit/test_reviewer_report_edit.py`, `tests/unit/test_main_reviewer.py`

**Interfaces:**
- Produces: `body_problems(text: str, allowed_links: tuple[str, ...], *, forge: str = "GitHub") -> list[str]`; on `"GitLab"` it refuses, besides images and `@` mentions, `!N`, `group/project!N`, `#N` (as an issue reference), `&N`, `~label`, `%milestone`, `$N` with one problem text each (`a GitLab reference (<the reference>)`); inline code and fenced code are not checked, as today. `_allowed_links` on GitLab = `https://<host>/<top group>/` plus the tracker host. Callers pass `forge=ctx.forge.name`.

- [ ] **Step 1: Write the failing tests** — `test_gitlab_refs_refused` (each kind), `test_gitlab_refs_in_code_allowed`, `test_github_rules_unchanged`, `test_gitlab_allowed_links_nested_group` (`team/sub/example-repo` → `https://gitlab.example.com/team/`).
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS.

### Task 13: Telegram review buttons on GitLab

**Files:**
- Modify: `orchestrator/reviewer/messages.py:158-175`, `orchestrator/reviewer/grammar.py`/`actions.py` (a `REQUEST_CHANGES` command), `orchestrator/reviewer/runner.py:693` (passes the forge)
- Test: `tests/unit/test_reviewer_messages.py`, `tests/unit/test_reviewer_actions.py`

**Interfaces:**
- Produces: `review_buttons(job_id, suggested, *, own_pr=False, confirmed=True, forge="GitHub")`; on GitLab no Request changes button, and a suggested `REQUEST_CHANGES` is offered as Comment first, with the review message's event line saying `suggested: request changes (GitLab: posted as comments)`. A typed `request changes` reply on a GitLab repo is refused: `GitLab has no request-changes review: reply "post …" to comment.`

- [ ] **Step 1: Write the failing tests** — `test_gitlab_buttons_no_request_changes`, `test_gitlab_suggested_request_changes_offers_comment`, `test_gitlab_request_changes_reply_refused`, `test_github_buttons_unchanged`.
- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS).

### Task 14: Wiring, credentials and the dashboard

**Files:**
- Modify: `main.py:131-190` (`_reviewer_contexts`), `health/credentials.py` (texts only, if any name GitHub for a GitLab repo), `dashboard/reviews_api.py`, `orchestrator/reviewer/board.py` (avatars into the row), `orchestrator/reviewer/models.py` (`BoardRow.avatars: dict = field(default_factory=dict)`), `dashboard/static/js/reviews-board.js`, `dashboard/static/js/reviews.js`
- Test: `tests/unit/test_main_reviewer.py`, `tests/unit/test_dashboard_reviews.py`, `tests/unit/test_reviewer_board.py`, `tests/js/reviews-board.test.mjs`

**Interfaces:**
- Consumes: Tasks 6–11.
- Produces:
  - `_reviewer_contexts` on a GitLab repo: adapter from `_build_vcs_adapter` (a `GitLabAdapter`); `ReviewClone(..., url=clone_target URL, git_user="oauth2", pr_ref=gitlab_pr_ref)`; `GitLabForgeReader(adapter, project=<path with namespace>, web_url=<https://host/path>)`; `GitLabReadiness(reader)`; `GitLabPoster(reader)`. A numeric `project_id` without `git.clone_url` is skipped with a warning naming the repo (as the skill flow refuses it).
  - `/api/reviews` per repo: `"forge": "GitHub" | "GitLab"`, `"pr_sign": "#" | "!"`; per PR `"avatars": {login: url}`.
  - JS: avatar = `pr.avatars[login]`, else the GitHub rule (only on github.com PRs), else initials; post links are any `https://` URL on the PR URL's host; every visible "GitHub" names `repo.forge`, every `#N` uses `repo.pr_sign`; the merge dialog lists the methods the API gives.

- [ ] **Step 1: Write the failing tests** — `test_gitlab_context_built` (classes, clone URL, pr_ref), `test_gitlab_numeric_id_without_clone_url_skipped`, `test_gitlab_context_token_failing_pauses`, `test_api_reviews_forge_and_avatars`, `test_board_row_avatars_from_snapshot`; JS: `gitlab card shows !12 and GitLab labels`, `avatar from pr.avatars`, `post link on gitlab host`.
- [ ] **Step 2–4:** Run (FAIL), implement, run Python and JS suites (PASS).

### Task 15: End to end on a mocked GitLab

**Files:**
- Test: `tests/unit/test_reviewer_gitlab_e2e.py` (new)

- [ ] **Step 1: Write the test** `test_gitlab_poll_review_post` — a `ReviewerService` with a GitLab `RepoContext` (respx-mocked GitLab, a local bare git repo as the clone origin with an MR head ref, a fake session that writes a valid report): one poll lists the MR with my `review` turn; the quiet window passes; the job runs Prepare (anchors.json present, meta.env from numstat) and the fake session; a `post 1 2` reply posts one discussion and the body note; `check_review` holds; the Telegram line names `!12`. Follow the structure of the existing service/runner tests for the fakes.
- [ ] **Step 2: Run** — PASS once Tasks 1–14 are in; any failure is fixed in the task that owns the code.

### Task 16: Docs and the process document templates

**Files:**
- Create: `config-live.example/projects/example-project/repos/example-repo.review.md`, `example-repo.address.md`
- Modify: `config-live.example/projects/example-project/repos/example-repo.yaml`, `docs/dashboard.md` (Reviews view, REST API), `docs/telegram.md` (GitLab differences), `docs/features/gitlab-integration.md` (reviewer section), the reviewer spec's "Adding a GitLab repo later" gets a pointer to this design

**Interfaces:**
- The review template meets the process contract (spec §4): a `## Prepare` section (Cleave replaces it), the review steps (run the `code-review` skill on `pr-review/{pr}` against `{MB}`; read `ticket.json`, `existing_comments.md`, `prior_comments.md`, `checks.json`, `anchors.json`; triage; write `report_<sha9>.md` in the report format of `report.py`, with the `(anchor moves to line L)` / `(outside the diff - goes to the review body)` notes taken from `anchors.json`; `verdicts.json` and `tg_lines.json` as the GitHub process document requires them), a `## Re-check` section writing the replies plan, and a line `Team rules: read <path> in the base checkout and apply them` with an example path. The address template covers the address job's contract the same way. Read `orchestrator/reviewer/report.py`, `session.py` and `runner.py` for the exact files and formats the core reads.

- [ ] **Step 1:** Write the templates and docs.
- [ ] **Step 2: Verify** — `test_config_reviewer.py` gains `test_example_gitlab_repo_loads` loading the example GitLab YAML with `doc_file: example-repo.review.md`; and a grep of docs, config-live.example, orchestrator, config, dashboard and tests for the operator's employer and repo names prints nothing.

### Task 17: The operator's repo (live, not committed)

**Files (gitignored `config-live/`, never committed):**
- Create: `config-live/projects/<org>/repos/<repo>.review.md`, `<repo>.address.md` from the Task 16 templates, pointing at the repo's own review guide and review command in its base checkout.
- Modify: `config-live/projects/<org>/repos/<repo>.yaml` — a `reviewer:` section: `enabled: true`, `base_branch` as the ticket flow's, `doc_file`, `address_doc_file`, `run_dir: ".cleave-review/PR_{pr}"`, `replies_plan: ".cleave-review/PR_{pr}/replies_{head9}.json"`, `worktree_dir: "../review-wt/PR_{pr}"`.

- [ ] **Step 1:** Load the live config: `.venv/bin/python -c "from config.config_loader import load_all; ..."` (the loader entry `main.py` uses) — no error.
- [ ] **Step 2:** Pause reviews (the `Reviews: paused ⏸` pill or `reviews stop`), restart the daemon (Settings → Restart daemon), open the dashboard: the repo's Reviews tab shows the board of its MRs, no `Reviews are off for this repo.`
- [ ] **Step 3:** Check the GitLab version (`GET /api/v4/version` through the daemon's token) and that the endpoints of Tasks 7–11 answer on it; adjust where the spec's "Left to the builder" says so.
- [ ] **Step 4:** With reviews still paused, press **Review now** on one MR the board lists in To review, resume reviews for that one job only if the runner needs it, and check the job reaches `done` with a report in the format and a Telegram message with numbered findings. Nothing posts to GitLab without the operator's reply. Then pause reviews again and report what to look at.
