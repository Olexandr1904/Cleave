# tests/unit/test_skillflow_store.py
from __future__ import annotations
import json
import logging
from datetime import datetime
import pytest
from orchestrator.reviewer.db import MIGRATIONS, connect
from orchestrator.skillflow.store import SkillStore

NOW, LATER = "2026-11-16T10:00:00+00:00", "2026-11-16T10:05:00+00:00"

@pytest.fixture
def store(tmp_path):
    return SkillStore(connect(tmp_path / "reviewer.db"))

def test_add_and_read_back(store):
    run = store.add_run("acme/app", "ACME-1", "2026-11-16T10:00:00+00:00", skill="fix-this", model="claude-opus-5-5")
    got = store.run(run.id)
    assert (got.state, got.phase, got.skill, got.model, got.unsent) == ("queued", "work", "fix-this", "claude-opus-5-5", 0)
    assert store.runs_for_ticket("acme/app", "ACME-1") == [got] and store.run("nope") is None

def test_save_keeps_data_and_counts_the_outbox(store):
    run = store.add_run("acme/app", "ACME-1", NOW)
    run.state, run.branch, run.outbox = "waiting", "ACME-1-fix", [{"text": "hi", "buttons": True}]
    store.save(run, LATER)
    got = store.run(run.id)
    assert (got.state, got.branch, got.unsent, got.updated_at) == ("waiting", "ACME-1-fix", 1, LATER)
    assert store.unsent_runs() == [got] and store.in_states(("waiting",)) == [got]

def test_claim_changes_only_from_the_given_states(store):
    run = store.add_run("acme/app", "ACME-1", NOW)
    assert store.claim(run.id, ("waiting",), LATER, "queued", pending="x") is None
    assert store.run(run.id).pending == ""
    run.state = "waiting"; store.save(run, NOW)
    claimed = store.claim(run.id, ("waiting", "stopped"), LATER, "queued", pending="ok then", phase="work")
    assert (claimed.state, claimed.pending) == ("queued", "ok then")
    assert store.claim(run.id, ("waiting",), LATER, "queued") is None      # a second tap finds it gone

def test_claim_rejects_an_unknown_field(store):
    run = store.add_run("acme/app", "ACME-1", NOW)
    with pytest.raises(AttributeError):
        store.claim(run.id, ("queued",), LATER, "dropped", nonsense=1)

def test_claim_refuses_a_state_that_is_none_of_the_run_states(store):
    run = store.add_run("acme/app", "ACME-1", NOW)
    with pytest.raises(ValueError, match="Queued"):
        store.claim(run.id, ("queued",), LATER, "Queued")
    assert store.run(run.id).state == "queued"

def test_a_row_that_still_holds_notes_loads(store):
    """`notes` was a field of an earlier version; its key is skipped on load."""
    run = store.add_run("acme/app", "ACME-1", NOW, skill="fix-this")
    store._conn.execute("UPDATE skill_runs SET data = ? WHERE id = ?",
                        (json.dumps({"skill": "fix-this", "notes": ["an old note"]}), run.id))
    got = store.run(run.id)
    assert got is not None and got.skill == "fix-this" and not hasattr(got, "notes")

def test_anchor_round_trip(store):
    store.add_anchor("-100", 7, "r1", NOW)
    assert store.anchor("-100", 7) == "r1" and store.anchor("-100", 8) is None

def test_in_states_is_oldest_first(store):
    a = store.add_run("acme/app", "ACME-1", "2026-11-16T10:00:00+00:00")
    b = store.add_run("acme/app", "ACME-2", "2026-11-16T09:00:00+00:00")
    assert [r.id for r in store.in_states(("queued",))] == [b.id, a.id]

