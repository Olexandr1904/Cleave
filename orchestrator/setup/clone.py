"""The setup's clone: the full clone of the repo at the skill checkout's path, the forge token only ever in git's
environment, never in an argument or a .git/config."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from orchestrator.reviewer.commands import CommandResult, redact, run_command
from orchestrator.skillflow.checkout import CheckoutError, SkillCheckout, _local_env, _network_env, _reason

_PART = ".setup-clone"   # where the clone is made before its rename to the checkout's path


class SetupCloneError(Exception):
    """str(e) is what to tell the operator, the token masked; `made`: this call made the clone at the path before
    it failed."""

    def __init__(self, message: str, *, made: bool = False):
        super().__init__(message)
        self.made = made


def checkout_dir(skill_dir: Path, project_id: str, repo_id: str) -> Path:
    return skill_dir / "repos" / project_id / repo_id


async def clone_checkout(path: Path, *, url: str, auth_user: str, token: str, branch: str,
                         timeout: float = 3600.0) -> bool:
    """Make the full clone of `url` at `path`, detached at origin/<branch>, and return True; or use the full clone
    of `url` already there, fetched and moved by the skill checkout, and return False."""
    path = Path(path).absolute()
    if path.is_symlink() or path.exists():
        await _use_existing(path, url=url, auth_user=auth_user, token=token, branch=branch, timeout=timeout)
        return False
    part = part_dir(path)
    clear_part(part)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise SetupCloneError(f"{path.parent} cannot be made: {e}") from None
    await _git(["clone", "--no-recurse-submodules", url, str(part)], _network_env(token, url, auth_user),
               path.parent, token, timeout)
    try:
        os.rename(part, path)
    except OSError as e:   # the clone stays at `part`, which the next try removes and makes anew
        raise SetupCloneError(f"the clone could not be moved to {path}: {e.strerror}") from None
    try:
        if not await _has_branch(path, branch, timeout):
            raise SetupCloneError(f"the forge has no branch '{branch}'")
        await _git(["-C", str(path), "-c", "advice.detachedHead=false", "checkout", "--detach",
                    f"refs/remotes/origin/{branch}"], _local_env(), path.parent, token, timeout)
    except SetupCloneError as e:
        e.made = True   # the clone stays: the next try uses it
        raise
    return True


async def _use_existing(path: Path, *, url: str, auth_user: str, token: str, branch: str, timeout: float) -> None:
    """Fetch and move the full clone of `url` at `path` through SkillCheckout, whose courier keeps the token
    away from that directory's .git/config, which Cleave did not write; refuse anything else there."""
    git_dir = path / ".git"
    full_clone = (not path.is_symlink() and path.is_dir() and not git_dir.is_symlink() and git_dir.is_dir()
                  and not (git_dir / "shallow").exists())
    if full_clone:
        result = await _run(["-C", str(path), "config", "--get", "remote.origin.url"], _local_env(), path.parent,
                            timeout)
        full_clone = result.returncode == 0 and result.stdout.strip() == url
    if not full_clone:
        raise SetupCloneError(f"{path} is already there and is not a full clone of this repo: move it away, "
                              "or clone it by hand (deploy/README.md)")
    try:
        await SkillCheckout(path, url, branch, token, timeout, auth_user=auth_user).prepare()
    except CheckoutError as e:
        # Only the checkout step's own failure can mean the branch is missing; a failed fetch keeps its own words.
        moving = str(e).startswith(f"the skill checkout could not move to origin/{branch}:")
        if moving and not await _has_branch(path, branch, timeout):
            raise SetupCloneError(f"the forge has no branch '{branch}'") from None
        raise SetupCloneError(redact(str(e), [token])) from None


def part_dir(path: Path) -> Path:
    """Where the clone for the checkout at `path` is made before its rename."""
    return path.with_name(path.name + _PART)


def clear_part(part: Path) -> None:
    """Remove a clone an earlier try, or a clone cut by a discard, left half made: a directory that is empty or
    holds .git. Anything else at that name is not touched (SetupCloneError)."""
    try:
        if not (part.is_symlink() or part.exists()):
            return
        ours = not part.is_symlink() and part.is_dir() and ((part / ".git").exists() or not any(part.iterdir()))
        if not ours:
            raise SetupCloneError(f"{part} is in the way of the clone and is not one an earlier try left: "
                                  "move it away")
        # .git goes last: a removal cut at any point leaves a directory that holds .git, or an empty one, which
        # the next try still recognises as its own.
        for entry in list(part.iterdir()):
            if entry.name != ".git":
                _remove(entry)
        if (part / ".git").exists() or (part / ".git").is_symlink():
            _remove(part / ".git")
        part.rmdir()
    except OSError as e:
        raise SetupCloneError(f"{part}, left by an earlier try, cannot be removed: {e}") from None


def _remove(entry: Path) -> None:
    if entry.is_dir() and not entry.is_symlink():
        shutil.rmtree(entry)
    else:
        entry.unlink()


async def _has_branch(path: Path, branch: str, timeout: float) -> bool:
    result = await _run(["-C", str(path), "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}"],
                        _local_env(), path.parent, timeout)
    return result.returncode == 0


async def _git(args: list[str], env: dict[str, str], cwd: Path, token: str, timeout: float) -> str:
    result = await _run(args, env, cwd, timeout)
    if result.returncode != 0:
        # Redacted before _reason cuts it, so a token straddling the cut cannot leak in part.
        raise SetupCloneError(_reason(redact(result.stderr, [token])))
    return result.stdout


async def _run(args: list[str], env: dict[str, str], cwd: Path, timeout: float) -> CommandResult:
    env["LC_ALL"] = "C"   # _reason reads git's own words
    result = await run_command(["git", *args], cwd=cwd, env=env, timeout=timeout)
    if result.timed_out:
        raise SetupCloneError(f"the clone did not end in {int(timeout // 60)} minutes")
    return result
