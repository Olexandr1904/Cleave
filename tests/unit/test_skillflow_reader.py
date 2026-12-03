# tests/unit/test_skillflow_reader.py
from __future__ import annotations
import asyncio
import json
import pytest
from integrations.llm.claude_code_adapter import CLIError, QuotaExhaustedError
from orchestrator.skillflow.reader import reader_allowed_tools, reader_settings_json, run_reader
from tests.unit.skillflow_rig import T0, FakeLLM

ENVIRON = {"HOME": "/home/octo", "PATH": "/usr/bin:/bin", "JAVA_HOME": "/jdk", "GITHUB_TOKEN": "t"}


async def read(tmp_path, llm, **over):
    args = dict(checkout_dir=tmp_path / "app", session_dir=tmp_path / "run" / "reader", prompt="read it",
                model="claude-opus-5-5", effort="xhigh", secret_paths=[tmp_path / ".env"], environ=ENVIRON,
                plugin_source=tmp_path / "plugin", add_dirs=[tmp_path / "env"], number=2)
    return await run_reader(llm, **{**args, **over})


async def test_the_reader_runs_a_new_restricted_session_with_cleaves_plugin(tmp_path):
    llm = FakeLLM(["Status: PASS"])
    outcome = await read(tmp_path, llm)
    call = llm.calls[0]
    assert (outcome.kind, outcome.text, outcome.cost_usd, outcome.tokens_in) == ("ok", "Status: PASS", 0.5, 1000)
    assert call["cwd"] == str(tmp_path / "app") and call["add_dirs"] == [str(tmp_path / "env")]
    assert (call["model"], call["prompt"]) == ("claude-opus-5-5", "read it")
    assert "session_id" not in call and "resume" not in call
    # The whole list, as given: the adapter's own tool map, behind allowed_tools, would add tools to it.
    assert call["raw_allowed_tools"] == reader_allowed_tools() and "allowed_tools" not in call
    extra = call["extra_args"]
    assert extra[0] == "--restricted" and "--strict-mcp-config" in extra
    assert extra[extra.index("--tools") + 1] == "Read,Grep,Glob,Bash,Skill"
    assert extra[extra.index("--plugin-dir") + 1] == str(tmp_path / "plugin")
    assert call["raw_stream_path"] == tmp_path / "run" / "reader" / "stream-2.jsonl"
    assert (call["max_turns"], call["timeout"], call["effort"]) == (200, 1800, "xhigh")


async def test_the_readers_environment_holds_no_secret_and_no_build_variable(tmp_path):
    llm = FakeLLM(["Status: PASS"])
    await read(tmp_path, llm)
    env = llm.calls[0]["env"]
    assert "GITHUB_TOKEN" not in env and "JAVA_HOME" not in env and env["GIT_CONFIG_GLOBAL"] == "/dev/null"


def test_the_reader_is_allowed_to_read_and_nothing_else():
    tools = reader_allowed_tools()
    assert tools[:3] == ["Read", "Grep", "Glob"]
    assert "Skill(cleave:review-plan)" in tools and "Bash(git show:*)" in tools
    assert not any(t.startswith(("Write", "Edit", "Agent", "Bash(git push", "Bash(git checkout")) for t in tools)
    assert all(t.startswith(("Read", "Grep", "Glob", "Skill(cleave:review-plan", "Bash(git ")) for t in tools)


def test_the_readers_settings_refuse_every_write_and_the_network(tmp_path):
    secret = tmp_path / ".env"; secret.write_text("x")
    dirs = [tmp_path / "app", tmp_path / "env"]
    for d in dirs: d.mkdir()
    s = reader_settings_json([secret], dirs)
    deny = s["permissions"]["deny"]
    assert {"Write", "Edit", "NotebookEdit", "Agent", "WebFetch", "WebSearch", "Bash(git push:*)"} <= set(deny)
    assert f"Read(/{secret.resolve()})" in deny and s["permissions"]["blockReadsOutsideWorkingDirectories"] is True
    box = s["sandbox"]
    assert box["enabled"] and box["failIfUnavailable"] and box["allowUnsandboxedCommands"] is False
    assert box["autoAllowBashIfSandboxed"] is False and box["network"]["allowedDomains"] == []
    assert box["filesystem"]["allowWrite"] == []
    assert box["filesystem"]["denyWrite"] == [f"/{d.resolve()}/**" for d in dirs]


async def test_the_settings_file_is_written_for_the_session(tmp_path):
    (tmp_path / "app").mkdir(); (tmp_path / "env").mkdir()
    llm = FakeLLM(["Status: PASS"])
    await read(tmp_path, llm)
    settings = tmp_path / "run" / "reader" / "settings.json"
    assert llm.calls[0]["extra_args"][2] == str(settings) and "sandbox" in json.loads(settings.read_text())


@pytest.mark.parametrize("error, kind", [
    (QuotaExhaustedError("limit", retry_at=T0), "quota"),
    (CLIError("x", result_error="Not logged in · Please run /login"), "login"),
    (RuntimeError("Claude Code CLI timed out after 1800s"), "failed"),
])
async def test_a_reader_that_does_not_answer_is_classified_and_never_raises(tmp_path, error, kind):
    outcome = await read(tmp_path, FakeLLM([error]))
    assert outcome.kind == kind and outcome.text == ""


async def test_a_cancelled_reader_is_not_swallowed(tmp_path):
    with pytest.raises(asyncio.CancelledError):
        await read(tmp_path, FakeLLM([asyncio.CancelledError()]))


async def test_a_directory_that_reads_as_a_pattern_starts_no_session(tmp_path):
    llm = FakeLLM(["Status: PASS"])
    outcome = await read(tmp_path, llm, checkout_dir=tmp_path / "app[1]")
    assert outcome.kind == "failed" and "pattern" in outcome.error and llm.calls == []


async def test_an_added_directory_that_resolves_to_a_pattern_starts_no_session(tmp_path):
    (tmp_path / "env[1]").mkdir()
    (tmp_path / "env").symlink_to(tmp_path / "env[1]")        # denyWrite is built from the resolved path
    llm = FakeLLM(["Status: PASS"])
    outcome = await read(tmp_path, llm)
    assert outcome.kind == "failed" and "pattern" in outcome.error and llm.calls == []


async def test_a_settings_file_that_cannot_be_written_is_a_failed_reader(tmp_path):
    (tmp_path / "run").write_text("a file where the run's directory should be")
    llm = FakeLLM(["Status: PASS"])
    outcome = await read(tmp_path, llm)
    assert outcome.kind == "failed" and llm.calls == []
