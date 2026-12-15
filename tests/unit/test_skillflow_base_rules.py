"""The base rules: which base a run's ticket is built on."""
from __future__ import annotations

import pytest

from integrations.base.tracker import TicketComment, TicketData
from orchestrator.skillflow.base_rules import BaseNotOnForge, choose_base, mr_link

GITLAB = mr_link("https://gitlab.example.com/mobile/app.git", "gitlab")
GITHUB = mr_link("https://github.com/acme/app.git", "github")


def ticket(**fields):
    return TicketData(id="ACME-1", url="", summary="", **{"description": "", **fields})


def comment(body, n=1):
    return TicketComment(id=str(n), author="qa", created="2026-12-15", body=body)


class Forge:
    """The forge as the matcher asks it: the branches on it and the open MRs' source branches."""

    def __init__(self, branches=(), mrs=None):
        self.branches, self.mrs, self.asked = set(branches), dict(mrs or {}), []

    async def on_forge(self, branch):
        return branch in self.branches

    async def open_mr_branch(self, number):
        self.asked.append(number)
        return self.mrs.get(number)


async def choose(rules, t=None, comments=(), forge=None, link=GITLAB):
    forge = forge or Forge(branches={"develop", "stage", "feature/ACME-1", "mr-branch", "older-mr"})
    return await choose_base(rules, key="ACME-1", default="develop", ticket=t or ticket(), comments=list(comments),
                             on_forge=forge.on_forge, open_mr_branch=forge.open_mr_branch, link=link)


FEATURE = {"labels": ["feature-test"], "base": "feature/{key}", "branch": "{key}"}
URGENT = {"types": ["Bug", "Sub-bug"], "priorities": ["Urgent", "Blocker"], "base": "stage"}
MR = {"mr_in_ticket": True, "base": "{mr_branch}"}


async def test_no_rule_matches_the_default_branch():
    base = await choose([FEATURE, URGENT], ticket(labels=["Other"], issue_type="Bug", priority="Low"))
    assert (base.branch, base.branch_name) == ("develop", "") and base.reason == "no base rule matched"

async def test_no_rules_at_all_the_default_branch():
    assert (await choose([])).branch == "develop"

async def test_a_label_matches_and_fills_the_key():
    base = await choose([FEATURE], ticket(labels=["x", "feature-test"]))
    assert (base.branch, base.branch_name) == ("feature/ACME-1", "ACME-1")
    assert base.reason == "base_rules[0]: label feature-test"

async def test_type_and_priority_are_anded():
    assert (await choose([URGENT], ticket(issue_type="Bug", priority="Blocker"))).branch == "stage"
    assert (await choose([URGENT], ticket(issue_type="Story", priority="Blocker"))).branch == "develop"
    assert (await choose([URGENT], ticket(issue_type="Sub-bug", priority="Medium"))).branch == "develop"

async def test_names_are_matched_whatever_the_case():
    assert (await choose([URGENT], ticket(issue_type="bug", priority="BLOCKER"))).branch == "stage"

async def test_the_first_matching_rule_wins():
    base = await choose([URGENT, FEATURE], ticket(labels=["feature-test"], issue_type="Bug", priority="Urgent"))
    assert base.branch == "stage" and base.reason.startswith("base_rules[0]: ")

async def test_branch_exists():
    rule = {"branch_exists": "feature/{key}", "base": "feature/{key}", "branch": "{key}"}
    assert (await choose([rule])).branch == "feature/ACME-1"
    assert (await choose([rule], forge=Forge(branches={"develop"}))).branch == "develop"

async def test_a_matched_base_missing_on_the_forge_stops():
    with pytest.raises(BaseNotOnForge, match="feature/ACME-1 is not on the forge"):
        await choose([FEATURE], ticket(labels=["feature-test"]), forge=Forge(branches={"develop"}))

async def test_an_mr_named_in_a_comment_gives_its_source_branch():
    forge = Forge(branches={"mr-branch"}, mrs={12: "mr-branch"})
    base = await choose([MR], ticket(description="no mention"), [comment("Found on MR-12 build")], forge)
    assert base.branch == "mr-branch" and base.reason == "base_rules[0]: the ticket names the open MR 12"

async def test_the_newest_comment_is_read_first_then_the_older_then_the_description():
    forge = Forge(branches={"mr-branch", "older-mr"}, mrs={1: "desc", 2: "older-mr", 3: "mr-branch"})
    comments = [comment("seen on mr-2", 1), comment("now on MR-3, see also MR-4", 2)]
    base = await choose([MR], ticket(description="MR-1"), comments, forge)
    assert base.branch == "mr-branch" and forge.asked == [3]

async def test_a_closed_mr_is_passed_over_for_the_next_mention():
    forge = Forge(branches={"older-mr"}, mrs={2: "older-mr"})
    base = await choose([MR], ticket(description="MR-2"), [comment("MR-9 and MR-2")], forge)
    assert base.branch == "older-mr" and forge.asked == [9, 2]

async def test_no_open_mr_no_match():
    forge = Forge(branches={"stage"}, mrs={})
    base = await choose([MR, URGENT], ticket(description="MR-5", issue_type="Bug", priority="Urgent"), forge=forge)
    assert base.branch == "stage" and forge.asked == [5]

async def test_mr_needs_a_word_boundary():
    forge = Forge(mrs={5: "mr-branch"})
    assert (await choose([MR], ticket(description="XMR-5 and MR-5x"), forge=forge)).branch == "develop"
    assert forge.asked == []

async def test_a_gitlab_link_of_this_repo_counts_in_text_order():
    forge = Forge(branches={"mr-branch"}, mrs={44: "mr-branch", 7: "older-mr"})
    text = "see https://gitlab.example.com/mobile/app/-/merge_requests/44/diffs, then MR-7"
    assert (await choose([MR], ticket(description=text), forge=forge)).branch == "mr-branch"
    assert forge.asked == [44]

async def test_a_link_to_another_repo_does_not_count():
    forge = Forge(mrs={44: "mr-branch"})
    text = "https://gitlab.example.com/mobile/other/-/merge_requests/44"
    assert (await choose([MR], ticket(description=text), forge=forge)).branch == "develop"

async def test_a_github_pull_link_counts():
    forge = Forge(branches={"mr-branch"}, mrs={8: "mr-branch"})
    text = "https://github.com/acme/app/pull/8"
    assert (await choose([MR], ticket(description=text), forge=forge, link=GITHUB)).branch == "mr-branch"

async def test_the_mr_branch_placeholder_is_filled():
    forge = Forge(branches={"release/mr-branch"}, mrs={3: "mr-branch"})
    rule = {"mr_in_ticket": True, "base": "release/{mr_branch}"}
    assert (await choose([rule], ticket(description="MR-3"), forge=forge)).branch == "release/mr-branch"
