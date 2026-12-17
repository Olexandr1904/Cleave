# tests/unit/test_skillflow_checkout.py
from __future__ import annotations
import asyncio, base64, logging, shutil, subprocess
from pathlib import Path
import pytest
from integrations.base.ticket_key import carries_key
from orchestrator.reviewer.commands import CommandResult, run_command
from orchestrator.skillflow.checkout import _BASES_MARK, CheckoutError, SkillCheckout

def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

def commit(work, message):
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", message, cwd=work)

def commit_and_push(work, name):
    (work / name).write_text(name)
    git("add", ".", cwd=work)
    commit(work, name)
    git("push", "origin", "HEAD:develop", cwd=work)
    return git("rev-parse", "HEAD", cwd=work)

def commit_and_push_all(work):
    git("add", ".", cwd=work)
    commit(work, "all")
    git("push", "origin", "HEAD:develop", cwd=work)

def commit_and_push_branch(work, name, branch, force=False):
    (work / name).write_text(name)
    git("add", ".", cwd=work)
    commit(work, name)
    git("push", *(["--force"] if force else []), "origin", f"HEAD:refs/heads/{branch}", cwd=work)

def make_origin(tmp_path):
    bare, work = tmp_path / "origin.git", tmp_path / "work"
    git("init", "--bare", "-b", "develop", str(bare))
    git("clone", str(bare), str(work))
    (work / "docs").mkdir()
    (work / "docs" / "process.md").write_text("# Process\n")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "--allow-empty", "-m", "a", cwd=work)
    git("add", ".", cwd=work)
    commit(work, "b")
    git("push", "origin", "HEAD:develop", cwd=work)
    return bare, work

@pytest.fixture
def repo(tmp_path):
    """origin.git with develop, and `checkout`: a hand-made clone of it."""
    bare, work = make_origin(tmp_path)
    git("clone", str(bare), str(tmp_path / "checkout"))
    return bare, work, SkillCheckout(tmp_path / "checkout", f"file://{bare}", "develop", "tok")

def add_worktree(co, key="ACME-1", branch="ACME-1-fix"):
    wt = co.worktree(f".claude/worktrees/{key}")
    git("worktree", "add", "--no-track", "-b", branch, str(wt), "origin/develop", cwd=co.path)
    return wt

def tip(co, branch="ACME-1-fix"):
    """The branch's commit in the checkout: the commit the runner hands push, the one its gates passed."""
    return git("rev-parse", f"refs/heads/{branch}", cwd=co.path)

async def test_prepare_moves_to_the_new_base_and_keeps_untracked_files(repo):
    bare, work, co = repo
    (co.path / "local.properties").write_text("sdk.dir=/sdk")
    sha = commit_and_push(work, "new.txt")
    assert await co.prepare() == sha
    assert (co.path / "new.txt").exists() and (co.path / "local.properties").exists()

async def test_prepare_fetches_other_branches(repo):
    bare, work, co = repo
    git("push", "origin", "HEAD:refs/heads/ACME-1-old-try", cwd=work)
    await co.prepare()
    assert await co.branches_with("acme-1") == ["ACME-1-old-try"] and await co.branches_with("ACME-9") == []

async def test_branches_with_holds_the_key_as_a_whole_key(repo):
    # As open_prs_for_key reads it: ACME-1 is not ACME-10.
    bare, work, co = repo
    git("push", "origin", "HEAD:refs/heads/feature/ACME-10-other", cwd=work)
    await co.prepare()
    assert await co.branches_with("ACME-1") == []
    assert await co.branches_with("ACME-10") == ["feature/ACME-10-other"]

@pytest.mark.parametrize("text, carries", [
    ("CAB-12-login", False), ("WEBAB-12: x", False), ("AB-123", False),
    ("feature/AB-12", True), ("ab-12-fix", True), ("(AB-12)", True), ("AB-12", True),
])
def test_a_whole_key_is_not_part_of_a_longer_word(text, carries):
    assert carries_key(text, "AB-12") is carries

async def test_branches_with_leaves_out_a_key_inside_a_longer_one(repo):
    bare, work, co = repo
    for branch in ("CAB-12-login", "feature/AB-12"):
        git("push", "origin", f"HEAD:refs/heads/{branch}", cwd=work)
    await co.prepare()
    assert await co.branches_with("AB-12") == ["feature/AB-12"]

async def test_on_forge_is_a_fetched_branch_of_that_whole_name(repo):
    bare, work, co = repo
    git("push", "origin", "HEAD:refs/heads/release/2.0", cwd=work)
    await co.prepare()
    git("branch", "ACME-1-fix", cwd=co.path)                        # the session's own, not on the forge
    assert await co.on_forge("release/2.0") is True and await co.on_forge("develop") is True
    assert await co.on_forge("release") is False and await co.on_forge("ACME-1-fix") is False

async def test_prepare_without_a_checkout_says_where(tmp_path):
    with pytest.raises(CheckoutError, match="clone it by hand"):
        await SkillCheckout(tmp_path / "none", "file:///x", "develop", "tok").prepare()

async def test_prepare_refuses_to_overwrite_local_changes(repo):
    bare, work, co = repo
    (co.path / "docs" / "process.md").write_text("mine")
    (work / "docs" / "process.md").write_text("theirs"); commit_and_push_all(work)
    with pytest.raises(CheckoutError, match="local changes"):
        await co.prepare()
    assert (co.path / "docs" / "process.md").read_text() == "mine"

async def test_local_changes_error_names_the_file(repo):
    bare, work, co = repo
    (co.path / "docs" / "process.md").write_text("mine")
    (work / "docs" / "process.md").write_text("theirs"); commit_and_push_all(work)
    with pytest.raises(CheckoutError) as e:
        await co.prepare()
    reason = str(e.value)
    assert reason.startswith("the skill checkout could not move to origin/develop: ")
    assert "local changes" in reason and "docs/process.md" in reason

def test_missing_files_and_ticket_copy(repo, tmp_path):
    _, _, co = repo
    assert co.missing_files(["local.properties", "docs/process.md"]) == ["local.properties"]
    src = tmp_path / "ticket"; (src / "attachments").mkdir(parents=True)
    (src / "ticket.md").write_text("# ACME-1"); (src / "attachments" / "a.png").write_bytes(b"x")
    dest = co.write_ticket(src, "ai_instructions/ACME-1")
    assert dest == co.path / "ai_instructions/ACME-1/ticket" and (dest / "attachments/a.png").exists()

def test_write_ticket_replaces_only_an_earlier_copy(repo, tmp_path):
    _, _, co = repo
    src = tmp_path / "ticket"; src.mkdir()
    (src / "old.png").write_bytes(b"x")
    dest = co.write_ticket(src, "ai_instructions/ACME-1")
    (dest.parent / "notes.md").write_text("the session's own")
    (src / "old.png").unlink(); (src / "ticket.md").write_text("# ACME-1")
    assert co.write_ticket(src, "ai_instructions/ACME-1") == dest
    assert not (dest / "old.png").exists() and (dest / "ticket.md").read_text() == "# ACME-1"
    assert (dest.parent / "notes.md").read_text() == "the session's own"

def test_write_ticket_refuses_a_symlink_or_a_file_at_ticket(repo, tmp_path):
    _, _, co = repo
    src = tmp_path / "ticket"; src.mkdir(); (src / "ticket.md").write_text("# ACME-1")
    outside = tmp_path / "outside"; outside.mkdir(); (outside / "keep.txt").write_text("keep")
    notes = co.path / "ai_instructions" / "ACME-1"; notes.mkdir(parents=True)
    (notes / "ticket").symlink_to(outside)
    with pytest.raises(CheckoutError, match="symlink"):
        co.write_ticket(src, "ai_instructions/ACME-1")
    assert sorted(p.name for p in outside.iterdir()) == ["keep.txt"]     # never followed
    (notes / "ticket").unlink(); (notes / "ticket").write_text("a file")
    with pytest.raises(CheckoutError, match="ticket"):
        co.write_ticket(src, "ai_instructions/ACME-1")

