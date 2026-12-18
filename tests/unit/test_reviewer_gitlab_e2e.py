# tests/unit/test_reviewer_gitlab_e2e.py
"""A GitLab repo from a poll to a posted review: the context main builds from a loaded config, the real service, job
runner (Prepare in a job clone of a local bare repo), replies and posting, over a fake GitLab. Only the model session
is faked: it writes the report a review session writes."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import respx

from config.config_loader import load_config
from main import _reviewer_contexts
from orchestrator.reviewer import runner as runner_module
from orchestrator.reviewer.actions import ReviewerActions
from orchestrator.reviewer.anchors import ANCHORS_PREPARED
from orchestrator.reviewer.db import connect
from orchestrator.reviewer.posting import Posting
from orchestrator.reviewer.replies import ReviewerReplies
from orchestrator.reviewer.runner import JobRunner, RunnerConfig
from orchestrator.reviewer.service import ReviewerService
from orchestrator.reviewer.session import SessionOutcome
from orchestrator.reviewer.store import ReviewerStore
from orchestrator.switches import Switches
from orchestrator.tg_i18n import fill
from tests.unit.test_reviewer_poster_gitlab import ME, ME_ID, MR_URL, MRS, PROJECT, FakeGitLab, N
from tests.unit.test_reviewer_prepare import commit, git

T0 = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)  # the first poll; the fake GitLab's notes are written later
SCOPE = "example/example-repo"
CHAT_ID = "-1001"
TOKEN = "glpat-e2e-not-real"
PROCESS = "# Review process\n\n## Prepare\n\nCleave prepares the run directory.\n\n## Review\n\nRead the diff.\n"
REPO_YAML = f"""
repo:
  id: example-repo
vcs:
  provider: gitlab
  gitlab:
    token: "{TOKEN}"
    project_id: team/example-repo
    url: https://gitlab.example.com
    default_branch: develop
reviewer:
  enabled: true
  base_branch: develop
  process:
    doc_file: example-repo.review.md
    run_dir: ".cleave-review/PR_{{pr}}"
    replies_plan: ".cleave-review/PR_{{pr}}/replies_{{head9}}.json"
    worktree_dir: "../review-wt/PR_{{pr}}"
