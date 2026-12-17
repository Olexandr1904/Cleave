"""A run's own base (skill_flow.base_rules) through the runner: chosen at prepare, kept with the run, and used by the
checkout, the prompt, the gates, the push and the PR."""
from __future__ import annotations

import pytest

from integrations.base.tracker import TicketComment, TicketData
from tests.unit.skillflow_rig import BASE_SHA, NOW, SCOPE, Rig

FIXED = "ACME-1 | fixed | tested: partial | review: xhigh, 1 findings | needs user: no"
FEATURE = {"labels": ["feature-test"], "base": "feature/{key}", "branch": "{key}"}
MR = {"mr_in_ticket": True, "mr_names": True, "base": "{mr_branch}"}
REASON = "base_rules[0]: label feature-test"
GONE = "base branch feature/ACME-1 is gone from the forge: Drop the run and take the ticket again"


def prepares(rig):
    """The checkout's prepares, each "prepare" (moved to the default branch) or "prepare without a move"."""
    return [call for call in rig.checkout.calls if call in ("prepare", "prepare without a move")]


def ticket(**fields):
    return TicketData(id="ACME-1", url="", summary="Login crashes", **{"description": "", **fields})


def ready(tmp_path, rules, gates=None, **ticket_fields):
    """A run whose session commits a change on ACME-1, its ticket labelled as given, in a repo with `rules`."""
    rig = Rig(tmp_path, texts=[FIXED, "Committed."], gates=gates or {})
    rig.repo.cfg.skill_flow.base_rules = rules
    rig.tracker.ticket = ticket(**ticket_fields)
    rig.checkout.forge_branches = {"develop", "feature/ACME-1"}
    rig.checkout.changed, rig.checkout.states = True, [("ACME-1", "")]
    rig.write_description("## Summary\nFix.")
    return rig


async def test_a_repo_without_rules_works_as_before(tmp_path):
    rig = ready(tmp_path, [], gates={"test": "echo {base}"}, labels=["feature-test"])
    run = await rig.go()
    assert run.state == "pr_open" and rig.tracker.reads == 0
    assert "base_branch" not in run.facts and "base_reason" not in run.facts
    assert prepares(rig) == ["prepare"]
    assert {base for _, base in rig.checkout.bases} == {"develop"}
    assert rig.vcs.opened[0][1:4] == ("## Summary\nFix.", "ACME-1", "develop")
    assert "This ticket's base branch" not in rig.llm.calls[0]["prompt"]
    assert not any("base branch" in m.text for m in rig.notifier.sent[:-1])

async def test_a_matching_rule_sets_the_base_everywhere(tmp_path, monkeypatch):
    from orchestrator.skillflow import publish as publish_module
    seen = []
    real = publish_module.run_gates

    async def spy(worktree, commands, env, **kwargs):
        seen.append(commands)
        return await real(worktree, commands, env, **kwargs)

    monkeypatch.setattr(publish_module, "run_gates", spy)
    rig = ready(tmp_path, [FEATURE], gates={"test": "echo origin/{base}"}, labels=["feature-test"])
    run = await rig.go()
    assert run.state == "pr_open"
    assert (run.facts["base_branch"], run.facts["base_reason"], run.facts["branch_name"]) == (
        "feature/ACME-1", REASON, "ACME-1")
    # The shared checkout is fetched and moved to the default branch once, as without rules: the base is the
    # worktree's, chosen from what that fetch brought.
    assert prepares(rig) == ["prepare"]
    assert {base for _, base in rig.checkout.bases} == {"feature/ACME-1"}
    prompt = rig.llm.calls[0]["prompt"]
    assert f"  - Base branch: `feature/ACME-1`\n  - Why this base: {REASON}\n" in prompt
    assert "  - Branch name: `ACME-1`" in prompt
    assert "  - The checkout's working tree: `origin/develop`, not the base branch" in prompt
    assert seen == [{"test": "echo origin/feature/ACME-1"}]
    _, body, head, target, _ = rig.vcs.opened[0]
    assert (head, target) == ("ACME-1", "feature/ACME-1")
    assert body == f"Base branch: `feature/ACME-1` ({REASON})\n\n## Summary\nFix."
    told = rig.notifier.sent[0].text
    assert "base branch feature/ACME-1" in told and REASON in told