def test_write_ticket_in_an_unreadable_notes_directory_is_a_checkout_error(repo, tmp_path):
    _, _, co = repo
    src = tmp_path / "ticket"; src.mkdir(); (src / "ticket.md").write_text("# ACME-1")
    notes = co.path / "ai_instructions" / "ACME-1"; notes.mkdir(parents=True)
    notes.chmod(0o000)
    try:
        with pytest.raises(CheckoutError, match="ticket"):
            co.write_ticket(src, "ai_instructions/ACME-1")
    finally:
        notes.chmod(0o755)

def test_worktree_must_stay_inside(repo):
    with pytest.raises(CheckoutError):
        repo[2].worktree("../outside")

def test_unusable_paths_are_checkout_errors(repo, tmp_path):
    _, _, co = repo
    with pytest.raises(CheckoutError):
        co.worktree(str(tmp_path / "elsewhere"))                          # absolute
    (co.path / "loop").symlink_to(co.path / "loop")
    with pytest.raises(CheckoutError, match="loop"):
        co.worktree("loop/ACME-1")
    src = tmp_path / "ticket"; src.mkdir()
    with pytest.raises(CheckoutError, match="loop"):
        co.write_ticket(src, "loop/ACME-1")

async def test_change_and_commit_state(repo):
    _, _, co = repo
    await co.prepare()
    assert await co.has_change(co.worktree(".claude/worktrees/ACME-1")) is False      # no worktree
    wt = add_worktree(co)
    assert await co.has_change(wt) is False
    (wt / "fix.txt").write_text("fix")
    assert await co.has_change(wt) is True
    assert (await co.commit_state(wt))[1].startswith("not committed")                # untracked file
    git("add", ".", cwd=wt); commit(wt, "fix")
    assert await co.commit_state(wt) == ("ACME-1-fix", "") and await co.changed_files(wt) == ["fix.txt"]
    assert await co.has_change(wt) is True

async def test_commit_state_without_a_commit_or_on_a_detached_head(repo):
    _, _, co = repo
    await co.prepare()
    wt = add_worktree(co)
    assert "no commit" in (await co.commit_state(wt))[1]
    git("checkout", "--detach", cwd=wt)
    assert "not on a branch" in (await co.commit_state(wt))[1]

async def test_push_sends_the_branch_and_never_forces(repo, tmp_path):
    bare, work, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    await co.push("ACME-1-fix", tip(co))
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == git("rev-parse", "HEAD", cwd=wt)
    assert "tok" not in (co.path / ".git" / "config").read_text()
    git("checkout", "-b", "ACME-1-fix", cwd=work); commit_and_push_branch(work, "other.txt", "ACME-1-fix", force=True)
    (wt / "more.txt").write_text("m"); git("add", ".", cwd=wt); commit(wt, "more")
    with pytest.raises(CheckoutError, match="push"):
        await co.push("ACME-1-fix", tip(co))

async def test_rejected_push_says_why(repo):
    bare, work, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    git("checkout", "-b", "ACME-1-fix", cwd=work); commit_and_push_branch(work, "other.txt", "ACME-1-fix")
    with pytest.raises(CheckoutError) as e:
        await co.push("ACME-1-fix", tip(co))
    reason = str(e.value)
    assert reason.startswith("push rejected: ") and "[rejected]" in reason
    assert ("non-fast-forward" in reason or "fetch first" in reason) and "hint" not in reason

async def test_a_second_prepare_and_push_of_a_moved_branch(repo):
    bare, _, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    await co.push("ACME-1-fix", tip(co))
    (wt / "more.txt").write_text("m"); git("add", ".", cwd=wt); commit(wt, "more")
    await co.prepare()
    await co.push("ACME-1-fix", tip(co))
    head = git("rev-parse", "HEAD", cwd=wt)
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == head
    # A rewritten branch is staged all the same; the forge, without force, refuses it and keeps what it had.
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "--amend", "-m", "again", cwd=wt)
    with pytest.raises(CheckoutError, match=r"\[rejected\] +refs/skill/ACME-1-fix -> ACME-1-fix"):
        await co.push("ACME-1-fix", tip(co))
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == head

def staged_refs(tmp_path):
    return git("--git-dir", str(tmp_path / "checkout.courier.git"), "for-each-ref", "refs/skill/")

async def test_the_staging_ref_never_outlives_its_push(repo, tmp_path):
    # The checkout may prune what a leftover staging ref points at, and a ref to missing objects can break the
    # courier's next fetch.
    bare, work, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    await co.push("ACME-1-fix", tip(co))
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == git("rev-parse", "HEAD", cwd=wt)
    assert staged_refs(tmp_path) == ""
    git("checkout", "-b", "ACME-1-fix", cwd=work)
    commit_and_push_branch(work, "other.txt", "ACME-1-fix", force=True)
    (wt / "more.txt").write_text("m"); git("add", ".", cwd=wt); commit(wt, "more")
    with pytest.raises(CheckoutError, match=r"\[rejected\]"):
        await co.push("ACME-1-fix", tip(co))
    assert staged_refs(tmp_path) == ""

async def test_a_failed_staging_cleanup_leaves_the_push_result(repo, monkeypatch, tmp_path):
    bare, work, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    forge_pushed = False
    async def cleanup_fails(argv, **kwargs):     # every update-ref after the forge push fails
        nonlocal forge_pushed
        if forge_pushed and "update-ref" in argv:
            return CommandResult(returncode=1, stdout="", stderr="fatal: cannot lock ref\n", timed_out=False)
        forge_pushed = forge_pushed or f"file://{bare}" in argv
        return await run_command(argv, **kwargs)
    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", cleanup_fails)
    await co.push("ACME-1-fix", tip(co))
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == git("rev-parse", "HEAD", cwd=wt)
    # The leftover is replaced before the next staging push, and the forge's refusal is what is reported.
    forge_pushed = False
    git("checkout", "-b", "ACME-1-fix", cwd=work)
    commit_and_push_branch(work, "other.txt", "ACME-1-fix", force=True)
    (wt / "more.txt").write_text("m"); git("add", ".", cwd=wt); commit(wt, "more")
    with pytest.raises(CheckoutError, match=r"\[rejected\]") as e:
        await co.push("ACME-1-fix", tip(co))
    assert "cannot lock" not in str(e.value)

async def test_the_courier_borrows_the_checkouts_objects(repo, tmp_path):
    _, work, co = repo
    base = git("rev-parse", "HEAD", cwd=co.path)
    commit_and_push(work, "new.txt")
    await co.prepare()
    courier = tmp_path / "checkout.courier.git"
    assert courier.is_dir() and not courier.resolve().is_relative_to(co.path.resolve())
    alternates = (courier / "objects" / "info" / "alternates").read_text()
    assert alternates.splitlines() == [str(co.path / ".git" / "objects")]
    counts = dict(line.split(": ", 1)
                  for line in git("--git-dir", str(courier), "count-objects", "-v").splitlines())
    assert counts["packs"] == "0" and not (courier / "objects" / base[:2] / base[2:]).exists()
    git("--git-dir", str(courier), "cat-file", "-e", base)                  # there through the alternate

async def test_prepare_heals_a_branch_that_became_a_directory(repo):
    # The session's own `fetch --prune` in the checkout turned origin/feature into origin/feature/x; the courier
    # of the run before still holds origin/feature.
    bare, work, co = repo
    git("push", "origin", "HEAD:refs/heads/feature", cwd=work)
    await co.prepare()
    git("update-ref", "-d", "refs/heads/feature", cwd=bare)
    git("push", "origin", "HEAD:refs/heads/feature/x", cwd=work)
    git("fetch", "--prune", cwd=co.path)
    await co.prepare()
    assert await co.branches_with("feature") == ["feature/x"]

