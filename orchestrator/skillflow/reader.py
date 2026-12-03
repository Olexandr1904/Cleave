"""The reader's session: one restricted `claude` run that reads a run's plan with Cleave's review-plan skill and can
write nothing — its tool allowlist, Cleave's own settings file with the reviewer's sandbox, and how it ended."""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from config.schemas import REVIEW_SKILL
from orchestrator.reviewer.session import (
    _DENY,
    _GLOB_CHARS,
    READ_ONLY_GIT,
    _outcome,
    _rule_path,
    _secret_rules,
    session_env,
)
from orchestrator.skillflow.session import TurnOutcome

READER_TOOLS = "Read,Grep,Glob,Bash,Skill"     # the built-in tools the session has at all
READER_MAX_TURNS = 200
READER_TIMEOUT = 1800                           # seconds


def reader_allowed_tools() -> list[str]:
    """The whole --allowedTools list: the read tools, the review-plan skill and the reviewer's read-only git."""
    return ["Read", "Grep", "Glob", f"Skill({REVIEW_SKILL})", f"Skill({REVIEW_SKILL} *)",
            *(f"Bash(git {sub}:*)" for sub in READ_ONLY_GIT)]


def reader_settings_json(secret_paths: list[Path], dirs: list[Path]) -> dict:
    """Cleave's own settings file for the reader. `dirs`: the session's working directories, the checkout first.
    The reviewer's sandbox bounds every command: no secret reads, no reads outside the working directories, no
    write anywhere, no network. The deny rules also refuse every tool that writes, starts an agent or reaches the
    network."""
    secrets = _secret_rules(secret_paths)
    return {
        "permissions": {
            "deny": [*_DENY, "Write", "Edit", "NotebookEdit", "Agent", "WebFetch", "WebSearch",
                     *(f"Read({s})" for s in secrets)],
            "blockReadsOutsideWorkingDirectories": True,
        },
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,
            "allowUnsandboxedCommands": False,
            # The default (true) runs any sandboxed command without an allow rule: keep the allowlist the gate.
            "autoAllowBashIfSandboxed": False,
            "excludedCommands": [],
            "filesystem": {
                # ~/.gitconfig: the read block re-opens it to git; the session's git ignores it anyway.
                "denyRead": [*secrets, "~/.git-credentials", "~/.gitconfig"],
                # The working directories are writable by default.
                "denyWrite": [f"{_rule_path(d.resolve())}/**" for d in dirs],
                "allowWrite": [],
            },
            "network": {"allowedDomains": [], "strictAllowlist": True},
        },
    }


async def run_reader(
    llm, *, checkout_dir: Path, session_dir: Path, prompt: str, model: str, effort: str,
    secret_paths: list[Path], environ: Mapping[str, str], plugin_source: Path, add_dirs: list[Path], number: int,
) -> TurnOutcome:
    """Run the reader's session, a new one, and classify how it ended; never raises for a failed run (cancellation
    passes). `plugin_source`: Cleave's own plugin, the only one that holds the review-plan skill. `number`: which of
    the run's reader sessions this is; it names the stream file. --strict-mcp-config without --mcp-config: no MCP
    server configured on the host loads."""
    # Each directory as given and as resolved: the settings' denyWrite is built from the resolved paths.
    for directory in (checkout_dir, checkout_dir.resolve(), *add_dirs, *(d.resolve() for d in add_dirs)):
        if any(c in str(directory) for c in _GLOB_CHARS):
            return TurnOutcome("failed", error=(
                f"working directory {directory} holds *, ? or [: the session's permission rules would read it "
                "as a pattern"))
    settings = session_dir / "settings.json"
    try:
        session_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        settings.write_text(json.dumps(reader_settings_json(secret_paths, [checkout_dir, *add_dirs]), indent=2)
                            + "\n", encoding="utf-8")
    except OSError as e:
        # The class only: its text holds paths.
        return TurnOutcome("failed", error=f"the reader's settings file not written: {type(e).__name__}")
    try:
        response = await llm.execute_in_workspace(
            prompt=prompt,
            cwd=str(checkout_dir),
            model=model,
            effort=effort,
            timeout=READER_TIMEOUT,
            max_turns=READER_MAX_TURNS,
            add_dirs=[str(d) for d in add_dirs],
            env=session_env(environ),
            raw_allowed_tools=reader_allowed_tools(),
            extra_args=["--restricted", "--settings", str(settings), "--tools", READER_TOOLS, "--strict-mcp-config",
                        "--plugin-dir", str(plugin_source)],
            progress_log_path=session_dir / "progress.log",
            raw_stream_path=session_dir / f"stream-{number}.jsonl",
        )
    except Exception as e:
        o = _outcome(e)
        return TurnOutcome(o.kind, error=o.error, retry_at=o.retry_at, cost_usd=o.cost_usd, turns=o.turns)
    return TurnOutcome("ok", text=response.content, cost_usd=response.cost_usd, turns=response.num_turns,
                       tokens_in=response.input_tokens, tokens_out=response.output_tokens)
