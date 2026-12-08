# tests/unit/test_setup_clone.py
from __future__ import annotations
import subprocess
from pathlib import Path
import pytest
import orchestrator.setup.clone as clone_module
from orchestrator.reviewer.commands import CommandResult, run_command
from orchestrator.setup.clone import SetupCloneError, checkout_dir, clone_checkout
from orchestrator.skillflow.checkout import CheckoutError, SkillCheckout

SECRET = "forge-secret-1"


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def push_commit(work, name):
    (work / name).write_text(name)
    git(work, "add", ".")
    git(work, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", name)
    git(work, "push", "origin", "HEAD:main")


@pytest.fixture
def origin(tmp_path):
    """(bare, work, url): a bare repository with main, reached by a file:// URL, and a clone to push from."""
    bare, work = tmp_path / "origin.git", tmp_path / "work"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True, capture_output=True)
    subprocess.run(["git", "clone", str(bare), str(work)], check=True, capture_output=True)
    push_commit(work, "a.txt")
    return bare, work, f"file://{bare}"


@pytest.fixture
def path(tmp_path):
    return checkout_dir(tmp_path / "skill", "acme", "app")


async def clone(path, url, branch="main"):
    return await clone_checkout(path, url=url, auth_user="x-access-token", token=SECRET, branch=branch)


def test_checkout_dir_is_under_the_skill_dirs_repos(tmp_path):
    assert checkout_dir(tmp_path, "acme", "app") == tmp_path / "repos" / "acme" / "app"


