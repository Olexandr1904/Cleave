"""Tests for orchestrator/setup/uploads.py: an uploaded file lands inside the checkout, or nothing is written."""
from __future__ import annotations

import stat
import subprocess
from pathlib import Path

import pytest

from orchestrator.setup.uploads import MAX_UPLOAD, UploadRefused, place_upload


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def outside(tmp_path) -> Path:
    path = tmp_path / "outside"
    path.mkdir()
    return path


@pytest.fixture
def repo(tmp_path, outside) -> Path:
    """A git repo with a tracked file and a tracked symlink `linked -> outside`."""
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    (path / "README.md").write_text("readme\n")
    (path / "linked").symlink_to(outside)
    _commit(path, "README.md", "linked")
    return path


def _commit(repo: Path, *paths: str) -> None:
    _git(repo, "add", *paths)
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "files")


def _files(path: Path) -> list[str]:
    return sorted(str(p.relative_to(path)) for p in path.rglob("*"))


@pytest.mark.parametrize("rel, text", [
    ("/etc/passwd", "must be a path inside the repo, without '..'"),
    ("../x", "must be a path inside the repo, without '..'"),
    ("a/../../x", "must be a path inside the repo, without '..'"),
    ("", "must be a path inside the repo, without '..'"),
    (".git/config", "not inside .git"),
    (".git/hooks/pre-commit", "not inside .git"),
    (".GIT/config", "not inside .git"),
    ("sub/.Git/x", "not inside .git"),
])
async def test_a_path_that_leaves_the_checkout_is_refused(repo, rel, text):
    before = _files(repo)
    with pytest.raises(UploadRefused) as exc:
        await place_upload(repo, rel, b"x")
    assert str(exc.value) == text
    assert _files(repo) == before


async def test_a_tracked_file_is_refused(repo):
    with pytest.raises(UploadRefused) as exc:
        await place_upload(repo, "README.md", b"new")
    assert str(exc.value) == "git tracks this file: an upload never replaces a tracked file"
    assert (repo / "README.md").read_text() == "readme\n"


async def test_a_tracked_file_named_in_another_letter_case_is_refused(repo):
    (repo / "Local.properties").write_text("tracked\n")
    _commit(repo, "Local.properties")
    with pytest.raises(UploadRefused) as exc:
        await place_upload(repo, "local.properties", b"new")
    assert str(exc.value) == "git tracks this file: an upload never replaces a tracked file"
    assert (repo / "Local.properties").read_text() == "tracked\n"


async def test_a_glob_character_is_read_as_itself(repo):
    assert await place_upload(repo, "*.md", b"x") == 1
    assert (repo / "*.md").read_bytes() == b"x"


async def test_a_path_through_a_symlink_the_repo_ships_is_refused(repo, outside):
    with pytest.raises(UploadRefused) as exc:
        await place_upload(repo, "linked/secret.properties", b"x")
    assert str(exc.value) == "leads outside the checkout"
    assert list(outside.iterdir()) == []


@pytest.fixture
def linked_inside(repo) -> Path:
    """The repo also ships `hooks -> .git/hooks` and `alias -> src`, with a tracked `src/Main.java`."""
    (repo / "src").mkdir()
    (repo / "src" / "Main.java").write_text("class Main {}\n")
    (repo / "hooks").symlink_to(".git/hooks")
    (repo / "alias").symlink_to("src")
    _commit(repo, "src/Main.java", "hooks", "alias")
    return repo


@pytest.mark.parametrize("rel", ["hooks/pre-commit", "HOOKS/pre-commit"])
async def test_a_symlink_into_git_is_refused(linked_inside, rel):
    hooks = linked_inside / ".git" / "hooks"
    before = sorted(p.name for p in hooks.iterdir())
    with pytest.raises(UploadRefused) as exc:
        await place_upload(linked_inside, rel, b"#!/bin/sh\n")
    assert str(exc.value) == "passes through a symbolic link"
    assert sorted(p.name for p in hooks.iterdir()) == before


@pytest.mark.parametrize("rel", ["alias/Main.java", "ALIAS/Main.java", "alias/New.java"])
async def test_a_symlink_inside_the_checkout_is_refused(linked_inside, rel):
    with pytest.raises(UploadRefused) as exc:
        await place_upload(linked_inside, rel, b"overwritten")
    assert str(exc.value) == "passes through a symbolic link"
    assert (linked_inside / "src" / "Main.java").read_bytes() == b"class Main {}\n"
    assert sorted(p.name for p in (linked_inside / "src").iterdir()) == ["Main.java"]


async def test_a_directory_named_in_another_letter_case_is_not_a_symlink(repo):
    (repo / "app").mkdir()
    assert await place_upload(repo, "APP/dev.jks", b"x") == 1


async def test_git_that_cannot_tell_refuses_the_upload(tmp_path):
    not_a_repo = tmp_path / "plain"
    not_a_repo.mkdir()
    with pytest.raises(UploadRefused) as exc:
        await place_upload(not_a_repo, "local.properties", b"x")
    assert str(exc.value) == "git could not tell whether the file is tracked"
    assert list(not_a_repo.iterdir()) == []


async def test_a_path_through_a_file_is_refused(repo):
    with pytest.raises(UploadRefused) as exc:
        await place_upload(repo, "README.md/x", b"x")
    assert str(exc.value) == "a part of the path is a file"
    assert (repo / "README.md").read_text() == "readme\n"


async def test_a_target_that_is_a_symlink_is_refused(repo, outside):
    (repo / "keys.properties").symlink_to(outside / "keys.properties")
    with pytest.raises(UploadRefused) as exc:
        await place_upload(repo, "keys.properties", b"x")
    assert str(exc.value) == "leads outside the checkout"
    assert list(outside.iterdir()) == []


async def test_a_body_over_the_limit_is_refused(repo):
    with pytest.raises(UploadRefused) as exc:
        await place_upload(repo, "big.bin", b"x" * (MAX_UPLOAD + 1))
    assert str(exc.value) == "larger than 10 MB"
    assert not (repo / "big.bin").exists()


@pytest.mark.parametrize("rel", ["local.properties", "app/keys/dev.jks"])
async def test_a_file_is_placed_with_mode_0600(repo, rel):
    assert await place_upload(repo, rel, b"secret") == 6
    target = repo / rel
    assert target.read_bytes() == b"secret"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert [p.name for p in target.parent.iterdir() if p.name.startswith(f".{target.name}.")] == []


async def test_a_body_at_the_limit_is_placed(repo):
    assert await place_upload(repo, "big.bin", b"x" * MAX_UPLOAD) == MAX_UPLOAD


async def test_an_upload_again_replaces_the_file(repo):
    await place_upload(repo, "app/dev.jks", b"first")
    assert await place_upload(repo, "app/dev.jks", b"second!") == 7
    assert (repo / "app" / "dev.jks").read_bytes() == b"second!"
