"""The skill checkout: the operator's long-lived clone of the target repo, in which the skill session makes one
worktree per ticket, and every git call Cleave itself makes there and in its courier."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from enum import Enum
from itertools import islice, takewhile
from pathlib import Path
from urllib.parse import urlsplit

from integrations.base.ticket_key import carries_key
from orchestrator.reviewer.clone import git_env
from orchestrator.reviewer.commands import NO_HOST_GIT_ENV, base_env, redact, run_command, stderr_tail

_REASON_LIMIT = 300
_LISTED = 3   # the file names kept from a list git prints after a reason
_ORIGIN_REFS = "+refs/remotes/origin/*:refs/remotes/origin/*"   # between the checkout and the courier
_COURIER_MARK = "cleave-courier"   # in every courier Cleave made; nothing else at that path is used or removed
_BASES_MARK = "cleave-base-worktrees"    # in every <checkout>.base Cleave made; the sweep touches no other
_BASE_NAME = re.compile(r"[0-9a-f]{12}-[a-z0-9_]+")    # a base worktree's directory, as base_worktree names it
_FULL_SHA = re.compile(r"[0-9a-f]{40}")

logger = logging.getLogger(__name__)
# Settings that make git start a program or reach into another repository, held off on the calls that carry the
# token (GIT_ALLOW_PROTOCOL holds those to the URL's transport). Those calls read only the courier's config,
# which Cleave wrote, so most of these are a second line.
_NETWORK_OVERRIDES = (
    # Not a second line: this alone keeps git from running for-each-ref in the courier's alternate, the
    # checkout, whose config is the session's, with the token in its environment.
    ("core.alternateRefsCommand", "true"),
    ("push.gpgSign", "false"),               # a signed push runs gpg.program
    ("fetch.recurseSubmodules", "false"),    # a submodule's fetch or push reads that submodule's config
    ("push.recurseSubmodules", "no"),
    ("submodule.recurse", "false"),
)


class CheckoutError(Exception):
    pass


class _Courier(Enum):
    """Where a git call in the courier goes: between the courier and the checkout, or to the forge (the only
    calls that hold the token)."""
    LOCAL = "local"
    FORGE = "forge"


def _local_env() -> dict[str, str]:
    """The environment of a git call that stays on this host: no token, no host config, no prompt, no hook or
    fsmonitor (environment config outranks .git/config), and no gc or maintenance still running after the call
    returns."""
    return {
        **base_env(),
        **NO_HOST_GIT_ENV,
        "GIT_CONFIG_COUNT": "4",
        "GIT_CONFIG_KEY_0": "core.hooksPath",
        "GIT_CONFIG_VALUE_0": "/dev/null",
        "GIT_CONFIG_KEY_1": "core.fsmonitor",
        "GIT_CONFIG_VALUE_1": "false",
        "GIT_CONFIG_KEY_2": "gc.autoDetach",
        "GIT_CONFIG_VALUE_2": "false",
        "GIT_CONFIG_KEY_3": "maintenance.autoDetach",
        "GIT_CONFIG_VALUE_3": "false",
    }


def _network_env(token: str, url: str, user: str) -> dict[str, str]:
    """git_env(token) for `user`, its header bound to the host of the checkout's own URL (port kept), held to that
    URL's transport and with _NETWORK_OVERRIDES on top."""
    parts = urlsplit(url)
    # Bound to https whatever the URL says: the token never goes out in clear.
    env = git_env(token, user=user, host=f"https://{parts.netloc}/")
    first = int(env["GIT_CONFIG_COUNT"])
    for i, (key, value) in enumerate(_NETWORK_OVERRIDES, start=first):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = key, value
    env["GIT_CONFIG_COUNT"] = str(first + len(_NETWORK_OVERRIDES))
    # An insteadOf cannot send the call through ssh's or ext's program: this outranks every protocol.* setting.
    env["GIT_ALLOW_PROTOCOL"] = parts.scheme
    return env


def _remove(paths: list[Path]) -> None:
    """Remove each file, symlink or directory, best effort: what is left, a later sweep tries again."""
    for path in paths:
        with suppress(OSError):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink()


