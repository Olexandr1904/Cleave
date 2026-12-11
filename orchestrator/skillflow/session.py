"""One turn of the skill session: the `claude` run that works a ticket with a skill, Cleave's own or the repo's — its
scrubbed environment with the build's variables, Cleave's own settings file, and how the turn ended."""
from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from config.schemas import SkillFlowConfig
from health.validators import CLAUDE_ENV_KEYS
from integrations.llm.claude_code_adapter import BASH_TIMEOUT_DEFAULTS
from orchestrator.reviewer.commands import NO_HOST_GIT_ENV
from orchestrator.reviewer.session import ATTRIBUTION_OFF, _outcome, _secret_rules
from orchestrator.safety_rules import HARD_SAFETY_RULES
from orchestrator.skillflow.build_slot import HOOK_TIMEOUT, SLOTTED_IDLE_STALL_SECONDS

SKILL_TOOLS = ("Read", "Write", "Edit", "Glob", "Grep", "Bash", "Skill", "Agent", "TodoWrite")
SKILL_MAX_TURNS = 1000            # the wall clock is the real limit
# No sandbox bounds this session (it builds with the host's toolchain), so these rules carry the refusals: no forge
# or network client, no keychain, no git that reaches or rewires a remote or a credential (Cleave's own git calls
# fetch and push), no read of the host's credential files.
DENY = (
    "Bash(gh:*)", "Bash(glab:*)", "Bash(curl:*)", "Bash(wget:*)", "Bash(security:*)",
    "Bash(git push:*)", "Bash(git fetch:*)", "Bash(git pull:*)", "Bash(git ls-remote:*)",
    "Bash(git remote:*)", "Bash(git config:*)", "Bash(git credential:*)",
    "Read(~/.git-credentials)", "Read(~/.netrc)", "Read(~/.config/gh/**)",
    "Read(~/.config/glab-cli/**)", "Read(~/Library/Application Support/glab-cli/**)",
)
# A manual run's session that passes a skill `unattended` skips the skill's stop before code (seen live: sessions
# added it themselves). The hook reads the call's JSON on stdin; exit 2 refuses the call and hands the session the
# stderr line.
_INTERACTIVE_HOOKS = {"PreToolUse": [{"matcher": "Skill", "hooks": [{"type": "command", "command": (
    "/usr/bin/grep -Eq '\"tool_input\" *: *[{][^}]*unattended' && "
    "{ echo 'This session is interactive: call the skill without unattended, and make its stops.' >&2; exit 2; }; "
    "exit 0")}]}]}
# The CLI's wording when --resume names a session id it does not know: the cut turn ended before the CLI made the
# session, so it starts cold. Any other failure of that resume may leave a session that holds work.
_NO_SESSION = "no conversation found"


class MissingBuildVariable(Exception):
    """A build_env variable the host does not set; str(e) is its name."""


@dataclass(frozen=True)
class TurnOutcome:
    kind: str                     # "ok" | "quota" | "login" | "failed"
    text: str = ""
    error: str = ""
    retry_at: datetime | None = None
    cost_usd: float = 0.0
    turns: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    no_session: bool = False      # the CLI knows no session of that id


def skill_env(
    environ: Mapping[str, str], build_env: list[str], author_name: str, author_email: str, *,
    cleave_attribution: bool = True,
) -> dict[str, str]:
    """The session's whole environment: a few host variables, the repo's build variables, git without prompts or
    host config and with Cleave's author, and the Bash timeouts a build needs — no forge, tracker, Telegram or
    Claude API secret. Without `cleave_attribution` the name and email are the host's own git identity, and git
    gets them as its user.name and user.email: no author or committer is set."""
    for name in build_env:
        if name not in environ:
            raise MissingBuildVariable(name)
    if cleave_attribution:
        identity = {"GIT_AUTHOR_NAME": author_name, "GIT_AUTHOR_EMAIL": author_email,
                    "GIT_COMMITTER_NAME": author_name, "GIT_COMMITTER_EMAIL": author_email}
    else:
        # The session's git reads no host config (NO_HOST_GIT_ENV): the host's identity is handed to it here.
        # author.* and committer.* too: in the checkout's own config, which the session can write, they would win
        # over user.*.
        pairs = [(f"{who}.name", author_name) for who in ("user", "author", "committer")]
        pairs += [(f"{who}.email", author_email) for who in ("user", "author", "committer")]
        identity = {"GIT_CONFIG_COUNT": str(len(pairs))}
        for i, (key, value) in enumerate(pairs):
            identity |= {f"GIT_CONFIG_KEY_{i}": key, f"GIT_CONFIG_VALUE_{i}": value}
        # ... and a build variable does not set an author either.
        build_env = [name for name in build_env if not name.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))]
    return {
        **{k: environ[k] for k in CLAUDE_ENV_KEYS if k in environ},
        **{name: environ[name] for name in build_env},
        # Cleave's own variables come last: a build variable never brings back the host's git config, a prompt or
        # another author.
        **NO_HOST_GIT_ENV,
        **identity,
        **BASH_TIMEOUT_DEFAULTS,
    }


