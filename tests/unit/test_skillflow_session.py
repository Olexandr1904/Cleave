# tests/unit/test_skillflow_session.py
from __future__ import annotations
import json
import subprocess
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
import pytest
from config.schemas import SkillFlowConfig
from integrations.llm.claude_code_adapter import CLIError, QuotaExhaustedError
from integrations.llm.llm_interface import LLMResponse
from orchestrator.skillflow.build_slot import HOOK_TIMEOUT, SLOTTED_IDLE_STALL_SECONDS
from orchestrator.skillflow.session import (
    SKILL_MAX_TURNS, SKILL_TOOLS, MissingBuildVariable, run_turn, skill_env, skill_settings_json,
)

RESET = datetime(2026, 11, 16, 15, 0, tzinfo=timezone.utc)
Response = partial(LLMResponse, input_tokens=0, output_tokens=0)


class FakeLLM:
    """Records execute_in_workspace kwargs; returns or raises the next item."""

    def __init__(self, items: list) -> None:
        self.items = list(items)
        self.calls: list[dict] = []

    async def execute_in_workspace(self, **kwargs) -> LLMResponse:
        self.calls.append(kwargs)
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


async def turn(llm, tmp_path, resume, plugin_dir=None):
    return await run_turn(
        llm, checkout_dir=tmp_path / "checkout", session_dir=tmp_path / "session", prompt="the prompt",
        session_id="sid", resume=resume, model="claude-opus-5-5", cfg=SkillFlowConfig(effort="xhigh"),
        secret_paths=[], env={"HOME": "/h"}, turn=1, interactive=False,
        **({} if plugin_dir is None else {"plugin_dir": plugin_dir}),
    )


def test_env_is_scrubbed_and_carries_the_build(monkeypatch):
    environ = {"HOME": "/h", "PATH": "/bin", "JAVA_HOME": "/jdk", "GITHUB_TOKEN": "t", "TELEGRAM_BOT_TOKEN": "t",
               "ANTHROPIC_API_KEY": "k", "JIRA_API_TOKEN": "t"}
    env = skill_env(environ, ["JAVA_HOME"], "Cleave Bot", "cleave@pipeline.local")
    assert env["JAVA_HOME"] == "/jdk" and env["HOME"] == "/h"
    assert not {"GITHUB_TOKEN", "TELEGRAM_BOT_TOKEN", "ANTHROPIC_API_KEY", "JIRA_API_TOKEN"} & env.keys()
    assert env["GIT_CONFIG_GLOBAL"] == "/dev/null" and env["GIT_TERMINAL_PROMPT"] == "0"
    assert (env["GIT_AUTHOR_NAME"], env["GIT_COMMITTER_EMAIL"]) == ("Cleave Bot", "cleave@pipeline.local")
    assert env["BASH_MAX_TIMEOUT_MS"] == "1500000" and env["BASH_DEFAULT_TIMEOUT_MS"] == "900000"


def test_env_names_a_missing_build_variable():
    with pytest.raises(MissingBuildVariable, match="ANDROID_HOME"):
        skill_env({"HOME": "/h"}, ["ANDROID_HOME"], "a", "b")


def test_settings_deny_the_network_and_the_secrets(tmp_path):
    (tmp_path / ".env").write_text("X=1")
    deny = skill_settings_json([tmp_path / ".env"], interactive=False)["permissions"]["deny"]
    assert {"Bash(gh:*)", "Bash(git push:*)", "Bash(git config:*)", "Bash(curl:*)", "Bash(security:*)"} <= set(deny)
    assert any(rule.startswith("Read(") and rule.endswith("/.env)") for rule in deny)
    assert {"Read(~/.config/gh/**)", "Read(~/.config/glab-cli/**)",
            "Read(~/Library/Application Support/glab-cli/**)"} <= set(deny)
    assert "sandbox" not in skill_settings_json([], interactive=False)


def _skill_hook(settings: dict) -> str:
    [entry] = settings["hooks"]["PreToolUse"]
    [hook] = entry["hooks"]
    assert entry["matcher"] == "Skill" and hook["type"] == "command"
    return hook["command"]