def test_a_row_from_an_older_version_loads_the_defaults(store):
    run = store.add_run("acme/app", "ACME-1", NOW, skill="fix-this")
    store._conn.execute("UPDATE skill_runs SET data = ? WHERE id = ?",
                        (json.dumps({"skill": "fix-this", "future_field": 1}), run.id))
    got = store.run(run.id)
    assert (got.skill, got.phase, got.outbox, got.facts, got.cleaned) == ("fix-this", "work", [], {}, False)

def test_the_ask_message_ids_pushed_and_the_tokens_are_kept(store):
    run = store.add_run("acme/app", "ACME-1", NOW)
    assert (run.ask_message_ids, run.pushed, run.tokens_in, run.tokens_out) == ([], False, 0, 0)
    run.ask_message_ids, run.pushed, run.tokens_in, run.tokens_out = [501, 502], True, 12000, 3400
    store.save(run, LATER)
    got = store.run(run.id)
    assert (got.ask_message_ids, got.pushed, got.tokens_in, got.tokens_out) == ([501, 502], True, 12000, 3400)

def test_a_row_with_an_older_versions_single_ask_message_id_loads_with_none(store):
    run = store.add_run("acme/app", "ACME-1", NOW, skill="fix-this")
    store._conn.execute("UPDATE skill_runs SET data = ? WHERE id = ?",
                        (json.dumps({"skill": "fix-this", "ask_message_id": 501}), run.id))
    got = store.run(run.id)
    assert (got.skill, got.ask_message_ids, got.pushed) == ("fix-this", [], False)

def test_drop_sent_trims_the_stored_outbox_and_keeps_a_reply(store):
    run = store.add_run("acme/app", "ACME-1", NOW)
    run.state, run.outbox = "waiting", [{"text": "a", "buttons": True}, {"text": "b", "buttons": False}]
    store.save(run, NOW)
    store.claim(run.id, ("waiting",), NOW, "queued", pending="the login screen")   # a reply in between
    store.drop_sent(run.id, 1, LATER, ask_message_ids=[500, 501])
    got = store.run(run.id)
    assert (got.state, got.pending, got.outbox, got.unsent) == ("queued", "the login screen",
                                                                [{"text": "b", "buttons": False}], 1)
    assert (got.ask_message_ids, got.updated_at) == ([500, 501], LATER)
    store.drop_sent(run.id, 1, LATER)
    got = store.run(run.id)
    assert (got.outbox, got.unsent, got.ask_message_ids) == ([], 0, [500, 501])
    store.drop_sent("nope", 1, LATER)                     # a run that is gone: nothing to trim

def test_set_ask_message_ids_on_the_row_as_it_is_now(store):
    run = store.add_run("acme/app", "ACME-1", NOW)
    run.state, run.ask_message_ids, run.outbox = "waiting", [500], [{"text": "b", "buttons": False}]
    store.save(run, NOW)
    store.claim(run.id, ("waiting",), NOW, "queued", pending="the login screen")   # a reply
    store.set_ask_message_ids(run.id, [700, 701], LATER)
    got = store.run(run.id)
    assert (got.ask_message_ids, got.updated_at) == ([700, 701], LATER)
    assert (got.state, got.pending) == ("queued", "the login screen")
    assert got.outbox == [{"text": "b", "buttons": False}]
    store.set_ask_message_ids("nope", [700], LATER)       # a run that is gone: nothing to set

def test_mark_parts_adds_to_the_first_entrys_parts_on_the_row_as_it_is_now(store):
    run = store.add_run("acme/app", "ACME-1", NOW)
    run.state, run.outbox = "waiting", [{"text": "a", "buttons": True}, {"text": "b", "buttons": False}]
    store.save(run, NOW)
    store.claim(run.id, ("waiting",), NOW, "queued", pending="the login screen")   # a reply in between
    store.mark_parts(run.id, [500], LATER)
    store.mark_parts(run.id, [501], LATER)
    got = store.run(run.id)
    assert got.outbox == [{"text": "a", "buttons": True, "ids": [500, 501]}, {"text": "b", "buttons": False}]
    assert (got.state, got.pending, got.unsent, got.updated_at) == ("queued", "the login screen", 2, LATER)
    store.mark_parts("nope", [1], LATER)                  # a run that is gone: nothing to mark