def skill_settings_json(secret_paths: list[Path], *, interactive: bool, slot_hook: str = "",
                        cleave_attribution: bool = True) -> dict:
    """Cleave's own settings file for the session: the DENY rules and a Read deny for each secret; for a manual
    run's session, the hook that refuses a skill its unattended mode; with `slot_hook` (build_slot.hook_command),
    the hook that puts each Bash build in the host's build slot; without `cleave_attribution`, the attribution
    settings turned off. No sandbox: the session builds and needs the host's toolchain."""
    settings: dict = {"permissions": {"deny": [*DENY, *(f"Read({s})" for s in _secret_rules(secret_paths))]}}
    pre_tool_use = [*(_INTERACTIVE_HOOKS["PreToolUse"] if interactive else [])]
    if slot_hook:
        pre_tool_use.append({"matcher": "Bash", "hooks": [
            {"type": "command", "command": slot_hook, "timeout": HOOK_TIMEOUT}]})
    if pre_tool_use:
        settings["hooks"] = {"PreToolUse": pre_tool_use}
    if not cleave_attribution:
        settings.update(ATTRIBUTION_OFF)
    return settings


async def run_turn(
    llm, *, checkout_dir: Path, session_dir: Path, prompt: str, session_id: str, resume: bool, model: str,
    cfg: SkillFlowConfig, secret_paths: list[Path], env: dict[str, str], turn: int, interactive: bool,
    plugin_dir: Path | None = None, slot_hook: str = "", cleave_attribution: bool = True,
) -> TurnOutcome:
    """Run one turn of the skill session and classify how it ended; never raises for a failed run. A failed
    --resume fails the turn: a cold start would drop the session's work so far. --strict-mcp-config without
    --mcp-config: no MCP server configured on the host loads. `plugin_dir`: the run's own copy of Cleave's plugin,
    loaded on every turn, a resumed one too, for a run of a Cleave skill. `slot_hook`: see skill_settings_json; with
    it the stream may stay silent for SLOTTED_IDLE_STALL_SECONDS, as a build that waits for the slot keeps it.
    `cleave_attribution`: the repo's git.cleave_attribution (skill_settings_json)."""
    session_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    settings = session_dir / "settings.json"
    settings_json = skill_settings_json(secret_paths, interactive=interactive, slot_hook=slot_hook,
                                        cleave_attribution=cleave_attribution)
    settings.write_text(json.dumps(settings_json, indent=2) + "\n", encoding="utf-8")
    try:
        response = await llm.execute_in_workspace(
            prompt=prompt,
            cwd=str(checkout_dir),
            model=model,
            effort=cfg.effort,
            timeout=cfg.timeout_seconds,
            max_turns=SKILL_MAX_TURNS,
            system=HARD_SAFETY_RULES,
            env=env,
            session_id=session_id,
            resume=resume,
            resume_fallback=False,
            raw_allowed_tools=list(SKILL_TOOLS),
            extra_args=["--settings", str(settings), "--strict-mcp-config",
                        *([] if plugin_dir is None else ["--plugin-dir", str(plugin_dir)])],
            progress_log_path=session_dir / "progress.log",
            idle_stall_seconds=SLOTTED_IDLE_STALL_SECONDS if slot_hook else 0,
            raw_stream_path=session_dir / f"stream-{turn}.jsonl",
        )
    except Exception as e:
        o = _outcome(e)
        # Read from the whole text: the error is cut to one short line, and the CLI's words may sit past the cut.
        # A CLIError keeps the CLI's own error text apart, and it is not always in str(e).
        texts = (str(e), str(getattr(e, "result_error", "") or ""))
        return TurnOutcome(o.kind, error=o.error, retry_at=o.retry_at, cost_usd=o.cost_usd, turns=o.turns,
                           no_session=any(_NO_SESSION in text.casefold() for text in texts))
    return TurnOutcome("ok", text=response.content, cost_usd=response.cost_usd, turns=response.num_turns,
                       tokens_in=response.input_tokens, tokens_out=response.output_tokens)
