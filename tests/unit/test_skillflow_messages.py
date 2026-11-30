# tests/unit/test_skillflow_messages.py
from __future__ import annotations
from dataclasses import replace
from pathlib import Path
import pytest
from orchestrator.quality_gates import GateResult
from orchestrator.skillflow.messages import (
    cleave_stop_message, deferred_line, failed_line, header, interrupted_message, no_change_message,
    parked_buttons, pr_message, relay, result_note, stop_message, waiting_message, worktree_left_line,
)
from orchestrator.skillflow.models import SkillRun
from orchestrator.skillflow.status import read_turn_end
from orchestrator.tg_i18n import fill, marked_texts, telegram_language
from orchestrator.tg_uk import TEXTS

NOW = "2026-11-16T10:00:00+00:00"
RUN = SkillRun("r1", "acme/app", "ACME-1", "waiting", "", NOW, NOW, skill="fix-this", chat_id="-100",
               outcome="stopped: low-confidence", reason="push rejected: non-fast-forward", phase="push",
               pr_url="https://github.com/acme/app/pull/5", status_line="ACME-1 | fixed | needs user: no")
NOTES = Path("/data/skill/repos/acme/app/ai_instructions/ACME-1")
CUT = "… (cut: see the notes directory for the session's files)"

def test_header_and_buttons():
    assert header(RUN) == "ACME-1 · skill run (fix-this)"
    assert [(b.label, b.action) for b in parked_buttons("r1")] == [("Approve", "sk_ok:r1"), ("Drop", "sk_drop:r1")]

def test_waiting_message_relays_the_text_unchanged():
    text = waiting_message(RUN, "План такий: …\nДай ок.", NOTES)
    assert text.startswith("ACME-1 · skill run (fix-this) — waiting for your answer: reply or tap below\n\n"
                           "План такий: …\nДай ок.\n")
    assert f"Notes: {NOTES}" in text and text.endswith("Reply to answer, or tap Approve to say ok; Drop ends the run.")

def test_stop_messages():
    assert stop_message(RUN, "t", NOTES).splitlines()[0] == (
        "ACME-1 · skill run (fix-this) — stopped, waiting for you: low-confidence")
    assert cleave_stop_message(RUN).splitlines()[0].endswith(
        "— stopped, waiting for you: push rejected: non-fast-forward")
    assert "Approve tries this step again" in cleave_stop_message(RUN)

def test_pr_message():
    text = pr_message(RUN, [GateResult("test", "t", 0, True, ""), GateResult("lint", "l", 0, True, "")])
    assert "draft PR opened, nothing to do now: https://github.com/acme/app/pull/5" in text
    assert "ACME-1 | fixed | needs user: no" in text and "Gates: test ok, lint ok" in text
    assert "Gates: none configured" in pr_message(RUN, [])

def test_relay_cuts_a_long_text():
    text = relay("x" * 20000, "ACME-1")
    assert len(text) < 9200 and text.endswith("… (cut: see the notes directory for the session's files)")
    assert relay("short", "ACME-1") == "short"

def test_interrupted_and_deferred():
    assert "interrupted by a restart at the push step" in interrupted_message(RUN)
    run = replace(RUN, retry_at="2026-11-16T15:30:00+00:00", reason="usage limit")
    assert deferred_line(run).splitlines()[0].endswith("— deferred until 15:30 UTC (usage limit); nothing to do now")

def test_a_deferral_to_another_day_names_the_day():
    run = replace(RUN, updated_at="2026-11-16T23:50:00+00:00", retry_at="2026-11-17T01:30:00+00:00",
                  reason="usage limit")
    assert "— deferred until 17 Nov 01:30 UTC (usage limit);" in deferred_line(run)

@pytest.mark.parametrize("outcome, first", [
    ("Stopped:  low-confidence ", "— stopped, waiting for you: low-confidence"),
    ("STOPPED: needs a device", "— stopped, waiting for you: needs a device"),
    ("stopped", "— stopped, waiting for you"),
    ("blocked by a flaky test", "— stopped, waiting for you: blocked by a flaky test"),
])
def test_the_stop_condition_is_the_outcome_without_its_stopped(outcome, first):
    assert stop_message(replace(RUN, outcome=outcome), "t", NOTES).splitlines()[0] == f"{header(RUN)} {first}"

