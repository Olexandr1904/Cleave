"""The forge's name and PR reference in the reviewer's texts: GitHub's texts read as before this seam (the literals
below were captured from the code before it), GitLab's name GitLab and write "!12"."""
from __future__ import annotations

import dataclasses
from datetime import datetime, timezone

import pytest

from orchestrator.reviewer import actions as A
from orchestrator.reviewer import lines as L
from orchestrator.reviewer import messages as M
from orchestrator.reviewer import posting as P
from orchestrator.reviewer import service as S
from orchestrator.reviewer.board import TurnChange
from orchestrator.reviewer.forge_words import forge_name, forge_texts, pr_ref, reviewer_texts
from orchestrator.reviewer.merge_block import refusal_text
from orchestrator.reviewer.models import BoardRow, Check, MergeState
from orchestrator.reviewer.poster import PosterRun
from orchestrator.reviewer.report import parse_report
from orchestrator.tg_i18n import current_language, fill, telegram_language, tr
from orchestrator.tg_live import Linked
from tests.unit.test_reviewer_report import HEAD, REPORT

ROW = BoardRow(12, "Fix cart", "https://github.com/acme/app/pull/12", "octo", [], "a" * 40, "", False, 640, [], [],
               False, "", "", "")
SHA, NEW = "a" * 40, "b" * 40
URL = "https://github.com/acme/app/pull/12"
REPLIES = [{"n": 1, "thread_id": "T1", "body": "Done."}]
ENTRY = {"n": 2, "thread_id": "T2", "body": "Done.", "resolve": True}
BLOCKED = MergeState(status="BLOCKED", base="develop", head_ref="feature/x", head_sha=SHA, cross_repo=False,
                     review="APPROVED", checks=(Check("lint", "passed", "success"),))


def test_default_is_github():
    assert forge_name() == "GitHub" and pr_ref(7) == "#7"


def test_gitlab_block():
    with forge_texts("GitLab"):
        assert forge_name() == "GitLab" and pr_ref(7) == "!7"
    assert pr_ref(7) == "#7"


def test_any_other_forge_writes_a_hash():
    with forge_texts("Gitea"):
        assert forge_name() == "Gitea" and pr_ref(7) == "#7"


def test_reviewer_texts_sets_both_for_the_block():
    with reviewer_texts("uk", "GitLab"):
        assert (current_language(), forge_name(), pr_ref(7)) == ("uk", "GitLab", "!7")
    assert (current_language(), forge_name()) == ("en", "GitHub")


def test_forge_unreadable_line():
    assert L.forge_unreadable_line(12, "x") == "GitHub could not be read for #12 (x): nothing posted."
    with forge_texts("GitLab"):
        assert L.forge_unreadable_line(12, "x") == "GitLab could not be read for !12 (x): nothing posted."


def test_gitlab_in_ukrainian():
    with telegram_language("uk"), forge_texts("GitLab"):
        line = L.forge_unreadable_line(12, "PR gone")
        note = L.forge_note()
    assert line == "Не вдалося прочитати GitLab для !12 (PR більше немає): нічого не опубліковано."
    assert note == "\n\n(На GitLab піде англійський текст.)"


def test_gitlab_merge_refusals():
    with forge_texts("GitLab"):
        assert refusal_text(None, 7) == "GitLab refused the merge (GitLab 405): checks, reviews or conflicts block it."
        assert refusal_text(dataclasses.replace(BLOCKED, status="DIRTY"), 7) == (
            "GitLab refused the merge: !7 has conflicts with develop.")
        assert refusal_text(BLOCKED, 7) == (
            "GitLab refused the merge: a rule of develop blocks it, though no check on aaaaaaaaa runs or failed: "
            "see !7 on GitLab.")


