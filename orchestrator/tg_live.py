"""Live Telegram messages: one message per (chat, subject), changed in place rather than sent again.

A row holds what the message shows: its parts, buttons, a state line and a short log of presses
and notes, rendered as a footer under the last part. Rows live in reviewer.db's live_messages.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import sqlite3
import threading
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from typing import Any

from integrations.base.notifier import Button
from orchestrator.tg_i18n import tr

logger = logging.getLogger(__name__)

LIMIT = 4096  # Telegram's limit of a message, in UTF-16 units
LOG_ENTRIES = 5
KEEP = timedelta(days=30)  # a row untouched this long is removed at start
FRESH = timedelta(minutes=10)  # a message touched this recently is edited in place, not moved

_COLUMNS = ("chat_id", "subject", "touched_at")
_SELECT = f"SELECT {', '.join(_COLUMNS)}, data FROM live_messages"
_UNREADABLE = (ValueError, TypeError, KeyError)  # what _load raises on data it cannot read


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
        """Mark no entry pending: after a restart no press still runs. touched_at stays. A row
        that cannot be read is removed."""
        with self._lock:
            for found in self._conn.execute(_SELECT).fetchall():
                try:
                    row = _load(found)
                except _UNREADABLE as e:
                    logger.warning("Live message %s not read, removed: %s", found[1],
                                   type(e).__name__)
                    self._conn.execute(
                        "DELETE FROM live_messages WHERE chat_id = ? AND subject = ?", found[:2]
                    )
                    continue
                if any(entry.pending for entry in row.log):
                    for entry in row.log:
                        entry.pending = False
                    self._write(row)

    def prune(self, before: str) -> None:
        """Remove the rows untouched since `before`, but none with buttons: they still act, and
        the row is what keeps them right."""
        with self._lock:
            self._conn.execute(
                "DELETE FROM live_messages WHERE touched_at < ? "
                "AND json_array_length(data, '$.buttons') = 0", (before,)
            )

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
    row), and a single entry that still does not fit is cut. When the state line leaves no room for
    an entry, the log is left out and the state line is cut to fit: the turn always shows."""
    text, _ = _render(row)
    return text.text, [
        (units(text.text[:start]), units(text.text[start:start + length]), url)
        for start, length, url in text.links
    ]


def shows(row: LiveRow, entry_id: int) -> bool:
    """Whether render's text shows the log entry `entry_id` whole: one left out or cut is not read
    as it is, and its caller sends it as before."""
    return entry_id in _render(row)[1]


def _render(row: LiveRow) -> tuple[Linked, list[int]]:
    """render's text, its links counted in characters, and the ids of the log entries it shows
    whole."""
    state = [] if row.owner == "line" or not row.state else [Linked(f"→ {row.state}")]
    entries = [_entry_line(entry) for entry in row.log]
    ids = [entry.id for entry in row.log]
    if not state and not entries:
        return Linked(row.parts[-1]), []
    text = _footed(row.parts[-1], state + entries)
    while units(text.text) > LIMIT and len(entries) > 1:
        del entries[0]
        del ids[0]
        text = _footed(row.parts[-1], state + entries)
    over = units(text.text) - LIMIT
    if over > 0 and entries:
        entries[-1] = _cut(entries[-1], units(entries[-1].text) - over - units("…"))
        ids.pop()
        text = _footed(row.parts[-1], state + entries)
    if units(text.text) > LIMIT and state:
        over = units(_footed(row.parts[-1], state).text) - LIMIT
        if over > 0:
            state = [_cut(state[0], units(state[0].text) - over - units("…"))]
        text = _footed(row.parts[-1], state)
        ids = []
    return text, ids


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


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _local_time() -> time:
    return datetime.now().time()


