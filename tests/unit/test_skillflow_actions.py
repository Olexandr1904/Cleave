# tests/unit/test_skillflow_actions.py
from __future__ import annotations

import dataclasses
import logging
from datetime import datetime, timezone

import pytest

from orchestrator.reviewer.db import connect
from orchestrator.skillflow.actions import ACTIONS, Outcome, SkillActions, outcome_text, version_of
from orchestrator.skillflow.compare_store import ComparisonStore
from orchestrator.skillflow.models import RUN_STATES
from orchestrator.skillflow.store import SkillStore
from orchestrator.tg_i18n import ENGLISH, current_language, telegram_language
from orchestrator.tg_uk import TEXTS

T0 = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
NOW = T0.isoformat()
CHAT = "-100"


class FakeChat:
    """Records each settle (the run, and the language current at the call) and each note; `note_result` is what
    note returns, or an exception it raises."""

    def __init__(self):
        self.settled: list[tuple[str, str]] = []
        self.notes: list[tuple[str, str]] = []
        self.note_result: bool | Exception = True

    async def settle(self, run):
        self.settled.append((run.id, current_language()))

    async def note(self, run, text):
        self.notes.append((run.id, text))
        if isinstance(self.note_result, Exception):
            raise self.note_result
        return self.note_result


class Wake:
    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1


@pytest.fixture
def conn(tmp_path):
    return connect(tmp_path / "reviewer.db")


@pytest.fixture
def store(conn):
    return SkillStore(conn)


@pytest.fixture
def comparisons(conn):
    return ComparisonStore(conn)


@pytest.fixture
def chat():
    return FakeChat()


@pytest.fixture
def wake():
    return Wake()


@pytest.fixture
def language():
    """The run's language as the layer's language_of gives it; a test sets ["uk"]."""
    return [ENGLISH]


@pytest.fixture
def actions(store, chat, wake, comparisons, language):
    return SkillActions(store, chat, wake, now=lambda: T0, comparisons=comparisons,
                        language_of=lambda scope: language[0])


def waiting_run(store, state="waiting", phase="work", ask=(100,), **data):
    """A run of ACME-1 in `state` at `phase`, its asking message gone out as `ask`."""
    run = store.add_run("acme/app", "ACME-1", NOW, skill="fix-this", chat_id=CHAT, phase=phase, **data)
    run.state = state
    store.save(run, NOW)
    store.drop_sent(run.id, 0, NOW, ask_message_ids=list(ask))
    return store.run(run.id)


def _queue(store, run, **entry):
    """An entry waiting in the run's outbox."""
    run = store.run(run.id)
    store.save(dataclasses.replace(run, outbox=[*run.outbox, {"text": "ACME-1 · skill run", **entry}]), NOW)
    return store.run(run.id)


# --- the matrix ---

TAKES = {
    "approve": ("waiting", "stopped", "interrupted"),
    "text": ("waiting", "stopped", "interrupted", "no_change"),
    "drop": ("queued", "deferred", "waiting", "stopped", "interrupted"),
    "close": ("no_change",),
}
TAKEN_TO = {"approve": "queued", "text": "queued", "drop": "dropped", "close": "dropped"}


@pytest.mark.parametrize("what, state", [(what, state) for what in ACTIONS for state in RUN_STATES])
async def test_each_action_is_taken_in_its_states_only(actions, store, what, state):
    run = waiting_run(store, state=state, standalone=True)
    out = await actions.act(run.id, what, text="use the staging login")
    got = store.run(run.id)
    if state in TAKES[what]:
        assert out.done and got.state == TAKEN_TO[what] and out.run.state == got.state
        if what == "text":
            assert got.pending == "use the staging login"
        if what == "approve":
            assert got.pending == ""
        if what in ("drop", "close"):
            assert got.reason == ("dropped by the operator" if what == "drop" else "closed by the operator")
    else:
        assert (out.done, out.code, out.values) == (False, "state", {"state": state}) and got.state == state


# --- the texts ---