async def test_a_full_clone_detached_at_the_branch(origin, path):
    bare, _, url = origin
    made = await clone(path, url)
    assert made is True
    assert not (path / ".git" / "shallow").exists()
    assert git(path, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"
    assert git(path, "rev-parse", "HEAD") == git(bare, "rev-parse", "refs/heads/main")
    assert not path.with_name(path.name + ".setup-clone").exists()


async def test_the_token_is_not_in_git_config(origin, path):
    await clone(path, origin[2])
    config = (path / ".git" / "config").read_text()
    assert SECRET not in config and "extraheader" not in config.lower()


async def test_a_full_clone_of_the_same_url_is_used_and_fetched(origin, path):
    bare, work, url = origin
    await clone(path, url)
    push_commit(work, "b.txt")
    assert await clone(path, url) is False
    assert git(path, "rev-parse", "HEAD") == git(bare, "rev-parse", "refs/heads/main")
    assert (path / "b.txt").exists()


async def test_a_directory_with_another_origin_is_refused(origin, path, tmp_path):
    other = tmp_path / "other.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(other)], check=True, capture_output=True)
    await clone(path, origin[2])
    git(path, "remote", "set-url", "origin", f"file://{other}")
    before = git(path, "rev-parse", "HEAD")
    with pytest.raises(SetupCloneError) as e:
        await clone(path, origin[2])
    assert str(path) in str(e.value) and "not a full clone of this repo" in str(e.value)
    assert e.value.made is False
    assert git(path, "config", "--get", "remote.origin.url") == f"file://{other}"
    assert git(path, "rev-parse", "HEAD") == before


async def test_a_shallow_clone_there_is_refused(origin, path):
    bare, work, url = origin
    push_commit(work, "b.txt")
    path.parent.mkdir(parents=True)
    subprocess.run(["git", "clone", "--depth", "1", url, str(path)], check=True, capture_output=True)
    assert (path / ".git" / "shallow").exists()
    with pytest.raises(SetupCloneError, match="not a full clone of this repo"):
        await clone(path, url)


async def test_a_plain_directory_there_is_refused(origin, path):
    path.mkdir(parents=True)
    (path / "notes.txt").write_text("mine")
    with pytest.raises(SetupCloneError, match="not a full clone of this repo"):
        await clone(path, origin[2])
    assert (path / "notes.txt").read_text() == "mine"


async def test_a_git_file_instead_of_a_git_directory_is_refused(origin, path, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    subprocess.run(["git", "clone", origin[2], str(elsewhere)], check=True, capture_output=True)
    path.mkdir(parents=True)
    (path / ".git").write_text(f"gitdir: {elsewhere / '.git'}\n")
    with pytest.raises(SetupCloneError, match="not a full clone of this repo"):
        await clone(path, origin[2])


async def test_a_missing_branch_says_so(origin, path):
    await clone(path, origin[2])
    with pytest.raises(SetupCloneError) as e:
        await clone(path, origin[2], branch="nope")
    assert str(e.value) == "the forge has no branch 'nope'"
    assert e.value.made is False


async def test_a_missing_branch_after_the_clone_was_made_says_it_made_it(origin, path):
    with pytest.raises(SetupCloneError) as e:
        await clone(path, origin[2], branch="nope")
    assert str(e.value) == "the forge has no branch 'nope'"
    assert e.value.made is True
    assert (path / ".git").is_dir()


async def test_a_try_after_a_missing_branch_uses_the_clone_it_made(origin, path):
    bare, _, url = origin
    with pytest.raises(SetupCloneError):
        await clone(path, url, branch="nope")
    assert await clone(path, url) is False
    assert git(path, "rev-parse", "HEAD") == git(bare, "rev-parse", "refs/heads/main")


@pytest.mark.parametrize("left", ["with_git", "empty"])
async def test_a_half_made_clone_does_not_block_the_next_try(origin, path, left):
    part = path.with_name(path.name + ".setup-clone")
    part.mkdir(parents=True)
    if left == "with_git":
        subprocess.run(["git", "init", str(part)], check=True, capture_output=True)
        (part / "half.txt").write_text("half")
    assert await clone(path, origin[2]) is True
    assert not part.exists() and not (path / "half.txt").exists()


async def test_a_leftover_holding_only_git_is_cleaned(origin, path):
    # The state a kill late in the cleanup leaves: the work tree gone, .git still there.
    part = path.with_name(path.name + ".setup-clone")
    part.mkdir(parents=True)
    subprocess.run(["git", "init", str(part)], check=True, capture_output=True)
    assert await clone(path, origin[2]) is True
    assert not part.exists()


async def test_a_cleanup_cut_part_way_leaves_a_leftover_the_next_try_still_owns(origin, path, monkeypatch):
    part = path.with_name(path.name + ".setup-clone")
    part.mkdir(parents=True)
    subprocess.run(["git", "init", str(part)], check=True, capture_output=True)
    for name in ("a", "b", "c"):
        (part / name).mkdir()
        (part / name / "f.txt").write_text(name)
    real_rmtree, cut = clone_module.shutil.rmtree, []

    def rmtree_cut_once(target, *args, **kwargs):
        if Path(target).name == "b" and not cut:
            cut.append(target)
            raise OSError("killed")
        return real_rmtree(target, *args, **kwargs)
    monkeypatch.setattr(clone_module.shutil, "rmtree", rmtree_cut_once)
    with pytest.raises(SetupCloneError):
        await clone(path, origin[2])
    assert cut and (part / ".git").is_dir()
    assert await clone(path, origin[2]) is True
    assert not part.exists()


async def test_a_failed_fetch_of_an_existing_clone_keeps_its_own_error(origin, path, monkeypatch):
    await clone(path, origin[2])

    async def failed_fetch(self):
        raise CheckoutError("git fetch failed: fatal: Authentication failed")
    monkeypatch.setattr(SkillCheckout, "prepare", failed_fetch)
    with pytest.raises(SetupCloneError) as e:
        await clone(path, origin[2], branch="nope")
    assert str(e.value) == "git fetch failed: fatal: Authentication failed"


async def test_a_checkout_that_cannot_move_to_a_missing_branch_says_no_branch(origin, path, monkeypatch):
    await clone(path, origin[2])

    async def cannot_move(self):
        raise CheckoutError(f"the skill checkout could not move to origin/{self.base_branch}: git checkout failed")
    monkeypatch.setattr(SkillCheckout, "prepare", cannot_move)
    with pytest.raises(SetupCloneError) as e:
        await clone(path, origin[2], branch="nope")
    assert str(e.value) == "the forge has no branch 'nope'"


async def test_a_failed_rename_into_place_is_reported_and_the_next_try_succeeds(origin, path, monkeypatch):
    real_rename, failed = clone_module.os.rename, []

    def rename_fails_once(src, dst):
        if not failed:
            failed.append(dst)
            raise OSError(13, "Permission denied")
        return real_rename(src, dst)
    monkeypatch.setattr(clone_module.os, "rename", rename_fails_once)
    with pytest.raises(SetupCloneError) as e:
        await clone(path, origin[2])
    assert str(path) in str(e.value) and "Permission denied" in str(e.value)
    assert e.value.made is False and not path.exists()
    assert await clone(path, origin[2]) is True


async def test_a_leftover_that_is_not_a_half_made_clone_is_not_touched(origin, path):
    part = path.with_name(path.name + ".setup-clone")
    part.mkdir(parents=True)
    (part / "notes.txt").write_text("mine")
    with pytest.raises(SetupCloneError) as e:
        await clone(path, origin[2])
    assert str(part) in str(e.value)
    assert (part / "notes.txt").read_text() == "mine" and not path.exists()


async def test_a_failed_clone_masks_the_token(path, monkeypatch):
    async def fake(argv, *, cwd, env, timeout):
        return CommandResult(returncode=128, stdout="", timed_out=False,
                             stderr=f"Cloning...\nfatal: unable to access 'https://{SECRET}@gitlab.example.com/': 403\n")
    monkeypatch.setattr(clone_module, "run_command", fake)
    with pytest.raises(SetupCloneError) as e:
        await clone(path, "https://gitlab.example.com/acme/app.git")
    assert SECRET not in str(e.value) and str(e.value).startswith("fatal: unable to access")
    assert e.value.made is False and not path.exists()


async def test_a_clone_that_times_out_says_so(path, monkeypatch):
    async def fake(argv, *, cwd, env, timeout):
        return CommandResult(returncode=-9, stdout="", stderr="", timed_out=True, timeout=timeout)
    monkeypatch.setattr(clone_module, "run_command", fake)
    with pytest.raises(SetupCloneError, match="^the clone did not end in 60 minutes$"):
        await clone(path, "https://gitlab.example.com/acme/app.git")


async def test_the_token_is_in_no_argument_and_every_call_reads_git_in_english(origin, path, monkeypatch):
    calls = []

    async def spy(argv, *, cwd, env, timeout):
        calls.append((argv, env))
        return await run_command(argv, cwd=cwd, env=env, timeout=timeout)
    monkeypatch.setattr(clone_module, "run_command", spy)
    await clone(path, origin[2])
    assert calls and all(SECRET not in " ".join(argv) and env["LC_ALL"] == "C" for argv, env in calls)
    assert any("clone" in argv for argv, _ in calls)


async def test_an_existing_clone_is_fetched_through_the_checkouts_courier(origin, path, monkeypatch):
    bare, work, url = origin
    await clone(path, url)
    push_commit(work, "b.txt")
    envs = []

    async def spy(argv, *, cwd, env, timeout):
        envs.append(env)
        return await run_command(argv, cwd=cwd, env=env, timeout=timeout)
    monkeypatch.setattr(clone_module, "run_command", spy)
    assert await clone(path, url) is False
    assert envs
    assert not any("extraheader" in value.lower() or "AUTHORIZATION" in value for env in envs for value in env.values())
    assert git(path, "rev-parse", "HEAD") == git(bare, "rev-parse", "refs/heads/main")
