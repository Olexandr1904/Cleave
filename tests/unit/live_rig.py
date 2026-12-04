# tests/unit/live_rig.py — the live layer over a fake notifier, for its tests and its callers'
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from orchestrator.reviewer.db import connect
from orchestrator.tg_live import LiveMessages, LiveStore

T0 = datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)


class Clock:
    """A UTC clock that moves only when told: set `t`, or advance(minutes=…)."""

    def __init__(self, start: datetime = T0):
        self.t = start

    def now(self) -> datetime:
        return self.t

    def advance(self, **delta) -> None:
        self.t += timedelta(**delta)


class FakeNotifier:
    """Records what is done to Telegram; sent messages get the ids 1001, 1002, … A message id in
    `fail_delete` or `fail_edit`, or a text in `fail_send`, makes that call raise an error whose
    text holds a token; an id in `gone` makes its edit raise as Telegram does for a deleted
    message, and one in `edit_errors` raises the text it maps to."""

    def __init__(self):
        self.sent: list[tuple[str, str, dict]] = []
        self.edits: list[tuple[int, str, dict]] = []
        self.buttons_set: list[tuple[int, list | None]] = []
        self.deleted: list[int] = []
        self.fail_delete: set[int] = set()
        self.fail_edit: set[int] = set()
        self.fail_send: set[str] = set()
        self.gone: set[int] = set()
        self.edit_errors: dict[int, str] = {}
        self._next_id = 1001

    async def send_message(self, chat_id, text, buttons=None, reply_to_message_id=None,
                           links=None) -> int:
        if text in self.fail_send:
            raise RuntimeError("token 123")
        kw = {"buttons": buttons, "reply_to_message_id": reply_to_message_id, "links": links}
        self.sent.append((chat_id, text, kw))
        self._next_id += 1
        return self._next_id - 1

    async def edit_message(self, chat_id, message_id, text, buttons=None, links=None):
        if message_id in self.gone:
            raise RuntimeError("Message to edit not found")
        if message_id in self.edit_errors:
            raise RuntimeError(self.edit_errors[message_id])
        if message_id in self.fail_edit:
            raise RuntimeError("token 123")
        self.edits.append(
            (message_id, text, {"buttons": buttons or None, "links": list(links or [])}))

    async def set_buttons(self, chat_id, message_id, buttons):
        self.buttons_set.append((message_id, buttons))

    async def delete_message(self, chat_id, message_id):
        if message_id in self.fail_delete:
            raise RuntimeError("token 123")
        self.deleted.append(message_id)


def live_rig(tmp_path) -> tuple[LiveMessages, FakeNotifier, Clock]:
    """A live layer on a new reviewer.db under `tmp_path`, its fake notifier, and its clock at
    T0; the host's local time is 12:22."""
    tg, clock = FakeNotifier(), Clock()
    store = LiveStore(connect(tmp_path / "reviewer.db"))
    return LiveMessages(tg, store, now=clock.now, local_time=lambda: time(12, 22)), tg, clock