def test_keep_translation_replaces_the_first_entrys_text_only_while_it_is_that_text_with_no_part_out(store):
    run = store.add_run("acme/app", "ACME-1", NOW)
    run.state, run.outbox = "waiting", [{"text": "a", "buttons": True}, {"text": "b", "buttons": False}]
    store.save(run, NOW)
    store.claim(run.id, ("waiting",), NOW, "queued", pending="the login screen")   # a reply in between
    store.keep_translation(run.id, "a", "а", LATER)
    got = store.run(run.id)
    assert got.outbox == [{"text": "а", "buttons": True}, {"text": "b", "buttons": False}]
    assert (got.state, got.pending, got.updated_at) == ("queued", "the login screen", LATER)
    store.keep_translation(run.id, "a", "x", LATER)       # the first entry is no longer that text
    store.mark_parts(run.id, [500], LATER)
    store.keep_translation(run.id, "а", "y", LATER)       # a part of it is out: its parts are counted on it
    assert store.run(run.id).outbox[0] == {"text": "а", "buttons": True, "ids": [500]}
    store.keep_translation("nope", "a", "b", LATER)       # a run that is gone: nothing to keep

def _damage(store, run_id, data):
    store._conn.execute(
        "INSERT INTO skill_runs (id, scope, ticket_id, state, retry_at, unsent, created_at, updated_at, data) "
        "VALUES (?, 'acme/app', 'ACME-1', 'queued', '', 1, ?, ?, ?)", (run_id, NOW, NOW, data))

@pytest.mark.parametrize("data, error", [("{not json", "JSONDecodeError"), ("[1, 2]", "AttributeError"),
                                         ("null", "AttributeError")])
def test_a_damaged_row_is_skipped_with_a_warning(store, caplog, data, error):
    good = store.add_run("acme/app", "ACME-1", NOW)
    good.outbox = [{"text": "hi", "buttons": False}]
    store.save(good, NOW)
    _damage(store, "damaged1", data)
    with caplog.at_level(logging.WARNING, logger="orchestrator.skillflow.store"):
        assert [r.id for r in store.in_states(("queued",))] == [good.id]
        assert [r.id for r in store.unsent_runs()] == [good.id]
        assert [r.id for r in store.runs_for_ticket("acme/app", "ACME-1")] == [good.id]
        assert store.run("damaged1") is None
        assert store.claim("damaged1", ("queued",), LATER, "dropped") is None
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 5 and all("damaged1" in w and error in w for w in warnings)

def test_the_gated_commit_is_kept(store):
    run = store.add_run("acme/app", "ACME-1", NOW)
    assert run.gated_sha == ""
    run.gated_sha = "b" * 40
    store.save(run, LATER)
    assert store.run(run.id).gated_sha == "b" * 40

def test_a_skip_is_kept_once(store):
    store.add_skip("acme/app", "ACME-1", "worked by the staged flow", NOW)
    store.add_skip("acme/app", "ACME-1", "again", LATER)
    assert store.has_skip("acme/app", "ACME-1") and not store.has_skip("acme/app", "ACME-2")
    assert not store.has_skip("acme/web", "ACME-1")

def test_a_run_stored_before_is_not_standalone(store):
    run = store.add_run("acme/app", "ACME-1", NOW, skill="fix-this", standalone=True, tracker_tried=True)
    got = store.run(run.id)
    assert (got.standalone, got.tracker_tried) == (True, True)
    store._conn.execute("UPDATE skill_runs SET data = ? WHERE id = ?", (json.dumps({"skill": "fix-this"}), run.id))
    got = store.run(run.id)
    assert (got.skill, got.standalone, got.tracker_tried) == ("fix-this", False, False)

