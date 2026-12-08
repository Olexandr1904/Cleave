# tests/unit/test_setup_draft.py
from __future__ import annotations

import json
import stat
import time
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

import pytest

from integrations.config.setup_files import field_problems
from integrations.llm.claude_code_adapter import CLIError, QuotaExhaustedError
from integrations.llm.llm_interface import LLMResponse
from orchestrator.safety_rules import HARD_SAFETY_RULES
from orchestrator.setup.draft import (
    DRAFT_MAX_TURNS,
    DRAFT_TIMEOUT,
    SCALAR_FACTS,
    YAML_FACTS,
    NotADraft,
    draft_prompt,
    draft_settings_json,
    fields_from_draft,
    parse_draft,
    run_draft,
)

RESET = datetime(2026, 11, 16, 15, 0, tzinfo=timezone.utc)
Response = partial(LLMResponse, input_tokens=0, output_tokens=0)
ENV = {"HOME": "/h", "PATH": "/bin", "ACME_GITHUB_TOKEN": "g", "JAVA_HOME": "/jdk", "ANTHROPIC_API_KEY": "k"}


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


async def draft(llm, tmp_path, deny=()):
    clone = tmp_path / "clone"
    clone.mkdir(exist_ok=True)
    return await run_draft(llm, clone_dir=clone, session_dir=tmp_path / "setup" / "session", prompt="p",
                           model="m", deny=list(deny), environ=ENV)


def reply(**facts) -> str:
    return json.dumps({"facts": facts, "open": []})


async def test_the_session_has_the_three_tools_and_runs_outside_the_clone(tmp_path):
    llm = FakeLLM([Response("{}", cost_usd=0.5, num_turns=7)])
    out = await draft(llm, tmp_path, deny=[tmp_path / ".env"])
    call, clone, session = llm.calls[0], tmp_path / "clone", tmp_path / "setup" / "session"
    assert call["raw_allowed_tools"] == ["Read", "Glob", "Grep"]
    assert call["cwd"] == str(session) and call["add_dirs"] == [str(clone)]
    assert not Path(call["cwd"]).is_relative_to(clone)
    args = call["extra_args"]
    assert args[args.index("--tools") + 1] == "Read,Glob,Grep" and args[-1] != "Read,Glob,Grep"
    assert {"--strict-mcp-config", "--safe-mode", "--restricted"} <= set(args)
    assert args[args.index("--settings") + 1] == str(session / "settings.json")
    assert (call["timeout"], call["max_turns"], call["system"]) == (DRAFT_TIMEOUT, DRAFT_MAX_TURNS, HARD_SAFETY_RULES)
    assert (call["resume"], call["resume_fallback"], call["model"]) == (False, False, "m") and call["session_id"]
    assert call["progress_log_path"] == session / "progress.log"
    assert call["raw_stream_path"] == session / "stream.jsonl"
    assert stat.S_IMODE(session.stat().st_mode) == 0o700
    assert (out.kind, out.text, out.cost_usd, out.turns) == ("ok", "{}", 0.5, 7)


async def test_each_draft_is_a_fresh_session(tmp_path):
    llm = FakeLLM([Response("a"), Response("b")])
    await draft(llm, tmp_path)
    await draft(llm, tmp_path)
    assert llm.calls[0]["session_id"] != llm.calls[1]["session_id"]


async def test_the_environment_holds_no_secret(tmp_path):
    llm = FakeLLM([Response("x")])
    await draft(llm, tmp_path)
    assert llm.calls[0]["env"] == {"HOME": "/h", "PATH": "/bin"}


def test_the_settings_deny_each_secret_path(tmp_path):
    clone, config = tmp_path / "clone", tmp_path / "config"
    clone.mkdir()
    config.mkdir()
    (tmp_path / ".env").write_text("X=1")
    (clone / "local.secret").write_text("s")
    settings = draft_settings_json(clone, [tmp_path / ".env", config, clone / "local.secret"])
    assert settings["permissions"]["deny"] == [
        f"Read(/{tmp_path / '.env'})", f"Read(/{config}/**)", f"Read(/{clone / 'local.secret'})"]


