"""Tests for main.py startup branching with zero projects."""

from __future__ import annotations

import asyncio
import logging
import socket
import sqlite3
import threading
from unittest.mock import patch

import pytest
from telegram.error import TimedOut
from telegram.ext import Application

import main
from dashboard import settings_store
from health.credentials import CredentialHealth
from orchestrator.orchestrator import Orchestrator


def test_main_runs_dashboard_with_zero_projects(tmp_path):
    """With zero projects, main() must NOT early-exit before the dashboard.

    Before the fix, main.py returned 0 immediately when projects was empty.
    After: asyncio.run(_run_and_close()) must be reached.
    """
    cfg = tmp_path / "config-live"
    (cfg / "projects").mkdir(parents=True)
    global_yaml = _MINIMAL_GLOBAL_YAML.format(
        ws=tmp_path / "ws",
        log=tmp_path / "log",
        db=tmp_path / "events.db",
        rv=tmp_path / "rv" / "reviewer.db",
    )
    (cfg / "global.yaml").write_text(global_yaml, encoding="utf-8")

    reached = {"run_all": False}

    def fake_asyncio_run(coro):
        reached["run_all"] = True
        coro.close()

    with patch("asyncio.run", side_effect=fake_asyncio_run):
        rc = main.main(["--config", str(cfg)])

    assert reached["run_all"], (
        "main() must reach asyncio.run(_run_and_close()) even with zero projects"
    )
    assert rc == 0


def _start_that_fails(tmp_path, monkeypatch, error, *, telegram: bool = False, dashboard: str = "enabled: false"):
    """main() over a config with no project, expected to raise `error`; the dashboard's section is `dashboard`, and
    with `telegram` a bot token is set. Returns the names of the threads the start left that keep a process alive:
    those that are not daemon threads (the event store's connection has one) and have not ended 5 s later. With such
    a thread, a daemon whose main() has raised never exits, so launchd never starts it again."""
    cfg = tmp_path / "config-live"
    (cfg / "projects").mkdir(parents=True)
    global_yaml = _MINIMAL_GLOBAL_YAML.format(
        ws=tmp_path / "ws", log=tmp_path / "log", db=tmp_path / "events.db", rv=tmp_path / "rv" / "reviewer.db",
    )
    if telegram:
        global_yaml = global_yaml.replace("bot_token: ''", "bot_token: '123:not-a-real-bot-token'", 1)
        global_yaml = global_yaml.replace("default_chat_id: ''", "default_chat_id: '42'", 1)
    global_yaml += f"dashboard:\n  {dashboard}\n  db_path: {tmp_path / 'events.db'}\n"
    (cfg / "global.yaml").write_text(global_yaml, encoding="utf-8")

    async def idle(self, stop):
        self.first_round.set()
        await stop.wait()

    monkeypatch.setattr(CredentialHealth, "run", idle)
    monkeypatch.setenv("GRADLE_USER_HOME", str(tmp_path / "gradle"))   # main caps build memory there
    root = logging.getLogger()
    before_handlers = list(root.handlers)
    monkeypatch.setattr(root, "handlers", list(before_handlers))   # main adds its log file's handler
    before = set(threading.enumerate())
    try:
        with pytest.raises(error):
            main.main(["--config", str(cfg)])
    finally:
        for handler in root.handlers:
            if handler not in before_handlers:
                handler.close()
    kept = [t for t in threading.enumerate() if t not in before and not t.daemon]
    for thread in kept:
        thread.join(timeout=5)
    return [t.name for t in kept if t.is_alive()]


def test_a_failed_telegram_start_leaves_no_thread_that_keeps_the_process_alive(tmp_path, monkeypatch):
    """Right after a boot the network may not be up yet, and the bot's start times out."""
    async def no_network(self):
        await asyncio.sleep(0.3)   # a timeout takes its time: the start's own events are stored by then
        raise TimedOut()

    monkeypatch.setattr(Application, "initialize", no_network)   # the bot's first request, as the adapter makes it

    assert _start_that_fails(tmp_path, monkeypatch, TimedOut, telegram=True) == []


def test_a_start_that_fails_before_the_bot_leaves_no_such_thread_either(tmp_path, monkeypatch):
    """Any step after the event store is opened: here the settings table, on a database that is locked."""
    async def locked(conn):
        await asyncio.sleep(0.3)
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(settings_store, "init_settings", locked)

    assert _start_that_fails(tmp_path, monkeypatch, sqlite3.OperationalError) == []


def test_a_dashboard_port_that_is_taken_leaves_no_such_thread_either(tmp_path, monkeypatch):
    """The dashboard's server ends the process itself (SystemExit) when it cannot bind its port."""
    async def forever(self):
        await asyncio.Event().wait()

    monkeypatch.setattr(Orchestrator, "run", forever)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen(1)
        dashboard = f"enabled: true\n  host: 127.0.0.1\n  port: {taken.getsockname()[1]}"

        assert _start_that_fails(tmp_path, monkeypatch, SystemExit, dashboard=dashboard) == []


_MINIMAL_GLOBAL_YAML = """\
telegram:
  bot_token: ''
  default_chat_id: ''
claude:
  api_key: ''
workspaces:
  base_dir: {ws}
  max_age_days: 14
  min_free_disk_gb: 0
  max_workspace_size_gb: 2
defaults:
  poll_interval_seconds: 300
  max_iterations:
    scope_guard: 1
    fix: 1
    qa: 1
    dev: 1
  max_parallel_tickets: 1
  pr_comment_fetch_delay_minutes: 30
logging:
  level: WARNING
  dir: {log}
heartbeat:
  enabled: false
  interval_hours: 24
  send_at: '09:00'
operator:
  role: ''
  stack: []
  preferences:
    code_style: ''
    commit_format: ''
  rules: []
reviewer:
  db_path: {rv}
"""