def test_the_review_and_the_session_costs_are_kept(store):
    run = store.add_run("acme/app", "ACME-1", NOW, review={"held": "x", "step": "read"}, session_cost_usd=1.5,
                        reader_cost_usd=0.5)
    got = store.run(run.id)
    assert (got.review, got.session_cost_usd, got.reader_cost_usd) == ({"held": "x", "step": "read"}, 1.5, 0.5)

def test_a_run_stored_before_has_no_review_and_no_session_costs(store):
    run = store.add_run("acme/app", "ACME-1", NOW, skill="fix-this", review={"held": "x"}, session_cost_usd=1.5)
    store._conn.execute("UPDATE skill_runs SET data = ? WHERE id = ?", (json.dumps({"skill": "fix-this"}), run.id))
    got = store.run(run.id)
    assert (got.skill, got.review, got.session_cost_usd, got.reader_cost_usd) == ("fix-this", {}, 0.0, 0.0)

def test_a_database_of_the_last_version_gets_the_table(tmp_path, monkeypatch):
    path = tmp_path / "reviewer.db"
    monkeypatch.setattr("orchestrator.reviewer.db.MIGRATIONS", MIGRATIONS[:-1])
    assert connect(path).execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS) - 1
    monkeypatch.undo()
    conn = connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'skill_skips'").fetchone() is not None

# --- what a run showed, and when it entered its state ---

T0, T1, T2, T3 = (f"2026-12-05T{h}:00:00+00:00" for h in (10, 11, 12, 13))
T_OLD = "2026-12-01T10:00:00+00:00"

def test_a_new_run_enters_its_state_at_its_creation(store):
    assert store.add_run("acme/app", "ACME-1", "2026-12-05T10:00:00+00:00").state_at == "2026-12-05T10:00:00+00:00"

def test_a_claim_that_changes_the_state_moves_state_at(store):
    run = store.add_run("acme/app", "ACME-1", T0)
    assert store.claim(run.id, ("queued",), T1, "running").state_at == T1
    assert store.run(run.id).state_at == T1

def test_a_claim_that_keeps_the_state_leaves_state_at(store):      # the sweep's `cleaned` claim
    run = store.add_run("acme/app", "ACME-1", T0)
    assert store.claim(run.id, ("queued",), T1, "queued", cleaned=True).state_at == T0
    assert store.run(run.id).state_at == T0

def test_a_sent_message_becomes_what_the_run_showed(store):
    run = store.add_run("acme/app", "ACME-1", T0, outbox=[{"text": "Q?", "buttons": True}])
    store.drop_sent(run.id, 1, T1, ask_message_ids=[7], shown="Питання?")
    assert store.run(run.id).shown == {"text": "Питання?", "at": T1}

def test_a_sent_line_that_is_no_card_message_leaves_shown(store):
    run = store.add_run("acme/app", "ACME-1", T0, outbox=[{"text": "Q?", "buttons": True},
                                                          {"text": "a line", "buttons": False, "card": False}])
    assert store.run(run.id).shown == {}
    store.drop_sent(run.id, 1, T1, ask_message_ids=[7], shown="Q?")
    store.drop_sent(run.id, 1, T2)
    got = store.run(run.id)
    assert (got.shown, got.outbox) == ({"text": "Q?", "at": T1}, [])

def test_other_saves_leave_state_at(store):
    run = store.add_run("acme/app", "ACME-1", T0, outbox=[{"text": "a", "buttons": True},
                                                          {"text": "b", "buttons": False}])
    store.keep_translation(run.id, "a", "а", T1)
    store.mark_parts(run.id, [500], T1)
    store.set_ask_message_ids(run.id, [500], T2)
    store.drop_sent(run.id, 1, T3, ask_message_ids=[500, 501])
    got = store.run(run.id)
    assert (got.state, got.state_at, got.updated_at) == ("queued", T0, T3)

