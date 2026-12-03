# tests/unit/test_skillflow_runner_review.py — the runner holds a plan stop and has it read
from __future__ import annotations

import asyncio
import json

import pytest

from integrations.llm.claude_code_adapter import QuotaExhaustedError
from orchestrator.skillflow.planreview import plan_hash
from orchestrator.skillflow.runner import LOGIN_BACKOFF
from tests.unit.skillflow_rig import NOW, Rig
from tests.unit.test_skillflow_runner import IN_TWO_HOURS, LOGIN, TIMEOUT

STOP = 'Problem\nthe cause\n\nWaiting for "ok"'
PASS = "Status: PASS"


def readers(rig):
    """The reader's calls, in order."""
    return [call for call in rig.llm.calls if "--restricted" in call["extra_args"]]


def reply(rig, run, text="the login screen"):
    """The operator's text reply, moved as replies._move moves it."""
    rig.store.claim(run.id, ("waiting",), NOW, "queued", pending=text, approved=False, phase="work", deferrals=0)


def stored_before(rig, **fields):
    """The rig's run as a version before the plan review stored it: its session started, and no review and no
    session costs in its row."""
    [run] = rig.store.in_states(("queued",))
    run.session_id, run.session_started = "sid-1", True
    for name, value in fields.items():
        setattr(run, name, value)
    rig.store.save(run, NOW)
    [data] = rig.store._conn.execute("SELECT data FROM skill_runs WHERE id = ?", (run.id,)).fetchone()
    data = {k: v for k, v in json.loads(data).items() if k not in ("review", "session_cost_usd", "reader_cost_usd")}
    rig.store._conn.execute("UPDATE skill_runs SET data = ? WHERE id = ?", (json.dumps(data), run.id))
    return run


async def test_a_plan_stop_is_read_before_the_operator_gets_it(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, "Status: PASS"])
    rig.plan("PLAN.md", "the fix")
    run = await rig.go()
    author, reader = rig.llm.calls
    assert "--restricted" in reader["extra_args"] and "--restricted" not in author["extra_args"]
    assert reader["prompt"].startswith("Run Cleave's skill `cleave:review-plan` with the Skill tool. "
                                       "Arguments: `ACME-1 fix-this`")
    assert "Plan files there: `PLAN.md`" in reader["prompt"] and STOP in reader["prompt"]
    assert reader["extra_args"][reader["extra_args"].index("--plugin-dir") + 1] == str(rig.plugin_source)
    assert (run.state, run.phase) == ("waiting", "work")
    assert run.review["held"] == "" and run.review["stop_sent"] is True
    assert run.review["reviewed"] == plan_hash(rig.notes, "cleave:fix-this")
    sent = rig.notifier.sent[-1]
    assert sent.buttons and len(rig.notifier.sent) == 1          # nothing went out before the review
    assert sent.text.index("Plan review: no findings.") < sent.text.index("Problem")
    assert (rig.notes / "PLAN_REVIEW.md").read_text() == "Status: PASS"


async def test_the_reader_gets_the_runs_environment_file(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, PASS])
    run = await rig.go()
    [reader] = readers(rig)
    skill_dir = rig.runs_dir / run.id / "plugin" / "skills" / "fix-this"
    assert reader["add_dirs"] == [str(skill_dir)]
    assert f"- The repo's environment facts: `{skill_dir / 'environment.md'}`" in reader["prompt"]


async def test_the_reader_does_not_hold_the_build_slot(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, PASS])
    rig.llm.on_call = lambda: rig.seen.append(rig.slot.locked())
    await rig.go()
    assert rig.seen == [True, False] and not rig.slot.locked()


def _plan_review_off(rig):
    rig.repo.cfg.skill_flow.plan_review = False


@pytest.mark.parametrize("cleave, mode, setup, text", [
    (True, "auto", None, STOP),
    (False, "manual", None, STOP),
    (True, "manual", _plan_review_off, STOP),
    (True, "manual", None, f"ACME-1 | stopped: low-confidence | needs user: yes\n{STOP}"),
], ids=["unattended", "repos-own-skill", "plan-review-off", "status-line"])
async def test_no_review_for_a_run_or_a_turn_it_does_not_cover(tmp_path, cleave, mode, setup, text):     # guard
    rig = Rig(tmp_path, mode=mode, cleave=cleave, texts=[text])
    rig.plan("PLAN.md", "the fix")
    if setup:
        setup(rig)
    await rig.go()
    assert len(rig.llm.calls) == 1 and rig.notifier.sent
    assert all("Plan review" not in m.text for m in rig.notifier.sent)