def _call(command: str, tool_input: dict) -> subprocess.CompletedProcess:
    """The hook command run as the CLI runs it, on the PreToolUse input of a Skill call."""
    payload = {"session_id": "sid", "transcript_path": "/h/.claude/projects/x/sid.jsonl", "cwd": "/repo",
               "permission_mode": "default", "hook_event_name": "PreToolUse", "tool_name": "Skill",
               "tool_input": tool_input}
    return subprocess.run(["/bin/sh", "-c", command], input=json.dumps(payload), capture_output=True, text=True,
                          timeout=10, check=False)


def test_an_interactive_session_may_not_call_a_skill_unattended():
    # Seen live: a manual run's session passed `unattended` to the skill itself and skipped its stop before code.
    command = _skill_hook(skill_settings_json([], interactive=True))
    refused = _call(command, {"skill": "fix-this", "args": "ACME-1 unattended"})
    assert refused.returncode == 2 and "This session is interactive" in refused.stderr
    for allowed in ({"skill": "fix-this", "args": "ACME-1"}, {"skill": "code-review", "args": "xhigh"},
                    {"skill": "superpowers:test-driven-development"}):
        assert _call(command, allowed).returncode == 0, allowed


def test_an_unattended_session_has_no_hook():
    assert "hooks" not in skill_settings_json([], interactive=False)


@pytest.mark.parametrize("interactive", [True, False])
def test_the_slot_hook_runs_on_bash_beside_the_mode_hook(interactive):
    hooks = skill_settings_json([], interactive=interactive, slot_hook="slot-hook")["hooks"]["PreToolUse"]
    bash = [group for group in hooks if group["matcher"] == "Bash"]
    assert bash == [{"matcher": "Bash", "hooks": [{"type": "command", "command": "slot-hook",
                                                   "timeout": HOOK_TIMEOUT}]}]
    assert [group["matcher"] for group in hooks] == (["Skill", "Bash"] if interactive else ["Bash"])


async def test_the_turns_settings_carry_the_hook_of_its_mode(tmp_path):
    llm = FakeLLM([Response("done"), Response("done")])
    for interactive in (True, False):
        await run_turn(
            llm, checkout_dir=tmp_path / "checkout", session_dir=tmp_path / "session", prompt="the prompt",
            session_id="sid", resume=False, model="claude-opus-5-5", cfg=SkillFlowConfig(), secret_paths=[],
            env={"HOME": "/h"}, turn=1, interactive=interactive,
        )
        args = llm.calls[-1]["extra_args"]
        settings = json.loads(Path(args[args.index("--settings") + 1]).read_text())
        assert ("hooks" in settings) is interactive


async def test_first_turn_starts_a_session(tmp_path):
    llm = FakeLLM([Response("ACME-1 | fixed | needs user: no", cost_usd=1.5, num_turns=40)])
    out = await turn(llm, tmp_path, resume=False)
    call = llm.calls[0]
    assert (out.kind, out.text, out.cost_usd, out.turns) == ("ok", "ACME-1 | fixed | needs user: no", 1.5, 40)
    assert call["session_id"] == "sid" and call["resume"] is False and call["resume_fallback"] is False
    assert call["cwd"] == str(tmp_path / "checkout") and call["max_turns"] == SKILL_MAX_TURNS
    assert call["raw_allowed_tools"] == list(SKILL_TOOLS) and "allowed_tools" not in call
    assert "--strict-mcp-config" in call["extra_args"] and "--restricted" not in call["extra_args"]
    settings = Path(call["extra_args"][call["extra_args"].index("--settings") + 1])
    assert json.loads(settings.read_text())["permissions"]["deny"]
    assert "HARD SAFETY RULES" in call["system"] and call["timeout"] == 14400 and call["effort"] == "xhigh"
    assert call["raw_stream_path"].name == "stream-1.jsonl"


async def test_an_ok_turn_carries_its_tokens(tmp_path):
    out = await turn(FakeLLM([Response("done", input_tokens=12000, output_tokens=3400)]), tmp_path, resume=False)
    assert (out.tokens_in, out.tokens_out) == (12000, 3400)
    failed = await turn(FakeLLM([RuntimeError("Claude Code CLI timed out after 14400s")]), tmp_path, resume=False)
    assert (failed.tokens_in, failed.tokens_out) == (0, 0)


