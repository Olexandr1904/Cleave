# tests/unit/test_github_adapter_prs.py
from __future__ import annotations
import json
import logging
import pytest, respx
from integrations.github.github_adapter import GitHubAdapter

API = "https://api.github.com/repos/acme/app"

@pytest.fixture
def adapter():
    return GitHubAdapter("tok", "acme", "app")

@respx.mock
async def test_open_pr_as_a_draft(adapter):
    route = respx.post(f"{API}/pulls").respond(201, json={"number": 5, "html_url": "u"})
    assert await adapter.open_pr("T", "B", "ACME-1-fix", "develop", draft=True) == (5, "u")
    assert json.loads(route.calls[0].request.content)["draft"] is True

@respx.mock
async def test_open_pr_default_sends_no_draft_flag(adapter):
    route = respx.post(f"{API}/pulls").respond(201, json={"number": 5, "html_url": "u"})
    await adapter.open_pr("T", "B", "h", "develop")
    assert "draft" not in json.loads(route.calls[0].request.content)

@respx.mock
async def test_open_pr_assigns_the_token_owner(adapter):
    respx.post(f"{API}/pulls").respond(201, json={"number": 5, "html_url": "u"})
    respx.get("https://api.github.com/user").respond(200, json={"login": "octo"})
    route = respx.post(f"{API}/issues/5/assignees").respond(201, json={})
    await adapter.open_pr("T", "B", "h", "develop")
    assert json.loads(route.calls[0].request.content) == {"assignees": ["octo"]}

@respx.mock
async def test_open_pr_returns_the_pr_when_the_assignment_fails(adapter):
    respx.post(f"{API}/pulls").respond(201, json={"number": 5, "html_url": "u"})
    respx.get("https://api.github.com/user").respond(403, json={"message": "Resource not accessible"})
    assert await adapter.open_pr("T", "B", "h", "develop") == (5, "u")

@respx.mock
async def test_open_prs_for_key(adapter):
    respx.get(f"{API}/pulls", params={"state": "open", "per_page": "100"}).respond(200, json=[
        {"number": 1, "title": "ACME-1: old try", "head": {"ref": "feature/x"}},
        {"number": 2, "title": "Other", "head": {"ref": "acme-1-second"}},
        {"number": 3, "title": "ACME-10: not it", "head": {"ref": "ACME-10-y"}},
    ])
    assert await adapter.open_prs_for_key("ACME-1") == [(1, "ACME-1: old try", "feature/x"), (2, "Other", "acme-1-second")]

@respx.mock
async def test_open_prs_for_key_leaves_out_a_key_inside_a_longer_one(adapter):
    respx.get(f"{API}/pulls", params={"state": "open", "per_page": "100"}).respond(200, json=[
        {"number": 1, "title": "WEBAB-12: x", "head": {"ref": "CAB-12-login"}},
        {"number": 2, "title": "Fix (AB-12)", "head": {"ref": "y"}},
    ])
    assert await adapter.open_prs_for_key("AB-12") == [(2, "Fix (AB-12)", "y")]

def pull(number, state, ref, head_repo="acme/app"):
    """A PR as GitHub answers it: its head from `head_repo` (None: a fork since deleted), its base this repo."""
    return {"number": number, "state": state,
            "head": {"ref": ref, "repo": None if head_repo is None else {"full_name": head_repo}},
            "base": {"ref": "develop", "repo": {"full_name": "acme/app"}}}

@respx.mock
async def test_open_pr_source_branch(adapter):
    respx.get(f"{API}/pulls/8").respond(200, json=pull(8, "open", "fix/x"))
    respx.get(f"{API}/pulls/9").respond(200, json=pull(9, "closed", "old"))
    assert await adapter.open_pr_source_branch(8) == "fix/x"
    assert await adapter.open_pr_source_branch(9) is None

@respx.mock
async def test_a_pr_from_a_fork_has_no_source_branch_here(adapter):
    respx.get(f"{API}/pulls/8").respond(200, json=pull(8, "open", "fix/x", head_repo="someone/app"))
    respx.get(f"{API}/pulls/9").respond(200, json=pull(9, "open", "fix/y", head_repo=None))
    assert await adapter.open_pr_source_branch(8) is None
    assert await adapter.open_pr_source_branch(9) is None

@respx.mock
async def test_open_pr_source_branch_of_no_pr(adapter, monkeypatch, caplog):
    monkeypatch.setattr("integrations.github.github_adapter.RETRY_BACKOFF", [0, 0, 0])
    missing = respx.get(f"{API}/pulls/7").respond(404, json={"message": "Not Found"})
    failing = respx.get(f"{API}/pulls/6").respond(500, json={})
    with caplog.at_level(logging.WARNING, logger="integrations.github.github_adapter"):
        assert await adapter.open_pr_source_branch(7) is None
    # No such PR is an answer, not a failure: asked once, nothing logged.
    assert missing.call_count == 1 and caplog.records == []
    with pytest.raises(RuntimeError):
        await adapter.open_pr_source_branch(6)
    assert failing.call_count == 3

@respx.mock
async def test_another_callers_404_is_still_retried(adapter, monkeypatch):
    monkeypatch.setattr("integrations.github.github_adapter.RETRY_BACKOFF", [0, 0, 0])
    missing = respx.get(f"{API}/pulls/7").respond(404, json={"message": "Not Found"})
    with pytest.raises(RuntimeError, match="404"):
        await adapter.pr_info(7)
    assert missing.call_count == 3