# Each literal as SkillReplies answered it before this layer (orchestrator/skillflow/replies.py).
TODAY = [
    (Outcome(False, "not_known"), "This skill run is not known; nothing was done."),
    (Outcome(False, "unreadable"), "This skill run cannot be read; nothing was done."),
    (Outcome(False, "decided"), "This run's comparison has its verdict; nothing was done."),
    (Outcome(False, "state", {"state": "running"}),
     "The run is working (running); nothing was done. Reply again when it stops."),
    (Outcome(False, "state", {"state": "dropped"}), "The run is finished (dropped); nothing was done."),
    (Outcome(False, "state", {"state": "no_change"}), "The run is finished (no_change); nothing was done."),
    (Outcome(False, "unsent"), "This run's newest message has not gone out yet; nothing was done. Wait for it."),
    (Outcome(True, "dropped"), "Dropped. Nothing was pushed."),
    (Outcome(True, "dropped_pushed", {"branch": "feature/ACME-1"}),
     "Dropped. The branch feature/ACME-1 is on the forge; Cleave pushes nothing more."),
    (Outcome(True, "dropped_push_started", {"branch": "feature/ACME-1"}),
     "Dropped. A push of feature/ACME-1 was started and may have reached the forge; Cleave pushes nothing more."),
    (Outcome(True, "review_reply"), ("The plan review continues; your reply was not passed to the session. Reply to"
                                     " the stop before code when it comes.")),
    (Outcome(True, "review_continues"), "The plan review continues; the stop before code comes next."),
    (Outcome(True, "replied"), "Got it — the session continues with your reply."),
    (Outcome(True, "approved"), "Approved — the session goes on."),
    (Outcome(True, "continuing", {"phase": "gates"}), "Continuing from the gates step."),
]
NEW = [
    (Outcome(False, "moved_on"), "The run has moved on since this card was drawn; nothing was done."),
    (Outcome(False, "compared"),
     "This run is compared with the staged flow: its comparison's verdict ends it; nothing was done."),
    (Outcome(True, "closed"), "Closed. Nothing was pushed."),
    (Outcome(True, "closed_pushed", {"branch": "feature/ACME-1"}),
     "Closed. The branch feature/ACME-1 is on the forge; Cleave pushes nothing more."),
    (Outcome(True, "closed_push_started", {"branch": "feature/ACME-1"}),
     "Closed. A push of feature/ACME-1 was started and may have reached the forge; Cleave pushes nothing more."),
]


@pytest.mark.parametrize("outcome, text", TODAY + NEW, ids=[o.code + str(o.values) for o, _ in TODAY + NEW])
def test_the_texts_are_todays(outcome, text):
    with telegram_language(ENGLISH):
        assert outcome_text(outcome) == text


@pytest.mark.parametrize("outcome, text", TODAY + NEW, ids=[o.code + str(o.values) for o, _ in TODAY + NEW])
def test_every_text_has_its_ukrainian(outcome, text):
    with telegram_language("uk"):
        assert outcome_text(outcome) != text


# --- the moves ---

async def test_approve_on_a_question_and_on_cleaves_stop(actions, store):
    run = waiting_run(store, pending="earlier reply")
    out = await actions.act(run.id, "approve")
    got = store.run(run.id)
    assert (out.done, out.code) == (True, "approved") and (got.approved, got.pending) == (True, "")
    stop = waiting_run(store, state="stopped", phase="gates", reason="gates failed")
    out = await actions.act(stop.id, "approve")
    assert (out.done, out.code, out.values) == (True, "continuing", {"phase": "gates"})
    assert store.run(stop.id).approved is False


async def test_inside_the_plan_review_nothing_reaches_the_session(actions, store):
    run = waiting_run(store, phase="review")
    out = await actions.act(run.id, "text", text="skip the UI tests")
    assert (out.done, out.code) == (True, "review_reply") and store.run(run.id).pending == ""
    run = waiting_run(store, phase="review")
    out = await actions.act(run.id, "approve")
    got = store.run(run.id)
    assert (out.done, out.code) == (True, "review_continues") and (got.pending, got.approved) == ("", False)


async def test_close_ends_a_run_without_a_change(actions, store):
    run = waiting_run(store, state="no_change", standalone=True)
    out = await actions.act(run.id, "close")
    assert (out.done, out.code) == (True, "closed") and outcome_text(out) == "Closed. Nothing was pushed."
    assert (store.run(run.id).state, store.run(run.id).reason) == ("dropped", "closed by the operator")


@pytest.mark.parametrize("data, code", [
    ({"pushed": True, "branch": "feature/ACME-1"}, "closed_pushed"),
    ({"push_branch": "feature/ACME-1"}, "closed_push_started"),
])
async def test_close_says_what_was_pushed(actions, store, data, code):
    run = waiting_run(store, state="no_change", standalone=True, **data)
    out = await actions.act(run.id, "close")
    assert (out.done, out.code, out.values) == (True, code, {"branch": "feature/ACME-1"})