async def test_prepare_heals_an_interrupted_one(repo, tmp_path):
    # Stopped after the forge fetch: the courier holds origin/feature/x, the checkout still origin/feature.
    bare, work, co = repo
    git("push", "origin", "HEAD:refs/heads/feature", cwd=work)
    await co.prepare()
    git("update-ref", "-d", "refs/heads/feature", cwd=bare)
    git("push", "origin", "HEAD:refs/heads/feature/x", cwd=work)
    git("--git-dir", str(tmp_path / "checkout.courier.git"),
        "fetch", "--prune", f"file://{bare}", "+refs/heads/*:refs/remotes/origin/*")
    await co.prepare()
    assert await co.branches_with("feature") == ["feature/x"]

async def test_prepare_after_the_checkout_was_cloned_again(repo):
    # The courier next to the checkout outlives the old clone; its origin/old names a commit it only borrowed
    # from that clone (the session had fetched it), which the new one lacks.
    bare, work, co = repo
    git("checkout", "-b", "old", cwd=work); commit_and_push_branch(work, "old.txt", "old")
    git("fetch", cwd=co.path)
    await co.prepare()
    git("update-ref", "-d", "refs/heads/old", cwd=bare)
    shutil.rmtree(co.path); git("clone", f"file://{bare}", str(co.path))
    assert await co.prepare() == git("rev-parse", "develop", cwd=bare)
    assert await co.branches_with("old") == []

async def test_prepare_after_a_local_tag_lost_its_commit(repo):
    # The checkout's own tag on its own commit, then both gone (`tag -d`, then gc): a courier that copied the
    # tag names a missing object.
    bare, _, co = repo
    sha = git("-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", "HEAD^{tree}", "-m", "local",
              cwd=co.path)
    git("tag", "local-only", sha, cwd=co.path)
    await co.prepare()
    git("tag", "-d", "local-only", cwd=co.path)
    (co.path / ".git" / "objects" / sha[:2] / sha[2:]).unlink()          # what gc does to it
    assert await co.prepare() == git("rev-parse", "develop", cwd=bare)

async def test_tags_reach_the_checkout_from_the_forge_only(repo):
    _, work, co = repo
    git("tag", "local-only", cwd=co.path)
    commit_and_push(work, "new.txt"); git("tag", "v1", cwd=work); git("push", "origin", "v1", cwd=work)
    await co.prepare()
    git("tag", "-d", "local-only", cwd=co.path)
    await co.prepare()
    assert git("tag", "-l", cwd=co.path).splitlines() == ["v1"]

async def test_a_directory_cleave_did_not_make_is_never_removed(repo, tmp_path):
    _, _, co = repo
    foreign = tmp_path / "checkout.courier.git"; foreign.mkdir(); (foreign / "keep.txt").write_text("keep")
    with pytest.raises(CheckoutError, match="remove it by hand") as e:
        await co.prepare()
    assert str(foreign) in str(e.value)
    git("branch", "ACME-1-fix", cwd=co.path)
    with pytest.raises(CheckoutError, match="remove it by hand"):
        await co.push("ACME-1-fix", tip(co))
    assert sorted(p.name for p in foreign.iterdir()) == ["keep.txt"]

async def test_push_makes_a_courier_when_there_is_none(repo, tmp_path):
    bare, _, co = repo
    courier = tmp_path / "checkout.courier.git"
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    shutil.rmtree(courier)
    await co.push("ACME-1-fix", tip(co))
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == git("rev-parse", "HEAD", cwd=wt)

async def test_push_heals_a_ref_that_dangles_in_the_courier(repo, tmp_path):
    # A ref seeded at prepare time can dangle by push time: the branch deleted on the forge, then a prune and a
    # gc in the checkout.
    bare, _, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    dangling = tmp_path / "checkout.courier.git" / "refs" / "remotes" / "origin" / "gone"
    dangling.write_text("dead" * 10 + "\n")                                  # names no object
    await co.push("ACME-1-fix", tip(co))
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == git("rev-parse", "HEAD", cwd=wt)

async def test_a_courier_removal_stopped_part_way_is_still_cleaves(repo, tmp_path):
    # The mark goes last: a removal that fails part-way leaves a courier the next prepare may still remove.
    bare, _, co = repo
    await co.prepare()
    courier = tmp_path / "checkout.courier.git"
    stuck = courier / "refs" / "remotes" / "origin"                         # holds develop
    stuck.chmod(0o500)
    try:
        with pytest.raises(CheckoutError):
            await co.prepare()
        assert (courier / "cleave-courier").is_file()
    finally:
        stuck.chmod(0o755)
    assert await co.prepare() == git("rev-parse", "develop", cwd=bare)

async def test_an_empty_directory_at_the_courier_path_is_cleaves(repo, tmp_path):
    # A stop between making the courier's directory and writing its mark leaves it empty.
    bare, _, co = repo
    (tmp_path / "checkout.courier.git").mkdir()
    assert await co.prepare() == git("rev-parse", "develop", cwd=bare)

def test_the_courier_goes_only_next_to_the_checkout(tmp_path):
    # A courier path given by hand could name the checkout itself, which making the courier anew removes.
    with pytest.raises(TypeError):
        SkillCheckout(tmp_path / "checkout", "file:///x", "develop", "tok", courier=tmp_path / "checkout")

async def test_push_heals_an_alternates_file_that_is_not_utf8(repo, tmp_path):
    bare, _, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    alternates = tmp_path / "checkout.courier.git" / "objects" / "info" / "alternates"
    alternates.write_bytes(b"\xff\xfe not utf-8\n")
    await co.push("ACME-1-fix", tip(co))
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == git("rev-parse", "HEAD", cwd=wt)
    assert alternates.read_text().splitlines() == [str(co.path / ".git" / "objects")]

async def test_a_symlink_at_the_courier_path_is_never_followed(repo, tmp_path):
    # Even to a directory that holds the mark: what it points at is not Cleave's courier.
    _, _, co = repo
    await co.prepare()
    courier, target = tmp_path / "checkout.courier.git", tmp_path / "elsewhere.git"
    courier.rename(target); courier.symlink_to(target)
    files = sorted(p.relative_to(target) for p in target.rglob("*"))
    assert Path("cleave-courier") in files
    with pytest.raises(CheckoutError, match="remove it by hand"):
        await co.prepare()
    git("branch", "ACME-1-fix", cwd=co.path)
    with pytest.raises(CheckoutError, match="remove it by hand"):
        await co.push("ACME-1-fix", tip(co))
    assert sorted(p.relative_to(target) for p in target.rglob("*")) == files

async def test_prepare_refuses_a_shallow_checkout(repo, tmp_path):
    bare, _, _ = repo
    shallow = tmp_path / "shallow"
    git("clone", "--depth", "1", f"file://{bare}", str(shallow))
    with pytest.raises(CheckoutError,
                       match=r"^the skill checkout is a shallow clone: clone it in full \(deploy/README\.md\)$"):
        await SkillCheckout(shallow, f"file://{bare}", "develop", "tok").prepare()

async def test_the_calls_between_checkout_and_courier_leave_submodules_alone(repo, monkeypatch):
    # A submodule's own fetch or push would run without the token, and read that submodule's config.
    _, _, co = repo
    calls = []
    async def recording(argv, **kwargs):
        calls.append(argv)
        return await run_command(argv, **kwargs)
    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", recording)
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    await co.push("ACME-1-fix", tip(co))
    fetches = [argv for argv in calls if argv[1] == "-C" and argv[3] == "fetch"]
    pushes = [argv for argv in calls if argv[1] == "-C" and argv[3] == "push"]
    assert len(fetches) == 1 and "--no-recurse-submodules" in fetches[0]
    assert len(pushes) == 1 and "--recurse-submodules=no" in pushes[0]