async def test_a_wait_that_is_no_plan_stop_says_so(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=["Which screen?"])
    run = await rig.go()
    assert len(rig.llm.calls) == 1 and (run.state, run.phase) == ("waiting", "work")
    assert "Plan review: none — this message is not the skill's stop before code." in rig.notifier.sent[-1].text


async def test_the_none_line_ends_with_the_first_stop_sent(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, PASS, "Which module?"])
    rig.plan("PLAN.md", "the fix")
    run = await rig.go()
    reply(rig, run)
    run = await rig.go()
    text = rig.notifier.sent[-1].text
    assert run.state == "waiting" and "Which module?" in text and "Plan review" not in text


async def test_an_unchanged_plan_is_not_read_twice(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, PASS, STOP])
    rig.plan("PLAN.md", "the fix")
    run = await rig.go()
    reply(rig, run)
    run = await rig.go()
    assert len(rig.llm.calls) == 3 and len(readers(rig)) == 1
    assert (run.state, run.phase) == ("waiting", "work")
    assert "Plan review: this plan was already reviewed." in rig.notifier.sent[-1].text


async def test_a_plan_changed_after_the_operators_reply_is_read_again(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, PASS, STOP, PASS])
    rig.plan("PLAN.md", "the fix")
    rig.llm.after_call[2] = lambda: rig.plan("PLAN.md", "the fix, on the login screen")
    run = await rig.go()
    reply(rig, run)
    run = await rig.go()
    first, second = readers(rig)
    assert (first["raw_stream_path"].name, second["raw_stream_path"].name) == ("stream-1.jsonl", "stream-2.jsonl")
    assert "Plan review: no findings." in rig.notifier.sent[-1].text
    assert run.review["reviewed"] == plan_hash(rig.notes, "cleave:fix-this")


async def test_a_stop_without_any_plan_file_is_read_once(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, PASS, STOP])
    run = await rig.go()
    [reader] = readers(rig)
    assert "Plan files there: none" in reader["prompt"]
    reply(rig, run)
    await rig.go()
    assert len(rig.llm.calls) == 3 and len(readers(rig)) == 1
    assert "Plan review: this plan was already reviewed." in rig.notifier.sent[-1].text


async def test_an_earlier_runs_plan_and_worktree_change_nothing(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=["Which screen?"])
    rig.plan("PLAN.md", "an earlier run's fix")
    assert rig.worktree.is_dir()
    run = await rig.go()
    assert readers(rig) == [] and (run.state, run.phase) == ("waiting", "work")
    assert "Plan review: none" in rig.notifier.sent[-1].text


async def test_a_reader_that_fails_once_is_run_again(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, RuntimeError("boom"), PASS])
    rig.plan("PLAN.md", "the fix")
    run = await rig.go()
    assert len(rig.llm.calls) == 3 and len(readers(rig)) == 2 and run.review["readers"] == 2
    assert run.state == "waiting" and "Plan review: no findings." in rig.notifier.sent[-1].text


async def test_a_reader_that_fails_twice_leaves_the_plan_unreviewed(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True,
              texts=[STOP, RuntimeError("boom"), RuntimeError("boom"), STOP, PASS])
    rig.plan("PLAN.md", "the fix")
    run = await rig.go()
    sent = rig.notifier.sent[-1]
    assert ("Plan review: not made — the reader's session failed. This plan was not checked by a reader."
            in sent.text)
    assert (run.state, run.phase) == ("waiting", "work") and sent.buttons and len(rig.notifier.sent) == 1
    assert "reviewed" not in run.review and run.review["held"] == ""
    reply(rig, run)
    run = await rig.go()                        # the same plan's next stop is read again
    assert len(readers(rig)) == 3 and "Plan review: no findings." in rig.notifier.sent[-1].text


async def test_an_answer_that_cannot_be_read_twice_says_so(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, "I think it is fine.", "Looks good."])
    rig.plan("PLAN.md", "the fix")
    run = await rig.go()
    assert len(readers(rig)) == 2 and run.state == "waiting"
    assert "Plan review: not made — the reader's answer could not be read." in rig.notifier.sent[-1].text
    assert not (rig.notes / "PLAN_REVIEW.md").exists()


async def test_a_review_file_that_cannot_be_written_counts_as_a_failed_reader(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, PASS, PASS])
    (rig.notes / "PLAN_REVIEW.md").mkdir(parents=True)
    run = await rig.go()
    assert len(readers(rig)) == 2 and (run.state, run.phase) == ("waiting", "work")
    assert "Plan review: not made — the reader's session failed." in rig.notifier.sent[-1].text