async def test_resume_turn(tmp_path):
    llm = FakeLLM([Response("done")])
    await turn(llm, tmp_path, resume=True)
    assert llm.calls[0]["resume"] is True


async def test_a_turn_loads_the_runs_plugin(tmp_path):
    llm = FakeLLM([Response("ok")])
    await turn(llm, tmp_path, resume=True, plugin_dir=tmp_path / "plugin")
    args = llm.calls[-1]["extra_args"]
    assert args[args.index("--plugin-dir") + 1] == str(tmp_path / "plugin") and "--strict-mcp-config" in args


async def test_a_turn_without_a_plugin_passes_none(tmp_path):                # guard
    llm = FakeLLM([Response("ok")])
    await turn(llm, tmp_path, resume=False)
    assert "--plugin-dir" not in llm.calls[-1]["extra_args"] and len(llm.calls[-1]["extra_args"]) == 3


@pytest.mark.parametrize("error, kind", [
    (QuotaExhaustedError("limit", retry_at=RESET), "quota"),
    (CLIError("x", result_error="Not logged in · Please run /login"), "login"),
    (RuntimeError("Claude Code CLI timed out after 14400s"), "failed"),
])
async def test_errors_are_classified(tmp_path, error, kind):
    out = await turn(FakeLLM([error]), tmp_path, resume=False)
    assert out.kind == kind and (kind != "quota" or out.retry_at == RESET)


async def test_a_missing_session_is_read_from_the_whole_error_text(tmp_path):
    error = CLIError("Claude Code returned error: " + "x" * 400 + " No conversation found with session ID: sid")
    out = await turn(FakeLLM([error]), tmp_path, resume=True)
    assert (out.kind, out.no_session) == ("failed", True) and "conversation" not in out.error.casefold()
    other = await turn(FakeLLM([RuntimeError("Claude Code CLI timed out after 14400s")]), tmp_path, resume=True)
    assert other.no_session is False


async def test_a_missing_session_is_read_from_the_clis_own_error_text(tmp_path):
    error = CLIError("x", result_error="No conversation found with session ID: sid")
    out = await turn(FakeLLM([error]), tmp_path, resume=True)
    assert (out.kind, out.no_session) == ("failed", True)


async def test_a_turn_with_the_slot_hook_may_stay_silent_longer(tmp_path):
    llm = FakeLLM([Response("done"), Response("done")])
    for hook in ("slot-hook", ""):
        await run_turn(
            llm, checkout_dir=tmp_path / "checkout", session_dir=tmp_path / "session", prompt="p",
            session_id="sid", resume=False, model="claude-opus-5-5", cfg=SkillFlowConfig(), secret_paths=[],
            env={"HOME": "/h"}, turn=1, interactive=False, slot_hook=hook,
        )
    assert [call["idle_stall_seconds"] for call in llm.calls] == [SLOTTED_IDLE_STALL_SECONDS, 0]


# --- git.cleave_attribution ---

from health.validators import CLAUDE_ENV_KEYS
from integrations.llm.claude_code_adapter import BASH_TIMEOUT_DEFAULTS
from orchestrator.reviewer.commands import NO_HOST_GIT_ENV
from orchestrator.skillflow.session import DENY

AUTHOR = {"GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"}
OFF_KEYS = {"attribution": {"commit": "", "pr": ""}, "includeCoAuthoredBy": False}


def test_on_the_env_is_todays():
    environ = {"HOME": "/h", "PATH": "/bin", "USER": "octo", "JAVA_HOME": "/jdk", "GITHUB_TOKEN": "t"}
    today = {"HOME": "/h", "PATH": "/bin", "USER": "octo", "JAVA_HOME": "/jdk", **NO_HOST_GIT_ENV,
             "GIT_AUTHOR_NAME": "Cleave Bot", "GIT_AUTHOR_EMAIL": "cleave@pipeline.local",
             "GIT_COMMITTER_NAME": "Cleave Bot", "GIT_COMMITTER_EMAIL": "cleave@pipeline.local",
             **BASH_TIMEOUT_DEFAULTS}
    assert set(today) - {"JAVA_HOME"} <= {*CLAUDE_ENV_KEYS, *NO_HOST_GIT_ENV, *AUTHOR, *BASH_TIMEOUT_DEFAULTS}
    assert skill_env(environ, ["JAVA_HOME"], "Cleave Bot", "cleave@pipeline.local") == today
    assert skill_env(environ, ["JAVA_HOME"], "Cleave Bot", "cleave@pipeline.local", cleave_attribution=True) == today