class LiveMessages:
    """Adopts a message that is out as the live message of its subject, then changes it in place.

    One lock serialises the operations. Each saves the row before it calls Telegram, never raises
    (a failure is logged with the exception's class only: a Telegram error's text can hold the bot
    token) and says whether it acted, so a caller told no sends today's message instead."""

    def __init__(self, notifier: Any, store: LiveStore, now: Callable[[], datetime] = _utcnow,
                 local_time: Callable[[], time] = _local_time):
        self._notifier = notifier  # the Telegram adapter: send, edit and delete a message
        self._store = store
        self._now = now
        self._local_time = local_time  # the time a log entry shows
        self._lock = asyncio.Lock()
        self._unreadable: set[tuple[str, str]] = set()  # rows already logged as not read
        self._movers: dict[str, Callable[[str, str, list[int], list[int]], None]] = {}

    def row(self, chat_id: str, subject: str) -> LiveRow | None:
        """The subject's row; None when it has none, its row cannot be read or the store fails."""
        try:
            return self._read(chat_id, subject)
        except Exception as e:
            logger.warning("Live message %s not read: %s", subject, type(e).__name__)
            return None

    def _read(self, chat_id: str, subject: str) -> LiveRow | None:
        """The subject's row; None when it has none or its data cannot be read (logged once). A
        store error raises: inside an operation it must not pass for no row, which would take a
        waiting message over or send a line again."""
        try:
            return self._store.get(chat_id, subject)
        except _UNREADABLE as e:
            if (chat_id, subject) not in self._unreadable:
                self._unreadable.add((chat_id, subject))
                logger.warning("Live message %s not read: %s", subject, type(e).__name__)
            return None

    async def adopt(self, chat_id: str, subject: str, message_ids: list[int], parts: list[str],
                    buttons: list[Button] | None, *, owner: str, short: str = "",
                    replaces: Sequence[str] = (),
                    take: Callable[[LiveRow], bool] | None = None) -> bool:
        """The message `message_ids` (`parts` its texts as sent, `buttons` its keyboard) becomes the
        subject's live message. It takes over the subject's row and the rows of `replaces`: their
        logs merged, the first state among them (a closed row gives none: its PR left the board),
        and their messages are retired after the new message is edited to show the footer. When
        that edit fails they are retired all the same: the row holds the log for the next edit, and
        nothing would ever retire them later. A row with buttons of another family is never taken
        over: the subject's own refuses the adoption (False, nothing changes), one of `replaces` is
        left alone. `take`, when given, is asked under the lock about each row of `replaces` that
        could be taken over, and leaves alone one it says no to; the subject's own row is not
        asked."""
        try:
            async with self._lock:
                return await self._adopt(chat_id, subject, message_ids, parts, buttons,
                                         owner=owner, short=short, replaces=replaces, take=take)
        except Exception as e:
            _failed("adopt", subject, e)
            return False

    async def _adopt(self, chat_id: str, subject: str, message_ids: list[int], parts: list[str],
                     buttons: list[Button] | None, *, owner: str, short: str = "",
                     replaces: Sequence[str] = (), take: Callable[[LiveRow], bool] | None = None,
                     state: str | None = None) -> bool:
        """adopt, the lock held. `state`, when given, replaces the state taken over."""
        family = owner.partition(":")[0]
        own = self._read(chat_id, subject)
        if own is not None and not _can_take(own, family):
            return False
        found = (self._read(chat_id, s) for s in replaces if s != subject)
        others = [r for r in found
                  if r is not None and _can_take(r, family) and (take is None or take(r))]
        taken = [r for r in (own, *others) if r is not None]
        row = LiveRow(chat_id, subject, list(message_ids), list(parts), owner,
                      buttons=list(buttons or []), short=short, touched_at=self._stamp(),
                      state=next((r.state for r in taken if r.state and not r.closed), ""))
        row.log, row.seq = _merged(own, taken)
        if state is not None:
            row.state = state
        self._store.save(row)
        for other in others:
            self._store.delete(chat_id, other.subject)
        if render(row)[0] != row.parts[-1]:
            await self._show(row)
        for old in taken:
            await self._retire(old, [i for i in old.message_ids if i not in message_ids])
        return True

    async def begin(self, chat_id: str, subject: str, label: str, *,
                    owner: str = "") -> Press | None:
        """A press's entry `— 13:50 <label> → ⏳` in the subject's live message, returned as the
        handle its results go through; with `owner`, only in that owner's message. None without
        such a message, or when the message could not show the entry whole (it is taken back
        out: nothing would end it)."""
        try:
            async with self._lock:
                row = self._read(chat_id, subject)
                if row is None or (owner and row.owner != owner):
                    return None
                log = list(row.log)
                entry = self._append(row, label, pending=True)
                self._store.save(row)
                shown = await self._show(row)
                if shown and shows(row, entry.id):
                    return Press(self, chat_id, subject, entry.id)
                if self._read(chat_id, subject) is not None:  # the message is not gone
                    row.log = log
                    self._store.save(row)
                    if shown:  # it shows the entry cut
                        await self._show(row)
                return None
        except Exception as e:
            _failed("begin", subject, e)
            return None

    async def note(self, chat_id: str, subject: str, text: Linked | str, *,
                   owner: str = "") -> bool:
        """A one-line entry `— 13:50 <text>` in the subject's live message; with `owner`, only in
        that owner's. Whether the message shows it now, whole: when not, the entry stays in the
        row for the next edit."""
        try:
            async with self._lock:
                row = self._read(chat_id, subject)
                if row is None or (owner and row.owner != owner):
                    return False
                entry = self._append(row, text)
                self._store.save(row)
                return await self._show(row) and shows(row, entry.id)
        except Exception as e:
            _failed("note", subject, e)
            return False

    async def set_buttons(self, chat_id: str, subject: str, owner: str,
                          buttons: list[Button] | None, *,
                          ids: Sequence[int] | None = None) -> bool:
        """The keyboard of the owner's live message, stored and shown together; with `ids`, only
        while the live message is the one of those ids (a newer message of the owner keeps its
        own). Nothing on another owner's row, or on a closed one: its buttons never come back.
        After a failed edit the row is ahead of the message until an edit works: the stored
        buttons are the intended keyboard."""
        try:
            async with self._lock:
                row = self._read(chat_id, subject)
                if (row is None or row.owner != owner or row.closed
                        or (ids is not None and row.message_ids != list(ids))):
                    return False
                row.buttons = list(buttons or [])
                self._store.save(row)
                return await self._show(row)
        except Exception as e:
            _failed("set_buttons", subject, e)
            return False

    async def collapse(self, chat_id: str, subject: str, owner: str) -> bool:
        """The owner's live message shrinks to its short text: every part but the last is deleted
        and the last is edited. Nothing when it has no short text or shows it already. After a
        failed edit the row is ahead of the message until an edit works."""
        try:
            async with self._lock:
                row = self._read(chat_id, subject)
                if row is None or row.owner != owner or not row.short or row.parts == [row.short]:
                    return False
                return await self._shrink(row)
        except Exception as e:
            _failed("collapse", subject, e)
            return False

    def on_move(self, family: str,
                handler: Callable[[str, str, list[int], list[int]], None]) -> None:
        """`handler(chat_id, owner, old_ids, new_ids)` anchors a moved message of `family` at its
        new ids; one that raises undoes the move. A family without a handler is never moved: its
        message is edited in place."""
        self._movers[family] = handler

    async def turn(self, chat_id: str, subject: str, state: str, line: str,
                   send: Callable[[str], Awaitable[int]], *, quiet: bool = False) -> bool:
        """The subject's turns changed: `state` is their one line, `line` the full turn line that
        `send` sends as today (it returns the message's id).

        Without a live message, or over a line, the line is sent and becomes the subject's live
        message; its row keeps `state` unshown, so the message that replaces the line shows it. A
        job's or a run's message gets `state` as its state line: edited in place when touched
        within FRESH (the operator is looking at it) or when its family has no handler, else moved
        to the bottom of the chat. `quiet` (a turn went, others stand) sends and moves nothing: the
        line's text, or the message's state line, is edited in place."""
        try:
            async with self._lock:
                row = self._read(chat_id, subject)
                if row is None or row.owner == "line":
                    if not quiet:
                        return await self._line(chat_id, subject, line, send, state=state)
                    if row is None:
                        return False
                    row.parts = [line]
                row.state = state
                self._store.save(row)
                fresh = self._now() - datetime.fromisoformat(row.touched_at) < FRESH
                if quiet or fresh or row.family not in self._movers:
                    return await self._show(row)
                return await self._move(row)
        except Exception as e:
            _failed("turn", subject, e)
            return False

    async def clear_turn(self, chat_id: str, subject: str) -> bool:
        """The subject's turn is gone: a line is deleted with its row; a job's or a run's message
        loses its state line, silently. False when there is no turn to clear."""
        try:
            async with self._lock:
                row = self._read(chat_id, subject)
                if row is not None and row.owner == "line":
                    return await self._remove(row)
                if row is None or not row.state:
                    return False
                row.state = ""
                self._store.save(row)
                return await self._show(row)
        except Exception as e:
            _failed("clear_turn", subject, e)
            return False

    async def close(self, chat_id: str, subject: str, state: str, *, family: str = "") -> bool:
        """The subject's PR left the board: a line is deleted with its row; a job's or a run's
        message gets `state` as its state line, loses its buttons for good (a later set_buttons
        does nothing) and shrinks to its short text when it has one. With `family`, a message of
        another family is left as it is (False)."""
        try:
            async with self._lock:
                row = self._read(chat_id, subject)
                if row is None:
                    return False
                if row.owner == "line":
                    return await self._remove(row)
                if family and row.family != family:
                    return False
                row.state, row.buttons, row.closed = state, [], True
                if row.short and row.parts != [row.short]:
                    return await self._shrink(row)
                self._store.save(row)
                return await self._show(row)
        except Exception as e:
            _failed("close", subject, e)
            return False

    async def line(self, chat_id: str, subject: str, text: str,
                   send: Callable[[str], Awaitable[int]]) -> bool:
        """`send(text)` sends a line (a repo's poll line) and returns its id; the line becomes the
        subject's live message and the line before it is retired, so a line never repeats."""
        try:
            async with self._lock:
                return await self._line(chat_id, subject, text, send)
        except Exception as e:
            _failed("line", subject, e)
            return False

    def settle(self) -> None:
        """At start: no press still runs (its ⏳ goes with the message's next edit), and the rows
        untouched for KEEP and without buttons are removed. Never raises."""
        try:
            self._store.settle()
            self._store.prune((self._now() - KEEP).isoformat())
        except Exception as e:
            logger.warning("Live messages not settled: %s", type(e).__name__)

    async def _add(self, chat_id: str, subject: str, entry_id: int, piece: Linked | str) -> bool:
        try:
            async with self._lock:
                row, entry = self._entry(chat_id, subject, entry_id)
                if entry is None:
                    return False
                entry.pieces.append(_as_linked(piece))
                row.touched_at = self._stamp()
                self._store.save(row)
                return await self._show(row) and shows(row, entry.id)
        except Exception as e:
            _failed("add", subject, e)
            return False

    async def _end(self, chat_id: str, subject: str, entry_id: int) -> None:
        try:
            async with self._lock:
                row, entry = self._entry(chat_id, subject, entry_id)
                if entry is None or not entry.pending:
                    return
                entry.pending = False
                self._store.save(row)
                await self._show(row)
        except Exception as e:
            _failed("end", subject, e)

    def _entry(self, chat_id: str, subject: str,
               entry_id: int) -> tuple[LiveRow | None, Entry | None]:
        """The subject's current row and the entry of that id in its log, if it has it."""
        row = self._read(chat_id, subject)
        if row is None:
            return None, None
        return row, next((entry for entry in row.log if entry.id == entry_id), None)

    def _append(self, row: LiveRow, label: Linked | str, *, pending: bool = False) -> Entry:
        """A new entry at the end of the row's log, which is then cut as _trim cuts it; the new
        entry itself is never cut."""
        row.seq += 1
        entry = Entry(row.seq, self._local_time().strftime("%H:%M"), _as_linked(label), [], pending)
        row.log.append(entry)
        _trim(row.log, last=entry)
        row.touched_at = self._stamp()
        return entry

    async def _show(self, row: LiveRow) -> bool:
        """Edit the last part to show the row; whether it worked. A message Telegram no longer
        finds (the operator deleted it) loses its row; any other error, "chat not found" too,
        keeps it."""
        text, links = render(row)
        try:
            await self._notifier.edit_message(row.chat_id, row.message_ids[-1], text,
                                              buttons=row.buttons, links=links)
            return True
        except Exception as e:
            if "message to edit not found" in str(e).lower():
                self._store.delete(row.chat_id, row.subject)
            logger.warning("Live message %s not edited: %s", row.subject, type(e).__name__)
            return False

    async def _line(self, chat_id: str, subject: str, text: str,
                    send: Callable[[str], Awaitable[int]], *, state: str | None = None) -> bool:
        """Send a line and adopt it as the subject's live message, the lock held. Nothing is sent
        when the subject's message is one the line may not take over."""
        own = self._read(chat_id, subject)
        if own is not None and not _can_take(own, "line"):
            return False
        message_id = await send(text)
        return await self._adopt(chat_id, subject, [message_id], [text], None, owner="line",
                                 state=state)

    async def _move(self, row: LiveRow) -> bool:
        """Send the row's parts again at the bottom of the chat, the last with its footer, buttons
        and links; the row is saved with the new ids, the family's handler anchors them, then the
        old parts are retired. A send, the save or a handler that fails undoes the move: the row
        keeps the old ids (a failure to save them back is logged, and the undo goes on), the parts
        sent are deleted (one Telegram will not delete loses its buttons) and the old message is
        edited in place (new parts that are not anchored would take neither a tap nor a reply)."""
        text, links = render(row)
        old_ids, old_touched = row.message_ids, row.touched_at
        new_ids: list[int] = []
        saved = False
        try:
            for part in row.parts[:-1]:
                new_ids.append(await self._notifier.send_message(row.chat_id, part))
            new_ids.append(await self._notifier.send_message(row.chat_id, text,
                                                             buttons=row.buttons, links=links))
            row.message_ids, row.touched_at = new_ids, self._stamp()
            self._store.save(row)
            saved = True
            self._movers[row.family](row.chat_id, row.owner, list(old_ids), list(new_ids))
        except Exception as e:
            logger.warning("Live message %s not moved: %s", row.subject, type(e).__name__)
            row.message_ids, row.touched_at = old_ids, old_touched
            if saved:
                try:
                    self._store.save(row)
                except Exception as e:
                    logger.warning("Live message %s: its old ids not saved back: %s", row.subject,
                                   type(e).__name__)
            for message_id in await self._retire(row, new_ids, moved=False):
                try:
                    await self._notifier.set_buttons(row.chat_id, message_id, None)
                except Exception as e:
                    logger.warning("Live message %s: a part's buttons not removed: %s",
                                   row.subject, type(e).__name__)
            return await self._show(row)
        await self._retire(row, old_ids)
        return True

    async def _shrink(self, row: LiveRow) -> bool:
        """The row's message becomes its short text: every part but the last is deleted and the
        last is edited."""
        dropped = row.message_ids[:-1]
        row.parts, row.message_ids = [row.short], row.message_ids[-1:]
        self._store.save(row)
        await self._retire(row, dropped, moved=False)
        return await self._show(row)

    async def _remove(self, row: LiveRow) -> bool:
        """Delete a line and its row."""
        self._store.delete(row.chat_id, row.subject)
        await self._retire(row, row.message_ids, moved=False)
        return True

    async def _retire(self, row: LiveRow, message_ids: list[int], *,
                      moved: bool = True) -> list[int]:
        """Delete these parts of the row's message; the ids Telegram did not delete. Telegram
        deletes no message older than 48 hours: when a newer message replaces the parts (`moved`)
        such a part is edited to point below, without buttons; else it is left as it is."""
        refused = []
        for message_id in message_ids:
            try:
                await self._notifier.delete_message(row.chat_id, message_id)
            except Exception as e:
                refused.append(message_id)
                if not moved:
                    logger.warning("Live message %s: a part not deleted: %s", row.subject,
                                   type(e).__name__)
                    continue
                try:
                    await self._notifier.edit_message(
                        row.chat_id, message_id,
                        tr("Moved: the newest message about this is below."),
                    )
                except Exception as e:
                    logger.warning("Message %s neither deleted nor edited: %s", message_id,
                                   type(e).__name__)
        return refused

    def _stamp(self) -> str:
        return self._now().isoformat()