async def test_a_usage_limit_during_the_reader_defers_the_run_in_its_review_step(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True,
              texts=[STOP, QuotaExhaustedError("limit", retry_at=IN_TWO_HOURS), PASS])
    rig.plan("PLAN.md", "the fix")
    run = await rig.go()
    assert (run.state, run.phase, run.review["held"]) == ("deferred", "review", STOP)
    assert rig.notifier.sent and all(m.buttons is None for m in rig.notifier.sent)
    rig.clock.advance(hours=3)
    run = await rig.go()
    assert "--restricted" in rig.llm.calls[2]["extra_args"] and len(rig.llm.calls) == 3
    assert (run.state, run.phase) == ("waiting", "work") and "Plan review: no findings." in rig.notifier.sent[-1].text


async def test_a_failing_login_during_the_reader_defers_it_too(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, LOGIN, PASS])
    rig.plan("PLAN.md", "the fix")
    run = await rig.go()
    assert (run.state, run.phase, run.reason) == ("deferred", "review", "claude login failing")
    rig.clock.t += LOGIN_BACKOFF
    run = await rig.go()
    assert "--restricted" in rig.llm.calls[2]["extra_args"] and len(rig.llm.calls) == 3
    assert (run.state, run.phase) == ("waiting", "work")


async def test_a_third_limit_in_a_row_stops_the_run_in_its_review_step(tmp_path):
    limit = QuotaExhaustedError("limit", retry_at=None)
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, limit, limit, limit, PASS])
    rig.plan("PLAN.md", "the fix")
    for _ in range(3):
        run = await rig.go()
        rig.clock.advance(hours=2)
    assert (run.state, run.phase, run.review["held"]) == ("stopped", "review", STOP)
    assert "deferred 3 times" in run.reason and rig.notifier.sent[-1].buttons
    assert "Approve or a reply continues the plan review" in rig.notifier.sent[-1].text
    rig.store.claim(run.id, ("stopped",), rig.clock.now().isoformat(), "queued", deferrals=0)
    run = await rig.go()
    assert "--restricted" in rig.llm.calls[-1]["extra_args"] and len(readers(rig)) == 4
    assert (run.state, run.phase) == ("waiting", "work") and "Plan review: no findings." in rig.notifier.sent[-1].text


async def test_a_restart_during_the_reader_starts_the_reader_again(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, asyncio.CancelledError(), PASS])
    rig.plan("PLAN.md", "the fix")
    run = rig.runner.next_run()
    with pytest.raises(asyncio.CancelledError):          # the daemon stops while the reader reads
        await rig.runner.run_job(run)
    left = rig.store.run(run.id)
    assert (left.state, left.phase, left.review["held"]) == ("running", "review", STOP) and rig.notifier.sent == []
    await rig.runner.start()
    await rig.runner.flush_outbox()
    assert rig.store.run(run.id).state == "interrupted"
    assert "interrupted by a restart at the review step" in rig.notifier.sent[-1].text
    rig.store.claim(run.id, ("interrupted",), NOW, "queued", deferrals=0)
    run = await rig.go()
    assert ["--restricted" in call["extra_args"] for call in rig.llm.calls] == [False, True, True]
    assert (run.state, run.phase) == ("waiting", "work") and "Plan review: no findings." in rig.notifier.sent[-1].text


async def test_the_readers_cost_is_added_to_the_runs(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, PASS, "Which module?"])
    rig.plan("PLAN.md", "the fix")
    run = await rig.go()
    assert (run.cost_usd, run.session_cost_usd, run.reader_cost_usd) == (1.0, 0.5, 0.5)
    assert (run.tokens_in, run.tokens_out, run.turns) == (2000, 400, 6)
    reply(rig, run)
    run = await rig.go()                        # the author's session reports its cumulative 0.5 again
    assert (run.cost_usd, run.tokens_in) == (1.0, 3000)


async def test_a_stored_runs_cost_is_kept(tmp_path):        # guard
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[TIMEOUT])
    stored_before(rig, cost_usd=4.0)
    run = await rig.go()
    assert (run.state, run.cost_usd) == ("stopped", 4.0)


async def test_a_run_stored_before_this_change_is_reviewed(tmp_path):
    rig = Rig(tmp_path, mode="manual", cleave=True, texts=[STOP, PASS])
    rig.plan("PLAN.md", "the fix")
    stored_before(rig)
    run = await rig.go()
    author, reader = rig.llm.calls
    assert author["resume"] is True and "--restricted" in reader["extra_args"]
    assert (run.state, run.phase) == ("waiting", "work") and "Plan review: no findings." in rig.notifier.sent[-1].text
    assert run.review["reviewed"] == plan_hash(rig.notes, "cleave:fix-this")
