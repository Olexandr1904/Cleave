"""The repo's base rules (skill_flow.base_rules): the branch a run's ticket is built on and its PR goes into. The
first rule whose conditions all hold gives the base; none does: the repo's default branch. A matched base that is not
on the forge stops the run rather than falling back."""
from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from config.branch_name import not_plain
from integrations.base.tracker import TicketComment, TicketData
from orchestrator.pr_writes import PR_COMMENTS

CONDITIONS = ("labels", "types", "priorities", "branch_exists", "mr_in_ticket")
NO_MATCH = "no base rule matched"
# A merge request named as CI jobs often name it: MR-<n> for MR !<n>. Read with mr_names only: in a Jira project
# several repos share, it may be another repo's MR.
_MR_NAME = re.compile(r"\bMR-(\d+)\b", re.IGNORECASE)


class BaseNotOnForge(Exception):
    """A rule matched, but the base it names is not on the forge."""


class BaseRefused(Exception):
    """A rule matched, but the base or the run's branch it gives is not a plain branch name."""


@dataclass(frozen=True)
class Base:
    branch: str
    reason: str
    branch_name: str = ""   # the run's branch, when the rule fixes it


def mr_link(clone_url: str, provider: str) -> re.Pattern:
    """A link to one of this repo's merge requests (GitLab) or pull requests (GitHub), its number the group. The host
    follows a scheme or no letter, digit, `.` or `-`: one that only ends alike (evilgitlab.example.com) is another
    host."""
    parts = urlsplit(clone_url)
    repo = re.escape(f"{parts.netloc}{parts.path.rstrip('/').removesuffix('.git')}")
    tail = r"/-/merge_requests/(\d+)\b" if provider == "gitlab" else r"/pull/(\d+)\b"
    return re.compile(r"(?:https?://)?(?<![A-Za-z0-9.-])" + repo + tail, re.IGNORECASE)


async def choose_base(rules: list[dict], *, key: str, default: str, ticket: TicketData,
                      comments: list[TicketComment], on_forge: Callable[[str], Awaitable[bool]],
                      open_mr_branch: Callable[[int], Awaitable[str | None]], link: re.Pattern,
                      own_branches: set[str]) -> Base:
    """The run's base by the first rule that matches, else `default`. `comments`: the ticket's, oldest first;
    `open_mr_branch(n)`: the source branch of the open MR/PR n, None when there is none open; `own_branches`: the
    branches earlier runs of the ticket worked on and pushed, whose MRs are Cleave's own. Raises
    BaseNotOnForge, and BaseRefused for a base or branch name that is not a plain branch name or a run's branch that
    is its base or the default branch. An open MR whose branch is not a plain branch name is passed over."""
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
            found_mr = await _open_mr(ticket, comments, link, open_mr_branch, names=rule.get("mr_names", False),
                                      own_branches=own_branches)
            if found_mr is None:
                continue
            number, values["mr_branch"] = found_mr
            why.append(f"the ticket names the open MR {number}")
        base, branch_name = _fill(rule["base"], values), _fill(rule.get("branch", ""), values)
        for name in filter(None, (base, branch_name)):
            if refused := refusal(name):
                raise BaseRefused(refused)
        if branch_name and branch_name in (base, default):
            which = "its base" if branch_name == base else "the default branch"
            raise BaseRefused(f"the run's branch {branch_name[:80]!r} is {which}, which Cleave never pushes")
        reason = f"base_rules[{i}]: {', '.join(why)}"
        if not await on_forge(base):
            raise BaseNotOnForge(f"{base} is not on the forge ({reason})")
        return Base(base, reason, branch_name)
    return Base(default, NO_MATCH)


async def _open_mr(ticket: TicketData, comments: list[TicketComment], link: re.Pattern,
                   open_mr_branch: Callable[[int], Awaitable[str | None]], *, names: bool,
                   own_branches: set[str]) -> tuple[int, str] | None:
    """The first MR the ticket names (the newest comment first, the description last) that is open, with its source
    branch: by a link to this repo's MR, and with `names` by MR-<n> too. Cleave's own MRs name none, a run taken
    again would build on them: its comment on its PR (PR_COMMENTS) is not read, and an MR from one of
    `own_branches` is passed over."""
    asked = set()
    named = [c.body for c in reversed(comments) if not (c.body or "").lstrip().startswith(PR_COMMENTS)]
    patterns = (link, _MR_NAME) if names else (link,)
    for text in [*named, ticket.description]:
        found = [(m.start(), int(m[1])) for pattern in patterns for m in pattern.finditer(text or "")]
        for _, number in sorted(found):
            if number in asked:
                continue
            asked.add(number)
            # An MR's branch is anyone's name: one that is no plain branch name is passed over.
            branch = await open_mr_branch(number)
            if branch and not refusal(branch) and branch not in own_branches:
                return number, branch
    return None


def refusal(name: str) -> str:
    """Why `name` may not be a base or a run's branch, cut to 80 characters: it is no plain branch name; "" when it
    is one."""
    return f"{name[:80]!r} is not a plain branch name ({why})" if (why := not_plain(name)) else ""


def _among(value: str, names: list[str]) -> bool:
    return value.casefold() in {name.casefold() for name in names}


def _fill(pattern: str, values: dict[str, str]) -> str:
    # Not str.format: a branch name may hold other braces.
    for name, value in values.items():
        pattern = pattern.replace(f"{{{name}}}", value)
    return pattern
