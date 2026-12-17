"""Tests for GitLabAdapter MR / discussion / pipeline methods."""

from __future__ import annotations

import json
import logging
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import respx

from integrations.base.vcs import PRComment
from integrations.gitlab.gitlab_adapter import GitLabAdapter


def _make_adapter() -> GitLabAdapter:
    adapter = GitLabAdapter.__new__(GitLabAdapter)
    adapter._token = "t"
    adapter._project_id = "group/proj"
    adapter._url = "https://gitlab.com"
    adapter._project_path = "group%2Fproj"
    adapter._client = MagicMock()
    adapter._discussion_cache = {}
    return adapter


@pytest.mark.asyncio
async def test_open_pr_posts_correct_payload_and_returns_iid_and_url():
    adapter = _make_adapter()
    adapter._request = AsyncMock(return_value={
        "iid": 42,
        "web_url": "https://gitlab.com/group/proj/-/merge_requests/42",
    })

    iid, url = await adapter.open_pr(
        title="Add feature X",
        body="Implements ACME-123",
        head_branch="feature/x",
        base_branch="develop",
    )

    assert iid == 42
    assert url == "https://gitlab.com/group/proj/-/merge_requests/42"
    adapter._request.assert_awaited_once()
    method, path = adapter._request.await_args.args[:2]
    kwargs = adapter._request.await_args.kwargs
    assert method == "POST"
    assert path == "/projects/group%2Fproj/merge_requests"
    assert kwargs["json"] == {
        "source_branch": "feature/x",
        "target_branch": "develop",
        "title": "Add feature X",
        "description": "Implements ACME-123",
    }


@pytest.mark.asyncio
async def test_find_pr_by_branch_returns_first_open_match():
    adapter = _make_adapter()
    adapter._request = AsyncMock(return_value=[
        {"iid": 7, "web_url": "https://gitlab.com/group/proj/-/merge_requests/7"},
    ])

    result = await adapter.find_pr_by_branch("feature/x")
    assert result == (7, "https://gitlab.com/group/proj/-/merge_requests/7")
    kwargs = adapter._request.await_args.kwargs
    assert kwargs["params"] == {"source_branch": "feature/x", "state": "opened"}


@pytest.mark.asyncio
async def test_find_pr_by_branch_returns_none_when_empty():
    adapter = _make_adapter()
    adapter._request = AsyncMock(return_value=[])
    assert await adapter.find_pr_by_branch("feature/x") is None


@pytest.mark.asyncio
async def test_find_pr_by_branch_swallows_errors_and_returns_none():
    adapter = _make_adapter()
    adapter._request = AsyncMock(side_effect=RuntimeError("boom"))
    assert await adapter.find_pr_by_branch("feature/x") is None


@pytest.mark.asyncio
async def test_open_prs_for_key_lists_the_open_merge_requests_that_carry_it():
    adapter = _make_adapter()
    adapter._request = AsyncMock(return_value=[
        {"iid": 1, "title": "ACME-1: x", "source_branch": "feature/x"},
        {"iid": 2, "title": "Other", "source_branch": "feature/ACME-10-y"},   # ACME-10 is not ACME-1
        {"iid": 3, "title": "Another", "source_branch": "task/ACME-1-z"},
    ])

    assert await adapter.open_prs_for_key("ACME-1") == [(1, "ACME-1: x", "feature/x"),
                                                         (3, "Another", "task/ACME-1-z")]
    method, path = adapter._request.await_args.args[:2]
    assert (method, path) == ("GET", "/projects/group%2Fproj/merge_requests")
    assert adapter._request.await_args.kwargs["params"] == {"state": "opened", "per_page": 100}


def _diff_note(note_id: int, body: str, path: str = "a.py", line: int = 5):
    return {
        "id": note_id,
        "body": body,
        "author": {"username": "alice"},
        "position": {"new_path": path, "new_line": line},
    }


def _plain_note(note_id: int, body: str):
    return {
        "id": note_id,
        "body": body,
        "author": {"username": "alice"},
        # No "position" => general MR note, must be filtered out
    }


@pytest.mark.asyncio
async def test_get_pr_comments_returns_only_diff_position_notes():
    adapter = _make_adapter()
    discussions_page = [
        {
            "id": "abc123",
            "notes": [_diff_note(101, "fix indentation"), _diff_note(102, "rename var")],
        },
        {
            "id": "def456",
            "notes": [_plain_note(200, "LGTM overall")],
        },
    ]
    # 2 pages: first returns 2 discussions, second returns empty -> stop
    adapter._request = AsyncMock(side_effect=[discussions_page, []])

    comments = await adapter.get_pr_comments(42)

    assert len(comments) == 2
    assert all(isinstance(c, PRComment) for c in comments)
    assert {c.id for c in comments} == {101, 102}
    assert comments[0].path == "a.py"
    assert comments[0].line == 5
    assert comments[0].author == "alice"


