"""A PosterRun for the posting tests' fake posters: what a tool printed, parsed as the real poster parses it."""
from __future__ import annotations

from typing import Any, Callable

from orchestrator.reviewer.commands import CommandResult
from orchestrator.reviewer.poster import PosterRun, parsed_run
from orchestrator.reviewer.poster_output import (
    parse_replies_results, parse_replies_steps, parse_review_confirm, parse_review_dry_run,
)


def fake_run(stdout: str, returncode: int = 0, timed_out: bool = False, *, parse: Callable[[str], Any],
             confirm: bool, stderr: str = "", timeout: float = 0.0) -> PosterRun:
    return parsed_run(CommandResult(returncode, stdout, stderr, timed_out, timeout), parse, confirm)


def scripted_run(result: str | CommandResult, *, replies: bool, confirm: bool) -> PosterRun:
    """A scripted result (a str is the stdout of an exit 0) as the PosterRun of the run `replies`/`confirm` say."""
    if replies:
        parse = parse_replies_results if confirm else parse_replies_steps
    else:
        parse = parse_review_confirm if confirm else parse_review_dry_run
    if isinstance(result, str):
        result = CommandResult(0, result, "", False)
    return parsed_run(result, parse, confirm)