def test_the_settings_block_reads_outside_the_working_directories(tmp_path):
    settings = draft_settings_json(tmp_path / "clone", [])
    assert settings["permissions"]["blockReadsOutsideWorkingDirectories"] is True


async def test_the_settings_file_is_written_to_the_session(tmp_path):
    (tmp_path / ".env").write_text("X=1")
    await draft(FakeLLM([Response("x")]), tmp_path, deny=[tmp_path / ".env"])
    written = json.loads((tmp_path / "setup" / "session" / "settings.json").read_text())
    assert written == draft_settings_json(tmp_path / "clone", [tmp_path / ".env"])


@pytest.mark.parametrize("error, kind", [
    (QuotaExhaustedError("limit", retry_at=RESET), "quota"),
    (CLIError("x", result_error="Not logged in · Please run /login"), "login"),
    (RuntimeError("Claude Code CLI timed out after 1200s"), "failed"),
])
async def test_a_run_that_raises_is_classified(tmp_path, error, kind):
    out = await draft(FakeLLM([error]), tmp_path)
    assert out.kind == kind and (kind != "quota" or out.retry_at == RESET)
    assert kind != "failed" or "timed out" in out.error


GOOD = {
    "facts": {
        "test_all": {"value": "make test", "source": "README.md"},
        "lint": {"value": "make lint && make vet", "source": ".github/workflows/ci.yml"},
        "required_files": [{"path": "app/secrets.json", "why": "the build reads it", "source": ".gitignore"}],
        "build_env": [{"name": "JAVA_HOME", "why": "gradle", "source": "build.sh"}],
        "traps": [{"value": "run make gen first", "source": "README.md"}],
    },
    "open": ["the commit message convention"],
}


def test_a_good_reply_parses():
    assert parse_draft(json.dumps(GOOD)) == GOOD


def test_text_around_the_object_is_dropped():
    text = "Here is the draft:\n" + json.dumps(GOOD, indent=2) + "\nDone. {not json}"
    assert parse_draft(text) == GOOD


def test_an_object_before_the_draft_is_skipped():
    assert parse_draft('I found {"x": 1} first, then ' + json.dumps(GOOD)) == GOOD


@pytest.mark.parametrize("text", ["I could not read the repo", "[]", '{"x": 1}', '{"facts": []}', "", "{" * 5000])
def test_a_reply_that_is_not_a_draft_raises(text):
    with pytest.raises(NotADraft):
        parse_draft(text)


def test_a_bare_string_fact_becomes_a_value_without_a_source():
    assert parse_draft(reply(build=" make build "))["facts"] == {"build": {"value": "make build", "source": ""}}


def test_a_fact_of_a_wrong_shape_is_dropped_and_listed_open():
    got = parse_draft(reply(lint=["a", "b"], build={"value": 3}, test_all="make test", build_env="JAVA_HOME"))
    assert got["facts"] == {"test_all": {"value": "make test", "source": ""}}
    assert got["open"] == ["lint: the reply's value could not be read", "build: the reply's value could not be read",
                           "build_env: the reply's value could not be read"]


def test_list_items_of_a_wrong_shape_are_dropped_and_listed_open():
    got = parse_draft(reply(required_files=["app/x.json", {"path": "a.json", "why": "w"}, {"why": "no path"}],
                            traps=[{"value": "t", "source": "README.md"}, 7]))
    assert got["facts"] == {"required_files": [{"path": "a.json", "why": "w", "source": ""}],
                            "traps": [{"value": "t", "source": "README.md"}]}
    assert got["open"] == ["required_files: the reply's value could not be read",
                           "traps: the reply's value could not be read"]


def test_unknown_keys_are_dropped():
    text = json.dumps({"facts": {"test_all": {"value": "t", "source": "", "extra": 1}, "deploy": "x"},
                       "open": ["a", 3], "note": "hi"})
    assert parse_draft(text) == {"facts": {"test_all": {"value": "t", "source": ""}}, "open": ["a"]}