@pytest.mark.asyncio
async def test_get_pr_comments_populates_discussion_cache():
    adapter = _make_adapter()
    discussions_page = [
        {"id": "disc-a", "notes": [_diff_note(11, "x")]},
        {"id": "disc-b", "notes": [_diff_note(22, "y"), _diff_note(23, "z")]},
    ]
    adapter._request = AsyncMock(side_effect=[discussions_page, []])

    await adapter.get_pr_comments(42)
    cache = adapter._discussion_cache[42]
    assert cache == {11: "disc-a", 22: "disc-b", 23: "disc-b"}


@pytest.mark.asyncio
async def test_get_pr_comments_paginates_until_short_page():
    """Loop until a page returns fewer than 100 items."""
    adapter = _make_adapter()
    page1 = [{"id": f"d{i}", "notes": [_diff_note(i, "x")]} for i in range(100)]
    page2 = [{"id": "last", "notes": [_diff_note(999, "z")]}]
    adapter._request = AsyncMock(side_effect=[page1, page2])

    comments = await adapter.get_pr_comments(42)
    assert len(comments) == 101
    assert adapter._request.await_count == 2


@pytest.mark.asyncio
async def test_reply_to_comment_uses_cached_discussion_id():
    adapter = _make_adapter()
    adapter._discussion_cache = {42: {101: "disc-X"}}
    adapter._request = AsyncMock(return_value={})

    await adapter.reply_to_comment(42, 101, "looks good")

    method, path = adapter._request.await_args.args[:2]
    kwargs = adapter._request.await_args.kwargs
    assert method == "POST"
    assert path == "/projects/group%2Fproj/merge_requests/42/discussions/disc-X/notes"
    assert kwargs["json"] == {"body": "looks good"}


@pytest.mark.asyncio
async def test_reply_to_comment_refetches_discussions_on_cache_miss():
    adapter = _make_adapter()
    # Cache is empty — adapter must refetch and then post.
    discussions_page = [
        {"id": "disc-Y", "notes": [
            {"id": 555, "body": "x", "author": {}, "position": {"new_path": "f", "new_line": 1}},
        ]},
    ]
    # Sequence: discussions GET (page 1, short → break), then POST reply
    adapter._request = AsyncMock(side_effect=[discussions_page, {}])

    await adapter.reply_to_comment(42, 555, "thanks")

    assert adapter._request.await_count == 2
    final_call = adapter._request.await_args_list[-1]
    method, path = final_call.args[:2]
    assert method == "POST"
    assert "/discussions/disc-Y/notes" in path


@pytest.mark.asyncio
async def test_reply_to_comment_raises_on_hard_miss():
    adapter = _make_adapter()
    # Refetch returns no matching note; adapter must raise.
    adapter._request = AsyncMock(side_effect=[[], []])  # both pages empty

    with pytest.raises(RuntimeError) as exc:
        await adapter.reply_to_comment(42, 9999, "hi")
    assert "9999" in str(exc.value)


@pytest.mark.asyncio
async def test_resolve_comment_uses_cached_discussion_id():
    adapter = _make_adapter()
    adapter._discussion_cache = {42: {101: "disc-X"}}
    adapter._request = AsyncMock(return_value={})

    await adapter.resolve_comment(42, 101)

    method, path = adapter._request.await_args.args[:2]
    kwargs = adapter._request.await_args.kwargs
    assert method == "PUT"
    assert path == "/projects/group%2Fproj/merge_requests/42/discussions/disc-X"
    assert kwargs["params"] == {"resolved": "true"}


@pytest.mark.asyncio
async def test_check_pr_status_passing_when_latest_pipeline_success():
    adapter = _make_adapter()
    pipelines = [
        {"id": 1, "status": "failed", "created_at": "2026-05-12T10:00:00Z"},
        {"id": 2, "status": "success", "created_at": "2026-05-12T11:00:00Z"},
    ]
    adapter._request = AsyncMock(return_value=pipelines)

    status = await adapter.check_pr_status(42)

    assert status.all_passing is True
    assert len(status.checks) == 2


@pytest.mark.asyncio
async def test_check_pr_status_failing_when_latest_pipeline_failed():
    adapter = _make_adapter()
    pipelines = [
        {"id": 2, "status": "failed", "created_at": "2026-05-12T11:00:00Z"},
        {"id": 1, "status": "success", "created_at": "2026-05-12T10:00:00Z"},
    ]
    adapter._request = AsyncMock(return_value=pipelines)

    status = await adapter.check_pr_status(42)
    assert status.all_passing is False


@pytest.mark.asyncio
async def test_check_pr_status_picks_higher_id_on_identical_timestamps():
    """When two pipelines share a created_at (rapid retry), the higher id wins.

    This is the difference from the original created_at-sort: id is monotonic
    per project, so a retry that lands in the same wall-clock second still gets
    selected as latest.
    """
    adapter = _make_adapter()
    pipelines = [
        {"id": 9, "status": "success", "created_at": "2026-05-12T11:00:00Z"},
        {"id": 10, "status": "failed", "created_at": "2026-05-12T11:00:00Z"},
    ]
    adapter._request = AsyncMock(return_value=pipelines)

    status = await adapter.check_pr_status(42)
    # Higher id (10, failed) is latest → gate fails.
    assert status.all_passing is False