async def test_no_rule_matching_takes_the_default_and_says_so(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["Other"])
    run = await rig.go()
    assert (run.facts["base_branch"], run.facts["base_reason"]) == ("develop", "no base rule matched")
    assert "branch_name" not in run.facts and rig.vcs.opened[0][3] == "develop"
    assert prepares(rig) == ["prepare"]
    assert "base branch develop" in rig.notifier.sent[0].text

async def test_a_matched_base_missing_on_the_forge_stops_the_run(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    rig.checkout.forge_branches = set()
    run = await rig.go()
    assert run.state == "stopped" and rig.llm.calls == [] and run.session_id == ""
    assert run.reason == f"base branch not found: feature/ACME-1 is not on the forge ({REASON})"
    assert "base_branch" not in run.facts   # Approve chooses again, once the branch is there

async def test_an_mr_in_the_ticket_gives_its_source_branch(tmp_path):
    rig = ready(tmp_path, [MR], description="Found on MR-41")
    rig.tracker.ticket_comments = [TicketComment("1", "qa", "2026-12-15", "again on MR-42")]
    rig.vcs.sources = {42: "fix/payments"}
    rig.checkout.forge_branches = {"fix/payments"}
    run = await rig.go()
    assert run.facts["base_branch"] == "fix/payments" and rig.vcs.opened[0][3] == "fix/payments"
    assert rig.tracker.comment_reads == 1

async def test_the_comments_are_read_only_for_a_rule_that_reads_them(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    run = await rig.go()
    assert run.facts["base_branch"] == "feature/ACME-1"
    assert rig.tracker.reads == 1 and rig.tracker.comment_reads == 0

async def test_a_tracker_error_stops_the_run_with_its_class(tmp_path):
    rig = ready(tmp_path, [FEATURE])
    rig.tracker.read_error = RuntimeError("jira is down: secret detail")
    run = await rig.go()
    assert run.state == "stopped" and run.reason == "base branch not chosen: RuntimeError" and rig.llm.calls == []

def stored_base(rig, **facts):
    """The queued run of ACME-1 with base facts kept from an earlier prepare."""
    [run] = rig.store.runs_for_ticket(SCOPE, "ACME-1")
    rig.store.claim(run.id, ("queued",), NOW, "queued", facts={**run.facts, **facts})


async def test_a_run_with_a_base_keeps_it(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    rig.checkout.forge_branches.add("stage")
    [run] = rig.store.runs_for_ticket(SCOPE, "ACME-1")
    rig.store.claim(run.id, ("queued",), NOW, "queued",
                    facts={**run.facts, "base_branch": "stage", "base_reason": "base_rules[1]: type Bug"})
    run = await rig.go()
    assert rig.tracker.reads == 0 and run.facts["base_branch"] == "stage"
    assert prepares(rig) == ["prepare"] and rig.vcs.opened[0][3] == "stage"

async def test_the_branch_guard_refuses_the_runs_base(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    rig.checkout.states = [("feature/ACME-1", "")]
    run = await rig.go()
    assert run.state == "stopped" and "the change is on feature/ACME-1, which Cleave never pushes" in run.reason


async def test_the_runs_base_is_not_someone_elses_work_on_the_ticket(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    rig.checkout.branches = ["feature/ACME-1", "ACME-1-colleague"]
    rig.vcs.prs = [(7, "Feature ACME-1", "feature/ACME-1"), (8, "Fix ACME-1", "ACME-1-colleague")]
    run = await rig.go()
    assert run.facts["other_branches"] == ["ACME-1-colleague"]
    assert run.facts["other_prs"] == ["#8 Fix ACME-1 (ACME-1-colleague)"]

async def test_a_stored_base_gone_from_the_forge_is_chosen_again(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    stored_base(rig, base_branch="stage", base_reason="base_rules[1]: type Bug", branch_name="stage-ACME-1")
    run = await rig.go()
    assert run.state == "pr_open" and rig.tracker.reads == 1
    assert (run.facts["base_branch"], run.facts["base_reason"], run.facts["branch_name"]) == (
        "feature/ACME-1", f"stage is gone from the forge; {REASON}", "ACME-1")
    assert rig.vcs.opened[0][3] == "feature/ACME-1"
    assert f"base branch feature/ACME-1 (stage is gone from the forge; {REASON})" in rig.notifier.sent[0].text

async def test_a_base_chosen_again_drops_the_earlier_rules_branch_name(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["Other"])
    stored_base(rig, base_branch="stage", base_reason="base_rules[1]: type Bug", branch_name="stage-ACME-1")
    run = await rig.go()
    assert (run.facts["base_branch"], run.facts["base_reason"]) == (
        "develop", "stage is gone from the forge; no base rule matched")
    assert "branch_name" not in run.facts and "Branch name:" not in rig.llm.calls[0]["prompt"]

@pytest.mark.parametrize("turn, phase, reason", [(0, "work", GONE), (1, "commit", f"commit check failed: {GONE}")],
                         ids=["at the end of the work turn", "at the commit check"])
async def test_a_base_gone_once_the_session_has_started_stops_the_run(tmp_path, turn, phase, reason):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    rig.llm.after_call[turn] = lambda: rig.checkout.forge_branches.discard("feature/ACME-1")
    run = await rig.go()
    assert run.state == "stopped" and rig.checkout.pushed_shas == [] and rig.vcs.opened == []
    assert (run.phase, run.reason) == (phase, reason)

async def test_an_mr_branch_that_is_no_plain_branch_name_is_passed_over(tmp_path):
    rig = ready(tmp_path, [MR], description="MR-42")
    rig.vcs.sources = {42: "fix/$(touch pwned)"}
    rig.checkout.forge_branches.add("fix/$(touch pwned)")
    run = await rig.go()
    assert run.state == "pr_open" and run.facts["base_branch"] == "develop"

async def test_a_rules_base_that_is_no_plain_branch_name_stops_the_run(tmp_path):
    rig = ready(tmp_path, [{"labels": ["feature-test"], "base": "fix;id"}], labels=["feature-test"])
    rig.checkout.forge_branches.add("fix;id")
    run = await rig.go()
    assert run.state == "stopped" and rig.llm.calls == [] and "base_branch" not in run.facts
    assert run.reason == ("base branch refused: 'fix;id' is not a plain branch name (only letters, digits, '.', '_', "
                          "'/' and '-' are taken)")

# --- the run's base sha: the change must be built on its base ---

async def test_the_change_must_be_built_on_the_runs_base(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    rig.checkout.off_base = "the change is not built on origin/feature/ACME-1"   # made from the checkout, say
    run = await rig.go()
    assert run.facts["base_sha"] == BASE_SHA and ("base_problem", "feature/ACME-1", BASE_SHA) in rig.checkout.calls
    assert run.state == "stopped" and run.phase == "commit" and rig.checkout.pushed_shas == []
    assert run.reason == "commit check failed: the change is not built on origin/feature/ACME-1"

async def test_a_run_on_the_default_branch_keeps_no_base_sha(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["Other"])
    rig.checkout.off_base = "not checked"
    run = await rig.go()
    assert run.state == "pr_open" and "base_sha" not in run.facts
    checked = [call for call in rig.checkout.calls if isinstance(call, tuple)]
    assert not any(call[0] in ("fetched_sha", "base_problem") for call in checked)

# --- a stored base Cleave would not choose now ---

async def test_a_stored_base_that_is_no_plain_branch_name_is_chosen_again(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    rig.checkout.forge_branches.add("stage;id")
    stored_base(rig, base_branch="stage;id", base_reason="base_rules[1]: type Bug")
    run = await rig.go()
    assert run.state == "pr_open" and run.facts["base_branch"] == "feature/ACME-1"
    assert run.facts["base_reason"] == f"the stored base is not a plain branch name; {REASON}"

async def test_a_stored_branch_name_that_is_no_plain_branch_name_is_chosen_again(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    rig.checkout.forge_branches.add("stage")
    stored_base(rig, base_branch="stage", base_reason="base_rules[1]: type Bug", branch_name="x;y")
    run = await rig.go()
    assert (run.facts["base_branch"], run.facts["branch_name"]) == ("feature/ACME-1", "ACME-1")
    assert run.facts["base_reason"] == f"the stored branch name is not a plain branch name; {REASON}"

@pytest.mark.parametrize("branch_name, why", [("stage", "is its base"), ("develop", "is the default branch")])
async def test_a_stored_branch_name_cleave_never_pushes_is_chosen_again(tmp_path, branch_name, why):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    rig.checkout.forge_branches.add("stage")
    stored_base(rig, base_branch="stage", base_reason="base_rules[1]: type Bug", branch_name=branch_name)
    run = await rig.go()
    assert (run.facts["base_branch"], run.facts["branch_name"]) == ("feature/ACME-1", "ACME-1")
    assert run.facts["base_reason"] == f"the stored branch name {why}; {REASON}"

def with_session(rig, phase, **facts):
    """The queued run of ACME-1 taken up again at `phase`, its session started, with `facts` stored."""
    [run] = rig.store.runs_for_ticket(SCOPE, "ACME-1")
    rig.store.claim(run.id, ("queued",), NOW, "queued", phase=phase, session_id="s1", session_started=True,
                    facts={**run.facts, "base_reason": "base_rules[1]: type Bug", **facts})

async def test_a_stored_branch_name_that_is_no_plain_branch_name_stops_the_publish_step(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    rig.checkout.forge_branches.add("stage")
    with_session(rig, "commit", base_branch="stage", branch_name="x;y")
    run = await rig.go()
    assert run.state == "stopped" and rig.llm.calls == []
    assert run.reason == ("base branch refused: 'x;y' is not a plain branch name (only letters, digits, '.', '_', "
                          "'/' and '-' are taken)")

async def test_a_stored_base_that_is_no_plain_branch_name_is_refused_before_a_work_turn(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])     # 'stage;id' is not on the forge either
    with_session(rig, "work", base_branch="stage;id")
    run = await rig.go()
    assert run.state == "stopped" and rig.llm.calls == []
    assert run.reason == ("base branch refused: 'stage;id' is not a plain branch name (only letters, digits, '.', "
                          "'_', '/' and '-' are taken)")

async def test_a_stored_base_that_is_no_plain_branch_name_stops_the_publish_step(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"], gates={"test": "echo {base}"})
    [run] = rig.store.runs_for_ticket(SCOPE, "ACME-1")
    rig.store.claim(run.id, ("queued",), NOW, "queued", phase="commit", session_id="s1", session_started=True,
                    facts={**run.facts, "base_branch": "stage;id", "base_reason": "base_rules[1]: type Bug"})
    run = await rig.go()
    assert run.state == "stopped" and rig.llm.calls == [] and rig.checkout.pushed_shas == []
    assert run.reason == ("base branch refused: 'stage;id' is not a plain branch name (only letters, digits, '.', "
                          "'_', '/' and '-' are taken)")

async def test_a_stored_base_gone_in_a_repo_without_rules_falls_back_to_the_default_branch(tmp_path):
    rig = ready(tmp_path, [])
    stored_base(rig, base_branch="stage", base_reason="base_rules[1]: type Bug", branch_name="stage-ACME-1")
    run = await rig.go()
    assert run.state == "pr_open" and rig.tracker.reads == 0 and rig.vcs.opened[0][3] == "develop"
    assert not {"base_branch", "base_reason", "branch_name"} & set(run.facts)
    told = rig.notifier.sent[0].text
    assert "base branch develop (stage is gone from the forge; the repo has no base rules)" in told

async def test_a_failed_choice_again_keeps_the_stored_base_until_one_succeeds(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    stored_base(rig, base_branch="stage", base_reason="base_rules[1]: type Bug")
    rig.tracker.read_error = RuntimeError("jira is down")
    run = await rig.go()
    assert run.state == "stopped" and run.reason == "base branch not chosen: RuntimeError"
    assert (run.facts["base_branch"], run.facts["base_reason"]) == ("stage", "base_rules[1]: type Bug")
    rig.tracker.read_error = None
    rig.store.claim(run.id, ("stopped",), NOW, "queued")
    run = await rig.go()
    assert run.state == "pr_open" and run.facts["base_reason"] == f"stage is gone from the forge; {REASON}"

async def test_the_mr_of_an_earlier_run_of_the_ticket_is_not_its_base(tmp_path):
    rig = ready(tmp_path, [MR], description="Seen on MR-42, first found on MR-41")
    earlier = rig.add_run("ACME-1", "2026-11-15T10:00:00+00:00", summary="Login crashes")
    rig.store.claim(earlier.id, ("queued",), NOW, "pr_open", branch="ACME-1-fix", push_branch="ACME-1-fix")
    rig.vcs.sources = {42: "ACME-1-fix", 41: "fix/payments"}
    rig.checkout.forge_branches |= {"ACME-1-fix", "fix/payments"}
    run = await rig.go()
    assert run.id != earlier.id and run.facts["base_branch"] == "fix/payments"

async def test_a_base_gone_stops_a_run_taken_up_again_before_its_turn(tmp_path):
    # A deferred or cut run, or one Approve takes up again: no paid turn before the stop.
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    with_session(rig, "work", base_branch="stage")
    run = await rig.go()
    assert run.state == "stopped" and rig.llm.calls == []
    assert run.reason == "base branch stage is gone from the forge: Drop the run and take the ticket again"

async def test_a_base_gone_stops_the_plan_review_before_the_reader(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=['Problem\nthe cause\n\nWaiting for "ok"', "Status: PASS"])
    rig.repo.cfg.skill_flow.base_rules = [FEATURE]
    rig.tracker.ticket = ticket(labels=["feature-test"])
    rig.checkout.forge_branches = {"develop", "feature/ACME-1"}
    rig.plan("PLAN.md", "the fix")
    rig.llm.after_call[0] = lambda: rig.checkout.forge_branches.discard("feature/ACME-1")
    run = await rig.go()
    assert run.state == "stopped" and len(rig.llm.calls) == 1        # the author's turn, no reader
    assert run.reason == GONE

async def test_the_reader_is_told_the_runs_base_and_where_the_checkout_is(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=['Problem\nthe cause\n\nWaiting for "ok"', "Status: PASS"])
    rig.repo.cfg.skill_flow.base_rules = [FEATURE]
    rig.tracker.ticket = ticket(labels=["feature-test"])
    rig.checkout.forge_branches = {"develop", "feature/ACME-1"}
    rig.plan("PLAN.md", "the fix")
    await rig.go()
    reader = rig.llm.calls[1]["prompt"]
    assert "- Base branch: `feature/ACME-1`" in reader
    assert "- The checkout's working tree: `origin/develop`, not the base branch" in reader

async def test_a_base_gone_stops_the_commit_step_before_its_turn(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    with_session(rig, "commit", base_branch="stage")      # not on the forge
    run = await rig.go()
    assert run.state == "stopped" and rig.llm.calls == []
    assert run.reason == "base branch stage is gone from the forge: Drop the run and take the ticket again"

# --- base-aware gates: a failing gate runs on the run's own base ---

DEBT = "app/src/main/java/com/acme/shop/ui/HeaderCard.kt:428:1: Exceeded max line length (120) [MaximumLineLength]\n"
LINT = {"lint": ': "{base}"; if [ -s findings.txt ]; then sed "s|^|$(pwd)/|" findings.txt; exit 1; fi'}
ON_FEATURE, ON_DEVELOP = "c" * 40, "a" * 40

async def test_a_failing_gate_is_compared_with_the_runs_own_base(tmp_path):
    rig = ready(tmp_path, [FEATURE], gates=LINT, labels=["feature-test"])
    rig.repo.cfg.skill_flow.base_aware_gates = True
    rig.checkout.merge_bases = {"feature/ACME-1": ON_FEATURE, "develop": ON_DEVELOP}
    (rig.worktree / "findings.txt").write_text(DEBT)
    rig.checkout.base_files = {"findings.txt": DEBT}
    run = await rig.go()
    assert (run.state, len(rig.llm.calls)) == ("pr_open", 2)
    assert ("merge_base", "feature/ACME-1") in rig.checkout.bases
    assert ("base_worktree", ON_FEATURE) in rig.checkout.calls and ("base_worktree", ON_DEVELOP) not in rig.checkout.calls
    [record] = run.inherited
    assert (record["base"], "command" in record) == (ON_FEATURE, False)
    _, body, _, target, _ = rig.vcs.opened[0]
    assert target == "feature/ACME-1" and body.startswith(f"Base branch: `feature/ACME-1` ({REASON})\n\n")
    assert f"on the base {ON_FEATURE}:" in body