"""
PROJECT_YAML = "project:\n  id: example\ntracker:\n  provider: jira\n  jira:\n    url: https://initech.atlassian.net\n"


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch):
    monkeypatch.setattr("integrations.gitlab.gitlab_adapter.RETRY_BACKOFF", [0, 0, 0])


def lines(name: str, count: int) -> list[str]:
    return [f"// {name} line {n}\n" for n in range(1, count + 1)]


@pytest.fixture
def origin(tmp_path):
    """develop with app/Cart.kt (30 lines) and app/Sync.kt (10), and MR 12 on top of it at refs/merge-requests/12/head,
    as GitLab keeps it: Cart.kt's line 20 replaced and a line added after it, Sync.kt's line 5 replaced."""
    bare, work = tmp_path / "origin.git", tmp_path / "work"
    git("init", "--bare", "-b", "develop", str(bare))
    git("clone", str(bare), str(work))
    (work / "app").mkdir()
    (work / "app" / "Cart.kt").write_text("".join(lines("cart", 30)))
    (work / "app" / "Sync.kt").write_text("".join(lines("sync", 10)))
    commit(work, "base")
    git("push", "origin", "HEAD:develop", cwd=work)
    base = git("rev-parse", "HEAD", cwd=work)
    cart = lines("cart", 30)
    cart[19:20] = ["val total = items.sumOf { it.price }\n", "return total\n"]
    sync = lines("sync", 10)
    sync[4] = "retry()\n"
    (work / "app" / "Cart.kt").write_text("".join(cart))
    (work / "app" / "Sync.kt").write_text("".join(sync))
    commit(work, "Fix cart sync")
    git("push", "origin", f"HEAD:refs/merge-requests/{N}/head", cwd=work)
    head = git("rev-parse", "HEAD", cwd=work)
    # Each file's hunks as GitLab's /diffs gives them.
    files = {path: "@@" + git("diff", "-U3", base, head, "--", path, cwd=work).partition("\n@@")[2] + "\n"
             for path in ("app/Cart.kt", "app/Sync.kt")}
    return bare, base, head, files


class E2EGitLab(FakeGitLab):
    """FakeGitLab plus the reads of a poll and of Prepare: the open MRs, MR 12's reviewers, commits and versions, the
    project's commits on a path (none: no earlier MR commented on these files); the MR as a poll reads it, its diff
    refs on the base it branched from."""

    def __init__(self, base: str, head: str, files: dict[str, str]) -> None:
        super().__init__(heads=(head,), files=files)
        self.base, self.head_sha = base, head

    def mount(self, mock) -> None:
        super().mount(mock)
        mock.get(MRS).mock(side_effect=lambda request: httpx.Response(
            200, json=[self._mr(request).json()] if request.url.params.get("page", "1") == "1" else []))
        mock.get(f"{MRS}/{N}/reviewers").respond(200, json=[
            {"user": {"id": ME_ID, "username": ME}, "state": "unreviewed"}])
        mock.get(f"{MRS}/{N}/commits").respond(200, json=[
            {"id": self.head_sha, "parent_ids": [self.base], "committed_date": "2026-12-17T08:30:00.000+00:00",
             "created_at": "2026-12-17T08:30:00.000+00:00"}])
        mock.get(f"{MRS}/{N}/versions").respond(200, json=[
            {"id": 1, "head_commit_sha": self.head_sha, "base_commit_sha": self.base, "start_commit_sha": self.base,
             "created_at": "2026-12-17T08:31:00.000Z", "state": "collected"}])
        mock.get(f"{PROJECT}/repository/commits").respond(200, json=[])

    def _mr(self, request):
        mr = super()._mr(request).json()
        refs = {"base_sha": self.base, "start_sha": self.base, "head_sha": mr["sha"]}
        return httpx.Response(200, json={**mr, "changes_count": "2", "has_conflicts": False,
                                         "detailed_merge_status": "not_approved", "head_pipeline": None,
                                         "diff_refs": refs})


class FakeChat:
    """The reviewer chat without Telegram, a live layer or a translator: each message recorded with its buttons
    and anchored in the store as ReviewerChat anchors it; message ids from 100."""

    chat_id = CHAT_ID
    live = None

    def __init__(self, store):
        self.store, self.sent, self.buttons = store, [], {}

    async def send(self, text, *, job_id="", scope="", number=0, reply_to=None, buttons=None):
        message_id = 100 + len(self.sent)
        self.sent.append(text)
        self.buttons[message_id] = buttons
        self.store.add_anchor(CHAT_ID, message_id, job_id, T0.isoformat(), scope=scope, number=number)
        return message_id

    async def translations(self, texts):
        return {}

    async def localize(self, text):
        return fill(text, {})

    async def card(self, job, message_ids, parts, buttons, short):
        pass

    async def press(self, job, label):
        return None

    async def note(self, job, text):
        return False

    async def is_live(self, job):
        return False

    async def set_buttons(self, job, message_id, buttons):
        self.buttons[message_id] = buttons

    async def collapse(self, job):
        pass


def report(head: str) -> str:
    """The review session's report: #1 on an added line of the diff, #2 far from any (its line 2 is 15 lines from
    the hunk's first), a Summary."""
    return (f"# Review: PR !12 Fix cart sync\n\n**Head SHA:** `{head}`\n**Candidates:** 2 -> 2 confirmed\n"
            "**Suggested event:** REQUEST_CHANGES - the total drops the discount\n\n## 🔴 Critical\n\n"
            "### [ ] 1. Total ignores the discount\n**File:** `app/Cart.kt:20`\nThe new total drops the discount.\n\n"
            "## 🟡 Minor\n\n### [ ] 2. Stale header comment\n"
            "**File:** `app/Cart.kt:2` (outside the diff - goes to the review body)\n"
            "The header still names the old sync.\n\n## Summary\nOne real problem in the cart total.\n")