# Each text builder that names the forge or a PR, with fixed inputs. A PR is #12; a finding or a reply is 2 or 3.
CASES = {
    "turn_line": lambda: L.turn_line("acme/app", ROW, TurnChange(12, "review", ())),
    "turn_line_threads": lambda: L.turn_line("acme/app", ROW, TurnChange(12, "answer_threads", ("t1", "t2"))),
    "turn_state": lambda: L.turn_state(TurnChange(12, "review", ())),
    "turn_state_threads": lambda: L.turn_state(TurnChange(12, "answer_threads", ("t1",))),
    "large_line": lambda: L.large_line("acme/app", ROW),
    "readiness_failed_line": lambda: L.readiness_failed_line("acme/app", "PR gone", 5),
    "poll_failed_line": lambda: L.poll_failed_line("acme/app", "PR gone", 5),
    "doc_missing_line": lambda: L.doc_missing_line("acme/app", "docs/review.md", "develop"),
    "job_failed_line": lambda: L.job_failed_line("acme/app", 12, "review", "PR gone"),
    "job_deferred_line": lambda: L.job_deferred_line("acme/app", 12, "review",
                                                     datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc)),
    "login_line": lambda: L.login_line(),
    "drift_line": lambda: L.drift_line("acme/app", "docs/review.md", "Prepare"),
    "outdated_line_new_head": lambda: L.outdated_line("superseded", "new head"),
    "outdated_line_newer": lambda: L.outdated_line("superseded", "x"),
    "outdated_line_stale": lambda: L.outdated_line("stale", "PR gone"),
    "outdated_line_other": lambda: L.outdated_line("failed", "x"),
    "pr_closed_line": lambda: L.pr_closed_line(12),
    "head_moved_line": lambda: L.head_moved_line(SHA, NEW),
    "already_reviewed_line": lambda: L.already_reviewed_line("2026-01-02T03:04:05Z"),
    "body_problem_line": lambda: L.body_problem_line(3, "PR gone"),
    "recheck_body_problem_line": lambda: L.recheck_body_problem_line(3, "PR gone"),
    "address_body_problem_line": lambda: L.address_body_problem_line(3, "PR gone"),
    "not_posted_line": lambda: L.not_posted_line(12, "PR gone"),
    "not_pushed_line": lambda: L.not_pushed_line(12, "PR gone"),
    "pushed_line": lambda: L.pushed_line(12, SHA, URL, [1, 3]),
    "pushed_line_bare": lambda: L.pushed_line(12, SHA, URL, []),
    "pushed_brief": lambda: L.pushed_brief(SHA, URL),
    "nothing_left_line": lambda: L.nothing_left_line(12, SHA),
    "summary_landed_line": lambda: L.summary_landed_line(12, SHA),
    "posted_line": lambda: L.posted_line(12, SHA, "COMMENT", [URL, URL], [1], [2], [3], [4]),
    "posted_line_summary": lambda: L.posted_line(12, SHA, "APPROVE", [URL], [], [], [], []),
    "replies_posted_line": lambda: L.replies_posted_line(12, ["1: replied x", "2: resolved"]),
    "replies_posted_brief": lambda: L.replies_posted_brief({1: URL}, [1, 2]),
    "replies_partial_line": lambda: L.replies_partial_line(12, "PR gone", ["1: replied x"], ["by hand"],
                                                           "post replies 2", URL),
    "replies_partial_line_bare": lambda: L.replies_partial_line(12, "PR gone", ["1: replied x"], [], ""),
    "resolved_left_out_line": lambda: L.resolved_left_out_line([2, 3]),
    "all_resolved_line": lambda: L.all_resolved_line(12, [2, 3]),
    "left_out_line": lambda: L.left_out_line(12, "PR gone", URL),
    "partial_line": lambda: L.partial_line(12, SHA, [(1, URL)], 2, [1], [2], "PR gone", "post 2", [2]),
    "partial_line_bare": lambda: L.partial_line(12, SHA, [(1, URL)], 2, [], [], "PR gone", ""),
    "not_shown_line": lambda: L.not_shown_line(12, "PR gone", URL),
    "already_approved_line": lambda: L.already_approved_line(12, SHA),
    "approve_unknown_line": lambda: L.approve_unknown_line(12, SHA),
    "not_understood_line_findings": lambda: L.not_understood_line("findings"),
    "not_understood_line_address": lambda: L.not_understood_line("address"),
    "not_understood_line_recheck": lambda: L.not_understood_line("recheck"),
    "not_understood_line_review": lambda: L.not_understood_line("review"),
    "interrupted_line_push": lambda: L.interrupted_line("acme/app", 12, "push"),
    "interrupted_line_replies": lambda: L.interrupted_line("acme/app", 12, "replies", [1, 2]),
    "interrupted_line_review": lambda: L.interrupted_line("acme/app", 12),
    "unverified_line": lambda: L.unverified_line(12, "PR gone", URL),
    "approved_line": lambda: L.approved_line(12, SHA, URL),
    "review_posted_brief": lambda: L.review_posted_brief("APPROVE", URL),
    "unreadable_line": lambda: L.forge_unreadable_line(12, "PR gone"),
    "internal_error_line": lambda: L.internal_error_line(12, "KeyError"),
    "edited_line": lambda: L.edited_line("acme/app", 12, 3, "text"),
    "drafted_line": lambda: L.drafted_line("acme/app", 12, 3, "text"),
    "small_failed_line": lambda: L.small_failed_line("acme/app", 12, "edit", 3, "PR gone"),
    "note": lambda: L.forge_note(),
    "review_message_head": lambda: M.review_message("acme/app", 12, "Fix cart", "ACME-1", URL, 3,
                                                    parse_report(REPORT, HEAD), {}).split("\n")[0],
    "recheck_message_head": lambda: M.recheck_message("acme/app", 12, "Fix cart", URL, SHA, REPLIES,
                                                      {}).split("\n")[0],
    "address_message_head": lambda: M.address_message("acme/app", 12, "Fix cart", URL, SHA, REPLIES, {},
                                                      {}).split("\n")[0],
    "findings_message_head": lambda: M.findings_message("acme/app", 12, "Fix cart", URL, SHA, [], {},
                                                        {}).split("\n")[0],
    "fix_refused_under_way": lambda: A._fix_refused(12, "a post is under way"),
    "fix_refused_newest": lambda: A._fix_refused(12, "not the newest self-review"),
    "fix_refused_not_fixable": lambda: A._fix_refused(12, "not fixable: not your PR"),
    "fix_refused_queued": lambda: A._fix_refused(12, "x"),
    "reviewers_refusal_login": lambda: S._reviewers_refusal(["bad login"], "octo"),
    "landed_text_resolved": lambda: P._landed_text(2, ENTRY, ["reply", "resolve"], {2: URL}),
    "by_hand_resolve": lambda: P._by_hand_text(ENTRY, ["resolve"], True),
    "by_hand_known": lambda: P._by_hand_text(ENTRY, ["reply"], True),
    "by_hand_unknown": lambda: P._by_hand_text(ENTRY, ["reply"], False),
    "held_anyway": lambda: P._held_anyway(PosterRun(False, 1, "", "", None, "bad")),
    # check()'s answer while the forge token fails, as it calls tr() (test_reviewer_actions covers check() itself)
    "forge_failing": lambda: tr(A._FORGE_FAILING, forge=forge_name()),
}

