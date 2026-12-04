# tests/unit/test_reviewer_chat.py
from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import datetime, timezone

import pytest

from integrations.base.notifier import Button
from orchestrator.reviewer.chat import ReviewerChat
from orchestrator.reviewer.db import connect
from orchestrator.reviewer.messages import short_message
from orchestrator.reviewer.models import Anchor, JobRun
from orchestrator.reviewer.store import ReviewerStore
from orchestrator.tg_i18n import model_text, telegram_language
from tests.unit.live_rig import FakeNotifier, live_rig

T0 = datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc)
CHAT_ID = "-1001"


class Notifier:
    """Returns the given message ids in turn; records each send's chat, text, buttons and reply target."""
    def __init__(self, *ids):
        self.ids, self.sent = list(ids), []

    async def send_message(self, chat_id, text, buttons=None, reply_to_message_id=None):
        self.sent.append((chat_id, text, buttons, reply_to_message_id))
        return self.ids.pop(0)


def store_at(tmp_path):
    return ReviewerStore(connect(tmp_path / "rv" / "reviewer.db"))


async def test_chat_send_anchors(tmp_path, monkeypatch, caplog):
    store = store_at(tmp_path)
    notifier = Notifier(501, 502)
    chat = ReviewerChat(notifier, CHAT_ID, store=store, now=lambda: T0)
    assert await chat.send("a", job_id="j1", reply_to=7) == 501
    assert store.anchor(CHAT_ID, 501) == Anchor("j1", "", 0)
    buttons = [Button("Yes", "rv:yes:c1"), Button("No", "rv:no:c1")]
    assert await chat.send("b", scope="acme/app", number=1712, buttons=buttons) == 502
    assert store.anchor(CHAT_ID, 502) == Anchor("", "acme/app", 1712)
    assert notifier.sent == [(CHAT_ID, "a", None, 7), (CHAT_ID, "b", buttons, None)]

    plain = Notifier(501)
    assert await ReviewerChat(plain, CHAT_ID).send("a", job_id="j1") == 501   # no store: no anchor
    assert plain.sent == [(CHAT_ID, "a", None, None)]

    def locked(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")
    failing = store_at(tmp_path / "other")
    monkeypatch.setattr(failing, "add_anchor", locked)
    chat = ReviewerChat(Notifier(501, 502), CHAT_ID, store=failing, now=lambda: T0, sleep=no_wait)
    await chat.send("a")
    with caplog.at_level(logging.WARNING, logger="orchestrator.reviewer.chat"):
        assert await chat.send("b", job_id="j1") == 502   # the message is out: the failed write does not raise
    assert "OperationalError" in caplog.text and "database is locked" not in caplog.text


async def no_wait(seconds):
    pass


async def test_a_failed_anchor_write_is_tried_again(tmp_path, monkeypatch, caplog):
    """The anchor write is tried 3 times, 0.2 s apart. When it still fails the message is out but unanchored: an
    ERROR names its ids and the exception class, and the job's run gets a note (/code-review C5)."""
    store = store_at(tmp_path)
    job = store.add_job("acme/app", 1712, "review", "a" * 40, "a" * 40, T0.isoformat())
    store.save_run(JobRun(job.id, notes=["earlier note"]))
    real, failures = store.add_anchor, []

    def flaky(*args, **kwargs):
        if failures:
            raise failures.pop()
        return real(*args, **kwargs)

    monkeypatch.setattr(store, "add_anchor", flaky)
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    chat = ReviewerChat(Notifier(501, 502, 503), CHAT_ID, store=store, now=lambda: T0, sleep=sleep)
    failures[:] = [sqlite3.OperationalError("database is locked")] * 2
    assert await chat.send("a", job_id=job.id) == 501
    assert store.anchor(CHAT_ID, 501) == Anchor(job.id, "", 0) and waits == [0.2, 0.2]

    failures[:] = [sqlite3.OperationalError("database is locked")] * 3
    with caplog.at_level(logging.WARNING, logger="orchestrator.reviewer.chat"):
        assert await chat.send("b", job_id=job.id) == 502
    assert store.anchor(CHAT_ID, 502) is None and waits == [0.2] * 4
    assert store.run(job.id).notes == ["earlier note",
                                       "message 502 is not registered; replies to it are not recognised"]
    [error] = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert "502" in error.getMessage() and job.id in error.getMessage() and "OperationalError" in error.getMessage()
    assert "database is locked" not in caplog.text

    # A message about a repo or a PR has no run: the ERROR alone.
    failures[:] = [sqlite3.OperationalError("database is locked")] * 3
    assert await chat.send("c", scope="acme/app", number=1712) == 503
    assert len(store.run(job.id).notes) == 2


# --- The job's message as the live message of its kind on the PR ---

LIVE_CHAT = "7"
SHORT = "title\ncounts\nhttps://example.test/pr/12"


def live_chat(tmp_path):
    """A ReviewerChat in chat 7 over the live layer's fake notifier (live_rig), its store on the
    layer's reviewer.db; the chat, the layer, the notifier and the store."""
    live, tg, _ = live_rig(tmp_path)
    store = ReviewerStore(connect(tmp_path / "reviewer.db"))
    return ReviewerChat(tg, LIVE_CHAT, store=store, now=lambda: T0, live=live), live, tg, store


def done_job(store, kind):
    """A done job of the kind on acme/app#12, with a run."""
    job = store.add_job("acme/app", 12, kind, "a" * 40, "a" * 40, T0.isoformat())
    store.set_job_state(job.id, "done", "", T0.isoformat())
    store.save_run(JobRun(job.id))
    return store.job(job.id)


async def test_card_adopts_under_the_jobs_subject(tmp_path):
    chat, live, _, store = live_chat(tmp_path)
    job = done_job(store, "address")
    await chat.card(job, [1001, 1002], ["a", "b"], [Button("Push", f"rv_push:{job.id}")], SHORT)
    row = live.row(LIVE_CHAT, "acme/app#12/address")
    assert (row.owner, row.message_ids, row.short) == (f"job:{job.id}", [1001, 1002], SHORT)
    assert row.buttons == [Button("Push", f"rv_push:{job.id}")]
    assert store.run(job.id).live is True and await chat.is_live(job)


async def test_a_card_never_replaces_another_kinds_message_that_waits(tmp_path):
    chat, _, tg, store = live_chat(tmp_path)
    review, recheck = done_job(store, "review"), done_job(store, "recheck")
    await chat.card(review, [1001], ["review"], [Button("Approve", f"rv_approve:{review.id}")], "")
    await chat.card(recheck, [1002], ["recheck"], [Button("Reply all", f"rv_post:{recheck.id}")],
                    "")
    assert tg.deleted == [] and await chat.is_live(review) and await chat.is_live(recheck)


async def test_a_card_replaces_another_kinds_message_with_nothing_to_press(tmp_path):
    chat, live, tg, store = live_chat(tmp_path)
    review, recheck = done_job(store, "review"), done_job(store, "recheck")
    await chat.card(review, [1001], ["review"], [], "")   # posted: no buttons
    await chat.note(review, "APPROVE posted")
    await chat.card(recheck, [1002], ["recheck"], [Button("Reply all", f"rv_post:{recheck.id}")],
                    "")
    assert tg.deleted == [1001]
    assert tg.edits[-1][:2] == (1002, "recheck\n\n— 12:22 APPROVE posted")
    assert live.row(LIVE_CHAT, "acme/app#12/review") is None and not await chat.is_live(review)

    # Diff alone is nothing to press either: a threads fix pushed with every reply posted.
    address, findings = done_job(store, "address"), done_job(store, "findings")
    await chat.card(address, [1003], ["address"], [Button("Diff", f"rv_diff:{address.id}")], "")
    await chat.card(findings, [1004], ["findings"], [Button("Push", f"rv_push:{findings.id}")], "")
    assert tg.deleted == [1001, 1003] and not await chat.is_live(address)
    assert await chat.is_live(findings) and await chat.is_live(recheck)   # its Reply all waits


async def test_what_a_card_replaces_is_decided_under_the_layers_lock(tmp_path):
    """Two cards wait for the lock: the re-check's must not take the review that came in between."""
    chat, live, tg, store = live_chat(tmp_path)
    j1, j2 = done_job(store, "review"), done_job(store, "review")
    recheck = done_job(store, "recheck")
    await chat.card(j1, [1001], ["posted"], [], "")   # a posted review: nothing to press
    async with live._lock:
        cards = [
            asyncio.create_task(chat.card(j2, [1002], ["review"],
                                          [Button("Approve", f"rv_approve:{j2.id}")], "")),
            asyncio.create_task(chat.card(recheck, [1003], ["recheck"],
                                          [Button("Reply all", f"rv_post:{recheck.id}")], "")),
        ]
        for _ in range(3):
            await asyncio.sleep(0)
    await asyncio.gather(*cards)
    assert tg.deleted == [1001] and live.row(LIVE_CHAT, "acme/app#12/review").message_ids == [1002]
    assert await chat.is_live(j2) and await chat.is_live(recheck)


async def test_a_card_replaces_the_prs_own_message_and_an_older_job_of_its_kind(tmp_path):
    chat, live, tg, store = live_chat(tmp_path)
    j1, j2 = done_job(store, "address"), done_job(store, "address")

    async def send(text):
        return await tg.send_message(LIVE_CHAT, text)

    await live.turn(LIVE_CHAT, "acme/app#12", "your turn — merge", "#12: merge", send)
    await chat.card(j1, [1002], ["one"], [Button("Push", f"rv_push:{j1.id}")], "")
    assert tg.deleted == [1001] and tg.edits[-1][:2] == (1002, "one\n\n→ your turn — merge")
    await chat.card(j2, [1003], ["two"], [Button("Push", f"rv_push:{j2.id}")], "")
    assert tg.deleted == [1001, 1002]
    assert tg.edits[-1][:2] == (1003, "two\n\n→ your turn — merge")
    assert live.row(LIVE_CHAT, "acme/app#12") is None
    assert await chat.is_live(j2) and not await chat.is_live(j1)
    assert store.run(j1.id).live and store.run(j2.id).live


async def test_an_edit_keeps_the_keyboard_as_last_set(tmp_path):
    chat, _, tg, store = live_chat(tmp_path)
    job = done_job(store, "address")
    diff = Button("Diff", f"rv_diff:{job.id}")
    await chat.card(job, [1001], ["threads"], [Button("Push", f"rv_push:{job.id}"), diff], "")
    await chat.set_buttons(job, 1001, [diff])
    await chat.note(job, "🖥 Dashboard: push — done")
    assert tg.edits[-1][2]["buttons"] == [diff] and tg.buttons_set == []


async def test_a_press_goes_into_the_jobs_own_message(tmp_path):
    chat, _, tg, store = live_chat(tmp_path)
    job = done_job(store, "address")
    await chat.card(job, [1001], ["threads"], [Button("Push", f"rv_push:{job.id}")], "")
    press = await chat.press(job, "push")
    assert press is not None and tg.edits[-1][:2] == (1001, "threads\n\n— 12:22 push → ⏳")
    await press.add("pushed 5a6b7c8d9")
    await press.end()
    assert tg.edits[-1][:2] == (1001, "threads\n\n— 12:22 push → pushed 5a6b7c8d9")


async def test_set_buttons_of_a_job_never_adopted_goes_to_the_message(tmp_path):
    chat, _, tg, store = live_chat(tmp_path)
    job = done_job(store, "address")
    await chat.set_buttons(job, 555, None)
    assert tg.buttons_set == [(555, None)]


async def test_set_buttons_of_an_adopted_message_whose_row_is_gone_does_nothing(tmp_path):
    """A row with buttons is never pruned: one gone went with its message (deleted, or replaced
    by another kind's card), which must not get buttons back."""
    chat, live, tg, store = live_chat(tmp_path)
    job = done_job(store, "address")
    await chat.card(job, [1001], ["threads"], [Button("Push", f"rv_push:{job.id}")], "")
    live._store.delete(LIVE_CHAT, "acme/app#12/address")
    await chat.set_buttons(job, 1001, [Button("Diff", f"rv_diff:{job.id}")])
    assert tg.buttons_set == []


async def test_an_old_card_with_buttons_survives_settle_and_takes_its_buttons(tmp_path):
    chat, live, tg, store, clock = clocked_chat(tmp_path)
    job = done_job(store, "address")
    await chat.card(job, [1001], ["threads"], [Button("Push", f"rv_push:{job.id}")], "")
    clock.advance(days=31)
    live.settle()
    await chat.set_buttons(job, 1001, [Button("Diff", f"rv_diff:{job.id}")])
    assert tg.buttons_set == []                                   # through the layer
    assert tg.edits[-1][2]["buttons"] == [Button("Diff", f"rv_diff:{job.id}")]


async def test_set_buttons_of_a_retired_message_does_nothing(tmp_path):
    chat, _, tg, store = live_chat(tmp_path)
    j1, j2 = done_job(store, "address"), done_job(store, "address")
    await chat.card(j1, [1001], ["one"], [Button("Push", f"rv_push:{j1.id}")], "")
    await chat.card(j2, [1002], ["two"], None, "")   # the same kind: j1's message is retired
    await chat.set_buttons(j1, 1001, [Button("Push", f"rv_push:{j1.id}")])
    assert tg.buttons_set == [] and not await chat.is_live(j1) and not await chat.note(j1, "x")
    assert await chat.press(j1, "push") is None
    await chat.collapse(j1)   # another owner's message: nothing
    assert tg.deleted == [1001] and tg.edits == []


async def test_without_a_live_layer_the_message_is_as_today(tmp_path):
    tg, store = FakeNotifier(), store_at(tmp_path)
    chat = ReviewerChat(tg, LIVE_CHAT, store=store, now=lambda: T0)
    job = done_job(store, "address")
    await chat.card(job, [1001], ["threads"], [Button("Push", f"rv_push:{job.id}")], SHORT)
    await chat.collapse(job)
    assert not await chat.is_live(job) and not await chat.note(job, "x")
    assert await chat.press(job, "push") is None
    await chat.set_buttons(job, 1001, [])
    assert tg.buttons_set == [(1001, [])] and tg.edits == tg.deleted == []
    assert not store.run(job.id).live


async def test_moved_anchors_the_new_ids_and_keeps_them_on_the_run(tmp_path):
    chat, _, _, store = live_chat(tmp_path)
    job = done_job(store, "address")
    chat.moved(LIVE_CHAT, f"job:{job.id}", [1001], [2001, 2002])
    assert store.run(job.id).message_ids == [2001, 2002]
    assert store.anchor(LIVE_CHAT, 2001).job_id == store.anchor(LIVE_CHAT, 2002).job_id == job.id
    with pytest.raises(LookupError):   # the layer then undoes the move
        chat.moved(LIVE_CHAT, "job:gone", [1003], [2003])
    assert store.anchor(LIVE_CHAT, 2003) is None


# --- The PR's turns, and the repo's poll lines ---

MERGE_LINE = "[acme/app] #12: your turn — merge · u12"


def clocked_chat(tmp_path):
    """live_chat with the layer's clock as well."""
    live, tg, clock = live_rig(tmp_path)
    store = ReviewerStore(connect(tmp_path / "reviewer.db"))
    chat = ReviewerChat(tg, LIVE_CHAT, store=store, now=lambda: T0, live=live)
    return chat, live, tg, store, clock


async def test_a_turn_edits_the_prs_live_job_message_and_sends_nothing(tmp_path):
    chat, _, tg, store = live_chat(tmp_path)
    job = done_job(store, "address")
    await chat.card(job, [1001], ["threads"], [Button("Push", f"rv_push:{job.id}")], "")
    await chat.turn("acme/app", 12, "your turn — merge", MERGE_LINE)
    assert tg.sent == [] and tg.edits[-1][:2] == (1001, "threads\n\n→ your turn — merge")


async def test_a_turn_goes_to_the_newest_job_message_and_leaves_the_other_without_one(tmp_path):
    chat, live, tg, store, clock = clocked_chat(tmp_path)
    review, address = done_job(store, "review"), done_job(store, "address")
    await chat.card(review, [1001], ["review"], [Button("Approve", f"rv_approve:{review.id}")], "")
    await chat.turn("acme/app", 12, "your turn — merge", MERGE_LINE)
    assert live.row(LIVE_CHAT, "acme/app#12/review").state == "your turn — merge"
    clock.advance(minutes=1)
    await chat.card(address, [1002], ["threads"], [Button("Push", f"rv_push:{address.id}")], "")
    await chat.turn("acme/app", 12, "your turn — merge · your turn — resolve_conflicts",
                    MERGE_LINE + "\n[acme/app] #12: your turn — resolve_conflicts · u12")
    assert live.row(LIVE_CHAT, "acme/app#12/address").state == (
        "your turn — merge · your turn — resolve_conflicts")
    assert live.row(LIVE_CHAT, "acme/app#12/review").state == ""
    assert [edit[:2] for edit in tg.edits[-2:]] == [
        (1001, "review"),
        (1002, "threads\n\n→ your turn — merge · your turn — resolve_conflicts")]
    assert tg.sent == []


async def test_a_turn_never_moves_a_superseded_jobs_message(tmp_path):
    """Its Push no longer acts: sent again at the bottom it would ask for a dead press."""
    chat, live, tg, store, clock = clocked_chat(tmp_path)
    job = done_job(store, "address")
    await chat.card(job, [1001], ["threads"], [Button("Push", f"rv_push:{job.id}")], "")
    store.set_job_state(job.id, "superseded", "", T0.isoformat())
    clock.advance(minutes=11)
    await chat.turn("acme/app", 12, "your turn — merge", MERGE_LINE)
    assert [text for _, text, _ in tg.sent] == [MERGE_LINE]
    assert live.row(LIVE_CHAT, "acme/app#12").owner == "line"
    assert live.row(LIVE_CHAT, "acme/app#12/address").message_ids == [1001]


async def test_a_turn_never_goes_with_a_message_another_card_takes_over(tmp_path):
    """The turn is started while the layer's lock is held and a card of another kind waits for it
    too: the card takes the posted review over, and the turn is still shown somewhere."""
    chat, live, tg, store = live_chat(tmp_path)
    review, recheck = done_job(store, "review"), done_job(store, "recheck")
    await chat.card(review, [901], ["posted"], [], "")   # nothing to press: any card takes it
    async with live._lock:
        turn = asyncio.create_task(chat.turn("acme/app", 12, "your turn — merge", MERGE_LINE))
        for _ in range(3):
            await asyncio.sleep(0)
        card = asyncio.create_task(chat.card(recheck, [902], ["recheck"],
                                             [Button("Reply all", f"rv_post:{recheck.id}")], ""))
        for _ in range(3):
            await asyncio.sleep(0)
    await asyncio.gather(turn, card)
    states = [row.state for kind in ("", "/review", "/recheck")
              if (row := live.row(LIVE_CHAT, "acme/app#12" + kind)) is not None
              and row.family != "line"]
    assert "your turn — merge" in states or MERGE_LINE in [text for _, text, _ in tg.sent]


async def test_a_turn_without_a_message_is_a_line_that_a_job_message_takes_over(tmp_path):
    chat, _, tg, store = live_chat(tmp_path)
    await chat.turn("acme/app", 12, "your turn — merge", MERGE_LINE)
    assert [text for _, text, _ in tg.sent] == [MERGE_LINE]
    assert store.anchor(LIVE_CHAT, 1001) == Anchor("", "acme/app", 0)   # the repo's, as today
    job = done_job(store, "address")
    await chat.card(job, [1002], ["threads"], [Button("Push", f"rv_push:{job.id}")], "")
    assert tg.deleted == [1001] and tg.edits[-1][:2] == (1002, "threads\n\n→ your turn — merge")


async def test_clear_turn_and_close_reach_every_message_of_the_pr(tmp_path):
    chat, live, tg, store = live_chat(tmp_path)
    job = done_job(store, "address")
    await chat.card(job, [1001], ["threads"], [Button("Push", f"rv_push:{job.id}")], SHORT)
    await chat.turn("acme/app", 12, "your turn — merge", MERGE_LINE)
    await chat.clear_turn("acme/app", 12)
    assert tg.edits[-1][:2] == (1001, "threads")
    await chat.close("acme/app", 12, "the PR is no longer on the board")
    row = live.row(LIVE_CHAT, "acme/app#12/address")
    assert row.closed and row.buttons == [] and row.state == "the PR is no longer on the board"
    assert tg.edits[-1][:2] == (1001, SHORT + "\n\n→ the PR is no longer on the board")


async def test_close_leaves_a_runs_question_on_the_pr_as_it_is(tmp_path):
    """A run parked with buttons after its PR was found still takes its Approve and Drop."""
    chat, live, tg, _ = live_chat(tmp_path)
    ask = [Button("Approve", "sk_ok:r1"), Button("Drop", "sk_drop:r1")]
    await live.adopt(LIVE_CHAT, "acme/app#12", [900], ["question"], ask, owner="run:r1")
    await chat.close("acme/app", 12, "the PR is no longer on the board")
    row = live.row(LIVE_CHAT, "acme/app#12")
    assert (row.buttons, row.parts, row.state, row.closed) == (ask, ["question"], "", False)
    assert tg.edits == tg.deleted == []


async def test_close_takes_the_turn_off_a_runs_message(tmp_path):
    """No turn stands on a PR that left the board: a run's message does not keep "merge"."""
    chat, live, tg, _ = live_chat(tmp_path)
    ask = [Button("Drop", "sk_drop:r1")]
    await live.adopt(LIVE_CHAT, "acme/app#12", [900], ["PR opened"], ask, owner="run:r1")
    await chat.turn("acme/app", 12, "your turn — merge", MERGE_LINE)
    assert tg.edits[-1][:2] == (900, "PR opened\n\n→ your turn — merge")
    await chat.close("acme/app", 12, "the PR is no longer on the board")
    row = live.row(LIVE_CHAT, "acme/app#12")
    assert (row.buttons, row.parts, row.state, row.closed) == (ask, ["PR opened"], "", False)
    assert tg.edits[-1] == (900, "PR opened", {"buttons": ask, "links": []})


async def test_a_poll_line_replaces_the_last_one(tmp_path):
    chat, _, tg, store = live_chat(tmp_path)
    lines = ["[acme/app] poll failed: a", "[acme/app] poll failed: b"]
    for line in lines:
        await chat.poll_line("acme/app", line)
    assert [text for _, text, _ in tg.sent] == lines
    assert tg.deleted == [1001] and store.anchor(LIVE_CHAT, 1002) == Anchor("", "acme/app", 0)


class UkTranslator:
    async def translations(self, texts, language):
        return {text: f"{language}:{text}" for text in texts}


async def test_a_poll_line_is_translated_before_the_layer_takes_it(tmp_path):
    chat, live, tg, _ = live_chat(tmp_path)
    chat.translator = UkTranslator()
    with telegram_language("uk"):
        await chat.poll_line("acme/app", "[acme/app] poll failed: " + model_text("rate limited"))
    assert live.row(LIVE_CHAT, "acme/app!poll").parts == ["[acme/app] poll failed: uk:rate limited"]
    assert [text for _, text, _ in tg.sent] == ["[acme/app] poll failed: uk:rate limited"]


async def test_a_poll_line_the_layer_cannot_take_is_sent_once(tmp_path, monkeypatch):
    chat, live, tg, store = live_chat(tmp_path)

    def broken(*args):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(live._store, "get", broken)   # before the line is sent
    await chat.poll_line("acme/app", "[acme/app] poll failed: a")
    assert [text for _, text, _ in tg.sent] == ["[acme/app] poll failed: a"]
    assert store.anchor(LIVE_CHAT, 1001) == Anchor("", "acme/app", 0)
    monkeypatch.undo()
    monkeypatch.setattr(live._store, "save", broken)  # after it is sent
    await chat.poll_line("acme/app", "[acme/app] poll failed: b")
    assert [text for _, text, _ in tg.sent] == ["[acme/app] poll failed: a",
                                                "[acme/app] poll failed: b"]


async def test_a_turn_the_live_message_cannot_show_is_sent_as_a_line(tmp_path):
    chat, live, tg, store = live_chat(tmp_path)
    job = done_job(store, "address")
    await chat.card(job, [901], ["threads"], [Button("Push", f"rv_push:{job.id}")], "")
    tg.gone.add(901)   # the operator deleted it: the edit of a fresh message fails
    await chat.turn("acme/app", 12, "your turn — merge", MERGE_LINE)
    assert [text for _, text, _ in tg.sent] == [MERGE_LINE]
    assert store.anchor(LIVE_CHAT, 1001) == Anchor("", "acme/app", 0)
    assert live.row(LIVE_CHAT, "acme/app#12/address") is None
    await chat.turn("acme/app", 12, "your turn — merge", MERGE_LINE, quiet=True)   # nothing to show
    assert len(tg.sent) == 1


async def test_a_turn_line_the_layer_sent_is_not_sent_again(tmp_path, monkeypatch):
    """The line went out, then its adoption could not be saved: the layer says no, the line is
    out all the same."""
    chat, live, tg, _ = live_chat(tmp_path)

    def locked(row):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(live._store, "save", locked)
    await chat.turn("acme/app", 12, "your turn — merge", MERGE_LINE)
    assert [text for _, text, _ in tg.sent] == [MERGE_LINE]


async def test_without_a_live_layer_a_turn_does_nothing_and_a_poll_line_is_sent(tmp_path):
    """The service sends a turn's lines itself there, one message each."""
    tg, store = FakeNotifier(), store_at(tmp_path)
    chat = ReviewerChat(tg, LIVE_CHAT, store=store, now=lambda: T0)
    await chat.turn("acme/app", 12, "your turn — merge", MERGE_LINE)
    await chat.turn("acme/app", 12, "your turn — merge", MERGE_LINE, quiet=True)
    await chat.clear_turn("acme/app", 12)
    await chat.close("acme/app", 12, "the PR is no longer on the board")
    await chat.poll_line("acme/app", "[acme/app] poll failed: a")
    assert [text for _, text, _ in tg.sent] == ["[acme/app] poll failed: a"]
    assert store.anchor(LIVE_CHAT, 1001) == Anchor("", "acme/app", 0)
    assert tg.edits == tg.deleted == []


def test_short_message():
    assert short_message("a\nb\nc\nd", "u") == "a\nb\nu" and short_message("a\nb\nc", "u") == ""
