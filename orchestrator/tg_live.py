"""Live Telegram messages: one message per (chat, subject), changed in place rather than sent again.

A row holds what the message shows: its parts, buttons, a state line and a short log of presses
and notes, rendered as a footer under the last part. Rows live in reviewer.db's live_messages.
"""
from __future__ import annotations

import dataclasses
import json
import sqlite3
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field

from integrations.base.notifier import Button

LIMIT = 4096  # Telegram's limit of a message, in UTF-16 units
LOG_ENTRIES = 5

_COLUMNS = ("chat_id", "subject", "touched_at")
_SELECT = f"SELECT {', '.join(_COLUMNS)}, data FROM live_messages"


def units(text: str) -> int:
    """The length of `text` in UTF-16 code units, as Telegram counts it."""
    # surrogatepass: a lone surrogate (JSON can carry one) counts 1 instead of raising.
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def pr_subject(scope: str, number: int) -> str:
    return f"{scope}#{number}"


def ticket_subject(scope: str, ticket: str) -> str:
    return f"{scope}:{ticket}"


def poll_subject(scope: str) -> str:
    return f"{scope}!poll"


@dataclass(frozen=True)
class Linked:
    """A text with links on some of its words."""
    text: str
    links: tuple[tuple[int, int, str], ...] = ()  # (start, length, url) in characters of text


def linked(text: str, pairs: Sequence[tuple[str, str]]) -> Linked:
    """`text` with a link on each (needle, url) of `pairs`. Each needle is searched from the end
    of the previous match, so the same word can be linked in order; one not found is skipped."""
    links, start = [], 0
    for needle, url in pairs:
        at = text.find(needle, start)
        if at >= 0:
            links.append((at, len(needle), url))
            start = at + len(needle)
    return Linked(text, tuple(links))


@dataclass
class Entry:
    """One line of a message's log: a press and its results, or a note."""
    id: int
    at: str  # "13:50", the host's local time
    label: Linked
    pieces: list[Linked]
    pending: bool = False  # the press still runs: shown with ⏳


@dataclass
class LiveRow:
    """The live message of a subject in a chat."""
    chat_id: str
    subject: str
    message_ids: list[int]
    parts: list[str]  # the text of each part as sent, without a footer
    owner: str  # "job:<id>", "run:<id>" or "line"
    buttons: list[Button] = field(default_factory=list)
    short: str = ""  # the collapsed text, may be empty
    state: str = ""  # one line, may be empty
    log: list[Entry] = field(default_factory=list)
    seq: int = 0  # the id of the newest entry
    touched_at: str = ""
    closed: bool = False  # its PR left the board: no buttons come back

    @property
    def family(self) -> str:
        """The owner's part before ":": job, run or line."""
        return self.owner.partition(":")[0]


