"""Where the skill checkout fetches from and pushes to, and the user its token authenticates as."""

from __future__ import annotations

from urllib.parse import urlsplit

from config.schemas import GitConfig, VCSConfig


def clone_target(vcs: VCSConfig, git: GitConfig) -> tuple[str, str]:
    """(https clone URL, git auth user) of the repo's forge; ValueError when none can be had. No message quotes
    git.clone_url: it can hold a password."""
    if vcs.provider == "github":
        return f"https://github.com/{vcs.github.owner}/{vcs.github.repo}.git", "x-access-token"
    if vcs.provider != "gitlab":
        raise ValueError(f"the skill flow has no clone URL for a {vcs.provider!r} repo")
    url = vcs.gitlab.url.rstrip("/")
    forge = urlsplit(url)
    if forge.scheme != "https":
        raise ValueError("vcs.gitlab.url must be an https URL")
    project = str(vcs.gitlab.project_id)   # a YAML number reads as an int
    if not project.isdigit():
        return f"{url}/{project.strip('/').removesuffix('.git')}.git", "oauth2"
    # A numeric id builds no path, so the configured URL is used. The checkout sends the token to its host.
    clone = urlsplit(git.clone_url)
    if clone.scheme != "https":
        raise ValueError(f"vcs.gitlab.project_id {project} is a numeric id: git.clone_url must be the repo's "
                         "https URL")
    if clone.username is not None or clone.password is not None:
        raise ValueError("git.clone_url must hold no user or password: the token is sent apart from it")
    if clone.hostname != forge.hostname:
        raise ValueError(f"git.clone_url's host {clone.hostname} is not the host of vcs.gitlab.url "
                         f"({forge.hostname}): the token goes to no other host")
    return git.clone_url, "oauth2"