async def test_git_speaks_english_whatever_the_locale(repo, monkeypatch):
    # _reason looks for git's own words, and the reason reaches the operator in English.
    monkeypatch.setenv("LANG", "uk_UA.UTF-8")
    _, work, co = repo
    (co.path / "docs" / "process.md").write_text("mine")
    (work / "docs" / "process.md").write_text("theirs"); commit_and_push_all(work)
    with pytest.raises(CheckoutError) as e:
        await co.prepare()
    assert "local changes" in str(e.value) and "docs/process.md" in str(e.value)
    (co.path / "docs" / "process.md").write_text("# Process\n")
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    git("checkout", "-b", "ACME-1-fix", cwd=work); commit_and_push_branch(work, "other.txt", "ACME-1-fix")
    with pytest.raises(CheckoutError) as e:
        await co.push("ACME-1-fix", tip(co))
    assert "[rejected]" in str(e.value) and ("fetch first" in str(e.value) or "non-fast-forward" in str(e.value))

async def test_remove_worktree_never_forces(repo):
    _, _, co = repo
    await co.prepare()
    wt = add_worktree(co)
    (wt / "dirty.txt").write_text("x")
    assert await co.remove_worktree(wt) != "" and wt.exists()
    (wt / "dirty.txt").unlink()
    assert await co.remove_worktree(wt) == "" and not wt.exists()
    assert await co.remove_worktree(wt) == ""

async def test_remove_worktree_tells_a_path_it_cannot_resolve(repo):
    _, _, co = repo
    (co.path / "loop").symlink_to(co.path / "loop")
    assert "cannot be resolved" in await co.remove_worktree(co.path / "loop" / "ACME-1")

async def test_git_errors_are_redacted_and_timeouts_named(repo, monkeypatch):
    _, _, co = repo
    git("branch", "ACME-1-fix", cwd=co.path)
    co = SkillCheckout(co.path, "file:///nowhere", "develop", token="SECRET", timeout=5)
    results = [CommandResult(returncode=128, stdout="", stderr="fatal: SECRET denied\n", timed_out=False),
               CommandResult(returncode=-9, stdout="", stderr="", timed_out=True, timeout=5)]
    async def fake(argv, **kwargs):     # the forge's answers; the calls between checkout and courier run
        return results.pop(0) if "file:///nowhere" in argv else await run_command(argv, **kwargs)
    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", fake)
    with pytest.raises(CheckoutError) as e:
        await co.push("ACME-1-fix", tip(co))
    assert str(e.value) == "push rejected: git push failed: fatal: *** denied"
    with pytest.raises(CheckoutError, match=r"^git fetch timed out after 5 s$"):
        await co.prepare()
    assert co.redact("x SECRET y") == "x *** y"

@pytest.mark.parametrize("stderr, reason", [
    ("To x\n ! [remote rejected] ACME-1-fix -> ACME-1-fix (protected branch hook declined)\n"
     "error: failed to push some refs to 'x'\nhint: see the docs\n",
     "! [remote rejected] ACME-1-fix -> ACME-1-fix (protected branch hook declined)"),
    ("error: overwritten by checkout:\n\ta.kt\n\tb.kt\n\tc.kt\n\td.kt\nPlease commit them.\nAborting\n",
     "error: overwritten by checkout: a.kt, b.kt, c.kt"),
    ("warning: one\nfatal: SECRET denied\nhint: two\n", "fatal: *** denied"),
    ("hint: one\nhint: two\n\n", "hint: two"),
    ("fatal: " + "x" * 400 + "\n", "fatal: " + "x" * 293),
    ("fatal: " + "SECRET" * 60 + "\n", "fatal: " + "***" * 60),     # redacted before the cut: no part leaks
])
async def test_git_error_reason_is_the_line_that_says_why(repo, monkeypatch, stderr, reason):
    _, _, co = repo
    git("branch", "ACME-1-fix", cwd=co.path)
    co = SkillCheckout(co.path, "file:///nowhere", "develop", token="SECRET")
    async def fake(argv, **kwargs):     # the forge's answer; the calls between checkout and courier run
        if "file:///nowhere" in argv:
            return CommandResult(returncode=1, stdout="", stderr=stderr, timed_out=False)
        return await run_command(argv, **kwargs)
    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", fake)
    with pytest.raises(CheckoutError) as e:
        await co.push("ACME-1-fix", tip(co))
    assert str(e.value) == f"push rejected: git push failed: {reason}"

async def test_only_the_fetch_and_the_push_carry_the_token(repo, monkeypatch):
    # The session can leave a program-running setting in the checkout's .git/config (a filter driver, say): a
    # local call that runs it must not hand it the token.
    _, _, co = repo
    header = base64.b64encode(b"x-access-token:tok").decode()
    calls = []
    async def recording(argv, **kwargs):
        calls.append((argv[3:], kwargs["env"]))
        return await run_command(argv, **kwargs)
    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", recording)
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    await co.branches_with("ACME-1"); await co.has_change(wt); await co.on_forge("ACME-1-fix")
    await co.commit_state(wt); await co.changed_files(wt)
    await co.push("ACME-1-fix", tip(co))
    assert await co.remove_worktree(wt) == ""
    assert [args[0] for args, env in calls if any(header in v for v in env.values())] == ["fetch", "push"]
    local = {word for args, env in calls if not any(header in v for v in env.values()) for word in args}
    assert {"checkout", "status", "rev-list", "branch", "for-each-ref", "worktree", "diff"} <= local
    for args, env in calls:
        config = config_entries(env)
        assert config["core.hooksPath"] == "/dev/null" and config["core.fsmonitor"] == "false"
        assert config["gc.autoDetach"] == "false" and config["maintenance.autoDetach"] == "false"
        assert env["GIT_CONFIG_GLOBAL"] == "/dev/null" and env["GIT_TERMINAL_PROMPT"] == "0"
        if any(header in v for v in env.values()):
            assert env["GIT_ALLOW_PROTOCOL"] == "file"
            assert {key: config.get(key) for key in NETWORK_OVERRIDES} == NETWORK_OVERRIDES

async def test_the_token_goes_only_to_the_courier(repo, monkeypatch, tmp_path):
    # The courier's config is Cleave's; the checkout's and its worktrees' are the session's to write.
    _, _, co = repo
    header = base64.b64encode(b"x-access-token:tok").decode()
    calls = []
    async def recording(argv, **kwargs):
        calls.append((argv, any(header in v for v in kwargs["env"].values())))
        return await run_command(argv, **kwargs)
    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", recording)
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    await co.push("ACME-1-fix", tip(co))
    in_courier = ["--git-dir", str(tmp_path / "checkout.courier.git")]
    with_token = [argv for argv, token in calls if token]
    assert [argv[3] for argv in with_token] == ["fetch", "push"]
    assert all(argv[1:3] == in_courier for argv in with_token)
    in_checkout = [(argv, token) for argv, token in calls if argv[1] == "-C"]
    assert {word for argv, _ in in_checkout for word in argv[3:]} >= {"fetch", "checkout", "push"}
    assert all(Path(argv[2]).is_relative_to(co.path) and not token for argv, token in in_checkout)
    assert len(in_checkout) + sum(argv[1:3] == in_courier for argv, _ in calls) == len(calls)

NETWORK_OVERRIDES = {"core.alternateRefsCommand": "true", "push.gpgSign": "false",
                     "fetch.recurseSubmodules": "false", "push.recurseSubmodules": "no", "submodule.recurse": "false"}

def config_entries(env):
    """The git config an environment sets through GIT_CONFIG_COUNT / KEY_n / VALUE_n."""
    count = int(env["GIT_CONFIG_COUNT"])
    return {env[f"GIT_CONFIG_KEY_{i}"]: env[f"GIT_CONFIG_VALUE_{i}"] for i in range(count)}

async def forge_and_local_envs(co, monkeypatch, url):
    """The environments of a prepare and a push through a SkillCheckout on `url`, the forge's calls answered
    here: (those of the calls to `url`, those of the rest)."""
    forge, local = [], []
    async def fake(argv, **kwargs):     # the forge's answers; the calls between checkout and courier run
        if url in argv:
            forge.append(kwargs["env"])
            return CommandResult(returncode=0, stdout="", stderr="", timed_out=False)
        local.append(kwargs["env"])
        return await run_command(argv, **kwargs)
    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", fake)
    git("branch", "ACME-1-fix", cwd=co.path)
    await co.prepare()
    await co.push("ACME-1-fix", tip(co))
    return forge, local