class LiveStore:
    """Live messages' rows on reviewer.db's autocommit connection (isolation_level=None)."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._lock = threading.Lock()

    def get(self, chat_id: str, subject: str) -> LiveRow | None:
        found = self._conn.execute(
            f"{_SELECT} WHERE chat_id = ? AND subject = ?", (chat_id, subject)
        ).fetchone()
        return None if found is None else _load(found)

    def save(self, row: LiveRow) -> None:
        with self._lock:
            self._write(row)

    def delete(self, chat_id: str, subject: str) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM live_messages WHERE chat_id = ? AND subject = ?", (chat_id, subject)
            )

    def settle(self) -> None:
        """Mark no entry pending: after a restart no press still runs. touched_at stays."""
        with self._lock:
            for found in self._conn.execute(_SELECT).fetchall():
                row = _load(found)
                if any(entry.pending for entry in row.log):
                    for entry in row.log:
                        entry.pending = False
                    self._write(row)

    def prune(self, before: str) -> None:
        """Remove the rows untouched since `before`."""
        with self._lock:
            self._conn.execute("DELETE FROM live_messages WHERE touched_at < ?", (before,))

    def _write(self, row: LiveRow) -> None:
        # The caller holds the lock.
        self._conn.execute(
            f"INSERT OR REPLACE INTO live_messages ({', '.join(_COLUMNS)}, data) "
            "VALUES (?, ?, ?, ?)",
            (*(getattr(row, c) for c in _COLUMNS), _dump(row)),
        )


def _dump(row: LiveRow) -> str:
    data = {k: v for k, v in dataclasses.asdict(row).items() if k not in _COLUMNS}
    data["buttons"] = [[b.label, b.action, b.row] for b in row.buttons]
    return json.dumps(data)


def _load(found: tuple) -> LiveRow:
    chat_id, subject, touched_at, data = found
    d = json.loads(data)
    log = [
        Entry(e["id"], e["at"], _load_linked(e["label"]), [_load_linked(p) for p in e["pieces"]],
              e["pending"])
        for e in d["log"]
    ]
    return LiveRow(
        chat_id, subject, d["message_ids"], d["parts"], d["owner"],
        buttons=[Button(label, action, row) for label, action, row in d["buttons"]],
        short=d["short"], state=d["state"], log=log, seq=d["seq"], touched_at=touched_at,
        closed=d["closed"],
    )


def _load_linked(d: dict) -> Linked:
    return Linked(d["text"], tuple(tuple(link) for link in d["links"]))


def render(row: LiveRow) -> tuple[str, list[tuple[int, int, str]]]:
    """The last part with its footer, and the footer's links as (offset, length, url) in UTF-16
    units of that text.

    The footer is the state line, then the log oldest first. A line row never shows its state: the
    line is its own state. Over LIMIT, the oldest entries are left out of the text (they stay in the
    row), and a single entry that still does not fit is cut."""
    state = [] if row.owner == "line" or not row.state else [Linked(f"→ {row.state}")]
    entries = [_entry_line(entry) for entry in row.log]
    if not state and not entries:
        return row.parts[-1], []
    text = _footed(row.parts[-1], state + entries)
    while units(text.text) > LIMIT and len(entries) > 1:
        del entries[0]
        text = _footed(row.parts[-1], state + entries)
    over = units(text.text) - LIMIT
    if over > 0 and entries:
        entries[-1] = _cut(entries[-1], units(entries[-1].text) - over - units("…"))
        text = _footed(row.parts[-1], state + entries)
    return text.text, [
        (units(text.text[:start]), units(text.text[start:start + length]), url)
        for start, length, url in text.links
    ]


def _entry_line(entry: Entry) -> Linked:
    """`— <at> <label>`, then ` → ` and the pieces joined by ` · ` (⏳ last while pending)."""
    pieces = [*entry.pieces, Linked("⏳")] if entry.pending else entry.pieces
    line = _joined([f"— {entry.at}", entry.label], " ")
    return _joined([line, _joined(pieces, " · ")], " → ") if pieces else line


def _footed(part: str, lines: list[Linked]) -> Linked:
    return _joined([part, _joined(lines, "\n")], "\n\n")


def _joined(texts: Sequence[Linked | str], sep: str) -> Linked:
    """`texts` joined by `sep`, each one's links moved to where it lands."""
    text, links = "", []
    for i, piece in enumerate(texts):
        if isinstance(piece, str):
            piece = Linked(piece)
        if i:
            text += sep
        links += [(len(text) + start, length, url) for start, length, url in piece.links]
        text += piece.text
    return Linked(text, tuple(links))


def _cut(line: Linked, limit: int) -> Linked:
    """`line` cut between code points to at most `limit` UTF-16 units and ended with "…"; a link
    that reaches into the cut is dropped."""
    end = size = 0
    for char in line.text:
        size += units(char)
        if size > limit:
            break
        end += 1
    return Linked(
        line.text[:end] + "…", tuple(link for link in line.links if link[0] + link[1] <= end)
    )
