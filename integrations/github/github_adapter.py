"""GitHub adapter implementing VCSInterface."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from integrations.base.auth_failure import auth_failure_hook
from integrations.base.ticket_key import carries_key
from integrations.base.vcs import PRComment, PRStatus, VCSInterface

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
RETRY_BACKOFF = [1, 2, 4]
TIMEOUT = 30
SUBPROCESS_TIMEOUT = 300


@dataclass(frozen=True)
class PRInfo:
    number: int
    title: str
    state: str  # "open" | "closed" (GitHub's; a merged PR is "closed")
    draft: bool
    node_id: str
    url: str


class GitHubAdapter(VCSInterface):
    """GitHub REST API + git CLI adapter."""

    def __init__(
        self, token: str, owner: str, repo: str,
        *, on_auth_failure: Callable[[int], None] | None = None,
    ) -> None:
        self._owner = owner
        self._repo = repo
        # _token is read by _graphql_request; httpx headers cover REST only.
        self._token = token
        self._client = httpx.AsyncClient(
            base_url="https://api.github.com",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=TIMEOUT,
            event_hooks={"response": [auth_failure_hook(on_auth_failure)]},
        )

    @property
    def _repo_path(self) -> str:
        return f"/repos/{self._owner}/{self._repo}"

    async def _request(self, method: str, path: str, *, missing_ok: bool = False, retry: bool = True,
                       **kwargs: Any) -> dict | list | None:
        """Make an HTTP request with retries. `missing_ok`: a 404 answers None at once, neither retried nor logged.
        Not `retry`: sent once, for a write that must not land twice."""
        last_error = None
        tries = MAX_RETRIES if retry else 1
        for attempt in range(tries):
            try:
                response = await self._client.request(method, path, **kwargs)
                if missing_ok and response.status_code == 404:
                    return None
                if response.status_code in (401, 403):
                    raise httpx.HTTPStatusError(
                        f"Authentication failed: {response.status_code}",
                        request=response.request,
                        response=response,
                    )
                response.raise_for_status()
                if response.status_code == 204:
                    return {}
                return response.json()
            except (httpx.TimeoutException, httpx.HTTPStatusError) as e:
                last_error = e
                if isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (401, 403):
                    raise
                if attempt < tries - 1:
                    await asyncio.sleep(RETRY_BACKOFF[attempt])
                    logger.warning(
                        "GitHub request retry %d/%d for %s %s: %s",
                        attempt + 1, MAX_RETRIES, method, path, e,
                    )
        # All retries exhausted. For HTTP errors, surface the response body —
        # the default httpx error message strips it, so callers see "422
        # Unprocessable Entity" with no clue why GitHub rejected the request.
        if isinstance(last_error, httpx.HTTPStatusError) and last_error.response is not None:
            body = last_error.response.text[:1500]
            logger.error(
                "GitHub %s %s failed after %d tries → %d: %s",
                method, path, tries, last_error.response.status_code, body[:500],
            )
            raise RuntimeError(
                f"GitHub {method} {path} → {last_error.response.status_code}: {body[:500]}"
            ) from last_error
        raise last_error  # type: ignore[misc]

    @staticmethod
    async def _run_git(repo_dir: str, *args: str) -> tuple[str, str]:
        """Run a git command in the given repo directory.

        Async so the event loop isn't blocked for the duration of the git
        operation (which can be up to SUBPROCESS_TIMEOUT seconds for `push`).
        """
        cmd = ["git", "-C", repo_dir] + list(args)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(), timeout=SUBPROCESS_TIMEOUT,
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError(
                f"Git command timed out after {SUBPROCESS_TIMEOUT}s: {' '.join(cmd)}"
            )
        stdout = stdout_b.decode("utf-8", errors="replace")
        stderr = stderr_b.decode("utf-8", errors="replace")
        if proc.returncode != 0:
            raise RuntimeError(f"Git command failed: {' '.join(cmd)}\n{stderr.strip()}")
        return stdout, stderr

    async def clone_repo(self, url: str, dest: str, depth: int = 0) -> None:
        """Clone a repository."""
        cmd = ["git", "clone"]
        if depth > 0:
            cmd.extend(["--depth", str(depth)])
        cmd.extend([url, dest])

        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=SUBPROCESS_TIMEOUT)
        if proc.returncode != 0:
            raise RuntimeError(f"Git clone failed: {stderr.decode().strip()}")

    async def create_branch(self, repo_dir: str, branch_name: str) -> None:
        """Create and checkout a new branch."""
        await self._run_git(repo_dir, "checkout", "-b", branch_name)
        logger.info("Created branch: %s", branch_name)

    async def push(
        self, repo_dir: str, branch_name: str,
        force: bool = False, skip_hooks: bool = False,
    ) -> None:
        """Push branch to origin.

        Rewrites the `origin` URL with the adapter's current token before
        pushing so workspaces cloned with an older token still authenticate
        after a token rotation. Without this, a stale token baked into the
        existing remote URL is what reaches GitHub at push time.
        """
        canonical_url = (
            f"https://{self._token}@github.com/{self._owner}/{self._repo}.git"
        )
        await self._run_git(repo_dir, "remote", "set-url", "origin", canonical_url)

        args = ["push", "-u", "origin", branch_name]
        if force:
            args.insert(1, "--force")
        if skip_hooks:
            args.insert(1, "--no-verify")
        await self._run_git(repo_dir, *args)
        suffix = ""
        if force:
            suffix += " (force)"
        if skip_hooks:
            suffix += " (no-verify)"
        logger.info("Pushed branch: %s%s", branch_name, suffix)

    async def open_pr(
        self, title: str, body: str, head_branch: str, base_branch: str, draft: bool = False
    ) -> tuple[int, str]:
        """Open a pull request, as a draft when asked, assigned to the token's owner."""
        payload: dict[str, Any] = {
            "title": title,
            "body": body,
            "head": head_branch,
            "base": base_branch,
        }
        if draft:
            payload["draft"] = True
        data = await self._request("POST", f"{self._repo_path}/pulls", json=payload)
        pr_number = data["number"]
        pr_url = data["html_url"]
        logger.info("Opened PR #%d: %s", pr_number, pr_url)
        # The PR stands: an assignment that fails is logged, never raised, so no caller opens it again.
        try:
            login = (await self._request("GET", "/user"))["login"]
            await self._request(
                "POST", f"{self._repo_path}/issues/{pr_number}/assignees", json={"assignees": [login]},
            )
        except Exception as e:
            logger.warning("PR #%d not assigned to the token's owner: %s", pr_number, e)
        return pr_number, pr_url

    async def find_pr_by_branch(self, branch: str) -> tuple[int, str] | None:
        """Find an open PR for the given head branch."""
        try:
            data = await self._request(
                "GET", f"{self._repo_path}/pulls",
                params={"head": f"{self._owner}:{branch}", "state": "open"},
            )
            if data and isinstance(data, list) and len(data) > 0:
                pr = data[0]
                return pr["number"], pr["html_url"]
        except Exception as e:
            logger.warning("Failed to find PR for branch %s: %s", branch, e)
        return None

    async def open_prs_for_key(self, key: str) -> list[tuple[int, str, str]]:
        """(number, title, head branch) of the open PRs whose title or head branch holds the key as a whole
        key (carries_key), as branches are matched."""
        data = await self._request(
            "GET", f"{self._repo_path}/pulls", params={"state": "open", "per_page": 100},
        )
        return [
            (pr["number"], pr["title"], pr["head"]["ref"]) for pr in data
            if carries_key(pr["title"], key) or carries_key(pr["head"]["ref"], key)
        ]

    async def open_pr_source_branch(self, number: int) -> str | None:
        """The head branch of PR #number while it is open; None when it is not open, there is none, or it comes from
        another repo (a fork: its branch is not on this one, nor is a deleted fork's)."""
        pr = await self._request("GET", f"{self._repo_path}/pulls/{number}", missing_ok=True)
        if pr is None:
            return None
        head = pr["head"].get("repo") or {}
        if pr.get("state") != "open" or head.get("full_name") != pr["base"]["repo"]["full_name"]:
            return None
        return pr["head"]["ref"]

    async def get_pr_comments(self, pr_number: int) -> list[PRComment]:
        """Get all review comments on a PR (handles pagination)."""
        all_comments = []
        page = 1
        while True:
            data = await self._request(
                "GET", f"{self._repo_path}/pulls/{pr_number}/comments",
                params={"per_page": 100, "page": page},
            )
            if not data:
                break
            all_comments.extend(data)
            if len(data) < 100:
                break
            page += 1
        return [
            PRComment(
                id=c["id"],
                body=c.get("body", ""),
                path=c.get("path", ""),
                line=c.get("line"),
                author=c.get("user", {}).get("login", ""),
                in_reply_to_id=c.get("in_reply_to_id"),
            )
            for c in all_comments
        ]

    async def reply_to_comment(self, pr_number: int, comment_id: int, body: str) -> None:
        """Reply to a review comment."""
        await self._request(
            "POST",
            f"{self._repo_path}/pulls/{pr_number}/comments/{comment_id}/replies",
            json={"body": body},
        )

    async def _graphql_request(self, query: str, variables: dict | None = None) -> dict:
        """Execute a GitHub GraphQL request."""
        payload: dict[str, Any] = {"query": query}
        if variables:
            payload["variables"] = variables
        response = await self._client.post(
            "https://api.github.com/graphql",
            json=payload,
            headers={"Authorization": f"Bearer {self._token}"},
        )
        response.raise_for_status()
        return response.json()

    async def resolve_comment(self, pr_number: int, comment_id: int) -> None:
        """Resolve a PR review comment thread via GraphQL."""
        # Get the comment's node_id via REST
        try:
            data = await self._request(
                "GET", f"{self._repo_path}/pulls/comments/{comment_id}",
            )
        except Exception as e:
            logger.warning("Cannot fetch comment %d for resolve: %s", comment_id, e)
            return
        node_id = data.get("node_id")
        if not node_id:
            logger.warning("No node_id for comment %d", comment_id)
            return

        # Navigate directly from the comment to its thread (works regardless of
        # whether the comment is part of a formal review submission or standalone)
        query = """
        query($nodeId: ID!) {
          node(id: $nodeId) {
            ... on PullRequestReviewComment {
              pullRequestThread {
                id
                isResolved
              }
            }
          }
        }
        """
        try:
            result = await self._graphql_request(query, {"nodeId": node_id})
        except Exception as e:
            logger.warning("GraphQL query failed for comment %d: %s", comment_id, e)
            return

        thread = (
            result.get("data", {}).get("node", {})
            .get("pullRequestThread") or {}
        )
        if not thread or thread.get("isResolved"):
            return

        thread_id = thread.get("id")
        if not thread_id:
            return

        mutation = """
        mutation($threadId: ID!) {
          resolveReviewThread(input: {threadId: $threadId}) {
            thread { id isResolved }
          }
        }
        """
        try:
            await self._graphql_request(mutation, {"threadId": thread_id})
        except Exception as e:
            logger.warning("Failed to resolve thread for comment %d: %s", comment_id, e)

    async def check_pr_status(self, pr_number: int) -> PRStatus:
        """Check CI status for a PR."""
        pr_data = await self._request(
            "GET", f"{self._repo_path}/pulls/{pr_number}"
        )
        head_sha = pr_data["head"]["sha"]

        checks_data = await self._request(
            "GET", f"{self._repo_path}/commits/{head_sha}/check-runs"
        )
        check_runs = checks_data.get("check_runs", [])

        all_passing = all(
            cr.get("conclusion") == "success"
            for cr in check_runs
            if cr.get("status") == "completed"
        ) and len(check_runs) > 0

        return PRStatus(
            all_passing=all_passing,
            checks=[
                {"name": cr.get("name"), "status": cr.get("status"),
                 "conclusion": cr.get("conclusion")}
                for cr in check_runs
            ],
        )

    async def close_pr(self, pr_number: int) -> None:
        """Close a PR without merging."""
        await self._request(
            "PATCH",
            f"{self._repo_path}/pulls/{pr_number}",
            json={"state": "closed"},
        )
        logger.info("Closed PR #%d", pr_number)

    async def pr_info(self, pr_number: int) -> PRInfo:
        """Read a PR's number, title, state, draft flag, node id and URL."""
        data = await self._request("GET", f"{self._repo_path}/pulls/{pr_number}")
        return PRInfo(
            number=data["number"], title=data["title"], state=data["state"],
            draft=data["draft"], node_id=data["node_id"], url=data["html_url"],
        )

    async def mark_ready(self, pr_number: int) -> None:
        """Mark a draft PR ready for review; a PR that is not a draft is left alone."""
        info = await self.pr_info(pr_number)
        if not info.draft:
            return
        mutation = """
        mutation($id: ID!) {
          markPullRequestReadyForReview(input: {pullRequestId: $id}) {
            pullRequest { isDraft }
          }
        }
        """
        result = await self._graphql_request(mutation, {"id": info.node_id})
        # GraphQL reports failures with HTTP 200; checked here, not in _graphql_request, so
        # resolve_comment keeps its behaviour. The message may reach the operator: cut it.
        if result.get("errors"):
            message = str(result["errors"][0].get("message", ""))[:300]
            raise RuntimeError(f"GitHub could not mark PR #{pr_number} ready: {message}")
        logger.info("Marked PR #%d ready for review", pr_number)

    async def set_title(self, pr_number: int, title: str) -> None:
        """Retitle a PR."""
        await self._request(
            "PATCH", f"{self._repo_path}/pulls/{pr_number}", json={"title": title},
        )

    async def comment_on_pr(self, pr_number: int, body: str) -> None:
        """Post a conversation comment on a PR. Sent once: a comment whose answer was lost (a timeout, a 5xx) may
        stand, and a second POST would post it twice."""
        await self._request(
            "POST", f"{self._repo_path}/issues/{pr_number}/comments", json={"body": body}, retry=False,
        )

    async def close(self) -> None:
        """Close the HTTP client."""
        await self._client.aclose()
