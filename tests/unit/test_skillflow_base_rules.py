"""The base rules: which base a run's ticket is built on."""
from __future__ import annotations

import pytest

from integrations.base.tracker import TicketComment, TicketData
from orchestrator.pr_writes import PR_COMMENTS
from orchestrator.skillflow.base_rules import BaseNotOnForge, BaseRefused, choose_base, mr_link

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


async def choose(rules, t=None, comments=(), forge=None, link=GITLAB, own=frozenset()):
    forge = forge or Forge(branches={"develop", "stage", "feature/ACME-1", "mr-branch", "older-mr"})
    return await choose_base(rules, key="ACME-1", default="develop", ticket=t or ticket(), comments=list(comments),
                             on_forge=forge.on_forge, open_mr_branch=forge.open_mr_branch, link=link,
                             own_branches=set(own))


FEATURE = {"labels": ["feature-test"], "base": "feature/{key}", "branch": "{key}"}
URGENT = {"types": ["Bug", "Sub-bug"], "priorities": ["Urgent", "Blocker"], "base": "stage"}
MR = {"mr_in_ticket": True, "base": "{mr_branch}"}
MR_NAMES = {**MR, "mr_names": True}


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
    base = await choose([MR_NAMES], ticket(description="no mention"), [comment("Found on MR-12 build")], forge)
    assert base.branch == "mr-branch" and base.reason == "base_rules[0]: the ticket names the open MR 12"

async def test_the_newest_comment_is_read_first_then_the_older_then_the_description():
    forge = Forge(branches={"mr-branch", "older-mr"}, mrs={1: "desc", 2: "older-mr", 3: "mr-branch"})
    comments = [comment("seen on mr-2", 1), comment("now on MR-3, see also MR-4", 2)]
    base = await choose([MR_NAMES], ticket(description="MR-1"), comments, forge)
    assert base.branch == "mr-branch" and forge.asked == [3]

async def test_a_closed_mr_is_passed_over_for_the_next_mention():
    forge = Forge(branches={"older-mr"}, mrs={2: "older-mr"})
    base = await choose([MR_NAMES], ticket(description="MR-2"), [comment("MR-9 and MR-2")], forge)
    assert base.branch == "older-mr" and forge.asked == [9, 2]

async def test_no_open_mr_no_match():
    forge = Forge(branches={"stage"}, mrs={})
    t = ticket(description="MR-5", issue_type="Bug", priority="Urgent")
    base = await choose([MR_NAMES, URGENT], t, forge=forge)
    assert base.branch == "stage" and forge.asked == [5]

async def test_a_bare_mr_name_counts_only_with_mr_names():
    # MR-<n> may name another repo's MR in a Jira project several repos share: only a link is this repo's for sure.
    forge = Forge(branches={"mr-branch"}, mrs={12: "mr-branch"})
    assert (await choose([MR], ticket(description="Found on MR-12"), forge=forge)).branch == "develop"
    assert forge.asked == []
    assert (await choose([MR_NAMES], ticket(description="Found on MR-12"), forge=forge)).branch == "mr-branch"

async def test_mr_needs_a_word_boundary():
    forge = Forge(mrs={5: "mr-branch"})
    assert (await choose([MR_NAMES], ticket(description="XMR-5 and MR-5x"), forge=forge)).branch == "develop"
    assert forge.asked == []

async def test_a_gitlab_link_of_this_repo_counts_in_text_order():
    forge = Forge(branches={"mr-branch"}, mrs={44: "mr-branch", 7: "older-mr"})
    text = "see https://gitlab.example.com/mobile/app/-/merge_requests/44/diffs, then MR-7"
    assert (await choose([MR_NAMES], ticket(description=text), forge=forge)).branch == "mr-branch"
    assert forge.asked == [44]

async def test_a_link_to_another_repo_does_not_count():
    forge = Forge(mrs={44: "mr-branch"})
    text = "https://gitlab.example.com/mobile/other/-/merge_requests/44"
    assert (await choose([MR], ticket(description=text), forge=forge)).branch == "develop"

@pytest.mark.parametrize("text", [
    "https://evilgitlab.example.com/mobile/app/-/merge_requests/44",
    "see notgitlab.example.com/mobile/app/-/merge_requests/44",
    "see x-gitlab.example.com/mobile/app/-/merge_requests/44",
    "see sub.gitlab.example.com/mobile/app/-/merge_requests/44",
])
async def test_a_link_on_a_host_that_only_ends_alike_does_not_count(text):
    forge = Forge(mrs={44: "mr-branch"})
    assert (await choose([MR], ticket(description=text), forge=forge)).branch == "develop"
    assert forge.asked == []

@pytest.mark.parametrize("text", [
    "gitlab.example.com/mobile/app/-/merge_requests/44",
    "found on\ngitlab.example.com/mobile/app/-/merge_requests/44",
    "(gitlab.example.com/mobile/app/-/merge_requests/44)",
    "<https://gitlab.example.com/mobile/app/-/merge_requests/44>",
    "[the MR|https://gitlab.example.com/mobile/app/-/merge_requests/44]",
    "[gitlab.example.com/mobile/app/-/merge_requests/44]",
    "the MR|gitlab.example.com/mobile/app/-/merge_requests/44",
    "http://gitlab.example.com/mobile/app/-/merge_requests/44",
    "MR:gitlab.example.com/mobile/app/-/merge_requests/44",
])
async def test_a_link_counts_after_a_scheme_or_a_boundary(text):
    forge = Forge(branches={"mr-branch"}, mrs={44: "mr-branch"})
    assert (await choose([MR], ticket(description=text), forge=forge)).branch == "mr-branch"

@pytest.mark.parametrize("clone_url", ["https://gitlab.example.com/mobile/app.git/",
                                       "https://gitlab.example.com/mobile/app/"])
