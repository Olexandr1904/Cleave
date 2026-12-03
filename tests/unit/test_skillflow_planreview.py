# tests/unit/test_skillflow_planreview.py
from __future__ import annotations
import pytest
from orchestrator.skillflow.planreview import (
    Answer, Review, is_plan_stop, parse_review, plan_files, plan_hash, split_answer,
)


@pytest.mark.parametrize("last", [
    'Waiting for "ok"',
    '**Waiting for "ok"**',
    "`Waiting for “ok”`",
    "Waiting for 'ok'.",
    'Waiting for "ok", or tell me which decisions to change.',
    'Waiting for "ok". "ok" accepts every recommendation above.',
    "waiting for ok",
])
def test_the_skills_closing_line_marks_the_stop_before_code(last):
    assert is_plan_stop(f"Problem\nthe cause\n\n{last}\n")
    assert is_plan_stop(f"```\nProblem\n{last}\n```\n")       # the whole message in a fence

@pytest.mark.parametrize("text", [
    "",
    "Which screen does this happen on?",
    'Waiting for "ok"\n\nOne more thing: which screen?',       # not the last line
    "Чекаю на «ok»",                                           # translated
    "Waiting for okay from the backend team",                  # "ok" must be a word of its own
    "Waiting for your answer",
])
def test_anything_else_is_no_stop_before_code(text):
    assert not is_plan_stop(text)


def test_the_plan_files_are_the_skills_that_exist(tmp_path):
    (tmp_path / "PLAN.md").write_text("fix")
    (tmp_path / "PLAN_CHECK.md").write_text("check")
    assert plan_files(tmp_path, "cleave:fix-this") == ["PLAN.md"]
    assert plan_files(tmp_path, "cleave:implement-this") == ["PLAN_CHECK.md", "PLAN.md"]
    assert plan_files(tmp_path, "fix-this") == []              # a repo's own skill: Cleave knows no file of it

def test_the_hash_follows_the_plan_files_content(tmp_path):
    empty = plan_hash(tmp_path, "cleave:fix-this")
    (tmp_path / "PLAN.md").write_text("fix")
    first = plan_hash(tmp_path, "cleave:fix-this")
    (tmp_path / "REPORT.md").write_text("not a plan file")
    assert plan_hash(tmp_path, "cleave:fix-this") == first != empty
    (tmp_path / "PLAN.md").write_text("another fix")
    assert plan_hash(tmp_path, "cleave:fix-this") != first

def test_one_files_text_is_not_anothers(tmp_path):            # the name is part of the hash
    (tmp_path / "PLAN.md").write_text("x")
    one = plan_hash(tmp_path, "cleave:fix-this")
    (tmp_path / "PLAN.md").unlink(); (tmp_path / "INVESTIGATION.md").write_text("x")
    assert plan_hash(tmp_path, "cleave:fix-this") != one

def test_a_plan_file_that_cannot_be_read_is_left_out(tmp_path):
    (tmp_path / "PLAN.md").mkdir()                             # a directory where the file should be
    assert plan_files(tmp_path, "cleave:fix-this") == []
    assert plan_hash(tmp_path, "cleave:fix-this") == plan_hash(tmp_path / "nowhere", "cleave:fix-this")


FINDINGS = ("Status: FINDINGS\n\n### 1. The cache key drops the user\nPlan: PLAN.md → Changes\n"
            "Evidence: net/Cache.kt:40\nEffect: two users share a response\n\n"
            "### 2. The deleted file is still imported\nPlan: PLAN.md → Changes\nEvidence: a/B.kt:3\n"
            "Effect: no build\n")

def test_a_pass_has_no_findings():
    assert parse_review("Status: PASS\n") == Review((), "Status: PASS\n")
    assert parse_review("**Status: PASS**\nThe plan is sound.").titles == ()

def test_findings_keep_the_readers_titles_in_order():
    review = parse_review(FINDINGS)
    assert review.titles == ("The cache key drops the user", "The deleted file is still imported")
    assert review.text == FINDINGS

@pytest.mark.parametrize("text", [
    "",
    "Here is my review.\n\nStatus: PASS",                      # words before the status
    "Status: mostly pass",
    "Status: FINDINGS\n\nThe plan is wrong in two places.",    # no numbered block
    "Status: FINDINGS\n### 1. One\n### 3. Three",              # a gap
    "Status: FINDINGS\n### 2. Two",                            # does not start at 1
])
def test_an_answer_that_cannot_be_read_is_none(text):
    assert parse_review(text) is None

def test_no_more_than_five_findings_are_kept():
    text = "Status: FINDINGS\n" + "".join(f"### {n}. Finding {n}\nbody\n" for n in range(1, 8))
    assert parse_review(text).titles == tuple(f"Finding {n}" for n in range(1, 6))

def test_what_the_author_is_given_ends_with_the_fifth_finding():
    text = "Status: FINDINGS\n" + "".join(f"### {n}. Finding {n}\nbody {n}\n" for n in range(1, 8))
    kept = parse_review(text).text
    assert kept.rstrip().endswith("body 5") and "Finding 6" not in kept

@pytest.mark.parametrize("text, titles", [
    ("**Status:** FINDINGS\n### 1. A", ("A",)),
    ("Status: **FINDINGS**\n### 1. A", ("A",)),
    ("**Status**: PASS", ()),
])
def test_the_status_line_may_carry_markup_between_its_parts(text, titles):
    assert parse_review(text).titles == titles