def _commit(tmp_path, env) -> str:
    """A commit made in a new repo with `env`, as the session's git makes one: its author and committer."""
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "x"], cwd=repo, check=True, env=env)
    return subprocess.run(["git", "log", "-1", "--format=%an <%ae>|%cn <%ce>"], cwd=repo, check=True, env=env,
                          capture_output=True, text=True).stdout.strip()


def test_off_the_env_sets_no_author_and_git_commits_as_the_host(tmp_path):
    import os
    environ = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "JAVA_HOME": "/jdk"}
    env = skill_env(environ, ["JAVA_HOME"], "Host Person", "host@example.com", cleave_attribution=False)
    assert not AUTHOR & env.keys()
    assert {k: env[k] for k in NO_HOST_GIT_ENV} == NO_HOST_GIT_ENV       # still no host config read
    assert env["JAVA_HOME"] == "/jdk" and env["BASH_MAX_TIMEOUT_MS"] == "1500000"
    assert _commit(tmp_path, env) == "Host Person <host@example.com>|Host Person <host@example.com>"


def test_on_the_settings_are_todays():
    today = {"permissions": {"deny": list(DENY)}}
    for settings in (skill_settings_json([], interactive=False),
                     skill_settings_json([], interactive=False, cleave_attribution=True)):
        assert json.dumps(settings, indent=2) == json.dumps(today, indent=2)


def test_off_the_settings_turn_the_attribution_off():
    on = skill_settings_json([], interactive=True, slot_hook="hook")
    off = skill_settings_json([], interactive=True, slot_hook="hook", cleave_attribution=False)
    assert off == {**on, **OFF_KEYS}


@pytest.mark.parametrize("cleave_attribution, extra", [(True, {}), (False, OFF_KEYS)])
async def test_the_turns_settings_file_carries_the_switch(tmp_path, cleave_attribution, extra):
    llm = FakeLLM([Response("done")])
    await run_turn(
        llm, checkout_dir=tmp_path / "checkout", session_dir=tmp_path / "session", prompt="the prompt",
        session_id="sid", resume=False, model="claude-opus-5-5", cfg=SkillFlowConfig(), secret_paths=[],
        env={"HOME": "/h"}, turn=1, interactive=False, cleave_attribution=cleave_attribution,
    )
    args = llm.calls[-1]["extra_args"]
    settings = json.loads(Path(args[args.index("--settings") + 1]).read_text())
    assert settings == {**skill_settings_json([], interactive=False), **extra}


def test_off_a_build_variable_does_not_set_an_author():
    environ = {"GIT_AUTHOR_NAME": "Cleave Bot", "GIT_COMMITTER_EMAIL": "cleave@pipeline.local", "JAVA_HOME": "/jdk"}
    env = skill_env(environ, ["GIT_AUTHOR_NAME", "GIT_COMMITTER_EMAIL", "JAVA_HOME"], "Host Person",
                    "host@example.com", cleave_attribution=False)
    assert not AUTHOR & env.keys()
    assert env["JAVA_HOME"] == "/jdk"


def test_off_the_checkouts_own_author_does_not_win(tmp_path):
    import os
    repo = tmp_path / "repo"
    repo.mkdir()
    environ = {"HOME": str(tmp_path), "PATH": os.environ["PATH"]}
    env = skill_env(environ, [], "Host Person", "host@example.com", cleave_attribution=False)
    git = partial(subprocess.run, cwd=repo, env=env, check=True, capture_output=True, text=True)
    git(["git", "init", "-q"])
    git(["git", "config", "author.name", "Someone Else"])
    git(["git", "config", "committer.email", "else@example.com"])
    git(["git", "commit", "-q", "--allow-empty", "-m", "x"])
    assert git(["git", "log", "-1", "--format=%an <%ae> %cn <%ce>"]).stdout.strip() == (
        "Host Person <host@example.com> Host Person <host@example.com>")