def _reason(stderr: str) -> str:
    """The line of git's stderr that says why (the first error, fatal or rejected line, with up to three of the
    file names git lists under it), else its last line; cut to _REASON_LIMIT characters."""
    lines = stderr.splitlines()
    for i, line in enumerate(lines):
        text = line.strip()
        if text.startswith(("error:", "fatal:")) or "[rejected]" in text or "! [remote rejected]" in text:
            if text.endswith(":"):
                listed = takewhile(lambda after: after[:1].isspace() and after.strip(), lines[i + 1:])
                if names := [name.strip() for name in islice(listed, _LISTED)]:
                    text = f"{text} {', '.join(names)}"
            return text[:_REASON_LIMIT]
    return stderr_tail(stderr, _REASON_LIMIT)


class SkillCheckout:
    """The clone at `path`, made once by hand; Cleave moves it to origin/<base_branch> (detached) before each
    ticket and never forces anything in it: a checkout, a push or a worktree removal git refuses is reported,
    not overridden.

    The session can write the checkout's .git/config, and git runs the programs it names (hooks, drivers,
    ssh), so the forge token never meets that file. The fetch and the push run in the courier, a bare
    repository next to the checkout whose config Cleave wrote and which borrows the checkout's objects through
    alternates; token-less local calls move refs between the two. The token lives only in those two calls'
    environment, never in a config file, and the origin URL in .git/config is left as the operator set it.

    Runs of several tickets work at once: the git calls that move the checkout or its refs, remake the courier, or
    add or remove a worktree or its record (prepare, push, remove_worktree, base_worktree, sweep_bases), take turns
    under one lock. That lock and the count of base worktrees in use are this object's: only the daemon's runner, which
    makes the base worktrees, sweeps them (sweep_bases), never another SkillCheckout of the same clone (the setup's)."""

    def __init__(self, path: Path, url: str, base_branch: str, token: str, timeout: float = 300.0, *,
                 auth_user: str = "x-access-token"):
        self.path = Path(path).absolute()
        self.base_branch = base_branch
        self._url = url
        self._token = token
        self._auth_user = auth_user
        self._timeout = timeout
        self._courier = self.path.parent / (self.path.name + ".courier.git")
        self._bases = self.path.parent / (self.path.name + ".base")    # the base worktrees (base_worktree)
        self._bases_in_use = 0      # base worktrees made, in use or being removed: no sweep while there is one
        self._unmarked_told = False  # the log named a <path>.base Cleave did not mark
        self._lock = asyncio.Lock()

    async def prepare(self, *, move: bool = True) -> str:
        """Fetch every branch, move the checkout to origin/<base_branch> detached (the default branch, never a run's
        own base), and return its sha. Untracked files (local.properties, say) stay; local changes the new base would
        overwrite stop it. Not `move`: the fetch only, the checkout left where it is (another run's session works in
        it)."""
        async with self._lock:
            return await self._prepare(move)

    async def _prepare(self, move: bool) -> str:
        if not (self.path / ".git").exists():
            raise CheckoutError(f"the skill checkout is missing at {self.path}: "
                                "clone it by hand (deploy/README.md)")
        # The courier borrows the checkout's objects, and a shallow store cannot be borrowed without its
        # shallow file.
        if (self.path / ".git" / "shallow").exists():
            raise CheckoutError("the skill checkout is a shallow clone: clone it in full (deploy/README.md)")
        # Made anew: refs left from an earlier run can clash with the checkout's or name objects it no longer
        # has, and would stop this fetch every time.
        await self._courier_ready()
        # The courier starts from the checkout's branches, so the fetch asks the forge only for what is new.
        # Not its tags: those would travel back, and a tag deleted in the checkout would return.
        await self._git("fetch", ["fetch", "--prune", "--no-tags", str(self.path), _ORIGIN_REFS], _Courier.LOCAL)
        await self._git("fetch", ["fetch", "--prune", self._url, "+refs/heads/*:refs/remotes/origin/*"],
                        _Courier.FORGE)
        # A submodule's own fetch would run here without the token, and read that submodule's config.
        await self._git("fetch", ["fetch", "--prune", "--no-recurse-submodules", str(self._courier), _ORIGIN_REFS],
                        self.path)
        base = f"refs/remotes/origin/{self.base_branch}"
        if move:
            try:
                await self._git("checkout", ["-c", "advice.detachedHead=false", "checkout", "--detach", base],
                                self.path)
            except CheckoutError as e:
                raise CheckoutError(f"the skill checkout could not move to origin/{self.base_branch}: {e}") \
                    from None
        return (await self._git("rev-parse", ["rev-parse", f"{base}^{{commit}}"], self.path)).strip()

    def missing_files(self, required: list[str]) -> list[str]:
        return [rel for rel in required if not (self.path / rel).exists()]

    def write_ticket(self, source: Path, notes_rel: str) -> Path:
        """Copy the ticket's files (source/*) into <path>/<notes_rel>/ticket and return that directory. An
        earlier copy there is removed first, so no stale file stays; the rest of the notes directory is the
        session's."""
        dest = self._inside(notes_rel) / "ticket"
        try:
            if dest.is_symlink():
                raise CheckoutError(f"{notes_rel}/ticket in the skill checkout is a symlink: no ticket is "
                                    "written through one")
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(source, dest)
        except OSError as e:
            raise CheckoutError(f"the ticket could not be written to {notes_rel}/ticket: {e}"[:_REASON_LIMIT]) \
                from None
        return dest

    async def branches_with(self, key: str) -> list[str]:
        """The fetched branches that hold the key as a whole key (carries_key), as open PRs are matched."""
        out = await self._git("for-each-ref", ["for-each-ref", "--format=%(refname:lstrip=3)",
                                               "refs/remotes/origin/"], self.path)
        return [name for name in out.splitlines() if name != "HEAD" and carries_key(name, key)]

    async def on_forge(self, branch: str) -> bool:
        """Whether the branch was on the forge at the last fetch: refs/remotes/origin/<branch> in the checkout."""
        ref = f"refs/remotes/origin/{branch}"
        # A pattern also matches the refs below it (origin/release matches origin/release/2.0): only the whole name.
        out = await self._git("for-each-ref", ["for-each-ref", "--format=%(refname)", ref], self.path)
        return ref in out.splitlines()

    async def fetched_sha(self, branch: str) -> str:
        """The sha of origin/<branch> as the last fetch brought it."""
        return (await self._git("rev-parse", ["rev-parse", f"refs/remotes/origin/{branch}^{{commit}}"],
                                self.path)).strip()

    async def base_problem(self, worktree: Path, base: str, sha: str) -> str:
        """What keeps the worktree's change from being built on a run's own base `base` (not base_branch); "" when
        nothing. Built on it is a HEAD that holds origin/<base> as now fetched, or `sha` (origin/<base> at the run's
        prepare) when the base only moved on from it since. A base rewritten since, so that it no longer holds `sha`
        (force-pushed, its MR rebased, or forced back), wants the worktree on its new commits and none of `sha`'s.
        And its commits past origin/<base> hold none of origin/<base_branch>'s: a worktree made from the checkout,
        on base_branch, holds a base that is behind base_branch, but its PR would carry base_branch's later
        commits."""
        tip = await self.fetched_sha(base)
        holds_tip = await self._holds(worktree, tip)
        rewritten = sha != tip and await self._count(self.path, f"{tip}..{sha}") != 0
        if rewritten and (not holds_tip or await self._holds(worktree, sha)):
            return (f"the change is not built on origin/{base}: start the worktree from origin/{base} (origin/{base} "
                    "may have been rewritten since the run started; Drop and take the ticket again if so)")
        if not holds_tip and (sha == tip or not await self._holds(worktree, sha)):
            return f"the change is not built on origin/{base}: start the worktree from origin/{base}"
        past, default = f"refs/remotes/origin/{base}..HEAD", f"^refs/remotes/origin/{self.base_branch}"
        if await self._count(worktree, past) != await self._count(worktree, past, default):
            return (f"the change holds commits of origin/{self.base_branch} that origin/{base} lacks: start the "
                    f"worktree from origin/{base}")
        return ""

    def worktree(self, rel: str) -> Path:
        return self._inside(rel)

    async def has_change(self, worktree: Path, base: str = "") -> bool:
        """Whether the worktree exists and holds anything new: a change not committed, or a commit past the base
        (base_branch when `base` is "")."""
        if not worktree.is_dir():
            return False
        if (await self._git("status", ["status", "--porcelain"], worktree)).strip():
            return True
        return await self._commits_ahead(worktree, base) > 0

    async def commit_state(self, worktree: Path, base: str = "") -> tuple[str, str]:
        """(branch, problem): what keeps the worktree's change from being pushed as it is; "" when nothing. `base`:
        the run's base, base_branch when it is "")."""
        # Not `symbolic-ref -q`: it exits 1 on a detached HEAD, which _git reads as a failure.
        branch = (await self._git("branch", ["branch", "--show-current"], worktree)).strip()
        if not branch:
            return "", "not on a branch"
        out = await self._git("status", ["status", "--porcelain"], worktree)
        status = [line.strip() for line in out.splitlines() if line.strip()]
        if status:
            return branch, f"not committed: {'; '.join(status[:3])}"
        if await self._commits_ahead(worktree, base) == 0:
            return branch, "no commit on the branch"
        return branch, ""

    async def head(self, worktree: Path) -> str:
        """The sha of the worktree's HEAD."""
        return (await self._git("rev-parse", ["rev-parse", "HEAD"], worktree)).strip()

    async def changed_files(self, worktree: Path, base: str = "") -> list[str]:
        """The files the branch changed since it left origin/<base> (merge-base .. HEAD); base_branch when `base`
        is ""."""
        out = await self._git("diff", ["diff", "--name-only", "-z",
                                       f"refs/remotes/origin/{base or self.base_branch}...HEAD"], worktree)
        return [rel for rel in out.split("\0") if rel]

    async def merge_base(self, worktree: Path, base: str = "") -> str:
        """The commit the worktree's branch left origin/<base> at; base_branch when `base` is ""."""
        args = ["merge-base", "HEAD", f"refs/remotes/origin/{base or self.base_branch}"]
        return (await self._git("merge-base", args, worktree)).strip()

    @asynccontextmanager
    async def base_worktree(self, sha: str, required: list[str]) -> AsyncIterator[Path]:
        """A worktree of the commit `sha`, detached, in <path>.base beside the checkout (marked as Cleave's,
        _BASES_MARK), with each of `required` that the commit lacks taken from the checkout: a file or a directory
        copied (a local build properties file, a keystore directory, its symlinks kept), a symlink made again to reach
        what it reaches from the checkout (a relative one pointing at its target's absolute path). Removed when the
        block ends, also when it raises or is cancelled: its directory first, in a thread and outside the lock (a build
        leaves much in it, and the lock is the whole repo's), then git's record of it, under the lock (_forget_bases);
        what a removal leaves, sweep_bases takes. A <path>.base Cleave did not make (another checkout, say) is not
        used."""
        self._bases_in_use += 1
        try:
            try:
                self._bases_ready()
                path = Path(tempfile.mkdtemp(prefix=f"{sha[:12]}-", dir=self._bases))
            except OSError as e:
                raise CheckoutError(f"no base worktree can be made in {self._bases}: {e}"[:_REASON_LIMIT]) from None
            try:
                async with self._lock:
                    await self._git("worktree add", ["worktree", "add", "--detach", str(path), f"{sha}^{{commit}}"],
                                    self.path)
                try:
                    for rel in required:
                        source, target = self.path / rel, path / rel
                        if target.exists() or target.is_symlink():
                            continue
                        if source.is_symlink():
                            # To what it reaches from the checkout: a relative link written as it is would read
                            # from the base worktree.
                            link = os.readlink(source)
                            target.parent.mkdir(parents=True, exist_ok=True)
                            os.symlink(link if os.path.isabs(link) else source.resolve(), target)
                        elif source.is_dir():
                            shutil.copytree(source, target, symlinks=True)
                        elif source.is_file():
                            target.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(source, target)
                except OSError as e:
                    raise CheckoutError(f"the base worktree did not get its files: {e}"[:_REASON_LIMIT]) from None
                yield path
            finally:
                await asyncio.to_thread(_remove, [path])
                async with self._lock:
                    await self._forget_bases([path])
        finally:
            self._bases_in_use -= 1

    def _bases_ready(self) -> None:
        """<path>.base, made and marked as Cleave's, or taken when it is already: marked, or empty (made, then stopped
        before the mark). Anything else there is not Cleave's (another repo's checkout, an operator's folder):
        CheckoutError."""
        bases = self._bases
        if bases.is_symlink() or bases.exists() and not (bases / _BASES_MARK).is_file() and (
                not bases.is_dir() or any(bases.iterdir())):
            raise CheckoutError(f"Cleave did not make {bases}, where the base worktrees go: move it away for the gates "
                                "to run on the base")
        bases.mkdir(exist_ok=True)
        if not (bases / _BASES_MARK).is_file():
            (bases / _BASES_MARK).write_text("Cleave's base worktrees: Cleave removes what a stopped daemon left.\n")

    async def sweep_bases(self) -> None:
        """Remove what base worktrees left in <path>.base (a daemon stopped while a gate ran on the base, a removal cut
        short), then git's records of them (_forget_bases). The daemon's runner calls it on its own checkout, at
        its start and when it prepares a run; nothing is swept while a base worktree of this checkout is in use. Only a
        <path>.base Cleave marked is touched, and in it only base worktrees' directories (_BASE_NAME): another repo's
        checkout at that path, or an operator's folder, is left alone. The leftovers are listed under the lock and
        removed outside it, in a thread. Best effort, and never raises: what is left, the next sweep takes. No
        <path>.base, no git call: a repo whose gates never ran on the base sweeps nothing."""
        async with self._lock:
            if (left := self._leftovers()) is None:
                return
        await asyncio.to_thread(_remove, left)
        async with self._lock:
            await self._forget_bases(left)

    async def _forget_bases(self, mine: list[Path]) -> None:
        """Remove git's records of base worktrees, under the lock; best effort. Only records of worktrees in the marked
        <path>.base, and of those only `mine` (a base run's own, the sweep's leftovers) and those whose directory is
        gone: one that is there and not `mine` is a base run's under way. Each is unlocked first when locked (a `git
        worktree add` killed part-way leaves its record locked), then removed with `git worktree remove --force
        --force`; when git refuses one whose directory is gone, its own directory under .git/worktrees goes instead.
        No repo-wide prune: it would drop the records of the operator's own worktrees too."""
        try:
            out = await self._git("worktree list", ["worktree", "list", "--porcelain"], self.path)
            bases, ours = self._bases.resolve(), {path.resolve() for path in mine}
        except (CheckoutError, OSError):
            return
        for block in out.split("\n\n"):
            lines = block.splitlines()
            if not lines or not lines[0].startswith("worktree "):
                continue
            path = Path(lines[0].removeprefix("worktree "))
            try:
                if not path.resolve().is_relative_to(bases) or (path.resolve() not in ours and path.exists()):
                    continue
            except OSError:
                continue
            if any(line == "locked" or line.startswith("locked ") for line in lines):
                with suppress(CheckoutError):
                    await self._git("worktree unlock", ["worktree", "unlock", str(path)], self.path)
            try:
                await self._git("worktree remove", ["worktree", "remove", "--force", "--force", str(path)], self.path)
            except CheckoutError:
                if not path.exists():
                    self._drop_record(path)

    def _drop_record(self, path: Path) -> None:
        """Remove the record of the worktree at `path` from .git/worktrees: the directory whose gitdir file names it.
        Best effort."""
        with suppress(OSError):
            for record in (self.path / ".git" / "worktrees").iterdir():
                gitdir = Path((record / "gitdir").read_text().strip())
                if gitdir.parent.resolve() == path.resolve():
                    shutil.rmtree(record, ignore_errors=True)
                    return

    def _leftovers(self) -> list[Path] | None:
        """The base worktrees' directories in <path>.base; None when nothing is to be swept: no such directory, a base
        worktree in use, or a directory Cleave did not mark (named in the log once)."""
        try:
            if self._bases_in_use or self._bases.is_symlink() or not self._bases.is_dir():
                return None
            if not (self._bases / _BASES_MARK).is_file():
                if not self._unmarked_told:
                    logger.info("%s is not marked as Cleave's: no base worktree is swept there", self._bases)
                    self._unmarked_told = True
                return None
            return [entry for entry in self._bases.iterdir() if _BASE_NAME.fullmatch(entry.name)]
        except OSError:
            return None

    async def push(self, branch: str, sha: str, base: str = "") -> None:
        """Push the commit `sha` to the branch of the same name; a remote that moved on rejects it. The commit, not
        the branch by name: one made on the branch since it was judged stays here. It reaches the forge from the
        courier, staged there as refs/skill/<branch> for the push only. Neither base_branch nor the run's `base` is
        ever pushed: refused before any git runs; a commit off the branch's history before anything reaches the
        forge."""
        async with self._lock:
            await self._push(branch, sha, base)

    async def _push(self, branch: str, sha: str, base: str) -> None:
        if branch in (self.base_branch, base):
            raise CheckoutError(f"{branch} is the base branch, which Cleave never pushes")
        # A full id only: a short one, HEAD or a branch name could name another commit by the time git reads it.
        if not _FULL_SHA.fullmatch(sha):
            raise CheckoutError(f"{sha!r} is not a full commit id")
        # Peeled: git matches a push source against local ref names before it reads it as an object id, and the
        # session can make a branch or a tag named as the sha on another commit.
        commit = f"{sha}^{{commit}}"
        try:
            await self._git("merge-base", ["merge-base", "--is-ancestor", commit, f"refs/heads/{branch}"],
                            self.path)
        except CheckoutError:
            raise CheckoutError(f"the commit {sha} is not on {branch}") from None
        staged = f"refs/skill/{branch}"
        try:
            # Made anew as well: a ref seeded at prepare time can dangle by now (the branch deleted on the forge,
            # then a prune and a gc in the checkout), and would stop this push every time. So no staging ref is
            # left from an earlier push either: a rewritten branch reaches the forge, to be refused there.
            await self._courier_ready()
            # The courier takes no signed push, so a push.gpgSign the checkout holds would stop this one; and the
            # checkout's submodules are not the branch's to push.
            await self._git("push", ["push", "--no-signed", "--recurse-submodules=no", str(self._courier),
                                     f"{commit}:{staged}"], self.path)
            try:
                await self._git("push", ["push", self._url, f"{staged}:refs/heads/{branch}"], _Courier.FORGE)
            finally:
                # The staging ref is for this push only. Best effort: the push's own result or error is what
                # counts.
                with suppress(CheckoutError):
                    await self._git("update-ref", ["update-ref", "-d", staged], _Courier.LOCAL)
        except CheckoutError as e:
            raise CheckoutError(f"push rejected: {e}") from None

    async def remove_worktree(self, worktree: Path) -> str:
        """Remove the worktree: "" once removed or when none is registered there, else why not. A worktree git
        refuses to remove (changes, untracked files) is left as it is."""
        async with self._lock:
            return await self._remove_worktree(worktree)

    async def _remove_worktree(self, worktree: Path) -> str:
        try:
            if await self._has_worktree(worktree):
                await self._git("worktree remove", ["worktree", "remove", str(worktree)], self.path)
        except CheckoutError as e:
            return str(e)
        except (RuntimeError, OSError) as e:   # a symlink loop in the path
            return f"the worktree path cannot be resolved: {e}"[:_REASON_LIMIT]
        return ""

    def redact(self, text: str) -> str:
        """text with the token masked, so callers can clean output without holding the token."""
        return redact(text, [self._token])

    def _inside(self, rel: str) -> Path:
        """<path>/<rel>, which must lead inside the checkout: not absolute, not out through `..` or a
        symlink."""
        try:
            target, root = (self.path / rel).resolve(), self.path.resolve()
        except (RuntimeError, OSError) as e:   # a symlink loop: RuntimeError up to Python 3.12, OSError after
            raise CheckoutError(f"{rel!r} in the skill checkout cannot be resolved: {e}"[:_REASON_LIMIT]) \
                from None
        if target == root or not target.is_relative_to(root):
            raise CheckoutError(f"{rel!r} is not inside the skill checkout at {self.path}")
        return self.path / rel

    async def _holds(self, worktree: Path, sha: str) -> bool:
        # Not `merge-base --is-ancestor`: it answers by its exit code, which _git reads as a failure. The commits of
        # `sha` that HEAD lacks are counted instead.
        return await self._count(worktree, f"HEAD..{sha}") == 0

    async def _count(self, worktree: Path, *revisions: str) -> int:
        return int((await self._git("rev-list", ["rev-list", "--count", *revisions], worktree)).strip())

    async def _commits_ahead(self, worktree: Path, base: str) -> int:
        args = ["rev-list", "--count", f"refs/remotes/origin/{base or self.base_branch}..HEAD"]
        return int((await self._git("rev-list", args, worktree)).strip())

    async def _has_worktree(self, worktree: Path) -> bool:
        out = await self._git("worktree list", ["worktree", "list", "--porcelain"], self.path)
        # git lists real paths; worktree may reach the same directory through a symlink (/var vs /private/var).
        listed = {Path(line.removeprefix("worktree ")).resolve()
                  for line in out.splitlines() if line.startswith("worktree ")}
        return Path(worktree).resolve() in listed

    async def _courier_ready(self) -> None:
        """Make the courier anew, pointing at the checkout's objects. Only a directory holding _COURIER_MARK, or
        an empty one (made, then stopped before the mark), is removed; the mark goes last, so a removal stopped
        part-way leaves a directory that is still Cleave's to remove."""
        courier = self._courier
        try:
            if courier.is_symlink() or courier.exists():
                ours = not courier.is_symlink() and courier.is_dir() and (
                    (courier / _COURIER_MARK).is_file() or not any(courier.iterdir()))
                if not ours:
                    raise CheckoutError(f"Cleave did not make {courier}, where the skill checkout's courier goes: "
                                        "remove it by hand")
                for entry in courier.iterdir():
                    if entry.name == _COURIER_MARK:
                        continue
                    if entry.is_dir() and not entry.is_symlink():
                        shutil.rmtree(entry)
                    else:
                        entry.unlink()
                (courier / _COURIER_MARK).unlink(missing_ok=True)
                courier.rmdir()
            # Marked before git writes anything, so a courier whose making failed is still Cleave's to remove.
            courier.mkdir()
            (courier / _COURIER_MARK).write_text("Cleave's courier: Cleave removes and remakes it.\n")
            await self._git("init", ["init", "--bare"], _Courier.LOCAL)
            (courier / "objects" / "info" / "alternates").write_text(f"{self.path / '.git' / 'objects'}\n")
        except OSError as e:
            raise CheckoutError(f"the courier at {courier} cannot be used: {e}"[:_REASON_LIMIT]) from None

    async def _git(self, verb: str, args: list[str], repo: Path | _Courier) -> str:
        """git in the checkout or one of its worktrees (a Path), or in the courier, named as the git directory
        so nothing is looked up; only _Courier.FORGE holds the token."""
        env = _network_env(self._token, self._url, self._auth_user) if repo is _Courier.FORGE else _local_env()
        env["LC_ALL"] = "C"   # _reason reads git's own words, and the reason reaches the operator in English
        if isinstance(repo, _Courier):
            where = ["--git-dir", str(self._courier)]
        else:
            cwd = Path(repo).absolute()
            where = ["-C", str(cwd)]
            # The ceiling keeps git from walking up out of a broken checkout or worktree into the repo around
            # it (a worktree's is the checkout itself). The process runs from the checkout's parent, so a
            # worktree that is not there reads as git's own "cannot change to" error.
            env["GIT_CEILING_DIRECTORIES"] = str(cwd.parent)
        result = await run_command(["git", *where, *args], cwd=self.path.parent, env=env, timeout=self._timeout)
        if result.timed_out:
            raise CheckoutError(f"git {verb} timed out after {int(self._timeout)} s")
        if result.returncode != 0:
            # Redact before cutting, so a token straddling the cut cannot leak in part.
            raise CheckoutError(f"git {verb} failed: {_reason(self.redact(result.stderr))}")
        return result.stdout