class Press:
    """A press's entry in a live message's log. It is found by its id in the subject's current row,
    so it follows a newer message that took the log over."""

    def __init__(self, live: LiveMessages, chat_id: str, subject: str, entry_id: int):
        self._live = live
        self._chat_id = chat_id
        self._subject = subject
        self._id = entry_id

    async def add(self, piece: Linked | str) -> bool:
        """A result of the press, after the entry's others; whether the message shows it now, the
        entry whole."""
        return await self._live._add(self._chat_id, self._subject, self._id, piece)

    async def end(self) -> None:
        """The press has run: the entry's ⏳ goes. A second call does nothing."""
        await self._live._end(self._chat_id, self._subject, self._id)


def _can_take(row: LiveRow, family: str) -> bool:
    """Whether an owner of `family` may take the row over: a message with buttons of another
    family waits for the operator."""
    return not row.buttons or row.family == family


def _merged(own: LiveRow | None, taken: list[LiveRow]) -> tuple[list[Entry], int]:
    """The log of every row taken over, the rows oldest-touched first, and the highest id. The own
    row's entries keep their ids (a running press finds its entry by id). Another subject's entries
    get new ids above every id in use and lose their ⏳: no press finds them under this subject."""
    seq = max((r.seq for r in taken), default=0)
    log = []
    for r in sorted(taken, key=lambda r: r.touched_at):
        for entry in r.log:
            if r is not own:
                seq += 1
                entry = dataclasses.replace(entry, id=seq, pending=False)
            log.append(entry)
    _trim(log)
    return log, seq


def _trim(log: list[Entry], *, last: Entry | None = None) -> None:
    """Cut `log` to LOG_ENTRIES by dropping its oldest entries that do not run any more. A pending
    entry is never dropped, nor `last` (an entry just added): the log holds more until one ends."""
    while len(log) > LOG_ENTRIES:
        done = next((i for i, e in enumerate(log) if not e.pending and e is not last), None)
        if done is None:
            break
        del log[done]


def _as_linked(text: Linked | str) -> Linked:
    return text if isinstance(text, Linked) else Linked(text)


def _failed(what: str, subject: str, e: Exception) -> None:
    logger.warning("Live message %s: %s failed: %s", subject, what, type(e).__name__)
