# tests/unit/test_tg_live.py
from __future__ import annotations
import asyncio
import sqlite3
from integrations.base.notifier import Button
from orchestrator.reviewer.db import connect
from orchestrator.tg_live import LiveStore, linked
from tests.unit.live_rig import T0, live_rig

SUBJECT = "acme/app#12"

async def test_adopt_then_note_edits_the_last_part(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    assert await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], [Button("Push", "rv_push:j1")], owner="job:j1")
    assert tg.edits == []                                   # no footer yet: nothing to edit
    assert await live.note("7", SUBJECT, "Approved")
    assert tg.edits == [(101, "b\n\n— 12:22 Approved", {"buttons": [Button("Push", "rv_push:j1")], "links": []})]

async def test_a_new_message_replaces_the_old_and_keeps_the_log(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], None, owner="job:j1")
    await live.note("7", SUBJECT, "Approved")
    await live.adopt("7", SUBJECT, [200], ["new"], None, owner="job:j2")
    assert tg.deleted == [100, 101]
    assert tg.edits[-1][:2] == (200, "new\n\n— 12:22 Approved")

async def test_a_part_too_old_to_delete_is_edited(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    tg.fail_delete = {100}
    await live.adopt("7", SUBJECT, [100], ["old"], [Button("Push", "rv_push:j1")], owner="job:j1")
    assert await live.adopt("7", SUBJECT, [200], ["new"], None, owner="job:j2")
    assert tg.edits == [(100, "Moved: the newest message about this is below.", {"buttons": None, "links": []})]
    assert live.row("7", SUBJECT).message_ids == [200]

async def test_another_family_never_replaces_a_message_with_buttons(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["ask"], [Button("Approve", "sk_ok:r1")], owner="run:r1")
    assert not await live.adopt("7", SUBJECT, [200], ["card"], None, owner="job:j1")
    assert tg.deleted == [] and live.row("7", SUBJECT).owner == "run:r1"
    await live.set_buttons("7", SUBJECT, "run:r1", None)
    assert await live.adopt("7", SUBJECT, [200], ["card"], None, owner="job:j1")     # no buttons left: replaced

async def test_replaces_takes_the_other_subjects_log(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", "acme/app:ACME-512", [100], ["ask"], None, owner="run:r1")
    await live.note("7", "acme/app:ACME-512", "Approved")
    await live.adopt("7", SUBJECT, [200], ["pr"], None, owner="run:r1", replaces=["acme/app:ACME-512"])
    assert tg.deleted == [100] and live.row("7", "acme/app:ACME-512") is None
    assert tg.edits[-1][:2] == (200, "pr\n\n— 12:22 Approved")

async def test_a_press_is_one_entry(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    press = await live.begin("7", SUBJECT, "push and post")
    assert tg.edits[-1][1] == "card\n\n— 12:22 push and post → ⏳"
    await press.add(linked("pushed 0f1e2d3c4", [("0f1e2d3c4", "https://example.test/c")]))
    assert tg.edits[-1][1] == "card\n\n— 12:22 push and post → pushed 0f1e2d3c4 · ⏳"
    assert tg.edits[-1][2]["links"] == [(37, 9, "https://example.test/c")]
    await press.add("replies 1 2 posted")
    await press.end(); await press.end()
    assert tg.edits[-1][1] == "card\n\n— 12:22 push and post → pushed 0f1e2d3c4 · replies 1 2 posted"

async def test_two_presses_overlap(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    one, two = await live.begin("7", SUBJECT, "push"), await live.begin("7", SUBJECT, "diff")
    await asyncio.gather(one.add("pushed abc"), two.add("shown"), one.end(), two.end())
    assert tg.edits[-1][1] == "card\n\n— 12:22 push → pushed abc\n— 12:22 diff → shown"

async def test_a_press_follows_the_message_that_replaced_it(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    press = await live.begin("7", SUBJECT, "push")
    await live.adopt("7", SUBJECT, [200], ["next"], None, owner="job:j2")
    await press.add("pushed abc"); await press.end()
    assert tg.edits[-1][:2] == (200, "next\n\n— 12:22 push → pushed abc")

async def test_the_log_keeps_five_entries(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    for n in range(7):
        await live.note("7", SUBJECT, f"n{n}")
    assert [e.label.text for e in live.row("7", SUBJECT).log] == ["n2", "n3", "n4", "n5", "n6"]

async def test_buttons_and_collapse_are_the_owners(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], [Button("Push", "rv_push:j1")], owner="job:j1",
                     short="title\nhttps://example.test/pr")
    assert not await live.set_buttons("7", SUBJECT, "job:other", None)
    assert not await live.collapse("7", SUBJECT, "job:other")
    assert await live.set_buttons("7", SUBJECT, "job:j1", [Button("Diff", "rv_diff:j1")])
    assert await live.collapse("7", SUBJECT, "job:j1")
    assert tg.deleted == [100]
    assert tg.edits[-1] == (101, "title\nhttps://example.test/pr", {"buttons": [Button("Diff", "rv_diff:j1")], "links": []})
    assert not await live.collapse("7", SUBJECT, "job:j1")           # already collapsed

async def test_nothing_raises_and_no_error_text_is_logged(tmp_path, caplog):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    tg.fail_edit = {100}
    assert not await live.note("7", SUBJECT, "Approved")             # not shown: the caller sends a message
    assert live.row("7", SUBJECT).log[0].label.text == "Approved"    # the row holds it for the next edit
    assert "token 123" not in caplog.text and "RuntimeError" in caplog.text
    assert await live.begin("7", SUBJECT, "push") is None and len(live.row("7", SUBJECT).log) == 1

async def test_a_note_the_message_cannot_show_whole_is_not_shown(tmp_path):
    live, _, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["x" * 3900], None, owner="job:j1")
    assert not await live.note("7", SUBJECT, "y" * 200)              # cut: the caller sends it
    assert live.row("7", SUBJECT).log[-1].label.text == "y" * 200    # held for a later edit
    assert await live.note("7", SUBJECT, "short")

async def test_a_piece_the_message_cannot_show_whole_is_not_shown(tmp_path):
    live, _, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["x" * 3900], None, owner="job:j1")
    press = await live.begin("7", SUBJECT, "push")
    assert not await press.add("y" * 200)
    assert live.row("7", SUBJECT).log[-1].pieces[-1].text == "y" * 200
    other = await live.begin("7", SUBJECT, "post")
    assert await live.note("7", SUBJECT, "z" * 150)
    assert not await other.add("w" * 40)          # its entry, older than the note, is left out

async def test_a_press_the_message_cannot_show_whole_is_taken_back_out(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["x" * 3900], None, owner="job:j1")
    await live.turn("7", SUBJECT, "y" * 190, "line", sender(tg))
    assert await live.begin("7", SUBJECT, "push") is None
    assert live.row("7", SUBJECT).log == []
    assert tg.edits[-1][1] == "x" * 3900 + "\n\n→ " + "y" * 190     # shown again without it

async def test_a_message_that_is_gone_loses_its_row(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    tg.gone = {100}                                  # the edit raises RuntimeError("Message to edit not found")
    assert not await live.note("7", SUBJECT, "Approved") and live.row("7", SUBJECT) is None

async def test_only_a_message_telegram_cannot_find_loses_its_row(tmp_path):
    """"chat not found" says nothing of the message: it is still there."""
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    tg.edit_errors = {100: "Bad Request: chat not found"}
    assert not await live.note("7", SUBJECT, "Approved") and live.row("7", SUBJECT) is not None
    tg.edit_errors = {100: "Bad Request: message to edit not found"}
    assert not await live.note("7", SUBJECT, "Approved") and live.row("7", SUBJECT) is None

async def test_a_replaces_row_that_waits_is_left_alone(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", "acme/app#12", [100], ["ask"], [Button("Approve", "sk_ok:r1")], owner="run:r1")
    assert await live.adopt("7", "acme/app#12/address", [200], ["card"], None, owner="job:j1", replaces=["acme/app#12"])
    assert tg.deleted == [] and live.row("7", "acme/app#12").owner == "run:r1"

async def test_a_pending_entry_is_never_cut(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    press = await live.begin("7", SUBJECT, "push")
    for n in range(6):
        await live.note("7", SUBJECT, f"n{n}")
    assert await press.add("pushed abc")
    assert [e.label.text for e in live.row("7", SUBJECT).log] == ["push", "n2", "n3", "n4", "n5"]

async def test_without_a_row_nothing_is_done(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    assert await live.begin("7", SUBJECT, "push") is None
    assert not await live.note("7", SUBJECT, "x") and tg.edits == []

async def test_settle_drops_the_pending_marks(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    await live.begin("7", SUBJECT, "push")
    live.settle()
    assert live.row("7", SUBJECT).log[0].pending is False
    clock.advance(days=31); live.settle()
    assert live.row("7", SUBJECT) is None

async def test_settle_keeps_an_old_row_with_buttons(tmp_path):
    """Its buttons still act: the row is what keeps them right."""
    live, _, clock = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], [Button("Push", "rv_push:j1")], owner="job:j1")
    await live.adopt("7", "acme/app#13", [200], ["card"], None, owner="job:j2")
    clock.advance(days=31); live.settle()
    assert live.row("7", SUBJECT) is not None and live.row("7", "acme/app#13") is None

async def test_a_row_that_cannot_be_read_is_no_row(tmp_path, caplog):
    live, tg, _ = live_rig(tmp_path)
    db = connect(tmp_path / "reviewer.db")
    db.execute("INSERT INTO live_messages VALUES ('7', ?, '2026-12-03T10:00:00+00:00', '{')", (SUBJECT,))
    assert live.row("7", SUBJECT) is None
    assert not await live.note("7", SUBJECT, "x") and tg.edits == []
    assert caplog.text.count("not read: JSONDecodeError") == 1      # logged once
    live.settle()
    assert db.execute("SELECT COUNT(*) FROM live_messages").fetchone()[0] == 0

def sender(tg, chat="7"):
    async def send(text):
        return await tg.send_message(chat, text)
    return send

async def test_a_turn_without_a_message_is_a_line_and_never_repeats(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.turn("7", SUBJECT, "your turn — merge", "[acme/app] #12: your turn — merge · u",
                    sender(tg))
    await live.turn("7", SUBJECT, "your turn — resolve_conflicts",
                    "[acme/app] #12: your turn — resolve_conflicts · u", sender(tg))
    assert [text for _, text, _ in tg.sent] == ["[acme/app] #12: your turn — merge · u",
                                                "[acme/app] #12: your turn — resolve_conflicts · u"]
    assert tg.deleted == [1001] and live.row("7", SUBJECT).owner == "line"

async def test_a_turn_on_a_fresh_message_is_a_silent_edit(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    live.on_move("job", lambda *a: None)
    await live.adopt("7", SUBJECT, [100], ["card"], [Button("Diff", "rv_diff:j1")], owner="job:j1")
    clock.advance(minutes=9)
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    assert tg.sent == [] and tg.edits[-1][:2] == (100, "card\n\n→ your turn — merge")

async def test_a_turn_on_a_stale_message_moves_it(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    moved = []
    live.on_move("job", lambda *a: moved.append(a))
    await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], [Button("Diff", "rv_diff:j1")],
                     owner="job:j1")
    clock.advance(minutes=11)
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    assert [(text, kw.get("buttons")) for _, text, kw in tg.sent] == [
        ("a", None), ("b\n\n→ your turn — merge", [Button("Diff", "rv_diff:j1")])]
    assert moved == [("7", "job:j1", [100, 101], [1001, 1002])] and tg.deleted == [100, 101]
    assert live.row("7", SUBJECT).message_ids == [1001, 1002]

async def test_a_move_whose_send_fails_edits_in_place(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    live.on_move("job", lambda *a: None)
    await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], None, owner="job:j1")
    clock.advance(minutes=11)
    tg.fail_send = {"b\n\n→ your turn — merge"}
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    assert tg.deleted == [1001]                              # the part that did go out
    assert live.row("7", SUBJECT).message_ids == [100, 101] and tg.edits[-1][0] == 101

async def test_a_move_whose_handler_raises_edits_in_place(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    def boom(*a): raise RuntimeError("x")
    live.on_move("job", boom)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    clock.advance(minutes=11)
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    assert tg.deleted == [1001] and live.row("7", SUBJECT).message_ids == [100]
    assert tg.edits[-1][:2] == (100, "card\n\n→ your turn — merge")
    assert live.row("7", SUBJECT).touched_at == T0.isoformat()  # not moved: not touched

async def test_a_message_that_replaces_a_line_shows_its_turn(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.turn("7", SUBJECT, "your turn — merge", "[acme/app] #12: your turn — merge · u",
                    sender(tg))
    await live.adopt("7", "acme/app#12/address", [200], ["card"], None, owner="job:j1",
                     replaces=[SUBJECT])
    assert tg.deleted == [1001] and tg.edits[-1][:2] == (200, "card\n\n→ your turn — merge")

async def test_a_quiet_turn_sends_nothing(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    assert not await live.turn("7", SUBJECT, "s", "line", sender(tg), quiet=True) and tg.sent == []
    await live.turn("7", SUBJECT, "a · b", "line a\nline b", sender(tg))
    await live.turn("7", SUBJECT, "b", "line b", sender(tg), quiet=True)
    assert len(tg.sent) == 1 and tg.edits[-1][:2] == (1001, "line b")
    live.on_move("job", lambda *a: None)
    await live.adopt("7", "acme/app#13", [100], ["card"], None, owner="job:j1")
    clock.advance(hours=3)
    await live.turn("7", "acme/app#13", "b", "line b", sender(tg), quiet=True)
    assert len(tg.sent) == 1 and tg.edits[-1][:2] == (100, "card\n\n→ b")

async def test_a_closed_message_gets_no_buttons_back(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], [Button("Push", "rv_push:j1")], owner="job:j1")
    await live.close("7", SUBJECT, "the PR is no longer on the board")
    assert not await live.set_buttons("7", SUBJECT, "job:j1", [Button("Diff", "rv_diff:j1")])
    assert live.row("7", SUBJECT).buttons == []

async def test_a_line_that_cannot_be_deleted_is_left_as_it_is(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.turn("7", SUBJECT, "s", "line", sender(tg))
    tg.fail_delete = {1001}
    assert await live.clear_turn("7", SUBJECT) and tg.edits == [] and live.row("7", SUBJECT) is None

async def test_a_family_without_a_handler_is_edited_in_place(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="run:r1")
    clock.advance(hours=3)
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    assert tg.sent == [] and tg.edits[-1][0] == 100

async def test_clear_turn(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.turn("7", SUBJECT, "s", "line", sender(tg))
    assert await live.clear_turn("7", SUBJECT) and tg.deleted == [1001]
    assert live.row("7", SUBJECT) is None
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    assert not await live.clear_turn("7", SUBJECT)           # no state to clear
    await live.turn("7", SUBJECT, "s", "line", sender(tg))
    assert await live.clear_turn("7", SUBJECT) and tg.edits[-1][:2] == (100, "card")

async def test_close(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], [Button("Push", "rv_push:j1")],
                     owner="job:j1", short="title")
    assert await live.close("7", SUBJECT, "the PR is no longer on the board")
    assert tg.deleted == [100]
    assert tg.edits[-1] == (101, "title\n\n→ the PR is no longer on the board",
                            {"buttons": None, "links": []})
    assert live.row("7", SUBJECT) is not None                # kept: its last state

async def test_a_poll_line_replaces_the_last(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.line("7", "acme/app!poll", "poll failed: a", sender(tg))
    await live.line("7", "acme/app!poll", "poll failed: b", sender(tg))
    assert tg.deleted == [1001]

async def test_a_note_is_never_cut_by_the_presses_that_run(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    for n in range(5):
        await live.begin("7", SUBJECT, f"p{n}")
    assert await live.note("7", SUBJECT, "Approved")
    assert live.row("7", SUBJECT).log[-1].label.text == "Approved"

async def test_an_adoption_merges_the_state_and_the_logs_it_takes_over(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.turn("7", SUBJECT, "your turn — merge", "[acme/app] #12: your turn — merge · u",
                    sender(tg))
    await live.adopt("7", "acme/app#12/review", [100], ["review"], None, owner="job:r1")
    await live.note("7", "acme/app#12/review", "APPROVE posted")
    assert await live.adopt("7", "acme/app#12/recheck", [200], ["recheck"], None, owner="job:c1",
                            replaces=[SUBJECT, "acme/app#12/review"])
    assert sorted(tg.deleted) == [100, 1001]
    assert tg.edits[-1][:2] == (200, "recheck\n\n→ your turn — merge\n— 12:22 APPROVE posted")

async def test_an_adoption_keeps_the_own_presses_and_ends_the_carried_ones(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    mine = await live.begin("7", SUBJECT, "push")
    clock.advance(minutes=1)
    await live.adopt("7", "acme/app#12/review", [300], ["review"], None, owner="job:r1")
    carried = await live.begin("7", "acme/app#12/review", "diff")
    await live.adopt("7", SUBJECT, [200], ["next"], None, owner="job:j2",
                     replaces=["acme/app#12/review"])
    assert await mine.add("pushed abc")
    assert tg.edits[-1][:2] == (200, "next\n\n— 12:22 push → pushed abc · ⏳\n— 12:22 diff")
    assert not await carried.add("shown")

async def test_an_adoption_puts_the_older_log_first(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    await live.adopt("7", "acme/app#12/review", [100], ["review"], None, owner="job:r1")
    await live.note("7", "acme/app#12/review", "one")
    clock.advance(minutes=1)
    await live.adopt("7", "acme/app#12/address", [101], ["address"], None, owner="job:a1")
    await live.note("7", "acme/app#12/address", "two")
    await live.adopt("7", "acme/app#12/findings", [200], ["findings"], None, owner="job:f1",
                     replaces=["acme/app#12/address", "acme/app#12/review"])
    row = live.row("7", "acme/app#12/findings")
    assert [e.label.text for e in row.log] == ["one", "two"]
    assert row.seq == max(e.id for e in row.log)

async def test_the_old_message_goes_even_when_the_new_one_cannot_show_the_log(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    await live.note("7", SUBJECT, "Approved")
    tg.fail_edit = {200}
    assert await live.adopt("7", SUBJECT, [200], ["next"], None, owner="job:j2")
    assert tg.deleted == [100]
    row = live.row("7", SUBJECT)                     # the log shows with the next edit that works
    assert row.message_ids == [200] and [e.label.text for e in row.log] == ["Approved"]

async def test_row_is_none_when_the_store_fails(tmp_path, caplog):
    live, tg, _ = live_rig(tmp_path)
    connect(tmp_path / "reviewer.db").execute("DROP TABLE live_messages")
    assert live.row("7", SUBJECT) is None and "OperationalError" in caplog.text

def fail_store(monkeypatch, name, *calls):
    """LiveStore.<name> raises sqlite3.OperationalError on the calls numbered in `calls` from now
    (1 is the next), or on every call when none is named."""
    real, count = getattr(LiveStore, name), [0]
    def flaky(self, *args):
        count[0] += 1
        if not calls or count[0] in calls:
            raise sqlite3.OperationalError("disk I/O error")
        return real(self, *args)
    monkeypatch.setattr(LiveStore, name, flaky)

async def test_a_move_whose_save_fails_is_undone_before_it_is_anchored(tmp_path, monkeypatch):
    live, tg, clock = live_rig(tmp_path)
    moved = []
    live.on_move("job", lambda *a: moved.append(a))
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    clock.advance(minutes=11)
    fail_store(monkeypatch, "save", 2)              # the turn's state is saved, the new ids are not
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    assert moved == [] and tg.deleted == [1001]
    assert live.row("7", SUBJECT).message_ids == [100]
    assert tg.edits[-1][:2] == (100, "card\n\n→ your turn — merge")

async def test_an_undone_part_that_cannot_be_deleted_loses_its_buttons(tmp_path, caplog):
    live, tg, clock = live_rig(tmp_path)
    def boom(*a): raise RuntimeError("x")
    live.on_move("job", boom)
    await live.adopt("7", SUBJECT, [100], ["card"], [Button("Diff", "rv_diff:j1")],
                     owner="job:j1")
    clock.advance(minutes=11)
    tg.fail_delete = {1001}
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    assert tg.buttons_set == [(1001, None)]
    assert [message_id for message_id, _, _ in tg.edits] == [100]      # no "Moved" text on 1001
    assert "acme/app#12: a part not deleted: RuntimeError" in caplog.text

async def test_a_line_is_not_sent_over_a_message_that_waits(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["ask"], [Button("Approve", "sk_ok:r1")], owner="run:r1")
    assert not await live.line("7", SUBJECT, "line", sender(tg)) and tg.sent == []

async def test_a_line_whose_send_fails_is_not_adopted(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    tg.fail_send = {"poll failed: a"}
    assert not await live.line("7", "acme/app!poll", "poll failed: a", sender(tg))
    assert live.row("7", "acme/app!poll") is None

async def test_an_adoption_takes_no_state_from_a_closed_row(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    await live.note("7", SUBJECT, "Approved")
    await live.close("7", SUBJECT, "the PR is no longer on the board")
    assert await live.adopt("7", SUBJECT, [200], ["next"], None, owner="job:j2")
    assert tg.edits[-1][:2] == (200, "next\n\n— 12:22 Approved")          # the log, no state

async def test_a_store_error_is_not_taken_for_no_row(tmp_path, monkeypatch):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["ask"], [Button("Approve", "sk_ok:r1")], owner="run:r1")
    fail_store(monkeypatch, "get")
    assert not await live.adopt("7", SUBJECT, [200], ["card"], None, owner="job:j1")
    assert not await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    monkeypatch.undo()
    assert tg.sent == [] and tg.deleted == [] and tg.edits == []
    assert live.row("7", SUBJECT).message_ids == [100]                  # nothing saved

async def test_a_moved_message_is_fresh(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    live.on_move("job", lambda *a: None)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    clock.advance(minutes=11)
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    clock.advance(minutes=9)
    await live.turn("7", SUBJECT, "your turn — fix", "line", sender(tg))
    assert len(tg.sent) == 1 and tg.edits[-1][:2] == (1001, "card\n\n→ your turn — fix")

async def test_close_of_a_line_of_a_message_without_short_and_of_nothing(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    assert not await live.close("7", SUBJECT, "gone")
    await live.turn("7", SUBJECT, "s", "line", sender(tg))
    assert await live.close("7", SUBJECT, "gone") and live.row("7", SUBJECT) is None
    assert tg.deleted == [1001] and tg.edits == []
    await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], None, owner="job:j1")
    assert await live.close("7", SUBJECT, "gone")
    assert tg.deleted == [1001] and tg.edits[-1][:2] == (101, "b\n\n→ gone")

async def test_close_with_a_family_leaves_another_familys_message(tmp_path):
    """The reviewer closes job messages only: a run's question on the PR keeps its buttons."""
    live, tg, _ = live_rig(tmp_path)
    ask = [Button("Approve", "sk_ok:r1"), Button("Drop", "sk_drop:r1")]
    await live.adopt("7", SUBJECT, [100], ["ask"], ask, owner="run:r1")
    assert not await live.close("7", SUBJECT, "gone", family="job")
    row = live.row("7", SUBJECT)
    assert (row.buttons, row.state, row.closed) == (ask, "", False) and tg.edits == []
    await live.adopt("7", SUBJECT + "/review", [101], ["card"], [Button("Push", "rv_push:j1")],
                     owner="job:j1")
    assert await live.close("7", SUBJECT + "/review", "gone", family="job")
    assert live.row("7", SUBJECT + "/review").closed
    await live.turn("7", "acme/app#13", "s", "line", sender(tg))
    assert await live.close("7", "acme/app#13", "gone", family="job")
    assert live.row("7", "acme/app#13") is None

async def test_set_buttons_with_ids_acts_only_on_that_message(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["ask"], [Button("Drop", "sk_drop:r1")], owner="run:r1")
    assert not await live.set_buttons("7", SUBJECT, "run:r1", None, ids=[99])
    assert live.row("7", SUBJECT).buttons == [Button("Drop", "sk_drop:r1")] and tg.edits == []
    assert await live.set_buttons("7", SUBJECT, "run:r1", None, ids=[100])
    assert live.row("7", SUBJECT).buttons == [] and tg.edits[-1][0] == 100

async def test_take_is_asked_about_the_replaces_rows_only(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", "acme/app#12/review", [100], ["review"], None, owner="job:r1")
    await live.adopt("7", "acme/app#12/address", [101], ["address"], None, owner="job:a1")
    asked = []
    def refuse(row):
        asked.append(row.subject)
        return False
    assert await live.adopt("7", "acme/app#12/address", [200], ["next"], None, owner="job:a2",
                            replaces=["acme/app#12/review"], take=refuse)
    assert asked == ["acme/app#12/review"]                   # never the own row
    assert tg.deleted == [101] and live.row("7", "acme/app#12/review").owner == "job:r1"
    await live.adopt("7", SUBJECT, [300], ["ask"], [Button("Approve", "sk_ok:r1")], owner="run:r1")
    assert await live.adopt("7", "acme/app#12/findings", [400], ["card"], None, owner="job:f1",
                            replaces=[SUBJECT, "acme/app#12/review"], take=lambda row: True)
    assert tg.deleted == [101, 100] and live.row("7", SUBJECT).owner == "run:r1"   # it waits

async def test_a_press_or_a_note_for_an_owner_skips_another_owners_row(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j2")
    assert await live.begin("7", SUBJECT, "push", owner="job:j1") is None
    assert not await live.note("7", SUBJECT, "x", owner="job:j1") and tg.edits == []
    assert await live.begin("7", SUBJECT, "push", owner="job:j2") is not None
    assert await live.note("7", SUBJECT, "x", owner="job:j2")

async def test_an_undone_move_is_cleaned_up_when_its_row_cannot_be_saved_back(tmp_path, monkeypatch,
                                                                              caplog):
    live, tg, clock = live_rig(tmp_path)
    def boom(*a): raise RuntimeError("x")
    live.on_move("job", boom)
    await live.adopt("7", SUBJECT, [100], ["card"], [Button("Diff", "rv_diff:j1")], owner="job:j1")
    clock.advance(minutes=11)
    fail_store(monkeypatch, "save", 3)              # the old ids are not saved back
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    assert tg.deleted == [1001] and tg.edits[-1][:2] == (100, "card\n\n→ your turn — merge")
    assert "OperationalError" in caplog.text and "disk I/O error" not in caplog.text
