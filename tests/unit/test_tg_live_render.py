# tests/unit/test_tg_live_render.py
from __future__ import annotations
import dataclasses
from integrations.base.notifier import Button
from orchestrator.reviewer.db import connect
from orchestrator.tg_live import (
    LIMIT, Entry, Linked, LiveRow, LiveStore, linked, poll_subject, pr_subject, render, shows, ticket_subject,
    units,
)

def row(part="body", **kw):
    return LiveRow("7", "acme/app#12", [100], [part], "job:j1", **kw)

def entry(n, label, *pieces, pending=False, at="12:22"):
    return Entry(n, at, Linked(label), [p if isinstance(p, Linked) else Linked(p) for p in pieces], pending)

def test_no_footer_is_the_part():
    assert render(row()) == ("body", [])

def test_footer_lines():
    r = row(state="your turn — merge",
            log=[entry(1, "push and post", "pushed 0f1e2d3c4", "replies 1 2 posted"),
                 entry(2, "Approved — the session goes on.", at="23:06"),
                 entry(3, "push", pending=True, at="23:07")])
    assert render(r)[0] == ("body\n\n→ your turn — merge\n"
                            "— 12:22 push and post → pushed 0f1e2d3c4 · replies 1 2 posted\n"
                            "— 23:06 Approved — the session goes on.\n"
                            "— 23:07 push → ⏳")

def test_a_line_does_not_show_its_state():
    r = LiveRow("7", "acme/app#12", [100], ["[acme/app] #12: your turn — merge · u"], "line", state="your turn — merge")
    assert render(r) == ("[acme/app] #12: your turn — merge · u", [])

def test_link_offsets_after_an_emoji():
    piece = linked("pushed 0f1e2d3c4", [("0f1e2d3c4", "https://example.test/c")])
    text, links = render(row(part="🖥 body", log=[entry(1, "push", piece)]))
    [(offset, length, url)] = links
    encoded = text.encode("utf-16-le")
    assert encoded[offset * 2:(offset + length) * 2].decode("utf-16-le") == "0f1e2d3c4"

def test_linked_searches_in_order():
    assert linked("replies 1 2 11 posted", [("1", "a"), ("2", "b"), ("11", "c")]).links == (
        (8, 1, "a"), (10, 1, "b"), (12, 2, "c"))
    assert linked("replies posted", [("9", "a")]).links == ()

def test_render_fits_the_limit():
    part = "🖥" * 1950                                  # 3900 units
    log = [entry(n, "push and post", "pushed 0f1e2d3c4 · replies 1 2 3 posted") for n in range(1, 6)]
    text, _ = render(row(part=part, log=log))
    assert units(text) <= LIMIT and text.endswith("posted")      # the newest entry is whole
    assert text.count("—") < 5                                    # older ones were left out

def test_one_entry_too_long_is_cut():
    text, links = render(row(part="x" * 3900, log=[entry(1, "y" * 400)]))
    assert units(text) == LIMIT and text.endswith("…") and links == []

def test_shows_tells_an_entry_shown_whole():
    r = row(part="x" * 3900, log=[entry(1, "y" * 150), entry(2, "z" * 150)])
    assert (shows(r, 1), shows(r, 2)) == (False, True)                # left out, whole
    assert not shows(row(part="x" * 3900, log=[entry(1, "y" * 400)]), 1)               # cut
    assert not shows(row(part="x" * 3900, state="s" * 400, log=[entry(1, "push")]), 1)
    assert shows(row(log=[entry(1, "push")]), 1)

def test_store_round_trip(tmp_path):
    store = LiveStore(connect(tmp_path / "reviewer.db"))
    r = row(buttons=[Button("Diff", "rv_diff:j1", row=1)], short="s", state="st", seq=1,
            log=[entry(1, "push", linked("pushed abc", [("abc", "u")]), pending=True)], touched_at="2026-12-03T10:00:00+00:00")
    store.save(r)
    assert store.get("7", "acme/app#12") == r
    store.settle()
    assert store.get("7", "acme/app#12").log[0].pending is False
    store.prune("2026-12-04T00:00:00+00:00")
    assert store.get("7", "acme/app#12") is not None                  # its buttons still act
    store.save(dataclasses.replace(r, buttons=[]))
    store.prune("2026-12-04T00:00:00+00:00")
    assert store.get("7", "acme/app#12") is None

def test_subjects():
    assert (pr_subject("acme/app", 12), ticket_subject("acme/app", "ACME-512"), poll_subject("acme/app")) == (
        "acme/app#12", "acme/app:ACME-512", "acme/app!poll")

def test_a_state_too_long_is_cut():
    text, _ = render(row(part="x" * 3900, state="y" * 400))
    assert units(text) <= LIMIT and text.endswith("…") and "\n\n→ yyy" in text
    text, _ = render(row(part="x" * 3900, state="y" * 400, log=[entry(1, "push")]))
    assert units(text) <= LIMIT and text.endswith("…") and "push" not in text   # no room for it
