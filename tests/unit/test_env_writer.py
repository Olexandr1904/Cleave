import os
import stat
import subprocess
from pathlib import Path

import pytest

from dashboard.env_writer import (
    EnvCollisionError,
    EnvValueError,
    append_vars,
    read_existing_vars,
    remove_vars,
)
from integrations.config.setup_cli import read_env_values


def test_read_existing_vars_parses_simple_assignments(tmp_path: Path):
    env_path = tmp_path / ".env"
    env_path.write_text("FOO=bar\nBAZ=qux\n", encoding="utf-8")
    assert read_existing_vars(env_path) == {"FOO", "BAZ"}


def test_read_existing_vars_ignores_comments_and_blanks(tmp_path: Path):
    env_path = tmp_path / ".env"
    env_path.write_text("# comment\n\nFOO=bar\n", encoding="utf-8")
    assert read_existing_vars(env_path) == {"FOO"}


def test_read_existing_vars_missing_file_returns_empty(tmp_path: Path):
    assert read_existing_vars(tmp_path / ".env") == set()


def test_append_vars_atomic_write_and_chmod(tmp_path: Path):
    env_path = tmp_path / ".env"
    env_path.write_text("EXISTING=1\n", encoding="utf-8")
    append_vars(env_path, {"ACME_JIRA_TOKEN": "abc", "ACME_GITHUB_TOKEN": "def"})
    content = env_path.read_text(encoding="utf-8")
    assert "EXISTING=1" in content
    assert "ACME_JIRA_TOKEN=abc" in content
    assert "ACME_GITHUB_TOKEN=def" in content
    mode = stat.S_IMODE(env_path.stat().st_mode)
    assert mode == 0o600


def test_append_vars_creates_file_if_missing(tmp_path: Path):
    env_path = tmp_path / ".env"
    append_vars(env_path, {"X": "y"})
    assert env_path.read_text(encoding="utf-8") == "export X=y\n"


def test_append_vars_raises_on_collision(tmp_path: Path):
    env_path = tmp_path / ".env"
    env_path.write_text("ACME_JIRA_TOKEN=old\n", encoding="utf-8")
    with pytest.raises(EnvCollisionError) as exc:
        append_vars(env_path, {"ACME_JIRA_TOKEN": "new"})
    assert exc.value.vars == ["ACME_JIRA_TOKEN"]


def test_remove_vars_deletes_lines(tmp_path: Path):
    env_path = tmp_path / ".env"
    env_path.write_text("FOO=1\nACME_JIRA_TOKEN=abc\nBAR=2\n", encoding="utf-8")
    remove_vars(env_path, ["ACME_JIRA_TOKEN"])
    assert env_path.read_text(encoding="utf-8") == "FOO=1\nBAR=2\n"


@pytest.mark.parametrize("value", ["plain-Value_1.2", "two words", "a$HOME", "x#y", 'say "hi"', "a;b", "`id`",
                                   "", '"quoted"', "back\\slash", "tab\there"])
def test_a_value_survives_the_shell_and_the_reader(tmp_path: Path, value: str):
    env_path = tmp_path / ".env"
    env_path.write_text("EXISTING=1\n", encoding="utf-8")
    append_vars(env_path, {"BUILD_VAR": value})
    assert read_env_values(env_path)["BUILD_VAR"] == value
    shell = subprocess.run(["bash", "-c", f'set -a; source "{env_path}"; set +a; printf %s "$BUILD_VAR"'],
                           capture_output=True, text=True, check=True)
    assert shell.stdout == value


@pytest.mark.parametrize("value", ["it's", "two\nlines", "carriage\rreturn", "nul\0byte", "a\u2028b", "a\u2029b",
                                   "a\x0cb", "a\x0bb", "a\x1cb", "a\x1eb", "a\x85b", "a\rb", "trailing\x0c"])
def test_a_value_with_a_quote_or_a_line_break_is_refused(tmp_path: Path, value: str):
    env_path = tmp_path / ".env"
    env_path.write_text("EXISTING=1\n", encoding="utf-8")
    with pytest.raises(EnvValueError) as exc:
        append_vars(env_path, {"FIRST": "ok", "BUILD_VAR": value})
    assert exc.value.name == "BUILD_VAR"
    assert env_path.read_bytes() == b"EXISTING=1\n"


def test_a_plain_value_is_written_as_before(tmp_path: Path):
    env_path = tmp_path / ".env"
    append_vars(env_path, {"NAME": "a-Z_0.9/:@%+=,"})
    assert env_path.read_text(encoding="utf-8") == "export NAME=a-Z_0.9/:@%+=,\n"
