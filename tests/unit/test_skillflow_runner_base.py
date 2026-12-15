"""A run's own base (skill_flow.base_rules) through the runner: chosen at prepare, kept with the run, and used by the
checkout, the prompt, the gates, the push and the PR."""
from __future__ import annotations

from integrations.base.tracker import TicketComment, TicketData
from tests.unit.skillflow_rig import NOW, SCOPE, Rig

FIXED = "ACME-1 | fixed | tested: partial | review: xhigh, 1 findings | needs user: no"
FEATURE = {"labels": ["feature-test"], "base": "feature/{key}", "branch": "{key}"}
MR = {"mr_in_ticket": True, "base": "{mr_branch}"}
REASON = "base_rules[0]: label feature-test"


def ticket(**fields):
    return TicketData(id="ACME-1", url="", summary="Login crashes", **{"description": "", **fields})


def ready(tmp_path, rules, gates=None, **ticket_fields):
    """A run whose session commits a change on ACME-1, its ticket labelled as given, in a repo with `rules`."""
    rig = Rig(tmp_path, texts=[FIXED, "Committed."], gates=gates or {})
    rig.repo.cfg.skill_flow.base_rules = rules
    rig.tracker.ticket = ticket(**ticket_fields)
    rig.checkout.forge_branches = {"feature/ACME-1"}
    rig.checkout.changed, rig.checkout.states = True, [("ACME-1", "")]
    rig.write_description("## Summary\nFix.")
    return rig


async def test_a_repo_without_rules_works_as_before(tmp_path):
    rig = ready(tmp_path, [], gates={"test": "echo {base}"}, labels=["feature-test"])
    run = await rig.go()
    assert run.state == "pr_open" and rig.tracker.reads == 0
    assert "base_branch" not in run.facts and "base_reason" not in run.facts
    assert rig.checkout.prepared == [("develop", True, True)]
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
    # Fetched first (the rules read the branches on the forge), then moved to the chosen base without a fetch.
    assert rig.checkout.prepared == [("", False, True), ("feature/ACME-1", True, False)]
    assert {base for _, base in rig.checkout.bases} == {"feature/ACME-1"}
    prompt = rig.llm.calls[0]["prompt"]
    assert f"base branch is `feature/ACME-1` ({REASON})" in prompt and "branch exactly `ACME-1`" in prompt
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
    assert rig.checkout.prepared == [("", False, True), ("develop", True, False)]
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

async def test_a_tracker_error_stops_the_run_with_its_class(tmp_path):
    rig = ready(tmp_path, [FEATURE])
    rig.tracker.read_error = RuntimeError("jira is down: secret detail")
    run = await rig.go()
    assert run.state == "stopped" and run.reason == "base branch not chosen: RuntimeError" and rig.llm.calls == []

async def test_a_run_with_a_base_keeps_it(tmp_path):
    rig = ready(tmp_path, [FEATURE], labels=["feature-test"])
    [run] = rig.store.runs_for_ticket(SCOPE, "ACME-1")
    rig.store.claim(run.id, ("queued",), NOW, "queued",
                    facts={**run.facts, "base_branch": "stage", "base_reason": "base_rules[1]: type Bug"})
    run = await rig.go()
    assert rig.tracker.reads == 0 and run.facts["base_branch"] == "stage"
    assert rig.checkout.prepared == [("stage", True, True)] and rig.vcs.opened[0][3] == "stage"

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