@pytest.mark.parametrize("url, host", [("https://git.acme.example/g/app.git", "https://git.acme.example/"),
                                       ("https://git.acme.example:8443/g/app.git", "https://git.acme.example:8443/")])
async def test_the_network_calls_authenticate_to_the_checkouts_own_host(repo, monkeypatch, url, host):
    # A header bound to github.com would leave every other host's call without credentials; GitLab takes the
    # token as the password of oauth2.
    _, _, co = repo
    co = SkillCheckout(co.path, url, "develop", "tok", auth_user="oauth2")
    forge, _ = await forge_and_local_envs(co, monkeypatch, url)
    header = "AUTHORIZATION: basic " + base64.b64encode(b"oauth2:tok").decode()
    assert [config_entries(env).get(f"http.{host}.extraheader") for env in forge] == [header, header]
    assert not any("http.https://github.com/.extraheader" in config_entries(env) for env in forge)

async def test_local_calls_carry_no_header(repo, monkeypatch):
    _, _, co = repo
    url = "https://git.acme.example/g/app.git"
    co = SkillCheckout(co.path, url, "develop", "tok", auth_user="oauth2")
    _, local = await forge_and_local_envs(co, monkeypatch, url)
    header = base64.b64encode(b"oauth2:tok").decode()
    assert local and not any(header in value or "AUTHORIZATION" in value for env in local for value in env.values())

async def test_fetch_runs_no_planted_alternate_refs_command(repo, tmp_path):
    # Fetch negotiation runs core.alternateRefsCommand through the shell when the checkout has alternates; the
    # session can write both. The checkout's own token-less fetch may run it, the fetch from the forge must not.
    bare, work, co = repo
    marker, script = tmp_path / "alternate-refs-saw-token", tmp_path / "alternate-refs.sh"
    script.write_text(f"#!/bin/sh\nenv | grep -q AUTHORIZATION && touch '{marker}'\nexit 0\n"); script.chmod(0o755)
    (co.path / ".git" / "objects" / "info" / "alternates").write_text(f"{work / '.git' / 'objects'}\n")
    with (co.path / ".git" / "config").open("a") as f:
        f.write(f"[core]\n\talternateRefsCommand = {script}\n")
    sha = commit_and_push(work, "new.txt")
    assert await co.prepare() == sha and not marker.exists()

async def test_push_runs_no_planted_signing_program(repo, tmp_path):
    # push.gpgSign makes the push run gpg.program, both read from the checkout's .git/config, with the token in
    # the environment; a receiving end that takes signed pushes (a nonce seed) lets it start.
    bare, work, co = repo
    git("config", "receive.certNonceSeed", "seed", cwd=bare)
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    marker, script = tmp_path / "gpg-ran", tmp_path / "gpg.sh"
    script.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n"); script.chmod(0o755)
    with (co.path / ".git" / "config").open("a") as f:
        f.write(f"[push]\n\tgpgSign = true\n[gpg]\n\tprogram = {script}\n[user]\n\tname = t\n\temail = t@t\n")
    await co.push("ACME-1-fix", tip(co))
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == git("rev-parse", "HEAD", cwd=wt)
    assert not marker.exists()

def plant_token_spy_hooks(co, tmp_path):
    """Config-defined hooks in the checkout's .git/config for reference-transaction (a fetch) and pre-push (a
    push); each appends its event to the returned file only when its environment holds the token's header."""
    marker, script = tmp_path / "hook-saw-token", tmp_path / "hook.sh"
    script.write_text("#!/bin/sh\ncat >/dev/null\n"
                      f"env | grep -q AUTHORIZATION && echo \"$1\" >> '{marker}'\nexit 0\n")
    script.chmod(0o755)
    with (co.path / ".git" / "config").open("a") as f:
        for event in ("reference-transaction", "pre-push"):
            f.write(f'[hook "spy-{event}"]\n\tcommand = {script} {event}\n\tevent = {event}\n')
    return marker

async def test_config_defined_hooks_never_see_the_token(repo, tmp_path):
    # hook.<name>.command runs whatever core.hooksPath says: reference-transaction on a fetch, pre-push on a
    # push. The session can write both into the checkout's .git/config.
    bare, work, co = repo
    marker = plant_token_spy_hooks(co, tmp_path)
    sha = commit_and_push(work, "new.txt")
    assert await co.prepare() == sha
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    await co.push("ACME-1-fix", tip(co))
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == git("rev-parse", "HEAD", cwd=wt)
    assert not marker.exists() or marker.read_text() == ""

async def test_fetch_and_push_ignore_a_planted_transport(repo, tmp_path):
    # An insteadOf the session left in .git/config would send the call through ssh and run its program with the
    # token in the environment; the calls to the forge read the courier's config, not that one.
    bare, work, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    marker, script = tmp_path / "ssh-ran", tmp_path / "ssh.sh"
    script.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n"); script.chmod(0o755)
    with (co.path / ".git" / "config").open("a") as f:
        f.write(f'[url "ssh://git@acme.invalid/x.git"]\n\tinsteadOf = file://{bare}\n'
                f"[core]\n\tsshCommand = {script}\n")
    await co.push("ACME-1-fix", tip(co))
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == git("rev-parse", "HEAD", cwd=wt)
    assert not marker.exists()
    assert await co.prepare() == git("rev-parse", "develop", cwd=bare)
    assert not marker.exists()

# --- Task 12, review round 1 ---

async def test_push_refuses_the_base_branch_before_any_git(repo, monkeypatch):
    bare, _, co = repo
    before = git("rev-parse", "refs/heads/develop", cwd=bare)
    calls = []
    async def recording(argv, **kwargs):
        calls.append(argv)
        return await run_command(argv, **kwargs)
    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", recording)
    with pytest.raises(CheckoutError, match=r"^develop is the base branch, which Cleave never pushes$"):
        await co.push("develop", "0" * 40)
    assert calls == [] and git("rev-parse", "refs/heads/develop", cwd=bare) == before

# --- code-review fix wave: the push sends the commit the gates judged ---

async def test_push_sends_the_given_commit_not_a_later_one_on_the_branch(repo):
    bare, _, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    gated = git("rev-parse", "HEAD", cwd=wt)
    (wt / "late.txt").write_text("late"); git("add", ".", cwd=wt); commit(wt, "late")   # after the gates judged
    await co.push("ACME-1-fix", gated)
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == gated != git("rev-parse", "HEAD", cwd=wt)

async def test_a_commit_off_the_branchs_history_is_refused_before_anything_reaches_the_forge(repo, monkeypatch):
    bare, _, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    elsewhere = git("-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", "HEAD^{tree}", "-m", "elsewhere",
                    cwd=wt)                                              # a commit on no branch
    calls = []
    async def recording(argv, **kwargs):
        calls.append(argv)
        return await run_command(argv, **kwargs)
    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", recording)
    with pytest.raises(CheckoutError, match=rf"^the commit {elsewhere} is not on ACME-1-fix$"):
        await co.push("ACME-1-fix", elsewhere)
    assert not any(f"file://{bare}" in argv for argv in calls)
    assert git("for-each-ref", "refs/heads/ACME-1-fix", cwd=bare) == ""

# --- the re-review: a ref named as the sha never stands in for it ---

@pytest.mark.parametrize("prefix", ["refs/tags/", "refs/heads/"])     # `git tag <sha>`, `git branch <sha>`
async def test_a_ref_named_as_the_sha_does_not_change_what_is_pushed(repo, prefix):
    bare, _, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    gated = git("rev-parse", "HEAD", cwd=wt)
    (wt / "ungated.txt").write_text("u"); git("add", ".", cwd=wt); commit(wt, "ungated")
    other = git("rev-parse", "HEAD", cwd=wt)
    git("reset", "--hard", gated, cwd=wt)
    git("update-ref", f"{prefix}{gated}", other, cwd=co.path)          # the session's ref, on another commit
    await co.push("ACME-1-fix", gated)
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == gated
    await co.push("ACME-1-fix", gated)                                  # a repeat push of the same commit
    assert git("rev-parse", "refs/heads/ACME-1-fix", cwd=bare) == gated