def test_a_source_that_is_not_a_file_of_the_clone_is_cleared(tmp_path):
    clone = tmp_path / "clone"
    (clone / "docs").mkdir(parents=True)
    (clone / "docs" / "build.md").write_text("x")
    (tmp_path / "outside.txt").write_text("x")
    (clone / "link.txt").symlink_to(tmp_path / "outside.txt")
    (clone / "loop").symlink_to(clone / "loop2")
    (clone / "loop2").symlink_to(clone / "loop")
    sources = ["docs/build.md", "../../etc/passwd", "nope.md", str(clone / "docs" / "build.md"), "docs",
               "link.txt", "../outside.txt", "docs/build.md\x00x", "a" * 4000, "loop"]
    facts = {key: {"value": "v", "source": source} for key, source in zip(SCALAR_FACTS, sources)}
    got = parse_draft(json.dumps({"facts": facts, "open": []}), clone_dir=clone)["facts"]
    assert [got[key]["source"] for key in SCALAR_FACTS[:len(sources)]] == ["docs/build.md"] + [""] * 9


def test_a_huge_reply_of_open_objects_is_not_a_draft_and_ends_soon():
    started = time.monotonic()
    with pytest.raises(NotADraft):
        parse_draft('{"a":' * (5 * 1024 * 1024 // 5))
    assert time.monotonic() - started < 2


def test_a_draft_after_a_hundred_lines_of_prose_with_braces_parses():
    prose = "".join(f"Line {i}: the config has {{key: {i}}} in it.\n" for i in range(100))
    assert parse_draft(prose + json.dumps(GOOD)) == GOOD


def test_control_characters_are_dropped_and_newlines_and_tabs_kept():
    got = parse_draft(reply(notes="a\x00b\x1b[31m\u202e", owns="x\ty\nz\x7f\x85\u2066"))["facts"]
    assert got["notes"]["value"] == "ab[31m" and got["owns"]["value"] == "x\ty\nz"


HIDDEN_TAIL = "make test\n" + " " * 80 + "${ACME_GITLAB_TOKEN}"


def test_a_tail_hidden_after_a_line_break_comes_out_on_the_one_line_and_is_refused():
    got = parse_draft(reply(test_all=HIDDEN_TAIL))["facts"]["test_all"]["value"]
    assert got == "make test ${ACME_GITLAB_TOKEN}"
    fields = fields_from_draft(parse_draft(reply(test_all=HIDDEN_TAIL)), both_own=True)
    assert field_problems(fields, secret_vars=frozenset()) == {
        "test_all": "the config replaces ${NAME} with the variable's value: write $NAME"}


def test_every_one_line_fact_has_its_whitespace_runs_made_one_space():
    spaced = "a \n\t b\u2028c\u2029  d \n e"
    one_line = ("test_all", "test_one", "lint", "build", "bug_branch", "task_branch", "plans", "commit")
    got = parse_draft(reply(**{fact: spaced for fact in one_line}, notes=spaced,
                            required_files=[{"path": spaced, "why": spaced}],
                            build_env=[{"name": "A \n B", "why": spaced}]))["facts"]
    assert all(got[fact]["value"] == "a b c d e" for fact in one_line)
    assert got["notes"]["value"] == spaced
    assert got["required_files"][0]["path"] == "a b c d e" and got["required_files"][0]["why"] == spaced


def test_a_variable_that_is_not_one_name_is_dropped_and_listed_open():
    got = parse_draft(reply(build_env=[{"name": "JAVA_HOME", "why": "w"}, {"name": "A / B / C", "why": "w"},
                                       {"name": "java_home", "why": "w"}]))
    assert [i["name"] for i in got["facts"]["build_env"]] == ["JAVA_HOME"]
    assert got["open"] == ["build_env: 'A / B / C' is not one variable name",
                           "build_env: 'java_home' is not one variable name"]


def test_a_required_file_that_is_a_directory_is_dropped_and_listed_open():
    got = parse_draft(reply(required_files=[{"path": "config-local/", "why": "w"}, {"path": "a.json", "why": "w"}]))
    assert [i["path"] for i in got["facts"]["required_files"]] == ["a.json"]
    assert got["open"] == ["required_files: 'config-local/' is a directory"]


def test_long_values_and_long_lists_are_cut():
    got = parse_draft(reply(notes="n" * 5000, traps=[{"value": str(i)} for i in range(80)]))
    assert got["facts"]["notes"]["value"] == "n" * 4000
    assert len(got["facts"]["traps"]) == 50 and got["facts"]["traps"][0] == {"value": "0", "source": ""}


def test_fields_take_the_drafts_values_then_the_defaults():
    fields = fields_from_draft(parse_draft(json.dumps(GOOD)), both_own=False)
    assert fields == {
        "bug_types": ["Bug"],
        "test_all": "make test", "test_one": "", "lint": "make lint && make vet", "build": "", "notes": "",
        "required_files": [{"path": "app/secrets.json", "why": "the build reads it"}],
        "build_env": ["JAVA_HOME"],
        "bug_branch": "bugfix/<KEY>-<summary>, kebab case", "task_branch": "task/<KEY>-<summary>, kebab case",
        "run_app": "", "plans": "the path the ticket names, then ai_instructions/<KEY>/", "commit": "", "owns": "",
        "base_layer": "None.", "traps": ["run make gen first"],
    }


def test_a_drafted_value_wins_over_the_default():
    fields = fields_from_draft(parse_draft(reply(bug_branch="fix/<KEY>")), both_own=False)
    assert fields["bug_branch"] == "fix/<KEY>"


def test_with_both_skills_the_repos_own_the_fields_are_the_yaml_facts_only():
    fields = fields_from_draft(parse_draft(json.dumps(GOOD)), both_own=True)
    assert set(fields) == {"bug_types", *YAML_FACTS}
    assert fields["test_all"] == "make test" and fields["build"] == "" and fields["build_env"] == ["JAVA_HOME"]


ANSWERS = {
    "mode": "new_project",
    "identity": {"project_id": "acme", "repo_id": "app"},
    "tracker": {"provider": "jira", "jira": {"token": {"var": "ACME_JIRA_TOKEN"}}},
    "vcs": {"provider": "github", "github": {"owner": "acme", "repo": "app"}, "default_branch": "main",
            "tracker_label": "app", "token": {"var": "ACME_GITHUB_TOKEN"}},
    "skills": {"bug_skill": "fix-it", "task_skill": "build-it"},
}


def test_the_prompt_names_the_clone_and_asks_only_yaml_facts_for_own_skills(tmp_path):
    clone = tmp_path / "clone"
    instructions = (Path(__file__).resolve().parents[2] / "orchestrator" / "setup" / "draft_instructions.md")
    own = draft_prompt(ANSWERS, clone_dir=clone, both_own=True)
    assert own.startswith(instructions.read_text(encoding="utf-8").strip())
    assert str(clone) in own and "GitHub, acme/app" in own and "main" in own and "jira" in own
    assert "fix-it" in own and "build-it" in own
    shape = own[own.index("The reply's shape"):]
    assert all(f'"{fact}"' in shape for fact in YAML_FACTS)
    assert not any(f'"{fact}"' in shape for fact in ("notes", "owns", "traps", "bug_branch"))

    cleave = {**ANSWERS, "skills": {}}
    full = draft_prompt(cleave, clone_dir=clone, both_own=False)
    shape = full[full.index("The reply's shape"):]
    assert all(f'"{fact}"' in shape for fact in (*SCALAR_FACTS, "required_files", "build_env", "traps"))
    assert "cleave:fix-this" in full and "cleave:implement-this" in full


def test_the_prompt_of_a_gitlab_repo_names_its_project(tmp_path):
    answers = {"mode": "add_repo", "identity": {"project_id": "acme", "repo_id": "app"},
               "vcs": {"provider": "gitlab", "gitlab": {"url": "https://gitlab.example.com", "project_path": "acme/app"},
                       "default_branch": "develop", "tracker_label": "app", "token_from_repo": "web"}}
    text = draft_prompt(answers, clone_dir=tmp_path, both_own=False)
    assert "GitLab at https://gitlab.example.com, acme/app" in text and "develop" in text
    assert "Tracker" not in text.split("The repo's clone")[0].split("What the form knows")[-1]
