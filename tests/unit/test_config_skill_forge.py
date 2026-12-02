from __future__ import annotations

import pytest

from config.schemas import GitConfig, GitHubConfig, GitLabConfig, VCSConfig
from config.skill_forge import clone_target
from orchestrator.reviewer.clone import github_clone_url


def gitlab(url="https://gitlab.com", project_id="acme/app"):
    return VCSConfig(provider="gitlab", gitlab=GitLabConfig(url=url, project_id=project_id))


@pytest.mark.parametrize("url, project, want", [
    ("https://gitlab.com", "acme/app", "https://gitlab.com/acme/app.git"),
    ("https://git.acme.example/", "/group/sub/app.git/", "https://git.acme.example/group/sub/app.git"),
])
def test_a_gitlab_path_gives_the_clone_url(url, project, want):
    assert clone_target(gitlab(url=url, project_id=project), GitConfig()) == (want, "oauth2")

def test_a_numeric_project_takes_the_configured_clone_url():
    git = GitConfig(clone_url="https://gitlab.com/acme/app.git")
    assert clone_target(gitlab(project_id="123"), git) == ("https://gitlab.com/acme/app.git", "oauth2")

@pytest.mark.parametrize("clone_url, why", [
    ("", "https URL"),
    ("git@gitlab.com:acme/app.git", "https URL"),
    ("http://gitlab.com/acme/app.git", "https URL"),
    ("https://octo:secret@gitlab.com/acme/app.git", "no user or password"),
    ("https://evil.example/acme/app.git", "not the host of vcs.gitlab.url"),
])
def test_a_numeric_project_with_no_usable_clone_url_is_refused(clone_url, why):
    with pytest.raises(ValueError, match=why) as e:
        clone_target(gitlab(project_id="123"), GitConfig(clone_url=clone_url))
    assert "secret" not in str(e.value)   # the message reaches the startup error

def test_a_gitlab_that_is_not_https_is_refused():
    with pytest.raises(ValueError, match="vcs.gitlab.url must be an https URL"):
        clone_target(gitlab(url="http://gitlab.com"), GitConfig())

@pytest.mark.parametrize("url", ["https://octo:secret@gitlab.com", "https://octo@gitlab.com",
                                 "https://:secret@gitlab.com"])
@pytest.mark.parametrize("project", ["acme/app", "123"])
def test_a_gitlab_url_with_a_user_or_password_is_refused(url, project):
    git = GitConfig(clone_url="https://gitlab.com/acme/app.git")
    with pytest.raises(ValueError, match="vcs.gitlab.url must hold no user or password") as e:
        clone_target(gitlab(url=url, project_id=project), git)
    assert "secret" not in str(e.value) and "octo" not in str(e.value)   # the message reaches the startup error

@pytest.mark.parametrize("url", [None, ""])
def test_a_gitlab_url_left_out_is_gitlab_com_as_for_the_adapter(url):
    assert clone_target(gitlab(url=url), GitConfig()) == ("https://gitlab.com/acme/app.git", "oauth2")
    git = GitConfig(clone_url="https://gitlab.com/acme/app.git")   # a numeric id: the host is gitlab.com's
    assert clone_target(gitlab(url=url, project_id="123"), git) == (git.clone_url, "oauth2")

@pytest.mark.parametrize("project", [None, ""])
def test_a_gitlab_project_left_out_is_refused(project):
    with pytest.raises(ValueError, match="vcs.gitlab.project_id is empty"):
        clone_target(gitlab(project_id=project), GitConfig(clone_url="https://gitlab.com/acme/app.git"))

def test_github_is_as_before():
    vcs = VCSConfig(provider="github", github=GitHubConfig(owner="acme", repo="app"))
    # The configured clone URL is not GitHub's to read.
    git = GitConfig(clone_url="https://evil.example/acme/app.git")
    assert clone_target(vcs, git) == (github_clone_url("acme", "app"), "x-access-token")

def test_another_forge_is_refused():
    with pytest.raises(ValueError, match="no clone URL for a 'bitbucket' repo"):
        clone_target(VCSConfig(provider="bitbucket"), GitConfig())