def write_config(tmp_path: Path) -> Path:
    root = tmp_path / "config"
    repos = root / "projects" / "example" / "repos"
    repos.mkdir(parents=True)
    (root / "global.yaml").write_text(f'reviewer:\n  db_path: "{tmp_path / "rv" / "reviewer.db"}"\n')
    (root / "projects" / "example" / "project.yaml").write_text(PROJECT_YAML)
    (repos / "example-repo.yaml").write_text(REPO_YAML)
    (repos / "example-repo.review.md").write_text(PROCESS)
    return root


async def _no_sleep(seconds):
    pass


async def test_gitlab_poll_review_post(tmp_path, monkeypatch, origin):
    bare, base, head, files = origin
    global_config, projects = load_config(str(write_config(tmp_path)))
    [ctx] = _reviewer_contexts(global_config, projects, lambda key: lambda status: None)
    assert ctx.clone.url == "https://gitlab.example.com/team/example-repo.git"
    ctx.clone.url = f"file://{bare}"  # the origin is the local bare repo; the clone is otherwise main's (oauth2, ref)

    clock = [T0]
    rv = tmp_path / "rv"
    conn = connect(rv / "reviewer.db")
    store, switches = ReviewerStore(conn), Switches(conn)
    chat = FakeChat(store)
    service = ReviewerService([ctx], store, switches, lambda key: False, chat.send, now=lambda: clock[0])
    runner = JobRunner([ctx], store, switches, lambda key: False, lambda key, status: None, chat, object(), {},
                       RunnerConfig(rv / "jobs", [], global_config.reviewer.jobs, rv / "ledgers", rv / "work"),
                       now=lambda: clock[0])
    posting = Posting(store, ledgers_dir=rv / "ledgers", work_dir=rv / "work", now=lambda: clock[0],
                      sleep=_no_sleep)
    actions = ReviewerActions([ctx], store, service, posting, None, None, credential_failing=lambda key: False)
    replies = ReviewerReplies([ctx], store, service, chat, posting, None, None, credential_failing=lambda key: False,
                              now=lambda: clock[0], actions=actions)

    seen = {}

    async def session(llm, *, paths, prompt, **kw):
        """The review session: it reads Prepare's files in its run directory and writes the report there."""
        seen["anchors"] = json.loads((paths.run_dir / "anchors.json").read_text(encoding="utf-8"))
        seen["meta"] = dict(line.split("=", 1) for line in (paths.run_dir / "meta.env").read_text().splitlines())
        seen["prompt"] = prompt
        paths.report.write_text(report(head), encoding="utf-8")
        (paths.run_dir / "tg_lines.json").write_text(json.dumps({"1": "The total drops the discount.",
                                                                 "2": "The header names the old sync."}))
        return SessionOutcome("ok", cost_usd=0.5, turns=3)

    monkeypatch.setattr(runner_module, "run_session", session)
    checks = []
    check_review = ctx.forge.check_review

    async def recorded_check(*args, **kwargs):
        checks.append(await check_review(*args, **kwargs))
        return checks[-1]

    monkeypatch.setattr(ctx.forge, "check_review", recorded_check)
    fake = E2EGitLab(base, head, files)

    with respx.mock(assert_all_called=False) as mock:
        fake.mount(mock)
        # Last, so it answers only a request the fake does not model: Prepare would write such a read's failure
        # into a file and go on.
        unmodelled = mock.route().respond(418)
        # One poll lists MR !12 with my review turn; nothing is queued in the quiet window.
        await service.poll(ctx)
        row = store.board(SCOPE)[N]
        assert (row.url, row.head_sha, row.roles, row.my_actions) == (MR_URL, head, ["reviewer"], ["review"])
        state = store.repo_state(SCOPE)
        assert (state.status, state.me, store.jobs(SCOPE)) == ("ok", ME, [])
        clock[0] = T0 + timedelta(minutes=31)
        await service.poll(ctx)
        [job] = store.jobs(SCOPE)
        assert (job.number, job.kind, job.state, job.head_sha) == (N, "review", "queued", head)

        # The job: Prepare in a job clone, the session, the message.
        await runner.run_job(job)
        assert store.job(job.id).state == "done"
        job_dir = rv / "jobs" / job.id
        cart = {str(n): "added" if n in (20, 21) else "context" for n in range(17, 25)}
        sync = {str(n): "added" if n == 5 else "context" for n in range(2, 9)}
        assert seen["anchors"] == {"app/Cart.kt": cart, "app/Sync.kt": sync}
        assert json.loads((job_dir / ANCHORS_PREPARED).read_text(encoding="utf-8")) == seen["anchors"]
        # FILES and CHANGED from `git diff --numstat` in the job clone: GitLab's MR gives no line counts.
        assert {k: seen["meta"][k] for k in ("HEAD", "BASE", "FILES", "CHANGED", "MB")} == {
            "HEAD": head, "BASE": "develop", "FILES": "2", "CHANGED": "5", "MB": base}
        assert "process_doc.md" in seen["prompt"]
        assert (job_dir / "process_doc.md").read_text(encoding="utf-8") == PROCESS
        assert (job_dir / "prior_comments.md").read_text(encoding="utf-8") == "(none)\n"
        assert json.loads((job_dir / "checks.json").read_text(encoding="utf-8")) == {"checks": []}
        [message] = chat.sent
        assert message.startswith(f'[{SCOPE}] Review of PR !12 "Fix cart sync"\n')
        # No request-changes review on GitLab: its suggestion is offered as Comment.
        assert [b.action for b in chat.buttons[100]] == [f"rv_comment:{job.id}", f"rv_approve:{job.id}"]

        # "post 1 2": the body note (the Summary and #2, far from the diff), then #1's diff discussion.
        await replies.handle_reply(CHAT_ID, 100, "post 1 2")
        await replies.wait_idle()
        assert not unmodelled.calls, [str(call.request.url) for call in unmodelled.calls]

    body = ("One real problem in the cart total.\n\n### Findings without a diff anchor\n\n"
            "**Stale header comment** `app/Cart.kt:2`\n\nThe header still names the old sync.")
    position = {"base_sha": base, "start_sha": base, "head_sha": head, "position_type": "text",
                "old_path": "app/Cart.kt", "new_path": "app/Cart.kt", "new_line": 20}
    assert fake.writes == [
        ("POST", "/notes", {"body": body}),
        ("POST", "/discussions", {"body": "**Total ignores the discount**\n\nThe new total drops the discount.",
                                  "position": position})]
    urls = [f"{MR_URL}#note_1001", f"{MR_URL}#note_1002"]
    [check] = checks  # the post-condition held on its first read
    assert (check.why, check.landed, check.ids) == (None, ((1, urls[0]), (2, urls[1])), (1001, 1002))
    [post] = store.posts(SCOPE, N)
    assert (post.state, post.review_ids, post.urls, post.summary_posted, post.comments) == (
        "posted", [1001, 1002], urls, True, 1)
    assert sorted(item["n"] for item in post.landed) == [1, 2]
    assert store.job(job.id).state == "posted"
    # The Telegram answer names the MR by its GitLab reference and links each note.
    assert chat.sent[1:] == [
        f"Checking before posting: post 1 2 + COMMENT at {head[:9]}.",
        f"Posted on !12 at {head[:9]} — COMMENT, 2 notes: {' '.join(urls)}\ninline: 1 · in the body note: 2"]
    # The forge token reached no file Cleave keeps.
    assert not [path for path in rv.rglob("*") if path.is_file() and TOKEN.encode() in path.read_bytes()]
