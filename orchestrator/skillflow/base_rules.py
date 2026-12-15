"""The repo's base rules (skill_flow.base_rules): the branch a run's ticket is built on and its PR goes into. The
first rule whose conditions all hold gives the base; none does: the repo's default branch. A matched base that is not
on the forge stops the run rather than falling back."""
from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from integrations.base.tracker import TicketComment, TicketData

CONDITIONS = ("labels", "types", "priorities", "branch_exists", "mr_in_ticket")
NO_MATCH = "no base rule matched"
# A merge request named as CI jobs often name it: MR-<n> for MR !<n>.
_MR_NAME = re.compile(r"\bMR-(\d+)\b", re.IGNORECASE)


class BaseNotOnForge(Exception):
    """A rule matched, but the base it names is not on the forge."""


@dataclass(frozen=True)
class Base:
    branch: str
    reason: str
    branch_name: str = ""   # the run's branch, when the rule fixes it


def mr_link(clone_url: str, provider: str) -> re.Pattern:
    """A link to one of this repo's merge requests (GitLab) or pull requests (GitHub), its number the group."""
    parts = urlsplit(clone_url)
    repo = re.escape(f"{parts.netloc}{parts.path.removesuffix('.git')}")
    tail = r"/-/merge_requests/(\d+)\b" if provider == "gitlab" else r"/pull/(\d+)\b"
    return re.compile(repo + tail, re.IGNORECASE)


async def choose_base(rules: list[dict], *, key: str, default: str, ticket: TicketData,
                      comments: list[TicketComment], on_forge: Callable[[str], Awaitable[bool]],
                      open_mr_branch: Callable[[int], Awaitable[str | None]], link: re.Pattern) -> Base:
    """The run's base by the first rule that matches, else `default`. `comments`: the ticket's, oldest first;
    `open_mr_branch(n)`: the source branch of the open MR/PR n, None when there is none open. Raises
    BaseNotOnForge."""
    for i, rule in enumerate(rules):
        values = {"key": key}
        why = []
        if labels := rule.get("labels"):
            found = [label for label in ticket.labels if _among(label, labels)]
            if not found:
                continue
            why.append(f"label {found[0]}")
        if types := rule.get("types"):
            if not _among(ticket.issue_type, types):
                continue
            why.append(f"type {ticket.issue_type}")
        if priorities := rule.get("priorities"):
            if not _among(ticket.priority, priorities):
                continue
            why.append(f"priority {ticket.priority}")
        if branch := rule.get("branch_exists"):
            branch = _fill(branch, values)
            if not await on_forge(branch):
                continue
            why.append(f"{branch} is on the forge")
        if rule.get("mr_in_ticket"):
            found_mr = await _open_mr(ticket, comments, link, open_mr_branch)
            if found_mr is None:
                continue
            number, values["mr_branch"] = found_mr
            why.append(f"the ticket names the open MR {number}")
        base = _fill(rule["base"], values)
        reason = f"base_rules[{i}]: {', '.join(why)}"
        if not await on_forge(base):
            raise BaseNotOnForge(f"{base} is not on the forge ({reason})")
        return Base(base, reason, _fill(rule.get("branch", ""), values))
    return Base(default, NO_MATCH)


async def _open_mr(ticket: TicketData, comments: list[TicketComment], link: re.Pattern,
                   open_mr_branch: Callable[[int], Awaitable[str | None]]) -> tuple[int, str] | None:
    """The first MR the ticket names (the newest comment first, the description last) that is open, with its source
    branch."""
    asked = set()
    for text in [*(c.body for c in reversed(comments)), ticket.description]:
        found = [*((m.start(), int(m[1])) for m in _MR_NAME.finditer(text or "")),
                 *((m.start(), int(m[1])) for m in link.finditer(text or ""))]
        for _, number in sorted(found):
            if number in asked:
                continue
            asked.add(number)
            if branch := await open_mr_branch(number):
                return number, branch
    return None


def _among(value: str, names: list[str]) -> bool:
    return value.casefold() in {name.casefold() for name in names}


def _fill(pattern: str, values: dict[str, str]) -> str:
    # Not str.format: a branch name may hold other braces.
    for name, value in values.items():
        pattern = pattern.replace(f"{{{name}}}", value)
    return pattern