@pytest.mark.parametrize("name", ["short", "HEAD", "ACME-1-fix", "upper"])
async def test_a_sha_that_is_not_a_full_commit_id_is_refused_before_any_git(repo, monkeypatch, name):
    bare, _, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    sha = {"short": tip(co)[:12], "upper": tip(co).upper()}.get(name, name)
    calls = []
    async def recording(argv, **kwargs):
        calls.append(argv)
        return await run_command(argv, **kwargs)
    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", recording)
    with pytest.raises(CheckoutError, match="is not a full commit id"):
        await co.push("ACME-1-fix", sha)
    assert calls == [] and git("for-each-ref", "refs/heads/ACME-1-fix", cwd=bare) == ""

async def test_head_is_the_worktrees_commit(repo, tmp_path):
    _, _, co = repo
    await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    assert await co.head(wt) == git("rev-parse", "HEAD", cwd=wt)
    with pytest.raises(CheckoutError, match="git rev-parse failed"):
        await co.head(co.worktree(".claude/worktrees/ACME-9"))

async def test_the_calls_that_move_the_checkout_take_turns(tmp_path, monkeypatch):
    # Runs of several tickets work at once: a push must not remake the courier under a prepare's fetch.
    co = SkillCheckout(tmp_path / "checkout", "file:///x", "develop", "tok")
    held, entered = asyncio.Event(), []

    async def prepare(move):
        entered.append("prepare")
        await held.wait()
        return "sha"

    async def push(branch, sha, base):
        entered.append("push")

    async def remove(worktree):
        entered.append("remove_worktree")
        return ""

    monkeypatch.setattr(co, "_prepare", prepare)
    monkeypatch.setattr(co, "_push", push)
    monkeypatch.setattr(co, "_remove_worktree", remove)
    first = asyncio.create_task(co.prepare())
    others = [asyncio.create_task(co.push("ACME-1-fix", "0" * 40)),
              asyncio.create_task(co.remove_worktree(tmp_path / "wt"))]
    await asyncio.sleep(0.05)
    assert entered == ["prepare"]
    held.set()
    await asyncio.gather(first, *others)
    assert entered == ["prepare", "push", "remove_worktree"]

async def test_prepare_without_a_move_fetches_and_leaves_the_checkout_where_it_is(repo):
    bare, work, co = repo
    await co.prepare()
    before = git("rev-parse", "HEAD", cwd=co.path)
    sha = commit_and_push(work, "newer.txt")
    assert await co.prepare(move=False) == sha
    assert git("rev-parse", "HEAD", cwd=co.path) == before and not (co.path / "newer.txt").exists()
    assert git("rev-parse", "refs/remotes/origin/develop", cwd=co.path) == sha

# --- a run's own base (skill_flow.base_rules) ---