def test_a_clone_url_with_a_trailing_slash_gives_the_repos_links(clone_url):
    found = mr_link(clone_url, "gitlab").search("https://gitlab.example.com/mobile/app/-/merge_requests/3")
    assert found is not None and found[1] == "3"

async def test_a_github_pull_link_counts():
    forge = Forge(branches={"mr-branch"}, mrs={8: "mr-branch"})
    text = "https://github.com/acme/app/pull/8"
    assert (await choose([MR], ticket(description=text), forge=forge, link=GITHUB)).branch == "mr-branch"

async def test_the_mr_branch_placeholder_is_filled():
    forge = Forge(branches={"release/mr-branch"}, mrs={3: "mr-branch"})
    rule = {"mr_in_ticket": True, "mr_names": True, "base": "release/{mr_branch}"}
    assert (await choose([rule], ticket(description="MR-3"), forge=forge)).branch == "release/mr-branch"

# --- a base and a branch name go into shell commands and the prompt: plain branch names only ---

@pytest.mark.parametrize("name, why", [
    ("fix/$(touch pwned)", "only letters, digits, '.', '_', '/' and '-' are taken"),
    ("fix;id", "only letters, digits, '.', '_', '/' and '-' are taken"),
    ("fix `id`", "only letters, digits, '.', '_', '/' and '-' are taken"),
    ("fix\nnext", "only letters, digits, '.', '_', '/' and '-' are taken"),
    ("-fix", "it starts with '-'"),
    ("/fix", "it starts with '/'"),
    ("fix/../main", "it holds '..'"),
    ("fix//x", "it holds '//'"),
    ("fix/", "it ends with '/'"),
    ("fix.lock", "it ends with '.lock'"),
    ("fix.", "it ends with '.'"),
    ("fix/.hidden", "a part of it starts with '.'"),
    (".fix", "a part of it starts with '.'"),
    ("fix.lock/x", "a part of it ends with '.lock'"),
])
async def test_a_base_that_is_no_plain_branch_name_is_refused(name, why):
    rule = {"labels": ["feature-test"], "base": name}
    with pytest.raises(BaseRefused) as e:
        await choose([rule], ticket(labels=["feature-test"]), forge=Forge(branches={name}))
    assert str(e.value) == f"{name!r} is not a plain branch name ({why})"

async def test_a_refused_name_is_cut_to_80_characters():
    name = "x" * 100 + ";"
    with pytest.raises(BaseRefused) as e:
        await choose([{"labels": ["feature-test"], "base": name}], ticket(labels=["feature-test"]),
                     forge=Forge(branches={name}))
    assert str(e.value).startswith(f"{'x' * 80!r} is not a plain branch name")

async def test_the_runs_branch_name_is_refused_too():
    rule = {"labels": ["feature-test"], "base": "stage", "branch": "fix;id"}
    with pytest.raises(BaseRefused, match=r"^'fix;id' is not a plain branch name"):
        await choose([rule], ticket(labels=["feature-test"]))

async def test_an_mr_whose_branch_is_no_plain_branch_name_is_passed_over():
    # The MR is anyone's: its branch name is no reason to stop the run, only one not to build on it.
    forge = Forge(branches={"fix/ok"}, mrs={3: "fix/$(id)", 4: "fix/ok"})
    base = await choose([MR_NAMES], ticket(description="MR-3, then MR-4"), forge=forge)
    assert base.branch == "fix/ok" and forge.asked == [3, 4]

async def test_plain_names_pass():
    for name in ("release/2.0", "feature/ACME-1_x", "v1.2.3", "a"):
        forge = Forge(branches={name}, mrs={3: name})
        assert (await choose([MR_NAMES], ticket(description="MR-3"), forge=forge)).branch == name

async def test_a_runs_branch_that_is_its_base_or_the_default_branch_is_refused():
    same = {**MR_NAMES, "branch": "{key}"}
    with pytest.raises(BaseRefused, match=r"^the run's branch 'ACME-1' is its base, which Cleave never pushes$"):
        await choose([same], ticket(description="MR-3"), forge=Forge(branches={"ACME-1"}, mrs={3: "ACME-1"}))
    default = {"labels": ["feature-test"], "base": "stage", "branch": "develop"}
    with pytest.raises(BaseRefused, match=r"^the run's branch 'develop' is the default branch, which Cleave never"):
        await choose([default], ticket(labels=["feature-test"]))

@pytest.mark.parametrize("prefix", PR_COMMENTS)
async def test_cleaves_own_pr_comment_is_not_read(prefix):
    # A run taken again after its PR stands would otherwise build on its own earlier PR.
    forge = Forge(branches={"older-mr"}, mrs={44: "ACME-1-fix", 7: "older-mr"})
    link = "https://gitlab.example.com/mobile/app/-/merge_requests"
    comments = [comment(f"Seen on {link}/7", 1), comment(f"{prefix}{link}/44", 2)]
    base = await choose([MR], ticket(), comments, forge)
    assert base.branch == "older-mr" and forge.asked == [7]

async def test_an_mr_of_an_earlier_run_of_the_ticket_is_passed_over():
    # A ticket taken again names Cleave's own earlier MR too (a forge's comment on the ticket, say): not its base.
    forge = Forge(branches={"older-mr"}, mrs={44: "ACME-1-fix", 7: "older-mr"})
    link = "https://gitlab.example.com/mobile/app/-/merge_requests"
    comments = [comment(f"Seen on {link}/7", 1), comment(f"Merge request {link}/44 was opened", 2)]
    base = await choose([MR], ticket(), comments, forge, own={"ACME-1-fix"})
    assert base.branch == "older-mr" and forge.asked == [44, 7]