def test_a_pass_ignores_blocks_below_it():
    assert parse_review("Status: PASS\n### 1. A note").titles == ()

@pytest.mark.parametrize("opener, closer", [("```", "```"), ("```kotlin", "````"), ("~~~", "~~~")])
def test_a_line_inside_a_fence_is_no_finding(opener, closer):
    text = (f"Status: FINDINGS\n\n### 1. Real\nEvidence: Key.kt:3\n{opener}\n# 1. build the key\n"
            f"### 2. not a finding\n{closer}\n\n### 2. Second\nbody\n")
    assert parse_review(text) == Review(("Real", "Second"), text)

def test_a_fence_never_closed_runs_to_the_end():
    text = "Status: FINDINGS\n\n### 1. Real\n```\n# 1. build the key\n### 2. not a finding\n\n### 2. Second\nbody\n"
    assert parse_review(text) == Review(("Real",), text)

def test_a_fence_of_another_kind_or_shorter_does_not_close_it():
    text = "Status: FINDINGS\n### 1. Real\n````\n~~~\n```\n### 2. not a finding\n````\n### 2. Second\n"
    assert parse_review(text) == Review(("Real", "Second"), text)

def test_the_cut_before_the_sixth_finding_skips_a_fenced_one():
    blocks = "".join(f"### {n}. Finding {n}\nbody {n}\n" for n in range(1, 5))
    text = f"Status: FINDINGS\n{blocks}### 5. Finding 5\n```\n### 6. quoted\n```\n### 6. Finding 6\nbody 6\n"
    kept = text[:text.index("### 6. Finding 6")]
    assert parse_review(text) == Review(tuple(f"Finding {n}" for n in range(1, 6)), kept)

def test_an_answer_wrapped_whole_in_a_fence_reads_as_before():         # guard
    assert parse_review("```\nStatus: FINDINGS\n### 1. A\n### 2. B\n```\n").titles == ("A", "B")


@pytest.mark.parametrize("text", [
    "```\nStatus: FINDINGS\n```\n\n### 1. A\nbody\n\n### 2. B\nbody\n",                # the status line alone
    "Status: FINDINGS\n\n```\n### 1. A\nbody\n```\n\n```\n### 2. B\nbody\n```\n",        # each finding
    "```\nStatus: FINDINGS\n```\n```\n### 1. A\nbody\n```\n```\n### 2. B\nbody\n```\n",   # both
    "Status: FINDINGS\n\n~~~markdown\n### 1. A\nbody\n### 2. B\nbody\n~~~\n",            # the findings together
])
def test_a_fence_that_wraps_the_status_line_or_a_finding_hides_nothing(text):
    assert parse_review(text) == Review(("A", "B"), text)

def test_a_fenced_finding_still_quotes_code_in_a_fence_of_its_own():
    text = "Status: FINDINGS\n\n```\n### 1. A\n~~~\n# 2. build the key\n~~~\n```\n\n```\n### 2. B\n```\n"
    assert parse_review(text) == Review(("A", "B"), text)

def test_the_answer_splits_into_lines_and_the_message():
    answers, message = split_answer(
        "1: fixed — the key now holds the user id\n2: rejected — B.kt:3 imports another class\n---\n"
        "Problem\nthe cause\nWaiting for \"ok\"")
    assert answers == {1: Answer("fixed", "the key now holds the user id"),
                       2: Answer("rejected", "B.kt:3 imports another class")}
    assert message == 'Problem\nthe cause\nWaiting for "ok"'

def test_the_lines_are_read_tolerantly():
    answers, _ = split_answer("**1: Fixed** - changed PLAN.md\n2) REJECTED: not so\n\n----\nmessage")
    assert answers == {1: Answer("fixed", "changed PLAN.md"), 2: Answer("rejected", "not so")}

def test_an_answer_line_may_sit_behind_a_list_marker():
    answers, message = split_answer("1: fixed - x\n- 2: rejected - y\n* 3: fixed — z\n---\nmsg")
    assert answers == {1: Answer("fixed", "x"), 2: Answer("rejected", "y"), 3: Answer("fixed", "z")}
    assert message == "msg"

def test_without_a_separator_the_whole_text_is_the_message():
    text = "1: fixed — x\nProblem\nWaiting for \"ok\""
    assert split_answer(text) == ({}, text)

def test_a_later_rule_line_belongs_to_the_message():
    _, message = split_answer("1: fixed — x\n---\nProblem\n---\nDetails")
    assert message == "Problem\n---\nDetails"

def test_lines_that_are_no_answers_are_skipped():
    answers, message = split_answer("I checked both.\n1: fixed — x\nnot sure about 2\n---\nmessage")
    assert answers == {1: Answer("fixed", "x")} and message == "message"

@pytest.mark.parametrize("text", ["1: fixed — x\n---", "1: fixed — x\n---\n\n  \n"])
def test_a_separator_with_nothing_after_it_is_no_separator(text):
    assert split_answer(text) == ({}, text)                    # the operator still gets the session's words

@pytest.mark.parametrize("text", [
    "Problem\n---\nDetails\nWaiting for \"ok\"",
    "I looked at both findings.\n---\nProblem",
])
def test_a_rule_line_without_an_answer_above_it_is_no_separator(text):
    assert split_answer(text) == ({}, text)                    # a rule inside the message drops nothing above it

def test_a_finding_answered_twice_keeps_the_last_line():
    answers, _ = split_answer("1: rejected — x\n1: fixed — y\n---\nmessage")
    assert answers == {1: Answer("fixed", "y")}