# The first line says what happened and whether the operator must act now: a long message goes out in parts, and its
# closing line is on the last. The closing line offers only what the bot accepts in the run's state (waiting, stopped
# and interrupted take Approve, a reply and Drop; no_change a reply only), or, where nothing does, says what Cleave
# does next and which message comes next.
@pytest.mark.parametrize("text, first, closing", [
    (waiting_message(RUN, "t", NOTES), "ACME-1 · skill run (fix-this) — waiting for your answer: reply or tap below",
     "Reply to answer, or tap Approve to say ok; Drop ends the run."),
    (stop_message(RUN, "t", NOTES), "ACME-1 · skill run (fix-this) — stopped, waiting for you: low-confidence",
     "Reply with new information to continue, or tap Approve to continue without it; Drop ends the run."),
    (cleave_stop_message(RUN),
     "ACME-1 · skill run (fix-this) — stopped, waiting for you: push rejected: non-fast-forward",
     "Approve tries this step again; a reply goes to the session; Drop ends the run."),
    (result_note(replace(RUN, outcome="fixed"), "t", NOTES),
     "ACME-1 · skill run (fix-this) — fixed: Cleave publishes it now (commit, gates, draft PR); nothing to do now",
     "What the skill needs from a person is in its report (above, and REPORT.md in the notes). Next: the draft PR"
     " message, then the comparison message with the verdict buttons."),
    (no_change_message(replace(RUN, outcome="no app fix"), "t", NOTES),
     "ACME-1 · skill run (fix-this) — no app fix (no change): nothing to publish, nothing to do now",
     "A reply resumes the session; otherwise the comparison message comes once the staged side is at rest."),
    (interrupted_message(RUN),
     "ACME-1 · skill run (fix-this) — interrupted by a restart at the push step; waiting for you",
     "Approve continues it; Drop ends it."),
    (pr_message(RUN, []),
     "ACME-1 · skill run (fix-this) — draft PR opened, nothing to do now: https://github.com/acme/app/pull/5",
     "Next: the comparison message, once the staged side is at rest; its buttons pick the PR that goes to review."),
    (deferred_line(replace(RUN, retry_at="2026-11-16T15:30:00+00:00", reason="usage limit reached")),
     "ACME-1 · skill run (fix-this) — deferred until 15:30 UTC (usage limit reached); nothing to do now",
     "Cleave starts it again then, by itself."),
    (failed_line(replace(RUN, reason="internal error: KeyError")),
     "ACME-1 · skill run (fix-this) — failed: internal error: KeyError; nothing to do now",
     "The run has ended. Next: the comparison message, once the staged side is at rest."),
    (worktree_left_line(RUN, Path("/data/wt/ACME-1"), "it has uncommitted changes"),
     "ACME-1 · skill run (fix-this) — worktree left at /data/wt/ACME-1 (nothing urgent): it has uncommitted changes",
     "Cleave does not try again: remove it by hand once you no longer need its changes."),
])
def test_first_and_closing_lines(text, first, closing):
    lines = text.splitlines()
    assert (lines[0], lines[-1]) == (first, closing)

def test_a_result_that_needs_a_person_does_not_say_needs_you():
    # "needs user: yes" is work the skill lists for a person, not a reply or tap the running run could take.
    text = result_note(replace(RUN, outcome="fixed", needs_user=True), "ACME-1 | fixed | needs user: yes", NOTES)
    assert "needs you" not in text

def test_relayed_messages_carry_the_notes_before_the_closing_line():
    for build in (waiting_message, stop_message, result_note, no_change_message):
        assert build(RUN, "t", NOTES).splitlines()[-2:-1] == [f"Notes: {NOTES}"]

def test_cleave_stop_detail_follows_a_blank_line():
    lines = cleave_stop_message(RUN, "test `./gradlew test` exit 1:\nLoginTest failed").splitlines()
    assert lines[1:4] == ["", "test `./gradlew test` exit 1:", "LoginTest failed"]

def test_a_no_change_without_a_worktree_says_so():
    run = replace(RUN, outcome="fixed")
    text = no_change_message(run, "t", NOTES, missing_worktree=Path("/data/wt/ACME-1"))
    assert text.splitlines()[:2] == ["ACME-1 · skill run (fix-this) — fixed (no change): nothing to publish, nothing"
                                     " to do now", "No worktree at /data/wt/ACME-1."]
    assert text.splitlines()[-2] == f"Notes: {NOTES}"
    assert "No worktree" not in no_change_message(run, "t", NOTES)

@pytest.mark.parametrize("outcome, first", [
    ("_stopped_: low-confidence", "— stopped, waiting for you: low-confidence"),
    ("__stopped__: x", "— stopped, waiting for you: x"),
    ("**_stopped_**: x", "— stopped, waiting for you: x"),
    ("~~_stopped_~~: x", "— stopped, waiting for you: x"),
    ("[_stopped_] x", "— stopped, waiting for you: x"),
    ("**stopped:** x", "— stopped, waiting for you: x"),
])
def test_the_stop_condition_of_a_marked_up_stop_has_no_second_stopped(outcome, first):
    """The outcome as the status reader keeps it, its wrapping markup stripped."""
    status = read_turn_end(f"ACME-1 | {outcome} | needs user: yes", "ACME-1").status
    assert stop_message(replace(RUN, outcome=status.outcome), "t", NOTES).splitlines()[0] == f"{header(RUN)} {first}"

