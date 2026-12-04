"""Tests for integrations/config/setup_cli.py: one command, one JSON object, and the token never in its output."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import respx

from integrations.config import config_tools
from integrations.config.setup_cli import main, read_env_value

GH_REPO = "/repos/acme/app"
BOTH = "## What this repo owns\nthe app\n\n## Shared base layer\nnone\n"


def _github_argv(env_file: Path, token_var: str = "GITHUB_TOKEN") -> list[str]:
    return ["list-repo-skills", "--provider", "github", "--owner", "acme", "--repo", "app", "--branch", "main",
            "--token-var", token_var, "--env-file", str(env_file)]


def _gitlab_argv(env_file: Path) -> list[str]:
    return ["list-repo-skills", "--provider", "gitlab", "--project-id", "group/app",
            "--url", "https://gitlab.example.com", "--branch", "main",
            "--token-var", "GITLAB_TOKEN", "--env-file", str(env_file)]


@pytest.fixture
def calls(monkeypatch):
    """Replace list_repo_skills with a fake that records each call and answers with one skill."""
    recorded: list[dict] = []

    async def fake(provider, token, **kwargs):
        recorded.append({"provider": provider, "token": token, **kwargs})
        return {"success": True, "skills": ["fix-this"]}

    monkeypatch.setattr(config_tools, "list_repo_skills", fake)
    return recorded


@pytest.fixture(autouse=True)
def _no_token_in_the_environment(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITLAB_TOKEN", raising=False)


def _run(capsys, argv: list[str]) -> tuple[int, dict, str]:
    code = main(argv)
    out, err = capsys.readouterr()
    return code, json.loads(out), out + err


# --- read_env_value ---

@pytest.mark.parametrize("line", ["GITHUB_TOKEN=abc", "export GITHUB_TOKEN=abc", 'GITHUB_TOKEN="abc"',
                                  " GITHUB_TOKEN = abc "])
def test_the_one_name_is_read_from_env_lines(tmp_path, line):
    env = tmp_path / ".env"
    env.write_text(f"OTHER=x\n{line}\n")
    assert read_env_value(env, "GITHUB_TOKEN") == "abc"


def test_a_names_prefix_a_comment_and_an_equals_sign(tmp_path):
    env = tmp_path / ".env"
    env.write_text("#GITHUB_TOKEN=no\nGITHUB_TOKEN_2=two\nGITHUB_TOKEN=a=b\n")
    assert read_env_value(env, "GITHUB_TOKEN") == "a=b"
    assert read_env_value(env, "GITLAB_TOKEN") is None
    assert read_env_value(tmp_path / "missing.env", "GITHUB_TOKEN") is None


def test_a_name_written_twice_gives_its_last_value(tmp_path):
    env = tmp_path / ".env"
    env.write_text("GITHUB_TOKEN=old\nGITHUB_TOKEN=new\n")
    assert read_env_value(env, "GITHUB_TOKEN") == "new"


# --- main ---

def test_an_error_of_a_tool_is_one_json_object_without_a_traceback(tmp_path, capsys, monkeypatch):
    content = tmp_path / "env.md"
    content.write_text(BOTH)
    code, result, _ = _run(capsys, ["write-environment-file", "--config", str(tmp_path), "--project", "../x",
                                    "--repo", "app", "--content-file", str(content)])
    assert code == 1 and result["success"] is False and "Invalid project_id" in result["error"]

    async def raises(provider, token, **kwargs):
        raise RuntimeError("Bearer abc")

    monkeypatch.setattr(config_tools, "list_repo_skills", raises)
    monkeypatch.setenv("GITHUB_TOKEN", "abc")
    code, result, printed = _run(capsys, _github_argv(tmp_path / ".env"))
    assert code == 1 and result == {"success": False, "error": "internal error (RuntimeError)"}
    assert "abc" not in printed and "Traceback" not in printed


def test_the_token_comes_from_the_environment_first(tmp_path, capsys, monkeypatch, calls):
    env = tmp_path / ".env"
    env.write_text("GITHUB_TOKEN=from-file\n")
    monkeypatch.setenv("GITHUB_TOKEN", "from-env")
    code, result, _ = _run(capsys, _github_argv(env))
    assert code == 0 and result == {"success": True, "skills": ["fix-this"]}
    assert calls == [{"provider": "github", "token": "from-env", "branch": "main", "owner": "acme", "repo": "app"}]


def test_the_token_comes_from_env_file_when_the_environment_has_none(tmp_path, capsys, monkeypatch, calls):
    env = tmp_path / ".env"
    env.write_text("GITLAB_TOKEN=from-file\n")
    monkeypatch.setenv("GITLAB_TOKEN", "")
    code, _, _ = _run(capsys, _gitlab_argv(env))
    assert code == 0
    assert calls == [{"provider": "gitlab", "token": "from-file", "branch": "main", "project_id": "group/app",
                      "url": "https://gitlab.example.com"}]


def test_no_token_anywhere_is_said(tmp_path, capsys, monkeypatch, calls):
    monkeypatch.chdir(tmp_path)
    argv = ["list-repo-skills", "--provider", "github", "--owner", "acme", "--repo", "app", "--branch", "main",
            "--token-var", "GITHUB_TOKEN"]
    code, result, _ = _run(capsys, argv)
    assert code == 1
    assert result == {"success": False, "error": "GITHUB_TOKEN is set neither in the environment nor in .env"}
    assert calls == []


@respx.mock
def test_the_output_never_holds_the_token(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text("# a comment line\nOTHER=elsewhere\nGITHUB_TOKEN='s3cr3t-token'\n")
    route = respx.get(host="api.github.com", path=f"{GH_REPO}/contents/.claude")

    route.respond(200, json=[{"name": "settings.json", "type": "file", "sha": "f00"}])
    code, result, printed = _run(capsys, _github_argv(env))
    assert code == 0 and result == {"success": True, "skills": []}
    assert route.calls.last.request.headers["Authorization"] == "Bearer s3cr3t-token"

    route.respond(401, json={"message": "Bad credentials"})
    code2, result2, printed2 = _run(capsys, _github_argv(env))
    assert code2 == 1 and result2["success"] is False

    for text in (printed, printed2):
        assert "s3cr3t-token" not in text and "elsewhere" not in text and "a comment line" not in text


def test_a_token_variable_that_is_no_name_is_refused(tmp_path, capsys, calls):
    code, result, _ = _run(capsys, _github_argv(tmp_path / ".env", token_var="A B"))
    assert code == 1 and result["success"] is False and result["error"]
    assert calls == []


def test_write_environment_file_command(tmp_path, capsys):
    content = tmp_path / "env.md"
    content.write_text(BOTH)
    argv = ["write-environment-file", "--config", str(tmp_path / "config-live"), "--project", "acme",
            "--repo", "app", "--content-file", str(content)]
    path = tmp_path / "config-live" / "projects" / "acme" / "repos" / "app.environment.md"

    code, result, _ = _run(capsys, argv)
    assert code == 0 and result == {"success": True, "path": str(path), "backup": None}
    assert path.read_text() == BOTH

    code, result, _ = _run(capsys, argv)
    assert code == 1 and result["success"] is False and "already there" in result["error"]

    code, result, _ = _run(capsys, argv + ["--overwrite"])
    assert code == 0 and result["backup"] is not None


@pytest.mark.parametrize("argv", [
    [],
    ["no-such-command"],
    ["list-repo-skills", "--provider", "github"],
    ["list-repo-skills", "--provider", "bitbucket", "--branch", "main", "--token-var", "GITHUB_TOKEN"],
    ["list-repo-skills", "--provider", "github", "--branch", "main", "--token-var", "GITHUB_TOKEN"],
    ["list-repo-skills", "--provider", "gitlab", "--branch", "main", "--token-var", "GITLAB_TOKEN"],
    ["write-environment-file", "--config", "c", "--project", "acme", "--repo", "app",
     "--content-file", "no-such-file.md"],
    ["--help"],
])
def test_the_command_prints_one_json_object(tmp_path, capsys, monkeypatch, calls, argv):
    monkeypatch.chdir(tmp_path)
    code = main(argv)
    out, err = capsys.readouterr()
    result = json.loads(out)
    assert code == 1 and result["success"] is False and isinstance(result["error"], str)
    assert err == "" and calls == []
