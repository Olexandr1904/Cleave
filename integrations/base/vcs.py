"""Abstract VCS interface for version control and PR management."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass
class PRComment:
    """A review comment on a pull request."""
    id: int
    body: str
    path: str = ""
    line: int | None = None
    author: str = ""
    in_reply_to_id: int | None = None


@dataclass
class PRStatus:
    """Status of a pull request's CI checks."""
    all_passing: bool
    checks: list[dict[str, Any]] = field(default_factory=list)


class VCSInterface(ABC):
    """Abstract interface for VCS operations (GitHub, GitLab, etc.)."""

    @abstractmethod
    async def clone_repo(self, url: str, dest: str, depth: int = 0) -> None:
        """Clone a repository to a destination directory."""

    @abstractmethod
    async def create_branch(self, repo_dir: str, branch_name: str) -> None:
        """Create and checkout a new branch."""

    @abstractmethod
    async def push(
        self, repo_dir: str, branch_name: str,
        force: bool = False, skip_hooks: bool = False,
    ) -> None:
        """Push the current branch to origin.

        skip_hooks: pass `--no-verify` to git push. Useful when a project's
        local pre-push hook is incompatible with the pipeline host (e.g.
        x86-64 binary on ARM) or duplicates work already done in the QA stage.
        """

    @abstractmethod
    async def open_pr(
        self, title: str, body: str, head_branch: str, base_branch: str
    ) -> tuple[int, str]:
        """Open a pull request. Returns (pr_number, pr_url)."""

    @abstractmethod
    async def find_pr_by_branch(self, branch: str) -> tuple[int, str] | None:
        """Find an open PR for the given branch. Returns (pr_number, pr_url) or None."""

    @abstractmethod
    async def open_prs_for_key(self, key: str) -> list[tuple[int, str, str]]:
        """(number, title, head branch) of the open PRs whose title or head branch carries the key (carries_key)."""

    @abstractmethod
    async def open_pr_source_branch(self, number: int) -> str | None:
        """The source (head) branch of the PR/MR `number` while it is open; None when it is not open or there is
        no such PR/MR."""

    @abstractmethod
    async def get_pr_comments(self, pr_number: int) -> list[PRComment]:
        """Get all review comments on a PR."""

    @abstractmethod
    async def reply_to_comment(self, pr_number: int, comment_id: int, body: str) -> None:
        """Post a reply to a specific review comment."""

    @abstractmethod
    async def resolve_comment(self, pr_number: int, comment_id: int) -> None:
        """Mark a PR review comment thread as resolved."""

    @abstractmethod
    async def check_pr_status(self, pr_number: int) -> PRStatus:
        """Check whether all CI checks are passing."""

    @abstractmethod
    async def close_pr(self, pr_number: int) -> None:
        """Close a pull request without merging."""


def not_found(error: Exception) -> bool:
    """Whether an adapter's failed request (the RuntimeError its _request raises) was answered 404."""
    cause = error.__cause__
    return isinstance(cause, httpx.HTTPStatusError) and cause.response.status_code == 404
