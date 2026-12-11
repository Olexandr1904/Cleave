"""Organization-level `vcs` and `ci` in project.yaml, merged under each repo's own."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from config.config_loader import (
    ConfigError,
    _load_yaml_file,
    _parse_ci_section,
    _parse_vcs_section,
    env_var_refs,
    load_config,
    resolve_env_vars_recursive,
)
from config.schemas import CIConfig, RepoConfig

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures" / "config"

ORG = {"vcs": {"provider": "gitlab", "gitlab": {"url": "https://gitlab.example.com", "token": "${INITECH_GITLAB_TOKEN}"}}}
OWN = {"vcs": {"provider": "gitlab", "gitlab": {"url": "https://gitlab.example.com", "token": "${OTHER_TOKEN}",
                                                "project_id": "a/b"}}}


@pytest.fixture(autouse=True)
def _tokens(monkeypatch):
    monkeypatch.setenv("INITECH_GITLAB_TOKEN", "org-tok")
    monkeypatch.setenv("OTHER_TOKEN", "own-tok")
    monkeypatch.setenv("INITECH_JENKINS_TOKEN", "j-tok")


def load(tmp_path, project: dict, repo: dict) -> RepoConfig:
    """The repo `app` of the project `initech`, loaded through the whole hierarchy."""
    (tmp_path / "global.yaml").write_text("os: mac\n")
    pdir = tmp_path / "projects" / "initech"
    (pdir / "repos").mkdir(parents=True, exist_ok=True)
    (pdir / "project.yaml").write_text(yaml.safe_dump({"project": {"id": "initech"}, **project}))
    (pdir / "repos" / "app.yaml").write_text(yaml.safe_dump(repo))
    _, projects = load_config(str(tmp_path))
    return projects["initech"].repos["app"]


def test_a_project_without_blocks_leaves_the_repo_as_it_was(tmp_path, monkeypatch):
    repo = load(tmp_path, {}, OWN)
    assert repo.vcs == _parse_vcs_section(resolve_env_vars_recursive(OWN), "x")
    assert repo.ci == CIConfig()

    for name, value in {"TELEGRAM_BOT_TOKEN": "test-bot-token", "TELEGRAM_CHAT_ID": "12345",
                        "CLAUDE_API_KEY": "test-api-key", "TEST_JIRA_TOKEN": "jira-tok",
                        "TEST_JIRA_EMAIL": "test@example.com", "TEST_TELEGRAM_CHAT_ID": "67890",
                        "TEST_GITHUB_TOKEN": "gh-tok"}.items():
        monkeypatch.setenv(name, value)
    _, projects = load_config(str(FIXTURES_DIR))
    checked = 0
    for project_id, project in projects.items():
        for repo_id, loaded in project.repos.items():
            alone, refs, _ = _load_yaml_file(FIXTURES_DIR / "projects" / project_id / "repos" / f"{repo_id}.yaml")
            assert loaded.vcs == _parse_vcs_section(alone, "x")
            assert loaded.ci == _parse_ci_section(alone, "x")
            assert loaded.env_refs == refs
            checked += 1
    assert checked


def test_a_repo_inherits_the_org_forge(tmp_path):
    repo = load(tmp_path, ORG, {"vcs": {"gitlab": {"project_id": "team/app", "default_branch": "develop"}}})
    assert repo.vcs.provider == "gitlab"
    assert repo.vcs.gitlab.url == "https://gitlab.example.com"
    assert repo.vcs.gitlab.token == "org-tok"
    assert repo.vcs.gitlab.project_id == "team/app"
    assert repo.vcs.default_branch == "develop"


def test_a_repo_value_wins_key_by_key(tmp_path):
    repo = load(tmp_path, ORG, {"vcs": {"gitlab": {"project_id": "team/app", "token": "${OTHER_TOKEN}"}}})
    assert repo.vcs.gitlab.token == "own-tok"
    assert repo.vcs.gitlab.url == "https://gitlab.example.com"


@pytest.mark.parametrize("key, org_value, block_value, top_value", [
    ("default_branch", "main", "develop", "release"),
    ("branch_prefix", "task", "bugfix", "hotfix"),
])
def test_the_repo_branch_beats_the_org_branch_in_either_place(tmp_path, key, org_value, block_value, top_value):
    project = {"vcs": {**ORG["vcs"], key: org_value}}
    in_block = load(tmp_path, project, {"vcs": {"gitlab": {"project_id": "team/app", key: block_value}}})
    assert getattr(in_block.vcs, key) == block_value
    at_top = load(tmp_path, project, {"vcs": {key: top_value, "gitlab": {"project_id": "team/app"}}})
    assert getattr(at_top.vcs, key) == top_value
    neither = load(tmp_path, project, {"vcs": {"gitlab": {"project_id": "team/app"}}})
    assert getattr(neither.vcs, key) == org_value


def test_a_repo_on_another_forge_ignores_the_org_block(tmp_path):
    repo = load(tmp_path, ORG, {"vcs": {"provider": "github",
                                        "github": {"token": "${OTHER_TOKEN}", "owner": "acme", "repo": "app"}}})
    assert repo.vcs.provider == "github"
    assert repo.vcs.github.owner == "acme"
    assert repo.vcs.github.token == "own-tok"


def test_a_github_repo_without_a_token_under_a_gitlab_org_has_none(tmp_path):
    repo = load(tmp_path, ORG, {"vcs": {"provider": "github", "github": {"owner": "acme", "repo": "app"}}})
    assert repo.vcs.provider == "github"
    assert repo.vcs.github.token == ""


def test_an_org_token_goes_to_no_other_host(tmp_path):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, ORG, {"vcs": {"gitlab": {"url": "https://gitlab.other.net", "project_id": "team/app"}}})
    assert e.value.field == "vcs.gitlab.url"
    assert e.value.file_path.endswith("app.yaml")
    assert "gitlab.example.com" in str(e.value)

    repo = load(tmp_path, ORG, {"vcs": {"gitlab": {"url": "https://gitlab.other.net", "token": "${OTHER_TOKEN}",
                                                   "project_id": "team/app"}}})
    assert repo.vcs.gitlab.url == "https://gitlab.other.net"
    assert repo.vcs.gitlab.token == "own-tok"


@pytest.mark.parametrize("url", ["https://oauth2:secret@gitlab.other.net", "https://oauth2:secret@gitlab.other.net/"])
def test_the_refusal_names_only_the_hosts(tmp_path, url):
    project = {"vcs": {"provider": "gitlab", "gitlab": {"url": "https://bot:org-secret@gitlab.example.com",
                                                        "token": "${INITECH_GITLAB_TOKEN}"}}}
    with pytest.raises(ConfigError) as e:
        load(tmp_path, project, {"vcs": {"gitlab": {"url": url, "project_id": "team/app"}}})
    message = str(e.value)
    assert "the organization's token is for gitlab.example.com, not for gitlab.other.net" in message
    for secret in ("secret", "oauth2", "bot", "https"):
        assert secret not in message


UNREADABLE_URLS = ["https://oauth2:pw1#pw2@gitlab.other.net", "https://oauth2:pw1/pw2@gitlab.other.net",
                   "https://oauth2:pw1?pw2@gitlab.other.net", "https://oauth2:12#pw2@gitlab.other.net",
                   "https://oauth2:secret@gitlab.other.net:port", "https://[bad", ""]


@pytest.mark.parametrize("url", UNREADABLE_URLS)
def test_a_repo_url_whose_host_cannot_be_read_gets_no_org_token(tmp_path, url):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, ORG, {"vcs": {"gitlab": {"url": url, "project_id": "team/app"}}})
    assert (e.value.field, Path(e.value.file_path).name) == ("vcs.gitlab.url", "app.yaml")
    message = str(e.value)
    assert "the organization's token is for gitlab.example.com, not for a URL whose host cannot be read" in message
    for secret in ("oauth2", "pw1", "pw2", "12", "secret"):
        assert secret not in message


@pytest.mark.parametrize("org_url", [*UNREADABLE_URLS[:-1], "gitlab.example.com", "https://:8080", "https://@:443"])
def test_an_org_url_whose_host_cannot_be_read_gives_its_token_to_no_repo_url(tmp_path, org_url):
    """Two hosts that cannot be read are not the same host: a URL with no scheme or no host name, then a repo's empty
    one, or the very same URL."""
    project = {"vcs": {"provider": "gitlab", "gitlab": {"url": org_url, "token": "${INITECH_GITLAB_TOKEN}"}}}
    for repo_url in ("https://gitlab.example.com", "", org_url):
        with pytest.raises(ConfigError) as e:
            load(tmp_path, project, {"vcs": {"gitlab": {"url": repo_url, "project_id": "team/app"}}})
        assert (e.value.field, Path(e.value.file_path).name) == ("vcs.gitlab.url", "project.yaml")
        message = str(e.value)
        assert "the organization's token is for a URL whose host cannot be read" in message
        for secret in ("oauth2", "pw1", "pw2", "12", "secret"):
            assert secret not in message


def test_an_org_token_without_a_url_is_for_gitlab_com(tmp_path):
    project = {"vcs": {"provider": "gitlab", "gitlab": {"token": "${INITECH_GITLAB_TOKEN}"}}}
    with pytest.raises(ConfigError) as e:
        load(tmp_path, project, {"vcs": {"gitlab": {"url": "https://gitlab.other.net", "project_id": "team/app"}}})
    assert "the organization's token is for gitlab.com, not for gitlab.other.net" in str(e.value)
    repo = load(tmp_path, project, {"vcs": {"gitlab": {"url": "https://gitlab.com", "project_id": "team/app"}}})
    assert repo.vcs.gitlab.token == "org-tok"


def test_the_same_host_spelled_differently_is_the_same_host(tmp_path):
    repo = load(tmp_path, ORG, {"vcs": {"gitlab": {"url": "https://GitLab.example.com/", "project_id": "team/app"}}})
    assert repo.vcs.gitlab.token == "org-tok"
    under_a_path = load(tmp_path, ORG, {"vcs": {"gitlab": {"url": "https://gitlab.example.com/gitlab/",
                                                           "project_id": "team/app"}}})
    assert under_a_path.vcs.gitlab.token == "org-tok"


@pytest.mark.parametrize("path, value", [
    ("vcs.gitlab.project_id", "team/app"),
    ("vcs.github.owner", "acme"),
    ("vcs.skip_pre_push_hook", True),
    ("ci.jenkins.job_key", "pos"),
])
def test_repo_keys_are_refused_in_project_yaml(tmp_path, path, value):
    block: object = value
    for part in reversed(path.split(".")):
        block = {part: block}
    with pytest.raises(ConfigError) as e:
        load(tmp_path, block, {"vcs": {"gitlab": {"project_id": "team/app"}}})
    assert e.value.field == path
    assert e.value.file_path.endswith("project.yaml")


@pytest.mark.parametrize("project, path", [
    ({"vcs": "gitlab"}, "vcs"),
    ({"vcs": {"gitlab": "https://gitlab.example.com"}}, "vcs.gitlab"),
])
def test_an_org_block_is_a_mapping(tmp_path, project, path):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, project, {"vcs": {"gitlab": {"project_id": "team/app"}}})
    assert e.value.field == path
    assert e.value.file_path.endswith("project.yaml")


def test_ci_is_inherited(tmp_path):
    project = {"ci": {"provider": "jenkins", "jenkins": {"url": "https://jenkins.example.com", "username": "bot",
                                                         "token": "${INITECH_JENKINS_TOKEN}"}}}
    repo = load(tmp_path, project, {"ci": {"jenkins": {"job_key": "pos"}}})
    assert repo.ci.provider == "jenkins"
    assert repo.ci.jenkins.url == "https://jenkins.example.com"
    assert repo.ci.jenkins.username == "bot"
    assert repo.ci.jenkins.token == "j-tok"
    assert repo.ci.jenkins.job_key == "pos"

    own = load(tmp_path, project, {"ci": {"provider": "github_actions"}})
    assert own.ci.provider == "github_actions"


def test_the_inherited_token_keeps_its_variable_name(tmp_path, monkeypatch):
    monkeypatch.setenv("INITECH_JIRA_TOKEN", "jira-tok")
    jira = {"tracker": {"provider": "jira", "jira": {"token": "${INITECH_JIRA_TOKEN}"}}}

    inherited = load(tmp_path, {**ORG, **jira}, {"vcs": {"gitlab": {"project_id": "team/app"}}})
    assert inherited.env_refs == {"vcs.gitlab.token": "INITECH_GITLAB_TOKEN"}

    own = load(tmp_path, ORG, {"vcs": {"gitlab": {"project_id": "team/app", "token": "${OTHER_TOKEN}"}}})
    assert own.env_refs["vcs.gitlab.token"] == "OTHER_TOKEN"

    assert load(tmp_path, jira, OWN).env_refs == env_var_refs(OWN)


@pytest.mark.parametrize("token", ["glpat-literal", "", None])
def test_a_repos_own_token_that_is_no_variable_is_not_named_by_the_orgs(tmp_path, token):
    """The repo sets the key: the organization's variable no longer names its token for the credential checks."""
    repo = load(tmp_path, ORG, {"vcs": {"gitlab": {"project_id": "team/app", "token": token}}})
    assert repo.vcs.gitlab.token == token
    assert "vcs.gitlab.token" not in repo.env_refs


def test_the_org_token_does_not_go_to_its_host_over_another_scheme(tmp_path):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, ORG, {"vcs": {"gitlab": {"url": "http://gitlab.example.com", "project_id": "team/app"}}})
    assert e.value.field == "vcs.gitlab.url"
    assert "the organization's token is for https://gitlab.example.com, not for http://gitlab.example.com" in str(e.value)