async def test_close_waits_for_the_message_to_go_out(actions, store):
    run = _queue(store, waiting_run(store, state="no_change", standalone=True), buttons=False)
    out = await actions.act(run.id, "close")
    assert (out.done, out.code) == (False, "unsent") and store.run(run.id).state == "no_change"


async def test_close_takes_no_heed_of_an_unsent_line(actions, store):
    run = _queue(store, waiting_run(store, state="no_change", standalone=True), buttons=False, card=False)
    assert (await actions.act(run.id, "close")).code == "closed"


async def test_a_compared_run_is_not_closed(actions, store):
    run = waiting_run(store, state="no_change", standalone=False)
    out = await actions.act(run.id, "close")
    assert (out.done, out.code) == (False, "compared") and store.run(run.id).state == "no_change"
    assert outcome_text(out) == ("This run is compared with the staged flow: its comparison's verdict ends it;"
                                 " nothing was done.")


@pytest.mark.parametrize("what", ACTIONS)
async def test_a_run_whose_comparison_has_its_verdict_takes_nothing(actions, store, comparisons, what):
    run = waiting_run(store, state="no_change" if what == "close" else "waiting", standalone=True)
    c = comparisons.add("acme/app", "ACME-1", run.id, NOW, chat_id=CHAT)
    comparisons.claim(c.id, ("open",), NOW, "closed", verdict="staged")
    out = await actions.act(run.id, what, text="go on")
    assert (out.done, out.code) == (False, "decided") and store.run(run.id).state == run.state


async def test_an_open_comparison_takes_the_action(actions, store, comparisons):
    run = waiting_run(store)
    comparisons.add("acme/app", "ACME-1", run.id, NOW, chat_id=CHAT)
    assert (await actions.act(run.id, "approve")).code == "approved"


async def test_an_asking_message_still_unsent_refuses_approve_drop_and_close_and_takes_a_reply(actions, store):
    for what in ("approve", "drop"):
        run = _queue(store, waiting_run(store), buttons=True)
        assert (await actions.act(run.id, what)).code == "unsent" and store.run(run.id).state == "waiting"
    run = _queue(store, waiting_run(store, state="no_change", standalone=True), buttons=True)
    assert (await actions.act(run.id, "close")).code == "unsent"
    run = _queue(store, waiting_run(store), buttons=True)
    out = await actions.act(run.id, "text", text="use the staging login")
    assert (out.done, out.code) == (True, "replied")


async def test_an_unsent_line_without_buttons_holds_no_approval(actions, store):
    run = _queue(store, waiting_run(store), buttons=False)
    assert (await actions.act(run.id, "approve")).code == "approved"


async def test_an_unknown_run_is_not_known(actions):
    out = await actions.act("nope", "approve")
    assert (out.done, out.code, out.run) == (False, "not_known", None)


# --- the version ---

async def test_a_stale_version_does_nothing(actions, store, wake):
    run = waiting_run(store)
    out = await actions.act(run.id, "approve", version="2000-01-01T00:00:00+00:00")
    assert (out.done, out.code) == (False, "moved_on") and store.run(run.id).state == "waiting" and wake.calls == 0


async def test_the_current_version_is_taken_and_none_is_no_check(actions, store):
    run = waiting_run(store)
    assert version_of(run) == run.state_at == NOW
    assert (await actions.act(run.id, "approve", version=version_of(run))).code == "approved"
    run = waiting_run(store)
    assert (await actions.act(run.id, "approve", version=None)).code == "approved"


async def test_a_run_from_before_has_updated_at_as_its_version(actions, store):
    run = waiting_run(store)
    store.save(dataclasses.replace(run, state_at=""), "2026-12-05T11:00:00+00:00")
    old = store.run(run.id)
    assert version_of(old) == old.updated_at == "2026-12-05T11:00:00+00:00"
    assert (await actions.act(run.id, "approve", version="2026-12-05T11:00:00+00:00")).code == "approved"


async def test_a_run_without_an_asking_message_is_not_approved_by_id(actions, store):
    run = waiting_run(store, ask=())
    assert actions.check(run, "approve") is None
    out = await actions.act(run.id, "approve")
    assert (out.done, out.code) == (False, "unsent") and store.run(run.id).state == "waiting"
    assert (await actions.act(run.id, "text", text="go on")).code == "replied"
    run = waiting_run(store, ask=())
    assert (await actions.act(run.id, "drop")).code == "dropped"


# --- races ---