@pytest.mark.parametrize("text", ["", "x" * 30000, "**bold** `code` [link](http://x) _under_ <b>", "\n\n\n"])
def test_the_skills_text_cannot_break_a_builder(text):
    for build in (waiting_message, stop_message, result_note, no_change_message):
        message = build(RUN, text, NOTES)
        assert message.splitlines()[-2:] == [f"Notes: {NOTES}", build(RUN, "t", NOTES).splitlines()[-1]]
        assert (text[:100] in message) and (CUT in message) == (len(text) > 9000)


# --- the language ---

@pytest.fixture
def run():
    return replace(RUN)


@pytest.fixture
def catalogue_uk():
    # The real catalogue: the tests check that the skill flow's own lines are in it.
    return TEXTS


def test_in_ukrainian_the_skills_text_is_marked_for_translation(run, tmp_path, catalogue_uk):
    # The skill writes English; the Telegram setting asks for Ukrainian: its text goes out translated when sent.
    skill_text = "Which screen? Яке поле?"
    with telegram_language("uk"):
        built = [waiting_message(run, skill_text, tmp_path), stop_message(run, skill_text, tmp_path),
                 result_note(run, skill_text, tmp_path), no_change_message(run, skill_text, tmp_path)]
    for text in built:
        assert marked_texts(text) == [skill_text]
    assert "Reply to answer" not in built[0]


def test_in_ukrainian_the_cut_line_is_not_part_of_the_marked_text(catalogue_uk):
    with telegram_language("uk"):
        text = relay("x " * 10000, "ACME-1")
    assert marked_texts(text) == [("x " * 10000)[:9000]]
    assert fill(text, {}).endswith(TEXTS[CUT])


STATUS = "ACME-1 | done | gates: 9/11 | tested: partial | needs user: yes"
REPORT = "Done. Open: record the screenshot goldens on an emulator."


@pytest.mark.parametrize("build", [stop_message, result_note, no_change_message])
def test_in_ukrainian_the_status_line_goes_out_as_it_is(run, tmp_path, catalogue_uk, build):
    # docs/skill-flow.md, Language: the status line is never translated; the skill's report under it is.
    with telegram_language("uk"):
        text = build(run, f"{STATUS}\n\n{REPORT}", tmp_path)
    assert marked_texts(text) == [REPORT]
    assert f"\n\n{STATUS}\n\nЗвіт.\n\n" in fill(text, {REPORT: "Звіт."})


def test_a_status_line_in_markup_after_a_blank_line_goes_out_as_it_is(run, tmp_path, catalogue_uk):
    with telegram_language("uk"):
        text = result_note(run, f"\n**{STATUS}**\nThe rest.", tmp_path)
    assert marked_texts(text) == ["The rest."] and f"**{STATUS}**\n" in text


def test_another_tickets_status_line_is_translated_with_the_rest(run, tmp_path, catalogue_uk):
    text = f"{STATUS.replace('ACME-1', 'ACME-2')}\nThe rest."
    with telegram_language("uk"):
        assert marked_texts(waiting_message(run, text, tmp_path)) == [text]


def test_a_cut_text_keeps_its_status_line_unmarked(catalogue_uk):
    with telegram_language("uk"):
        text = relay(f"{STATUS}\n" + "x " * 10000, "ACME-1")
    assert text.startswith(f"{STATUS}\n") and marked_texts(text) == [("x " * 10000)[:9000 - len(STATUS) - 1]]


def test_in_ukrainian_every_first_and_closing_line_is_translated(run, tmp_path, catalogue_uk):
    def built():
        return [waiting_message(run, "t", tmp_path), stop_message(run, "t", tmp_path), cleave_stop_message(run),
                result_note(run, "t", tmp_path), no_change_message(run, "t", tmp_path), interrupted_message(run),
                pr_message(run, []), deferred_line(replace(run, retry_at=NOW)), failed_line(run),
                worktree_left_line(run, tmp_path, "why")]
    english = built()
    with telegram_language("uk"):
        ukrainian = built()
    for en, uk in zip(english, ukrainian):
        assert (en.splitlines()[0] != uk.splitlines()[0]) and (en.splitlines()[-1] != uk.splitlines()[-1])

def test_cleave_stop_keeps_its_reason(run, catalogue_uk):
    run.reason = "push failed: [rejected] fetch first"
    with telegram_language("uk"):
        assert "push failed: [rejected] fetch first" in cleave_stop_message(run)

def test_buttons_are_translated(catalogue_uk):
    with telegram_language("uk"):
        assert [b.label for b in parked_buttons("r1")] != ["Approve", "Drop"]