GITHUB_ENGLISH = {
    'turn_line': '[acme/app] #12: your turn — review · https://github.com/acme/app/pull/12',
    'turn_line_threads': '[acme/app] #12: replies in 2 thread(s) — handle them locally · https://github.com/acme/app/pull/12',
    'turn_state': 'your turn — review',
    'turn_state_threads': 'replies in 1 thread(s) — handle them locally',
    'large_line': '[acme/app] #12 is large (640 files) — no automatic review · https://github.com/acme/app/pull/12',
    'readiness_failed_line': '[acme/app] readiness command failed: PR gone. Keeping the last board; next try in 5 min.',
    'poll_failed_line': '[acme/app] poll failed: PR gone. Keeping the last board; next try in 5 min.',
    'doc_missing_line': '[acme/app] reviews are off: docs/review.md is not on develop.',
    'job_failed_line': '[acme/app] #12: review failed — PR gone',
    'job_deferred_line': '[acme/app] #12: review deferred — usage limit reached; next try at 03:04 UTC',
    'login_line': '[reviewer] claude is not logged in on the host. Log in from a GUI Terminal (run claude, then /login); reviews wait until then.',
    'drift_line': '[acme/app] The "Prepare" section of docs/review.md changed on the base branch: check that Cleave\'s Prepare still matches it.',
    'outdated_line_new_head': 'Outdated: there is a review of a newer head. Nothing was done.',
    'outdated_line_newer': 'Outdated: there is a newer review. Nothing was done.',
    'outdated_line_stale': 'Outdated: this report no longer matches the PR (PR gone). Nothing was done.',
    'outdated_line_other': 'This job ended failed: only "review again" and "skip" work here. Nothing was done.',
    'pr_closed_line': 'PR #12 is closed: nothing posted.',
    'head_moved_line': 'Head moved (aaaaaaaaa → bbbbbbbbb): nothing posted. Reply "review again" for a review of the new head.',
    'already_reviewed_line': 'You already submitted a review on this PR after the report (2026-01-02T03:04:05Z): nothing posted. Add "anyway" to your reply to post regardless.',
    'body_problem_line': '#3: its text PR gone: nothing posted. Fix it with "edit 3: …".',
    'recheck_body_problem_line': '#3: its text PR gone: nothing posted. A re-check reply cannot be edited here: answer that thread on GitHub yourself.',
    'address_body_problem_line': '#3: its text PR gone: nothing posted. Reply "again: …" to have it rewritten.',
    'not_posted_line': 'Not posted on #12: PR gone.',
    'not_pushed_line': 'Not pushed to #12: PR gone.',
    'pushed_line': 'Pushed aaaaaaaaa to #12: https://github.com/acme/app/pull/12\nReply "post replies 1 3" to answer the fixed threads.',
    'pushed_line_bare': 'Pushed aaaaaaaaa to #12: https://github.com/acme/app/pull/12',
    'pushed_brief': Linked(text='pushed aaaaaaaaa', links=((7, 9, 'https://github.com/acme/app/pull/12'),)),
    'nothing_left_line': 'Nothing left to post on #12 at aaaaaaaaa: what you named is already posted.',
    'summary_landed_line': 'The Summary already landed at #12 at aaaaaaaaa: add "no summary". Nothing was done.',
    'posted_line': 'Posted on #12 at aaaaaaaaa — COMMENT, 2 reviews: https://github.com/acme/app/pull/12 https://github.com/acme/app/pull/12\ninline: 1 · moved anchor: 2 · in the review body: 3 · already posted, skipped: 4',
    'posted_line_summary': 'Posted on #12 at aaaaaaaaa — APPROVE, 1 review: https://github.com/acme/app/pull/12\nSummary only',
    'replies_posted_line': 'Posted replies on #12:\n1: replied x\n2: resolved',
    'replies_posted_brief': Linked(text='replies 1 2 posted', links=((8, 1, 'https://github.com/acme/app/pull/12'),)),
    'replies_partial_line': 'Partly posted replies on #12 — PR gone.\n1: replied x\nby hand\nCheck the PR on GitHub before posting again: https://github.com/acme/app/pull/12\nReply "post replies 2" to post the rest.',
    'replies_partial_line_bare': 'Partly posted replies on #12 — PR gone.\n1: replied x',
    'resolved_left_out_line': 'Left out 2 3: their threads were resolved on GitHub after the replies were drafted.',
    'all_resolved_line': 'Nothing posted on #12: the threads of 2 3 were resolved on GitHub after the replies were drafted.',
    'left_out_line': 'Nothing posted on #12: the replies tool has nothing to post, but GitHub does not show everything posted (PR gone). Check the PR on GitHub: https://github.com/acme/app/pull/12',
    'partial_line': 'Partly posted on #12 at aaaaaaaaa: batch 1 of 2 landed (https://github.com/acme/app/pull/12); landed 1; not landed 2 — PR gone. The tool also reports batch 2 posted, which GitHub does not show: check the PR on GitHub.\nReply "post 2" to post the rest.',
    'partial_line_bare': 'Partly posted on #12 at aaaaaaaaa: batch 1 of 2 landed (https://github.com/acme/app/pull/12); landed none; not landed none — PR gone.',
    'not_shown_line': 'Posting on #12 ran, but GitHub does not show it as planned (PR gone). Check the PR on GitHub before posting again: https://github.com/acme/app/pull/12',
    'already_approved_line': 'Already approved #12 at aaaaaaaaa. Nothing was done.',
    'approve_unknown_line': 'An approve of #12 at aaaaaaaaa may have landed: check the PR, then add "anyway" to your reply to approve again. Nothing was done.',
    'not_understood_line_findings': 'Not understood; nothing was done. Reply like "push", "diff" or "again: …".',
    'not_understood_line_address': 'Not understood; nothing was done. Reply like "push", "post all", "text 2", "diff" or "again: …".',
    'not_understood_line_recheck': 'Not understood; nothing was done. Reply like "post replies 1 3", "text 1" or "review again".',
    'not_understood_line_review': 'Not understood; nothing was done. Reply like "post 1 2 4 approve", "text 2", "edit 2: …", "draft 7" or "review again".',
    'interrupted_line_push': '[acme/app] #12: a push was interrupted by a restart. Check the PR\'s commits, then reply "push" again if the fix is not there.',
    'interrupted_line_replies': '[acme/app] #12: a post of replies 1 2 was interrupted by a restart. Check the PR, then reply "post replies …" with the ones GitHub does not show.',
    'interrupted_line_review': '[acme/app] #12: a post was interrupted by a restart. Check the PR, then reply "post …" again with "anyway": what landed is skipped.',
    'unverified_line': 'Posting on #12 ran, but GitHub could not be read to check it (PR gone). Check the PR before posting again: https://github.com/acme/app/pull/12',
    'approved_line': 'Approved #12 at aaaaaaaaa without a body: https://github.com/acme/app/pull/12',
    'review_posted_brief': Linked(text='APPROVE posted', links=((0, 7, 'https://github.com/acme/app/pull/12'),)),
    'unreadable_line': 'GitHub could not be read for #12 (PR gone): nothing posted.',
    'internal_error_line': 'Posting on #12 ran, but stopped on an internal error (KeyError): it may have landed. Check the PR before posting again.',
    'edited_line': '[acme/app] #12: new text (nothing posted)\n\ntext\n\nReply "post 3" to post it, or "edit 3: …" again.',
    'drafted_line': '[acme/app] #12: drafted as a question (nothing posted)\n\ntext\n\nReply "post 3" to post it.',
    'small_failed_line': '[acme/app] #12: edit of 3 failed — PR gone',
    'note': '',
    'review_message_head': '[acme/app] Review of PR #12 "Fix cart" · ACME-1',
    'recheck_message_head': '[acme/app] Re-check of PR #12 "Fix cart"',
    'address_message_head': '[acme/app] Threads on your PR #12 "Fix cart"',
    'findings_message_head': '[acme/app] Self-review findings on your PR #12 "Fix cart"',
    'fix_refused_under_way': 'A push or a post of a fix of #12 is under way; try again when it ends. Nothing was done.',
    'fix_refused_newest': 'This is not the newest self-review of #12 at its head. Nothing was done.',
    'fix_refused_not_fixable': 'Cannot fix the findings of #12: not your PR. Nothing was done.',
    'fix_refused_queued': 'A run on #12 is already queued.',
    'reviewers_refusal_login': 'Not a GitHub login: bad login',
    'landed_text_resolved': '2: replied https://github.com/acme/app/pull/12 · resolved (reply not seen on GitHub: resolved threads are not listed)',
    'by_hand_resolve': '#2: your reply is in thread T2; resolve it on GitHub yourself.',
    'by_hand_known': '#2: thread T2 was resolved, but the tool reports no reply in it; reply on GitHub yourself if it is missing.',
    'by_hand_unknown': '#2: thread T2 was resolved, but the reply in it is not seen; reply on GitHub yourself if it is missing.',
    'held_anyway': "\nThe tool exited 1, but GitHub shows everything posted.\nThe tool's output was not understood (bad), but GitHub shows everything posted.",
    'forge_failing': 'The forge token is failing (see the dashboard): nothing posted.',
}

