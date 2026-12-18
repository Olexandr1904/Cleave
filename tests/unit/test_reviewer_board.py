# tests/unit/test_reviewer_board.py
from __future__ import annotations
import json
from dataclasses import replace
from orchestrator.reviewer.board import TurnChange, build_board
from orchestrator.reviewer.models import BoardRow, BoardSnapshot, PRDetails, SnapshotPR, Turn

T0, T1 = "2026-11-20T10:00:00+00:00", "2026-11-20T10:05:00+00:00"

def snap(*prs, me="octo"):
    return BoardSnapshot(me, tuple(prs))

def spr(n, turns, author="octo-author"):
    return SnapshotPR(n, f"Fix {n} ACME-{n}", f"u{n}", author, False, False, tuple(turns), {})

def det(n, head="a" * 40, author="octo-author", assignees=(), requested=("octo",), files=14):
    return PRDetails(n, f"Fix {n} ACME-{n}", f"u{n}", author, "open", head, False, tuple(assignees),
                     tuple(requested), files, "t")

def test_roles_turns_and_fields():
    u = build_board(snap(spr(1, [Turn("octo", "review"), Turn("octo-author", "fix_checks")])),
                    {1: det(1)}, {1: False}, {}, T0)
    r = u.rows[1]
    assert r.roles == ["reviewer"] and r.my_turns == [{"action": "review", "threads": []}]
    assert r.other_turns == [{"login": "octo-author", "action": "fix_checks"}]
    assert (r.ticket_key, r.head_first_seen_at, r.last_change) == ("ACME-1", T0, T0)
    assert [(t.number, t.action) for t in u.new_turns] == [(1, "review")] and u.gone_turns == []

def test_membership_rules():
    s = snap(spr(1, []), spr(2, []), spr(3, []), spr(4, []), spr(5, [], author="octo"))
    d = {1: det(1, requested=()), 2: det(2, requested=(), assignees=("octo",)), 3: det(3, requested=()),
         4: det(4), 5: det(5, author="octo", requested=())}
    u = build_board(s, d, {1: False, 2: False, 3: True, 4: False, 5: False}, {}, T0)
    assert sorted(u.rows) == [1, 2, 3, 4, 5]
    assert (u.rows[1].roles, u.rows[2].roles, u.rows[3].roles, u.rows[5].roles) == (
        [], ["assignee"], ["reviewer"], ["author"])

def test_a_pr_i_am_not_on_is_kept_without_a_role():
    """The board shows every PR the snapshot lists (`status --all` lists every open one): one I have no role on
    keeps its turns, which are someone else's, and sends no turn line."""
    u = build_board(snap(spr(1, [Turn("octo-author", "finish_draft")])), {1: det(1, requested=())},
                    {1: False}, {}, T0)
    r = u.rows[1]
    assert (r.roles, r.my_turns, r.other_turns) == ([], [], [{"login": "octo-author", "action": "finish_draft"}])
    assert u.new_turns == [] and u.gone_turns == []

def test_closed_pr_dropped():
    u = build_board(snap(spr(1, [Turn("octo", "review")])), {}, {}, {}, T0)
    assert u.rows == {} and u.new_turns == []

def test_pr_closed_between_list_and_details_dropped():
    closed = replace(det(1), state="closed")
    u = build_board(snap(spr(1, [Turn("octo", "review")])), {1: closed}, {1: False}, {}, T0)
    assert u.rows == {} and u.new_turns == []

def test_head_first_seen_and_last_change():
    first = build_board(snap(spr(1, [Turn("octo", "review")])), {1: det(1)}, {1: False}, {}, T0).rows
    same = build_board(snap(spr(1, [Turn("octo", "review")])), {1: det(1)}, {1: False}, first, T1)
    assert (same.rows[1].head_first_seen_at, same.rows[1].last_change, same.new_turns) == (T0, T0, [])
    pushed = build_board(snap(spr(1, [Turn("octo", "review")])), {1: det(1, head="b" * 40)}, {1: False}, first, T1)
    assert (pushed.rows[1].head_first_seen_at, pushed.rows[1].last_change) == (T1, T1)

def test_gone_turns_include_dropped_prs():
    prev = build_board(snap(spr(1, [Turn("octo", "review")]), spr(2, [Turn("octo", "merge")], author="octo")),
                       {1: det(1), 2: det(2, author="octo", requested=())}, {}, {}, T0).rows
    u = build_board(snap(spr(1, [])), {1: det(1)}, {}, prev, T1)
    assert sorted((t.number, t.action) for t in u.gone_turns) == [(1, "review"), (2, "merge")]

def test_an_address_turn_carries_its_threads():
    u = build_board(snap(spr(7, [Turn("octo", "answer_threads", ("T1", "T2"))], author="octo")),
                    {7: det(7, author="octo", requested=())}, {}, {}, T0)
    assert u.new_turns[0].threads == ("T1", "T2")