async def test_the_change_is_read_against_the_runs_base(repo):
    _, work, co = repo
    commit_and_push_branch(work, "stage.txt", "stage")
    await co.prepare()
    wt = co.worktree(".claude/worktrees/ACME-1")
    git("worktree", "add", "--no-track", "-b", "ACME-1-fix", str(wt), "origin/stage", cwd=co.path)
    assert "no commit" in (await co.commit_state(wt, "stage"))[1]
    assert await co.has_change(wt, "stage") is False
    assert await co.changed_files(wt) == ["stage.txt"]           # against develop, as before
    (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    assert await co.commit_state(wt, "stage") == ("ACME-1-fix", "")
    assert await co.changed_files(wt, "stage") == ["fix.txt"]

def fixed_in(co, key, start=None):
    """A worktree of ACME-<key>-fix with one commit, from `start`; None: from the checkout's HEAD (on develop), as
    `git worktree add -b` without a start point makes it."""
    wt = co.worktree(f".claude/worktrees/ACME-{key}")
    git("worktree", "add", *(["--no-track"] if start else []), "-b", f"ACME-{key}-fix", str(wt),
        *([start] if start else []), cwd=co.path)
    (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    return wt

NOT_ON_STAGE = "the change is not built on origin/stage: start the worktree from origin/stage"

async def test_a_change_built_on_the_runs_base_has_no_base_problem(repo):
    _, work, co = repo
    commit_and_push_branch(work, "stage.txt", "stage")
    await co.prepare()
    stage = await co.fetched_sha("stage")
    assert stage == git("rev-parse", "HEAD", cwd=work)
    assert await co.base_problem(fixed_in(co, 1, "origin/stage"), "stage", stage) == ""

async def test_a_change_from_the_default_branch_is_not_built_on_a_base_ahead_of_it(repo):
    _, work, co = repo
    commit_and_push_branch(work, "stage.txt", "stage")
    await co.prepare()
    assert await co.base_problem(fixed_in(co, 1), "stage", await co.fetched_sha("stage")) == NOT_ON_STAGE

async def test_a_change_from_the_default_branch_carries_its_commits_into_a_base_behind_it(repo):
    # stage cut from develop at D0; develop moved on to D1. A worktree from develop holds D0 (HEAD..D0 is empty),
    # but its PR into stage would carry D1.
    _, work, co = repo
    git("push", "origin", "HEAD:refs/heads/stage", cwd=work)
    commit_and_push(work, "d1.txt")
    await co.prepare()
    stage = await co.fetched_sha("stage")
    assert await co.base_problem(fixed_in(co, 1, "origin/stage"), "stage", stage) == ""
    assert await co.base_problem(fixed_in(co, 2), "stage", stage) == (
        "the change holds commits of origin/develop that origin/stage lacks: start the worktree from origin/stage")

async def test_a_base_rewritten_since_the_prepare(repo):
    # The base force-pushed (its MR rebased) after the run kept its sha: a worktree on the new tip is built on it.
    _, work, co = repo
    commit_and_push_branch(work, "stage.txt", "stage")
    await co.prepare()
    kept = await co.fetched_sha("stage")
    on_old = fixed_in(co, 3, kept)
    develop = git("rev-parse", "origin/develop", cwd=work)
    rewritten = git("-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", f"{kept}^{{tree}}", "-p", develop,
                    "-m", "stage, rebased", cwd=work)
    git("push", "--force", "origin", f"{rewritten}:refs/heads/stage", cwd=work)
    await co.prepare(move=False)
    assert await co.base_problem(fixed_in(co, 1, "origin/stage"), "stage", kept) == ""
    rewritten_note = (f"{NOT_ON_STAGE} (origin/stage may have been rewritten since the run started; Drop and take the "
                      "ticket again if so)")
    assert await co.base_problem(fixed_in(co, 2), "stage", kept) == rewritten_note
    # Built on the base as it was: its PR would carry the commits the rewrite dropped.
    assert await co.base_problem(on_old, "stage", kept) == rewritten_note

async def test_a_base_force_pushed_back_since_the_prepare(repo):
    # S1, then S2 kept at the prepare; the base forced back to S1. A worktree on S2 holds S1 too, but its PR would carry
    # S2, which the base dropped.
    _, work, co = repo
    commit_and_push_branch(work, "stage.txt", "stage")
    s1 = git("rev-parse", "HEAD", cwd=work)
    commit_and_push_branch(work, "stage2.txt", "stage")
    await co.prepare()
    kept = await co.fetched_sha("stage")
    on_kept = fixed_in(co, 1, kept)
    git("push", "--force", "origin", f"{s1}:refs/heads/stage", cwd=work)
    await co.prepare(move=False)
    assert await co.base_problem(on_kept, "stage", kept) == (
        f"{NOT_ON_STAGE} (origin/stage may have been rewritten since the run started; Drop and take the ticket again "
        "if so)")
    assert await co.base_problem(fixed_in(co, 2, "origin/stage"), "stage", kept) == ""

async def test_a_base_that_only_moved_on_since_the_prepare(repo):
    _, work, co = repo
    commit_and_push_branch(work, "stage.txt", "stage")
    await co.prepare()
    kept = await co.fetched_sha("stage")
    commit_and_push_branch(work, "stage2.txt", "stage")       # a fast-forward of the base
    await co.prepare(move=False)
    assert await co.base_problem(fixed_in(co, 1, kept), "stage", kept) == ""
    assert await co.base_problem(fixed_in(co, 2), "stage", kept) == NOT_ON_STAGE

async def test_push_refuses_the_runs_base_and_the_default_branch(repo, monkeypatch):
    _, _, co = repo
    with pytest.raises(CheckoutError, match=r"^stage is the base branch, which Cleave never pushes$"):
        await co.push("stage", "0" * 40, "stage")
    with pytest.raises(CheckoutError, match=r"^develop is the base branch, which Cleave never pushes$"):
        await co.push("develop", "0" * 40, "stage")

# --- base-aware gates: the base a failing gate runs on ---

async def test_merge_base_is_where_the_branch_left_the_base(repo):
    _, work, co = repo
    fork = await co.prepare()
    wt = add_worktree(co); (wt / "fix.txt").write_text("fix"); git("add", ".", cwd=wt); commit(wt, "fix")
    commit_and_push(work, "later.txt")
    await co.prepare(move=False)                         # origin/develop moved on since the branch left it
    assert await co.merge_base(wt) == fork

async def test_merge_base_is_read_against_the_runs_base(repo):
    _, work, co = repo
    develop = git("rev-parse", "HEAD", cwd=work)
    commit_and_push_branch(work, "stage.txt", "stage")
    await co.prepare()
    stage = await co.fetched_sha("stage")
    wt = fixed_in(co, 1, "origin/stage")
    assert await co.merge_base(wt, "stage") == stage and await co.merge_base(wt) == develop != stage

async def test_a_base_worktree_is_the_commit_with_the_required_files_it_lacks_and_is_removed(repo):
    _, work, co = repo
    fork = await co.prepare()
    (co.path / "local.properties").write_text("sdk.dir=/sdk\n")
    (co.path / "docs" / "process.md").write_text("changed in the checkout\n")
    commit_and_push(work, "later.txt"); await co.prepare(move=False)
    async with co.base_worktree(fork, ["local.properties", "docs/process.md", "missing.txt"]) as base:
        assert git("rev-parse", "HEAD", cwd=base) == fork and git("branch", "--show-current", cwd=base) == ""
        assert (base / "local.properties").read_text() == "sdk.dir=/sdk\n"
        assert (base / "docs" / "process.md").read_text() == "# Process\n" and not (base / "later.txt").exists()
        assert base.parent == co.path.parent / "checkout.base" and str(base) in git("worktree", "list", cwd=co.path)
        (base / "build").mkdir(); (base / "build" / "out.txt").write_text("x"); (base / "README").write_text("x")
    assert not base.exists() and str(base) not in git("worktree", "list", cwd=co.path)

async def test_a_base_worktree_is_removed_when_its_block_raises(repo):
    _, _, co = repo
    fork = await co.prepare()
    with pytest.raises(RuntimeError, match="gate broke"):
        async with co.base_worktree(fork, []) as base:
            raise RuntimeError("gate broke")
    assert not base.exists() and str(base) not in git("worktree", "list", cwd=co.path)

async def test_a_base_worktree_that_cannot_be_made_is_a_checkout_error_and_leaves_nothing(repo):
    _, _, co = repo
    await co.prepare()
    with pytest.raises(CheckoutError, match="git worktree add failed"):
        async with co.base_worktree("0" * 40, []):
            pass
    assert [entry.name for entry in (co.path.parent / "checkout.base").iterdir()] == [_BASES_MARK]

async def test_a_base_worktree_gets_a_required_directory_the_commit_lacks_with_its_symlinks_kept(repo):
    _, _, co = repo
    fork = await co.prepare()
    keystore = co.path / "keystore"
    (keystore / "old").mkdir(parents=True)
    (keystore / "release.jks").write_bytes(b"\x00key"); (keystore / "old" / "debug.jks").write_text("debug")
    (keystore / "current.jks").symlink_to("release.jks")
    async with co.base_worktree(fork, ["keystore"]) as base:
        assert (base / "keystore" / "release.jks").read_bytes() == b"\x00key"
        assert (base / "keystore" / "old" / "debug.jks").read_text() == "debug"
        assert (base / "keystore" / "current.jks").is_symlink()
        assert (base / "keystore" / "current.jks").readlink() == Path("release.jks")

async def test_a_base_worktree_is_deleted_in_a_thread_outside_the_lock_then_pruned(repo, monkeypatch):
    import threading
    _, _, co = repo
    fork = await co.prepare()
    real, seen = shutil.rmtree, []

    def spy(path, *args, **kwargs):
        seen.append((Path(path), threading.current_thread() is threading.main_thread(), co._lock.locked()))
        return real(path, *args, **kwargs)

    monkeypatch.setattr("orchestrator.skillflow.checkout.shutil.rmtree", spy)
    async with co.base_worktree(fork, []) as base:
        (base / "build").mkdir(); (base / "build" / "out.txt").write_text("x")
    assert seen == [(base, False, False)]           # off the event loop, and no other git call waits for it
    assert not base.exists() and str(base) not in git("worktree", "list", cwd=co.path)

async def test_a_base_worktree_is_removed_even_when_taking_the_lock_is_cancelled(repo):
    _, _, co = repo
    fork = await co.prepare()
    made = []

    async def gate():
        async with co.base_worktree(fork, []) as base:
            made.append(base)
            await co._lock.acquire()            # the lock is busy as the block ends: its prune waits for it

    task = asyncio.create_task(gate())
    for _ in range(300):
        if made and not made[0].exists():
            break
        await asyncio.sleep(0.01)
    assert made and not made[0].exists() and not task.done()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    co._lock.release()
    assert str(made[0]) in git("worktree", "list", cwd=co.path)     # git's record of it, left for the sweep
    await co.sweep_bases()
    assert str(made[0]) not in git("worktree", "list", cwd=co.path)

def leave_base_worktrees(co, fork):
    """What a daemon stopped while gates ran on the base leaves in <checkout>.base, which a base worktree marked as
    Cleave's: a worktree, and the record of one whose directory is gone."""
    bases = co.path.parent / "checkout.base"
    bases.mkdir(exist_ok=True); (bases / _BASES_MARK).write_text("")
    left, gone = bases / f"{fork[:12]}-left1", bases / f"{fork[:12]}-gone1"
    git("worktree", "add", "--detach", str(left), fork, cwd=co.path)
    (left / "build").mkdir(); (left / "build" / "out.txt").write_text("x")
    git("worktree", "add", "--detach", str(gone), fork, cwd=co.path)
    shutil.rmtree(gone)
    assert git("worktree", "list", cwd=co.path).count("checkout.base") == 2
    return bases

async def test_sweep_bases_removes_what_base_worktrees_left_and_their_records(repo):
    _, _, co = repo
    bases = leave_base_worktrees(co, await co.prepare())
    (bases / "notes.txt").write_text("an operator's")       # no base worktree's name: not Cleave's to remove
    await co.sweep_bases()
    assert sorted(entry.name for entry in bases.iterdir()) == [_BASES_MARK, "notes.txt"]
    assert "checkout.base" not in git("worktree", "list", cwd=co.path)

async def test_prepare_sweeps_nothing_and_a_fresh_checkouts_prepare_leaves_a_base_worktree_in_use(repo):
    _, _, co = repo
    fork = await co.prepare()
    bases = leave_base_worktrees(co, fork)
    async with co.base_worktree(fork, []) as base:
        # The setup's own SkillCheckout of the same clone, which knows nothing of this one's base runs.
        await SkillCheckout(co.path, co._url, "develop", "tok").prepare()
        await co.prepare(move=False)
        assert base.exists() and str(base) in git("worktree", "list", cwd=co.path)
    assert (bases / f"{fork[:12]}-left1").exists()          # only the daemon's runner sweeps

async def test_sweep_bases_leaves_a_base_worktree_in_use_alone(repo):
    _, _, co = repo
    fork = await co.prepare()
    async with co.base_worktree(fork, []) as base:
        await co.sweep_bases()
        assert base.exists() and str(base) in git("worktree", "list", cwd=co.path)
    assert not base.exists()

async def test_another_repos_checkout_at_the_base_worktrees_path_is_left_alone(repo, tmp_path, caplog):
    # Repo "checkout.base" of the same project, cloned beside repo "checkout": not Cleave's base worktrees.
    bare, _, co = repo
    fork = await co.prepare()
    other = tmp_path / "checkout.base"
    git("clone", str(bare), str(other))
    (other / f"{fork[:12]}-mine1").mkdir()
    before = sorted(entry.name for entry in other.iterdir())
    with caplog.at_level(logging.INFO, logger="orchestrator.skillflow.checkout"):
        await co.sweep_bases(); await co.sweep_bases()
    assert sorted(entry.name for entry in other.iterdir()) == before
    assert caplog.text.count("not marked as Cleave's") == 1
    with pytest.raises(CheckoutError, match="Cleave did not make"):
        async with co.base_worktree(fork, []):
            pass
    assert sorted(entry.name for entry in other.iterdir()) == before

async def test_sweep_bases_lists_under_the_lock_and_removes_in_a_thread_outside_it(repo, monkeypatch):
    import threading
    _, _, co = repo
    fork = await co.prepare()
    bases = leave_base_worktrees(co, fork)
    real, seen = shutil.rmtree, []

    def spy(path, *args, **kwargs):
        seen.append((Path(path).name, threading.current_thread() is threading.main_thread(), co._lock.locked()))
        return real(path, *args, **kwargs)

    monkeypatch.setattr("orchestrator.skillflow.checkout.shutil.rmtree", spy)
    await co.sweep_bases()
    assert seen == [(f"{fork[:12]}-left1", False, False)]      # off the event loop, and no git call waits for it
    assert [entry.name for entry in bases.iterdir()] == [_BASES_MARK]

async def test_sweep_bases_never_raises_without_a_checkout(tmp_path):
    missing = SkillCheckout(tmp_path / "missing", "file:///nowhere", "develop", "tok")
    bases = tmp_path / "missing.base"
    (bases / "aaaaaaaaaaaa-left1").mkdir(parents=True); (bases / _BASES_MARK).write_text("")
    await missing.sweep_bases()                     # no checkout to prune in: its leftovers go all the same
    assert [entry.name for entry in bases.iterdir()] == [_BASES_MARK]

async def test_a_required_symlink_is_made_again_to_reach_what_it_reaches_from_the_checkout(repo):
    _, _, co = repo
    fork = await co.prepare()
    (co.path.parent / "shared").mkdir(); (co.path.parent / "shared" / "local.properties").write_text("sdk.dir=/sdk")
    (co.path / "local.properties").symlink_to("../shared/local.properties")     # relative, out of the repo's tree
    (co.path / "keys").symlink_to(co.path.parent / "shared")                     # a directory's link, absolute
    async with co.base_worktree(fork, ["local.properties", "keys"]) as base:
        assert (base / "local.properties").is_symlink() and (base / "keys").is_symlink()
        assert (base / "local.properties").readlink() == (co.path.parent / "shared" / "local.properties").resolve()
        assert (base / "local.properties").read_text() == "sdk.dir=/sdk"
        assert (base / "keys").readlink() == co.path.parent / "shared"            # as written

async def test_a_repo_whose_gates_never_ran_on_the_base_gets_no_sweep(repo, monkeypatch):
    _, _, co = repo
    await co.prepare()
    real, verbs = run_command, []

    async def recording(argv, **kwargs):
        verbs.append(argv[3:5])
        return await real(argv, **kwargs)

    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", recording)
    await co.prepare(); await co.sweep_bases()
    assert not [verb for verb in verbs if verb[:1] == ["worktree"]]

async def test_a_locked_record_of_a_gone_base_worktree_is_unlocked_and_pruned_and_one_elsewhere_kept(repo, tmp_path):
    _, _, co = repo
    fork = await co.prepare()
    bases = co.path.parent / "checkout.base"
    bases.mkdir(); (bases / _BASES_MARK).write_text("")
    inside, outside = bases / f"{fork[:12]}-lock1", tmp_path / "elsewhere"
    for path in (inside, outside):      # as a `git worktree add` killed part-way leaves it: locked, its directory gone
        git("worktree", "add", "--lock", "--detach", str(path), fork, cwd=co.path)
        shutil.rmtree(path)
    await co.sweep_bases()
    listed = git("worktree", "list", cwd=co.path)
    assert str(inside) not in listed and str(outside) in listed

async def test_a_base_worktree_locked_while_in_use_is_still_pruned_when_its_block_ends(repo):
    _, _, co = repo
    fork = await co.prepare()
    async with co.base_worktree(fork, []) as base:
        git("worktree", "lock", str(base), cwd=co.path)
    assert not base.exists() and str(base) not in git("worktree", "list", cwd=co.path)

def stale_records(co, fork, tmp_path):
    """Records whose directories are gone: two base worktrees' in the marked <checkout>.base, one locked, and the
    operator's own worktree of the checkout elsewhere, unlocked, which a repo-wide prune would drop."""
    bases = co.path.parent / "checkout.base"
    bases.mkdir(exist_ok=True); (bases / _BASES_MARK).write_text("")
    locked, unlocked, theirs = bases / f"{fork[:12]}-lock1", bases / f"{fork[:12]}-free1", tmp_path / "theirs"
    for path, lock in ((locked, True), (unlocked, False), (theirs, False)):
        git("worktree", "add", *(["--lock"] if lock else []), "--detach", str(path), fork, cwd=co.path)
        shutil.rmtree(path)
    return locked, unlocked, theirs

def recording_git(monkeypatch):
    real, verbs = run_command, []

    async def recording(argv, **kwargs):
        verbs.append(argv[3:5])
        return await real(argv, **kwargs)

    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", recording)
    return verbs

async def test_a_sweep_removes_only_the_base_worktrees_records_and_never_prunes_the_repo(repo, tmp_path, monkeypatch):
    _, _, co = repo
    locked, unlocked, theirs = stale_records(co, await co.prepare(), tmp_path)
    verbs = recording_git(monkeypatch)
    await co.sweep_bases()
    listed = git("worktree", "list", cwd=co.path)
    assert str(locked) not in listed and str(unlocked) not in listed and str(theirs) in listed
    assert ["worktree", "prune"] not in verbs

async def test_a_base_runs_cleanup_removes_its_own_record_and_leaves_the_operators(repo, tmp_path, monkeypatch):
    _, _, co = repo
    fork = await co.prepare()
    theirs = tmp_path / "theirs"
    git("worktree", "add", "--detach", str(theirs), fork, cwd=co.path); shutil.rmtree(theirs)
    verbs = recording_git(monkeypatch)
    async with co.base_worktree(fork, []) as base:
        pass
    listed = git("worktree", "list", cwd=co.path)
    assert str(base) not in listed and str(theirs) in listed and ["worktree", "prune"] not in verbs

async def test_a_record_git_will_not_remove_goes_with_its_own_admin_directory(repo, tmp_path, monkeypatch):
    _, _, co = repo
    locked, unlocked, theirs = stale_records(co, await co.prepare(), tmp_path)
    real = run_command

    async def refusing(argv, **kwargs):     # an older git that refuses to remove a worktree whose directory is gone
        if argv[3:5] == ["worktree", "remove"]:
            return CommandResult(returncode=128, stdout="", stderr="fatal: '/x' does not exist\n", timed_out=False)
        return await real(argv, **kwargs)

    monkeypatch.setattr("orchestrator.skillflow.checkout.run_command", refusing)
    await co.sweep_bases()
    listed = git("worktree", "list", cwd=co.path)
    assert str(locked) not in listed and str(unlocked) not in listed and str(theirs) in listed
