"""Status handler — formats the daemon's status and its skill runs for Telegram responses."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from orchestrator.skillflow.models import SkillRun
from orchestrator.tg_i18n import tr

logger = logging.getLogger(__name__)

_REASON_CHARS = 160
# The skill runs /status counts: those that wait for the operator, and those that work. A run in any other state the
# reader gives (pr_open) is in neither.
_RUN_WAITS = ("waiting", "stopped", "interrupted", "no_change")
_RUN_WORKS = ("queued", "running", "gates", "deferred")
_RUN_REASON_CHARS = 80


def _first_line(text: Any, chars: int = _REASON_CHARS) -> str:
    """The first non-empty line of `text` (not a str: ""), cut to `chars` with an ellipsis."""
    if not isinstance(text, str):
        return ""
    line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return line[:chars] + "…" if len(line) > chars else line


def _run_waits_for(run: SkillRun) -> str:
    """What a run that waits for the operator waits on. Its reason and outcome are the skill flow's own words."""
    if run.state == "waiting":
        return tr("a question")
    if run.state == "stopped":
        reason = _first_line(run.reason, _RUN_REASON_CHARS)
        return tr("stopped: {reason}", reason=reason) if reason else tr("stopped by the skill")
    if run.state == "interrupted":
        return tr("interrupted by a restart")
    outcome = _first_line(run.outcome, _RUN_REASON_CHARS)
    return tr("no change: {outcome}", outcome=outcome) if outcome else tr("no change")


def _run_wait_line(run: SkillRun) -> str:
    """What a run waits on, under the line that names its state: the state is not said again."""
    if run.state == "stopped":
        reason = _first_line(run.reason, _RUN_REASON_CHARS)
        what = reason or tr("the skill stopped")
    elif run.state == "no_change":
        outcome = _first_line(run.outcome, _RUN_REASON_CHARS)
        what = tr("no change — {outcome}", outcome=outcome) if outcome else tr("no change")
    else:
        what = _run_waits_for(run)
    return tr("Waiting for you: {what}", what=what)


def _since(run: SkillRun) -> str:
    """When the run entered its state (a run stored before state_at: its last save), as UTC; "" when unreadable."""
    try:
        at = datetime.fromisoformat(run.state_at or run.updated_at)
    except (TypeError, ValueError):
        return ""
    return at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")


def _format_duration(seconds: float) -> str:
    """Format seconds into human-readable duration."""
    if seconds < 60:
        return tr("{s}s", s=int(seconds))
    if seconds < 3600:
        return tr("{m}m", m=int(seconds // 60))
    hours = int(seconds // 3600)
    days = hours // 24
    if days > 0:
        remaining_hours = hours % 24
        return tr("{d}d {h}h", d=days, h=remaining_hours)
    return tr("{h}h {m}m", h=hours, m=int((seconds % 3600) // 60))


class StatusHandler:
    """Formats the status summary, the skill runs block and one run."""

    def __init__(self, jira_base_url: str = "") -> None:
        self._jira_base_url = jira_base_url.rstrip("/")

    def format_summary(self, mode: str, uptime_seconds: float, last_poll_ago_seconds: float) -> str:
        """The summary's head: the mode, the uptime and when a tracker last answered the label scan."""
        lines = [
            tr("Cleave Status"),
            "",
            tr("Mode: {mode}", mode=mode),
            tr("Uptime: {duration}", duration=_format_duration(uptime_seconds)),
            tr("Last Jira poll: {duration} ago", duration=_format_duration(last_poll_ago_seconds)),
        ]
        return "\n".join(lines)

    def format_runs(self, runs: list[SkillRun]) -> str:
        """The skill runs that wait for the operator, a line each, and those that work, on one line; "" when none
        waits or works."""
        waiting = [run for run in runs if run.state in _RUN_WAITS]
        working = [run for run in runs if run.state in _RUN_WORKS]
        if not waiting and not working:
            return ""
        lines = [tr("Skill runs")]
        if waiting:
            lines.append(tr("Waiting for you ({n}):", n=len(waiting)))
            lines += [f"  {run.ticket_id} — {_run_waits_for(run)}" for run in waiting]
        if working:
            lines.append(tr("Working ({n}): {keys}", n=len(working), keys=", ".join(r.ticket_id for r in working)))
        return "\n".join(lines)

    def format_run(self, run: SkillRun) -> str:
        """One skill run: its key and title, its state, what it waits on (and, stopped or interrupted, the step
        Approve continues from) or the phase it works in, its PR, and since when it is in its state (left out when
        its time cannot be read)."""
        lines = [f"{run.ticket_id} — {run.summary}" if run.summary else run.ticket_id, "",
                 tr("Skill run: {state}", state=run.state)]
        if run.state in _RUN_WAITS:
            lines.append(_run_wait_line(run))
            if run.state in ("stopped", "interrupted"):
                lines.append(tr("Step: {phase}", phase=run.phase))
        elif run.state in _RUN_WORKS:
            lines.append(tr("Working: {phase}", phase=run.phase))
        if run.pr_url:
            lines.append(f"PR: {run.pr_url}")
        if since := _since(run):
            lines.append(tr("Since: {time} UTC", time=since))
        return "\n".join(lines)