async def test_a_second_press_finds_the_run_taken(actions, store, wake):
    run = waiting_run(store)
    first = await actions.act(run.id, "approve")
    second = await actions.act(run.id, "approve")
    assert (first.done, first.code) == (True, "approved")
    assert (second.done, second.code, second.values) == (False, "state", {"state": "queued"}) and wake.calls == 1


async def test_a_claim_lost_to_the_runner_is_said(actions, store, wake, chat, monkeypatch):
    run = waiting_run(store)
    real = store.claim

    def raced(run_id, *args, **kwargs):
        real(run_id, ("waiting",), NOW, "running")    # the runner got there first
        return real(run_id, *args, **kwargs)

    monkeypatch.setattr(store, "claim", raced)
    out = await actions.take(run, "approve")
    assert (out.done, out.code, out.values) == (False, "state", {"state": "running"})
    assert store.run(run.id).approved is False and wake.calls == 0 and chat.settled == []


async def test_a_claim_lost_to_a_run_gone_is_unreadable(actions, store, monkeypatch):
    run = waiting_run(store)
    monkeypatch.setattr(store, "claim", lambda *args, **kwargs: None)
    monkeypatch.setattr(store, "run", lambda run_id: None)
    assert (await actions.take(run, "approve")).code == "unreadable"


async def test_a_take_wakes_the_runner_and_settles_the_message(actions, store, chat, wake):
    run = waiting_run(store)
    out = await actions.take(run, "drop")
    assert out.done and wake.calls == 1 and chat.settled == [(run.id, ENGLISH)]
    assert out.run == store.run(run.id)


# --- offers ---

@pytest.mark.parametrize("state", RUN_STATES)
async def test_offers_are_what_check_would_take(actions, store, state):
    run = waiting_run(store, state=state, standalone=True)
    assert actions.offers(run) == tuple(what for what in ACTIONS if state in TAKES[what])


async def test_offers_while_unsent_compared_or_unasked(actions, store):
    run = _queue(store, waiting_run(store, state="stopped"), buttons=True)
    assert actions.offers(run) == ("text",)
    assert actions.offers(waiting_run(store, state="no_change", standalone=False)) == ("text",)
    assert actions.offers(waiting_run(store, ask=())) == ("text", "drop")


# --- the language and the dashboard's line ---

async def test_the_dashboard_line_is_in_the_runs_language(actions, store, chat, language):
    language[0] = "uk"
    run = waiting_run(store)
    out = await actions.act(run.id, "approve")
    await actions.announce("approve", out)
    line = TEXTS["🖥 Dashboard: {command} — {outcome}"].format(
        command=TEXTS["Approve"], outcome=TEXTS["Approved — the session goes on."])
    assert chat.notes == [(run.id, line)]


@pytest.mark.parametrize("what, label", [("drop", "Drop"), ("text", "Reply"), ("close", "Close")])
async def test_the_dashboard_line_names_the_action(actions, store, chat, what, label):
    run = waiting_run(store, state="no_change" if what == "close" else "waiting", standalone=True)
    out = await actions.act(run.id, what, text="go on")
    await actions.announce(what, out)
    assert chat.notes == [(run.id, f"🖥 Dashboard: {label} — {outcome_text(out)}")]


async def test_a_take_leaves_the_runs_own_language_on_its_buttons(actions, store, chat, language):
    language[0] = "uk"
    run = waiting_run(store)
    with telegram_language(ENGLISH):
        await actions.act(run.id, "approve")
    assert chat.settled == [(run.id, "uk")]


async def test_a_refusal_is_not_announced(actions, store, chat):
    run = waiting_run(store, state="running")
    out = await actions.act(run.id, "approve")
    await actions.announce("approve", out)
    assert not out.done and chat.notes == []


def _returns_false(chat):
    chat.note_result = False


def _raises_runtime_error(chat):
    chat.note_result = RuntimeError("telegram said no to chat -100")


@pytest.mark.parametrize("note", [_returns_false, _raises_runtime_error], ids=["false", "raises"])
async def test_a_line_that_fails_fails_nothing(actions, store, chat, note, caplog):
    note(chat)
    run = waiting_run(store)
    out = await actions.act(run.id, "approve")
    with caplog.at_level(logging.WARNING, logger="orchestrator.skillflow.actions"):
        await actions.announce("approve", out)
    assert out.done and store.run(run.id).state == "queued" and len(chat.notes) == 1
    assert "telegram said no" not in caplog.text
    if isinstance(chat.note_result, Exception):
        assert "RuntimeError" in caplog.text