def test_a_run_stored_before_has_no_shown_and_no_state_at(store):
    run = store.add_run("acme/app", "ACME-1", T0, skill="fix-this")
    store._conn.execute("UPDATE skill_runs SET data = ? WHERE id = ?", (json.dumps({"skill": "fix-this"}), run.id))
    got = store.run(run.id)
    assert (got.skill, got.shown, got.state_at) == ("fix-this", {}, "")

def _in_state(store, key, created, state, state_at, updated):
    run = store.add_run("acme/app", key, created)
    run.state, run.state_at = state, state_at
    store.save(run, updated)
    return run

def test_the_board_reads_every_open_run_and_the_done_window(store):
    queued = _in_state(store, "ACME-1", T0, "queued", T0, T0)
    waiting = _in_state(store, "ACME-2", T1, "waiting", T1, T1)
    no_change = _in_state(store, "ACME-3", T0, "no_change", T0, T0)
    pr_open = _in_state(store, "ACME-4", T0, "pr_open", T1, T3)           # the sweep moved its updated_at
    dropped = _in_state(store, "ACME-5", T0, "dropped", T2, T2)
    failed = _in_state(store, "ACME-6", T_OLD, "failed", T_OLD, T3)       # done before the window
    stored_before = _in_state(store, "ACME-7", T0, "dropped", "", T3)     # no state_at: its updated_at counts
    window = datetime.fromisoformat(T1)
    # Open: oldest first by created_at (ties by insertion); done: newest first, capped.
    assert [r.id for r in store.board(done_since=window, limit=2)] == [
        queued.id, no_change.id, waiting.id, stored_before.id, dropped.id]
    # The window's start is in it; a run done before it is not.
    assert [r.id for r in store.board(done_since=window, limit=10)][3:] == [stored_before.id, dropped.id, pr_open.id]
    assert [r.id for r in store.board(done_since=None, limit=10)][3:] == [
        stored_before.id, dropped.id, pr_open.id, failed.id]

def test_the_board_compares_times_not_strings(store):
    # As strings, 12:00+02:00 would be after 10:00:00.5 UTC; it is 10:00 UTC, before it.
    run = _in_state(store, "ACME-1", T0, "dropped", "2026-12-05T12:00:00+02:00", T3)      # 10:00 UTC
    assert store.board(done_since=datetime.fromisoformat("2026-12-05T10:00:00.500000+00:00"), limit=5) == []
    assert [r.id for r in store.board(done_since=datetime.fromisoformat(T0), limit=5)] == [run.id]

@pytest.mark.parametrize("state_at, updated_at, error", [
    ("garbage", T3, "ValueError"),                            # cannot be parsed
    (5, T3, "TypeError"),                                     # no string
    ("2026-12-05T10:00:00", T3, "TypeError"),                 # naive
    ("", "garbage", "ValueError"),                            # stored before state_at, its updated_at damaged
])
def test_the_board_skips_a_done_row_whose_time_cannot_be_read(store, caplog, state_at, updated_at, error):
    good = _in_state(store, "ACME-1", T0, "dropped", T1, T1)
    damaged = _in_state(store, "ACME-2", T0, "dropped", "", T1)
    data = json.loads(store._conn.execute("SELECT data FROM skill_runs WHERE id = ?", (damaged.id,)).fetchone()[0])
    store._conn.execute("UPDATE skill_runs SET updated_at = ?, data = ? WHERE id = ?",
                        (updated_at, json.dumps({**data, "state_at": state_at}), damaged.id))
    with caplog.at_level(logging.WARNING, logger="orchestrator.skillflow.store"):
        assert [r.id for r in store.board(done_since=None, limit=10)] == [good.id]
        assert [r.id for r in store.board(done_since=datetime.fromisoformat(T0), limit=10)] == [good.id]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [f"Skill run {damaged.id} not read: {error}"] * 2