@pytest.mark.asyncio
async def test_check_pr_status_no_pipelines_returns_not_passing():
    adapter = _make_adapter()
    adapter._request = AsyncMock(return_value=[])
    status = await adapter.check_pr_status(42)
    assert status.all_passing is False
    assert status.checks == []


@pytest.mark.asyncio
async def test_close_pr_sends_state_event_close():
    adapter = _make_adapter()
    adapter._request = AsyncMock(return_value={})

    await adapter.close_pr(42)

    method, path = adapter._request.await_args.args[:2]
    kwargs = adapter._request.await_args.kwargs
    assert method == "PUT"
    assert path == "/projects/group%2Fproj/merge_requests/42"
    assert kwargs["json"] == {"state_event": "close"}


@pytest.mark.asyncio
async def test_open_pr_source_branch_of_an_open_mr():
    adapter = _make_adapter()
    adapter._request = AsyncMock(return_value={"iid": 12, "state": "opened", "source_branch": "fix/x",
                                                "source_project_id": 7, "target_project_id": 7})
    assert await adapter.open_pr_source_branch(12) == "fix/x"
    assert adapter._request.await_args.args == ("GET", "/projects/group%2Fproj/merge_requests/12")


@pytest.mark.asyncio
async def test_an_mr_from_a_fork_has_no_source_branch_here():
    adapter = _make_adapter()
    adapter._request = AsyncMock(return_value={"iid": 12, "state": "opened", "source_branch": "fix/x",
                                                "source_project_id": 9, "target_project_id": 7})
    assert await adapter.open_pr_source_branch(12) is None


@pytest.mark.asyncio
async def test_open_pr_source_branch_of_a_merged_mr():
    adapter = _make_adapter()
    adapter._request = AsyncMock(return_value={"iid": 12, "state": "merged", "source_branch": "fix/x",
                                                "source_project_id": 7, "target_project_id": 7})
    assert await adapter.open_pr_source_branch(12) is None


MRS = "https://gitlab.example.com/api/v4/projects/group%2Fproj/merge_requests"


@respx.mock
async def test_open_pr_source_branch_of_no_mr(monkeypatch, caplog):
    monkeypatch.setattr("integrations.gitlab.gitlab_adapter.RETRY_BACKOFF", [0, 0, 0])
    adapter = GitLabAdapter("t", "group/proj", "https://gitlab.example.com")
    missing = respx.get(f"{MRS}/13").respond(404, json={"message": "404 Not found"})
    failing = respx.get(f"{MRS}/14").respond(500, json={})
    with caplog.at_level(logging.WARNING, logger="integrations.gitlab.gitlab_adapter"):
        assert await adapter.open_pr_source_branch(13) is None
    # No such MR is an answer, not a failure: asked once, nothing logged.
    assert missing.call_count == 1 and caplog.records == []
    with pytest.raises(RuntimeError):
        await adapter.open_pr_source_branch(14)
    assert failing.call_count == 3


@respx.mock
async def test_another_callers_404_is_still_retried(monkeypatch):
    monkeypatch.setattr("integrations.gitlab.gitlab_adapter.RETRY_BACKOFF", [0, 0, 0])
    adapter = GitLabAdapter("t", "group/proj", "https://gitlab.example.com")
    missing = respx.put(f"{MRS}/13").respond(404, json={"message": "404 Not found"})
    with pytest.raises(RuntimeError, match="404"):
        await adapter.close_pr(13)
    assert missing.call_count == 3


@respx.mock
async def test_comment_on_pr_posts_a_top_level_note_on_the_mr(monkeypatch):
    monkeypatch.setattr("integrations.gitlab.gitlab_adapter.RETRY_BACKOFF", [0, 0, 0])
    adapter = GitLabAdapter("t", "group/proj", "https://gitlab.example.com")
    route = respx.post(f"{MRS}/13/notes").respond(201, json={"id": 1})
    assert await adapter.comment_on_pr(13, "## Gates that fail on the base too") is None
    [call] = route.calls
    assert call.request.method == "POST" and call.request.headers["Private-Token"] == "t"
    assert json.loads(call.request.content) == {"body": "## Gates that fail on the base too"}
    # Sent once, never again: a note whose answer was lost may stand, and a second POST would post it twice.
    failing = respx.post(f"{MRS}/14/notes").respond(500, json={"message": "500 Internal Server Error"})
    with pytest.raises(RuntimeError, match="500"):
        await adapter.comment_on_pr(14, "x")
    lost = respx.post(f"{MRS}/15/notes").mock(side_effect=httpx.ReadTimeout("timed out"))
    with pytest.raises(httpx.TimeoutException):
        await adapter.comment_on_pr(15, "x")
    assert (failing.call_count, lost.call_count) == (1, 1)
    # Other writes keep their retries.
    closing = respx.put(f"{MRS}/16").respond(500, json={})
    with pytest.raises(RuntimeError):
        await adapter.close_pr(16)
    assert closing.call_count == 3
    await adapter.close()
