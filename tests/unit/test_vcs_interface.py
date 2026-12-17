"""The VCS port: every forge adapter can comment on a PR (a merge request on GitLab)."""
import inspect

from integrations.base.vcs import VCSInterface
from integrations.github.github_adapter import GitHubAdapter
from integrations.gitlab.gitlab_adapter import GitLabAdapter


def test_comment_on_pr_is_declared_on_the_port_and_both_adapters_have_it() -> None:
    assert "comment_on_pr" in VCSInterface.__abstractmethods__
    for adapter in (GitHubAdapter, GitLabAdapter):
        assert "comment_on_pr" not in adapter.__abstractmethods__
        assert inspect.iscoroutinefunction(adapter.comment_on_pr)
        assert list(inspect.signature(adapter.comment_on_pr).parameters) == ["self", "pr_number", "body"]