def test_repeated_action_is_one_turn_change():
    # One address_review turn per reviewer who requested changes: one change, first turn's threads.
    turns = [Turn("octo", "address_review", ("T1",), "rev-a"),
             Turn("octo", "address_review", ("T2",), "rev-b")]
    d = {1: det(1, author="octo", requested=())}
    first = build_board(snap(spr(1, turns, author="octo")), d, {}, {}, T0)
    assert first.new_turns == [TurnChange(1, "address_review", ("T1",))]
    gone = build_board(snap(spr(1, [], author="octo")), d, {}, first.rows, T1)
    assert gone.gone_turns == [TurnChange(1, "address_review", ("T1",))]

def test_existing_row_gains_a_turn():
    first = build_board(snap(spr(1, [Turn("octo", "review")])), {1: det(1)}, {1: False}, {}, T0).rows
    u = build_board(snap(spr(1, [Turn("octo", "review"), Turn("octo", "merge")])), {1: det(1)}, {1: False},
                    first, T1)
    assert u.new_turns == [TurnChange(1, "merge", ())] and u.gone_turns == []

def test_thread_turns_change_moves_with_my_thread_turns_only():
    """When the operator's own thread turns last changed (/code-review C6): another reviewer's turn, a role, the
    head or a turn of mine without threads leave it; a thread turn of mine that goes, or comes back the same,
    moves it."""
    T2, T3 = "2026-11-20T10:10:00+00:00", "2026-11-20T10:15:00+00:00"
    mine = [Turn("octo", "recheck", ("T1",))]
    first = build_board(snap(spr(1, mine)), {1: det(1)}, {1: False}, {}, T0).rows
    assert first[1].thread_turns_change == T0
    others = build_board(snap(spr(1, [*mine, Turn("octo-2", "review"), Turn("octo", "merge")])),
                         {1: det(1, head="b" * 40, assignees=("octo",))}, {1: False}, first, T1).rows
    assert (others[1].last_change, others[1].thread_turns_change) == (T1, T0)
    gone = build_board(snap(spr(1, [])), {1: det(1)}, {1: False}, others, T2).rows
    back = build_board(snap(spr(1, mine)), {1: det(1)}, {1: False}, gone, T3).rows
    assert (gone[1].thread_turns_change, back[1].thread_turns_change) == (T2, T3)
    # A row stored before the field existed starts from its last change.
    old = {1: replace(first[1], thread_turns_change="", last_change=T1)}
    assert build_board(snap(spr(1, mine)), {1: det(1)}, {1: False}, old, T2).rows[1].thread_turns_change == T1


def test_my_turns_change_on_same_head_moves_last_change_only():
    first = build_board(snap(spr(1, [Turn("octo", "answer_threads", ("T1",))])), {1: det(1)}, {1: False},
                        {}, T0).rows
    u = build_board(snap(spr(1, [Turn("octo", "answer_threads", ("T1", "T2"))])), {1: det(1)}, {1: False},
                    first, T1)
    assert (u.rows[1].last_change, u.rows[1].head_first_seen_at) == (T1, T0)


def test_my_request_review_turn_keeps_its_reviewer():
    """The status command names the reviewer who asked for changes: Re-request asks that one again. Only a
    request_review turn keeps it (an address_review turn's rows stay as stored)."""
    turns = [Turn("octo", "request_review", (), "rev-a"), Turn("octo", "request_review"),
             Turn("octo", "address_review", (), "rev-b")]
    u = build_board(snap(spr(1, turns, author="octo")), {1: det(1, author="octo", requested=())}, {}, {}, T0)
    assert u.rows[1].my_turns == [{"action": "request_review", "threads": [], "reviewer": "rev-a"},
                                  {"action": "request_review", "threads": []},
                                  {"action": "address_review", "threads": []}]


def test_board_row_avatars_from_snapshot():
    """A GitLab snapshot carries each person's avatar (extra["avatars"]): the row keeps them, and they move no
    last_change. A snapshot without them (GitHub's tool) and a row stored before the field give none."""
    avatars = {"octo-author": "https://gitlab.example.com/uploads/a.png"}
    pr = replace(spr(1, [Turn("octo", "review")]), extra={"avatars": avatars})
    first = build_board(snap(pr), {1: det(1)}, {1: False}, {}, T0).rows
    assert first[1].avatars == avatars
    moved = {"octo-author": "https://gitlab.example.com/uploads/b.png"}
    u = build_board(snap(replace(pr, extra={"avatars": moved})), {1: det(1)}, {1: False}, first, T1)
    assert (u.rows[1].avatars, u.rows[1].last_change) == (moved, T0)
    assert build_board(snap(spr(1, [])), {1: det(1)}, {1: False}, {}, T0).rows[1].avatars == {}
    odd = replace(pr, extra={"avatars": {"octo-author": 7, "x": "https://a/b.png"}})   # a tool's odd field
    assert build_board(snap(odd), {1: det(1)}, {1: False}, {}, T0).rows[1].avatars == {"x": "https://a/b.png"}
    assert build_board(snap(replace(pr, extra={"avatars": ["x"]})), {1: det(1)}, {1: False}, {}, T0
                       ).rows[1].avatars == {}
    stored = json.loads(first[1].to_json())
    del stored["avatars"]
    assert BoardRow.from_json(json.dumps(stored)).avatars == {}
