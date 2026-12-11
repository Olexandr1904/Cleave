"""git.cleave_attribution: one switch for Cleave's traces in commits, set in global.yaml, project.yaml or a repo's
YAML; the lowest level that sets it wins."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from config.config_loader import ConfigError, load_config
from config.schemas import GitConfig, GlobalConfig, ProjectConfig

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures" / "config"
REPO = {"repo": {"id": "app"}, "git": {"commit_author_name": "Cleave Bot"}}


def _git(value) -> dict:
    return {} if value is None else {"git": {"cleave_attribution": value}}


def write(tmp_path, global_value=None, project_value=None, repo_value=None) -> Path:
    """A config of one project `acme` with one repo `app`; each level sets git.cleave_attribution when its value is
    not None."""
    (tmp_path / "global.yaml").write_text(yaml.safe_dump({"os": "mac", **_git(global_value)}))
    pdir = tmp_path / "projects" / "acme"
    (pdir / "repos").mkdir(parents=True, exist_ok=True)
    (pdir / "project.yaml").write_text(yaml.safe_dump({"project": {"id": "acme"}, **_git(project_value)}))
    repo = {**REPO, "git": {**REPO["git"], **_git(repo_value).get("git", {})}}
    (pdir / "repos" / "app.yaml").write_text(yaml.safe_dump(repo))
    return tmp_path


def test_the_default_is_on():
    assert GitConfig().cleave_attribution is True
    assert GlobalConfig().cleave_attribution is True
    assert ProjectConfig().cleave_attribution is None


def test_a_config_without_the_key_is_on_at_every_level(tmp_path):
    global_config, projects = load_config(str(write(tmp_path)))
    assert global_config.cleave_attribution is True
    assert projects["acme"].config.cleave_attribution is None
    assert projects["acme"].repos["app"].git == GitConfig(commit_author_name="Cleave Bot")


def test_the_fixture_config_loads_on(monkeypatch):
    for name, value in {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "1", "CLAUDE_API_KEY": "k",
                        "TEST_JIRA_TOKEN": "t", "TEST_JIRA_EMAIL": "a@b.c", "TEST_TELEGRAM_CHAT_ID": "2",
                        "TEST_GITHUB_TOKEN": "t"}.items():
        monkeypatch.setenv(name, value)
    global_config, projects = load_config(str(FIXTURES_DIR))
    repos = [repo for project in projects.values() for repo in project.repos.values()]
    assert repos and all(repo.git.cleave_attribution is True for repo in repos)
    assert global_config.cleave_attribution is True


@pytest.mark.parametrize("global_value, project_value, repo_value, expected", [
    (False, None, None, False),
    (False, True, None, True),
    (False, True, False, False),
    (True, False, None, False),
    (None, False, True, True),
    (None, None, False, False),
    (False, None, True, True),
])
def test_the_lowest_level_that_sets_it_wins(tmp_path, global_value, project_value, repo_value, expected):
    global_config, projects = load_config(str(write(tmp_path, global_value, project_value, repo_value)))
    assert projects["acme"].repos["app"].git.cleave_attribution is expected
    assert global_config.cleave_attribution is (global_value is not False)
    assert projects["acme"].config.cleave_attribution is project_value


@pytest.mark.parametrize("level, file", [
    ("global_value", "global.yaml"),
    ("project_value", "projects/acme/project.yaml"),
    ("repo_value", "projects/acme/repos/app.yaml"),
])
@pytest.mark.parametrize("value", ["false", 0, "yes"])
def test_a_value_that_is_not_a_boolean_is_refused(tmp_path, level, file, value):
    write(tmp_path, **{level: value})
    with pytest.raises(ConfigError) as e:
        load_config(str(tmp_path))
    assert e.value.field == "git.cleave_attribution"
    assert e.value.file_path == str(tmp_path / file)
    assert "true or false" in str(e.value)


def test_an_upper_level_git_block_gives_only_the_switch(tmp_path):
    """The other keys of `git` in global.yaml and project.yaml stay unread, as before the switch."""
    write(tmp_path)
    (tmp_path / "global.yaml").write_text("os: mac\ngit:\n  commit_author_name: Global\n")
    (tmp_path / "projects" / "acme" / "project.yaml").write_text(
        "project:\n  id: acme\ngit:\n  commit_author_email: org@example.com\n  cleave_attribution: false\n")
    _, projects = load_config(str(tmp_path))
    git = projects["acme"].repos["app"].git
    assert (git.commit_author_name, git.commit_author_email) == ("Cleave Bot", "cleave@pipeline.local")
    assert git.cleave_attribution is False
