# tests/unit/test_tg_live.py
from __future__ import annotations
import asyncio
from integrations.base.notifier import Button
from orchestrator.reviewer.db import connect
from orchestrator.tg_live import linked
from tests.unit.live_rig import live_rig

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

async def test_a_message_that_is_gone_loses_its_row(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    tg.gone = {100}                                  # the edit raises RuntimeError("Message to edit not found")
    assert not await live.note("7", SUBJECT, "Approved") and live.row("7", SUBJECT) is None

async def test_a_note_for_a_family_skips_another_familys_row(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    assert not await live.note("7", SUBJECT, "Approved", family="run") and tg.edits == []
    assert await live.note("7", SUBJECT, "Approved", family="job")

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

async def test_a_row_that_cannot_be_read_is_no_row(tmp_path, caplog):
    live, tg, _ = live_rig(tmp_path)
    db = connect(tmp_path / "reviewer.db")
    db.execute("INSERT INTO live_messages VALUES ('7', ?, '2026-12-03T10:00:00+00:00', '{')", (SUBJECT,))
    assert live.row("7", SUBJECT) is None
    assert not await live.note("7", SUBJECT, "x") and tg.edits == []
    assert caplog.text.count("not read: JSONDecodeError") == 1      # logged once
    live.settle()
    assert db.execute("SELECT COUNT(*) FROM live_messages").fetchone()[0] == 0