GITHUB_UKRAINIAN = {
    'turn_line': "[acme/app] #12: ваша черга — рев'ю · https://github.com/acme/app/pull/12",
    'turn_line_threads': '[acme/app] #12: відповіді в тредах (2) — обробіть їх локально · https://github.com/acme/app/pull/12',
    'turn_state': "ваша черга — рев'ю",
    'turn_state_threads': 'відповіді в тредах (1) — обробіть їх локально',
    'large_line': "[acme/app] #12 великий (файлів: 640) — без автоматичного рев'ю · https://github.com/acme/app/pull/12",
    'readiness_failed_line': '[acme/app] команда readiness не спрацювала: PR більше немає. Лишаю останню дошку; наступна спроба через 5 хв.',
    'poll_failed_line': '[acme/app] опитування не вдалося: PR більше немає. Лишаю останню дошку; наступна спроба через 5 хв.',
    'doc_missing_line': "[acme/app] рев'ю вимкнено: docs/review.md немає в develop.",
    'job_failed_line': "[acme/app] #12: збій (рев'ю) — PR більше немає",
    'job_deferred_line': "[acme/app] #12: відкладено (рев'ю) — вичерпано ліміт використання; наступна спроба о 03:04 UTC",
    'login_line': "[reviewer] claude на хості не залогінений. Увійдіть із графічного Terminal (запустіть claude, потім /login); доти рев'ю чекають.",
    'drift_line': '[acme/app] Розділ "Prepare" у docs/review.md змінився в базовій гілці: перевірте, чи Prepare у Cleave досі йому відповідає.',
    'outdated_line_new_head': "Застаріло: є рев'ю новішого коміту. Нічого не зроблено.",
    'outdated_line_newer': "Застаріло: є новіше рев'ю. Нічого не зроблено.",
    'outdated_line_stale': 'Застаріло: цей звіт більше не відповідає PR (PR більше немає). Нічого не зроблено.',
    'outdated_line_other': 'Ця задача завершилась зі станом failed: тут діють лише "review again" і "skip". Нічого не зроблено.',
    'pr_closed_line': 'PR #12 закрито: нічого не опубліковано.',
    'head_moved_line': 'Head змістився (aaaaaaaaa → bbbbbbbbb): нічого не опубліковано. Відповідайте "review again", щоб отримати рев\'ю нового коміту.',
    'already_reviewed_line': 'Ви вже надіслали рев\'ю цього PR після звіту (2026-01-02T03:04:05Z): нічого не опубліковано. Щоб опублікувати попри це, додайте до відповіді "anyway".',
    'body_problem_line': '#3: його текст PR більше немає: нічого не опубліковано. Виправте через "edit 3: …".',
    'recheck_body_problem_line': '#3: його текст PR більше немає: нічого не опубліковано. Відповідь повторної перевірки тут не редагується: дайте відповідь у цьому треді на GitHub самі.',
    'address_body_problem_line': '#3: його текст PR більше немає: нічого не опубліковано. Відповідайте "again: …", щоб його переписали.',
    'not_posted_line': 'Не опубліковано в #12: PR більше немає.',
    'not_pushed_line': 'Не запушено в #12: PR більше немає.',
    'pushed_line': 'Запушено aaaaaaaaa у #12: https://github.com/acme/app/pull/12\nВідповідайте "post replies 1 3", щоб відповісти у виправлених тредах.',
    'pushed_line_bare': 'Запушено aaaaaaaaa у #12: https://github.com/acme/app/pull/12',
    'pushed_brief': Linked(text='запушено aaaaaaaaa', links=((9, 9, 'https://github.com/acme/app/pull/12'),)),
    'nothing_left_line': 'У #12 на aaaaaaaaa публікувати нічого: усе, що ви назвали, вже опубліковано.',
    'summary_landed_line': 'Summary вже опубліковано в #12 на aaaaaaaaa: додайте "no summary". Нічого не зроблено.',
    'posted_line': "Опубліковано в #12 на aaaaaaaaa — COMMENT, 2 рев'ю: https://github.com/acme/app/pull/12 https://github.com/acme/app/pull/12\nінлайн: 1 · прив'язку зміщено: 2 · у тексті рев'ю: 3 · уже опубліковано, пропущено: 4",
    'posted_line_summary': "Опубліковано в #12 на aaaaaaaaa — APPROVE, 1 рев'ю: https://github.com/acme/app/pull/12\nЛише Summary",
    'replies_posted_line': 'Відповіді в #12 опубліковано:\n1: replied x\n2: resolved',
    'replies_posted_brief': Linked(text='відповіді 1 2 опубліковано', links=((10, 1, 'https://github.com/acme/app/pull/12'),)),
    'replies_partial_line': 'Відповіді в #12 опубліковано частково — PR більше немає.\n1: replied x\nby hand\nПеревірте PR на GitHub, перш ніж публікувати знову: https://github.com/acme/app/pull/12\nВідповідайте "post replies 2", щоб опублікувати решту.',
    'replies_partial_line_bare': 'Відповіді в #12 опубліковано частково — PR більше немає.\n1: replied x',
    'resolved_left_out_line': 'Пропущено 2 3: їхні треди закрили на GitHub уже після того, як відповіді було підготовлено.',
    'all_resolved_line': 'У #12 нічого не опубліковано: треди 2 3 закрили на GitHub уже після того, як відповіді було підготовлено.',
    'left_out_line': 'У #12 нічого не опубліковано: інструменту відповідей нічого публікувати, але GitHub показує не все як опубліковане (PR більше немає). Перевірте PR на GitHub: https://github.com/acme/app/pull/12',
    'partial_line': 'Опубліковано частково в #12 на aaaaaaaaa: пройшла партія 1 з 2 (https://github.com/acme/app/pull/12); пройшли 1; не пройшли 2 — PR більше немає. Інструмент також повідомляє, що опубліковано партію 2, але GitHub її не показує: перевірте PR на GitHub.\nВідповідайте "post 2", щоб опублікувати решту.',
    'partial_line_bare': 'Опубліковано частково в #12 на aaaaaaaaa: пройшла партія 1 з 2 (https://github.com/acme/app/pull/12); пройшли жодного; не пройшли жодного — PR більше немає.',
    'not_shown_line': 'Публікацію в #12 виконано, але GitHub показує її не так, як планувалося (PR більше немає). Перевірте PR на GitHub, перш ніж публікувати знову: https://github.com/acme/app/pull/12',
    'already_approved_line': '#12 уже схвалено на aaaaaaaaa. Нічого не зроблено.',
    'approve_unknown_line': 'Схвалення #12 на aaaaaaaaa, можливо, вже пройшло: перевірте PR, а щоб схвалити ще раз, додайте до відповіді "anyway". Нічого не зроблено.',
    'not_understood_line_findings': 'Не зрозумів; нічого не зроблено. Відповідайте, наприклад, "push", "diff" або "again: …".',
    'not_understood_line_address': 'Не зрозумів; нічого не зроблено. Відповідайте, наприклад, "push", "post all", "text 2", "diff" або "again: …".',
    'not_understood_line_recheck': 'Не зрозумів; нічого не зроблено. Відповідайте, наприклад, "post replies 1 3", "text 1" або "review again".',
    'not_understood_line_review': 'Не зрозумів; нічого не зроблено. Відповідайте, наприклад, "post 1 2 4 approve", "text 2", "edit 2: …", "draft 7" або "review again".',
    'interrupted_line_push': '[acme/app] #12: пуш перервав перезапуск. Перевірте коміти PR, потім знову відповідайте "push", якщо виправлення там немає.',
    'interrupted_line_replies': '[acme/app] #12: публікацію відповідей 1 2 перервав перезапуск. Перевірте PR, потім відповідайте "post replies …" з тими, яких GitHub не показує.',
    'interrupted_line_review': '[acme/app] #12: публікацію перервав перезапуск. Перевірте PR, потім знову відповідайте "post …" з "anyway": те, що вже пройшло, буде пропущено.',
    'unverified_line': 'Публікацію в #12 виконано, але GitHub не вдалося прочитати для перевірки (PR більше немає). Перевірте PR, перш ніж публікувати знову: https://github.com/acme/app/pull/12',
    'approved_line': 'Схвалено #12 на aaaaaaaaa без тексту: https://github.com/acme/app/pull/12',
    'review_posted_brief': Linked(text='APPROVE опубліковано', links=((0, 7, 'https://github.com/acme/app/pull/12'),)),
    'unreadable_line': 'Не вдалося прочитати GitHub для #12 (PR більше немає): нічого не опубліковано.',
    'internal_error_line': 'Публікацію в #12 запущено, але вона зупинилася на внутрішній помилці (KeyError): можливо, щось уже опубліковано. Перевірте PR, перш ніж публікувати знову.',
    'edited_line': '[acme/app] #12: новий текст (нічого не опубліковано)\n\ntext\n\nВідповідайте "post 3", щоб опублікувати, або знову "edit 3: …".\n\n(На GitHub піде англійський текст.)',
    'drafted_line': '[acme/app] #12: чернетка питання (нічого не опубліковано)\n\ntext\n\nВідповідайте "post 3", щоб опублікувати.\n\n(На GitHub піде англійський текст.)',
    'small_failed_line': '[acme/app] #12: збій (редагування 3) — PR більше немає',
    'note': '\n\n(На GitHub піде англійський текст.)',
    'review_message_head': '[acme/app] Рев\'ю PR #12 "Fix cart" · ACME-1',
    'recheck_message_head': '[acme/app] Повторна перевірка PR #12 "Fix cart"',
    'address_message_head': '[acme/app] Треди у вашому PR #12 "Fix cart"',
    'findings_message_head': '[acme/app] Зауваження самоперевірки у вашому PR #12 "Fix cart"',
    'fix_refused_under_way': 'Пуш або публікація виправлення #12 ще триває; спробуйте, коли закінчиться. Нічого не зроблено.',
    'fix_refused_newest': 'Це не найновіша самоперевірка #12 на його поточному коміті. Нічого не зроблено.',
    'fix_refused_not_fixable': 'Не можу виправити зауваження #12: це не ваш PR. Нічого не зроблено.',
    'fix_refused_queued': 'Запуск для #12 уже в черзі.',
    'reviewers_refusal_login': 'Not a GitHub login: bad login',
    'landed_text_resolved': '2: відповідь у треді https://github.com/acme/app/pull/12 · тред закрито (відповіді на GitHub не видно: закриті треди не показуються)',
    'by_hand_resolve': '#2: ваша відповідь є в треді T2; закрийте його на GitHub самі.',
    'by_hand_known': '#2: тред T2 закрито, але інструмент не повідомляє про відповідь у ньому; якщо її немає, відповідайте на GitHub самі.',
    'by_hand_unknown': '#2: тред T2 закрито, але відповіді в ньому не видно; якщо її немає, відповідайте на GitHub самі.',
    'held_anyway': '\nІнструмент завершився з кодом 1, але GitHub показує, що все опубліковано.\nВивід інструмента не вдалося розібрати (bad), але GitHub показує, що все опубліковано.',
    'forge_failing': 'Токен GitHub не працює (див. дашборд): нічого не опубліковано.',
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_github_texts_unchanged(name):
    """A GitHub repo's texts, in English and in Ukrainian, are the bytes they were before the forge seam."""
    assert CASES[name]() == GITHUB_ENGLISH[name]
    with telegram_language("uk"):
        assert CASES[name]() == GITHUB_UKRAINIAN[name]
    with forge_texts("GitHub"):
        assert CASES[name]() == GITHUB_ENGLISH[name]


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("name", sorted(CASES))
def test_gitlab_texts_name_gitlab_and_its_reference(name, language):
    """On GitLab no text names GitHub or writes the PR as #12; one that named GitHub names GitLab, and one that wrote
    #12 writes !12."""
    with telegram_language(language), forge_texts("GitLab"):
        text = CASES[name]()
    text = text.text if isinstance(text, Linked) else text
    github = GITHUB_ENGLISH[name] if language == "en" else GITHUB_UKRAINIAN[name]
    github = github.text if isinstance(github, Linked) else github
    assert "GitHub" not in text and "#12" not in text
    assert text.count("GitLab") == github.count("GitHub")
    assert text.count("!12") == github.count("#12")


GITLAB_NOTES = {
    "en": {
        "posted_line": "Posted on !12 at aaaaaaaaa — COMMENT, 2 notes: {url} {url}\ninline: 1 · moved anchor: 2"
                       " · in the body note: 3 · already posted, skipped: 4",
        "posted_line_summary": "Posted on !12 at aaaaaaaaa — APPROVE, 1 note: {url}\nSummary only",
        "partial_line": "Partly posted on !12 at aaaaaaaaa: note 1 of 2 landed ({url}); landed 1; not landed 2 —"
                        " PR gone. Cleave also posted note 2, which GitLab does not show: check the PR on GitLab.\n"
                        'Reply "post 2" to post the rest.',
    },
    "uk": {
        "posted_line": "Опубліковано в !12 на aaaaaaaaa — COMMENT, 2 коментарі: {url} {url}\nінлайн: 1 · прив'язку"
                       " зміщено: 2 · у загальному коментарі: 3 · уже опубліковано, пропущено: 4",
        "posted_line_summary": "Опубліковано в !12 на aaaaaaaaa — APPROVE, 1 коментар: {url}\nЛише Summary",
        "partial_line": "Опубліковано частково в !12 на aaaaaaaaa: пройшов коментар 1 з 2 ({url}); пройшли 1; не"
                        " пройшли 2 — PR більше немає. Cleave також опублікував коментар 2, але GitLab його не показує:"
                        ' перевірте PR на GitLab.\nВідповідайте "post 2", щоб опублікувати решту.',
    },
}


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("name", ["posted_line", "posted_line_summary", "partial_line"])
def test_gitlab_posts_count_notes(name, language):
    """A GitLab review lands as notes, one by one: its texts count notes, not reviews or batches."""
    with telegram_language(language), forge_texts("GitLab"):
        assert CASES[name]() == GITLAB_NOTES[language][name].format(url=URL)


STOPPED = "the ledger could not be written (PermissionError)"
GITLAB_POSTER_CASES = {
    "held_anyway": lambda: fill(P._held_anyway(PosterRun(False, 1, STOPPED, STOPPED, [], "")), {}),
    "left_out_line": lambda: L.left_out_line(12, "PR gone", URL),
    "by_hand_known": lambda: P._by_hand_text(ENTRY, ["reply"], True),
    "partial_line_refused": lambda: L.partial_line(12, SHA, [(1, URL)], 3, [1], [2, 3], "PR gone", "post 3", (),
                                                   [2]),
    "not_posted_refused_line": lambda: L.not_posted_refused_line(12, "PR gone", [2], "post 3 no summary"),
}
GITLAB_POSTER = {
    "en": {
        "held_anyway": f"\nCleave stopped on: {STOPPED}, but GitLab shows everything posted.",
        "left_out_line": "Nothing posted on !12: Cleave finds nothing to post, but GitLab does not show everything"
                         " posted (PR gone). Check the PR on GitLab: {url}",
        "by_hand_known": "#2: thread T2 was resolved, but Cleave posted no reply in it; reply on GitLab yourself if"
                         " it is missing.",
        "partial_line_refused": "Partly posted on !12 at aaaaaaaaa: note 1 of 3 landed ({url}); landed 1; not landed"
                                " 2 3 — PR gone. GitLab refused the note of 2, so Cleave does not try it again: post"
                                ' it on GitLab yourself.\nReply "post 3" to post the rest.',
        "not_posted_refused_line": "Not posted on !12: PR gone. GitLab refused the note of 2, so Cleave does not try"
                                   ' it again: post it on GitLab yourself.\nReply "post 3 no summary" to post the'
                                   " rest.",
    },
    "uk": {
        "held_anyway": f"\nCleave зупинився: {STOPPED}, але GitLab показує, що все опубліковано.",
        "left_out_line": "У !12 нічого не опубліковано: Cleave не знаходить, що публікувати, але GitLab показує не все"
                         " як опубліковане (PR більше немає). Перевірте PR на GitLab: {url}",
        "by_hand_known": "#2: тред T2 закрито, але Cleave не опублікував у ньому відповіді; якщо її немає,"
                         " відповідайте на GitLab самі.",
        "partial_line_refused": "Опубліковано частково в !12 на aaaaaaaaa: пройшов коментар 1 з 3 ({url}); пройшли 1;"
                                " не пройшли 2 3 — PR більше немає. GitLab відхилив коментар 2, тож Cleave не"
                                " пробуватиме його знову: опублікуйте його на GitLab самі.\nВідповідайте"
                                ' "post 3", щоб опублікувати решту.',
        "not_posted_refused_line": "Не опубліковано в !12: PR більше немає. GitLab відхилив коментар 2, тож Cleave не"
                                   " пробуватиме його знову: опублікуйте його на GitLab самі.\nВідповідайте"
                                   ' "post 3 no summary", щоб опублікувати решту.',
    },
}


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("name", sorted(GITLAB_POSTER_CASES))
def test_gitlab_texts_name_cleave_not_a_tool(name, language):
    """GitLab's poster is Cleave's own, not a repo's tool: its texts name Cleave, and a run that stopped says on
    what."""
    with telegram_language(language), forge_texts("GitLab"):
        assert GITLAB_POSTER_CASES[name]() == GITLAB_POSTER[language][name].format(url=URL)


def test_gitlab_reasons_name_no_tool():
    """The reasons a post's answer gives (English, translated like a model's text): no tool and no threads
    command on GitLab."""
    assert P._unseen_text(ENTRY, "reply", {}, True) == (
        "the tool reports no reply (a resolved thread's replies are not listed)")
    with forge_texts("GitLab"):
        assert P._unseen_text(ENTRY, "reply", {}, True) == (
            "Cleave posted no reply (a resolved thread's replies are not listed)")
