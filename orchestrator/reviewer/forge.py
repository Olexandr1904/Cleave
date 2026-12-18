"""The forge seam: what the reviewer core reads and writes on a repo's forge (ForgeReader), the post check's answer
(ReviewCheck) and how it compares a posted text (normal_body) and a login (same_login), and the forge's errors
(ForgeError, and forge_error to make one of a failed call)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

import httpx

from orchestrator.reviewer.models import (
    DryRunPlan,
    ForgeReview,
    MergeState,
    PRComments,
    PRDetails,
    PRFull,
)

_STATUS_TEXT = re.compile(r"[A-Za-z]+ (\d{3})")  # "<Forge> <status>", as "GitHub 405"
_ADAPTER_STATUS = re.compile(r"→ (\d{3})")  # an adapter's "<Forge> GET <path> → <status>: …" after its retries
# The forge not reached, or no answer from it: httpx's timeouts and network errors, and the builtin ones should any
# get past httpx.
_UNREACHED = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError, TimeoutError, ConnectionError)


class ForgeError(Exception):
    """A failed forge read or write, as its HTTP status ("GitHub 404") or the exception's class. unavailable: the
    forge answered 5xx or was not reached (a timeout or a connection error), so the read may succeed later (and a
    write may have landed). status: the HTTP status the forge answered, None for none."""

    def __init__(self, text: str, unavailable: bool = False, *, status: int | None = None) -> None:
        super().__init__(text)
        self.unavailable = unavailable
        self._status = status

    @property
    def status(self) -> int | None:
        """The status given, else the one a "<Forge> <status>" text names."""
        if self._status is not None:
            return self._status
        m = _STATUS_TEXT.fullmatch(str(self))
        return int(m.group(1)) if m else None


def forge_error(forge: str, e: Exception) -> ForgeError:
    """The ForgeError of a failed call to `forge` ("GitHub", "GitLab"): "<forge> <status>" for the status an
    httpx.HTTPStatusError carries or an adapter's RuntimeError names, else the exception's class, unavailable when
    the forge was not reached."""
    # Never the response body: it is the forge's text, not ours, and may echo request data.
    if isinstance(e, httpx.HTTPStatusError):
        status = e.response.status_code
    elif isinstance(e, RuntimeError) and (m := _ADAPTER_STATUS.search(str(e))):
        status = int(m.group(1))
    else:
        return ForgeError(type(e).__name__, unavailable=isinstance(e, _UNREACHED))
    return ForgeError(f"{forge} {status}", unavailable=status >= 500, status=status)


def same_login(login: str, me: str) -> bool:
    return login.lower() == me.lower()  # GitHub's and GitLab's logins are case-insensitive


def normal_body(text: str) -> str:
    """A posted text as a post check compares it with the planned one: line endings and the ends' whitespace aside."""
    return text.replace("\r\n", "\n").strip()


class ReviewersRemoved(ForgeError):
    """A re-request the forge took half of: it removed `removed` (logins) from the PR's reviewers to add them back,
    then refused adding them back. The text and status are the refusal's."""

    def __init__(self, text: str, removed: list[str], *, status: int | None = None) -> None:
        super().__init__(text, status=status)
        self.removed = removed


@dataclass(frozen=True)
class ReviewersAsked:
    """What a request for review did, read back (GitLab): `again` the asked logins that were reviewers already, which
    GitLab asks again only by removing them and adding them back; `shown` the reviewers GitLab shows after when an
    asked login or an earlier reviewer is missing from them (an instance that keeps one reviewer per PR replaces
    rather than adds), else None."""
    again: tuple[str, ...] = ()
    shown: tuple[str, ...] | None = None


async def forge_write(client: httpx.AsyncClient, forge: str, method: str, url: str, *, json: dict | None = None,
                      params: dict | None = None) -> dict:
    """One write to `forge` ("GitHub", "GitLab") through `client`, never retried (a retry after a timeout could notify
    twice, answer a merge for another or start a second pipeline), and the forge's answer ({} when it is not a JSON
    object): ForgeError("<forge> <status>") when the forge refuses it, unavailable when it may have landed (no answer,
    a 5xx)."""
    try:
        response = await client.request(method, url, json=json, params=params)
    except Exception as e:
        # Never the message: it may echo request data.
        raise ForgeError(type(e).__name__, unavailable=True) from None
    if not response.is_success:
        raise ForgeError(f"{forge} {response.status_code}", unavailable=response.status_code >= 500,
                         status=response.status_code)
    try:
        answer = response.json()
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


@dataclass(frozen=True)
class ReviewCheck:
    """What the forge shows of a review post, from one read. why: what differs from the plan, None when the
    post-condition holds. landed: (1-based unit, url) of each planned unit the forge shows, in order, a prefix of the
    plan; ids: what a Post records as its review_ids; new: the forge shows something new by the operator; approved:
    the forge shows the operator's approval of an APPROVE (GitLab's check reads it: its approval follows the last
    note, while GitHub's rides the first batch)."""
    why: str | None
    landed: tuple[tuple[int, str], ...]
    ids: tuple[int, ...]
    new: bool
    approved: bool = False


class ForgeReader(Protocol):
    """A repo's forge as the reviewer core uses it. A failed call raises ForgeError; a write is one request, never
    retried."""

    name: str  # the forge's name in texts: "GitHub"

    async def open_prs(self) -> dict[int, str]: ...

    async def details(self, number: int, updated_at: str) -> PRDetails: ...

    async def reviewed_by(self, number: int, login: str, updated_at: str) -> bool: ...

    async def pr_full(self, number: int) -> PRFull: ...

    async def comments(self, number: int) -> PRComments: ...

    async def pr_files(self, number: int) -> list[tuple[str, str]]: ...

    async def prior_review_comments(self, number: int, paths: list[str]) -> list[dict]: ...

    async def reviews(self, number: int) -> list[ForgeReview]: ...

    async def approve(self, number: int, head: str) -> ForgeReview: ...

    async def request_reviewers(self, number: int, logins: list[str]) -> ReviewersAsked | None:
        """Ask `logins` to review the PR; what it did as GitLab reads it back, None on GitHub (which does not read
        it back). ReviewersRemoved when a re-request removed reviewers it could not add back."""
        ...

    async def merge(self, number: int, head: str, method: str) -> None: ...

    async def mark_ready(self, number: int) -> None: ...

    async def merge_state(self, number: int) -> MergeState: ...

    # Re-run CI: on GitHub the service pushes an empty commit through empty_commit; on GitLab rerun_ci starts the
    # pipeline again and says what it started.
    async def empty_commit(self, branch: str, head: str, message: str) -> str: ...

    async def rerun_ci(self, number: int, head: str) -> str: ...

    async def merge_methods(self) -> list[str]: ...

    async def review_candidates(self, number: int, author: str) -> list[dict]: ...

    async def check_review(self, number: int, me: str, before: set[int], plan: DryRunPlan, event: str,
                           head: str) -> ReviewCheck:
        """One read of the post-condition of a review post by `me` at `head` with `event`, the confirm run planned
        as `plan`; `before`: the ids the forge listed right before it. Posting reads it again until it holds."""
        ...

    def pr_url(self, number: int) -> str: ...

    def commit_url(self, sha: str) -> str: ...
