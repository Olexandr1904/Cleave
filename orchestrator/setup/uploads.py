"""An uploaded file of the setup, placed in the cloned checkout at the path the draft listed: inside the checkout,
never in `.git`, never over a file git tracks, never through a symlink, mode 0600. The bytes go nowhere else."""
from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path, PurePosixPath

MAX_UPLOAD = 10 * 1024 * 1024


class UploadRefused(Exception):
    """The upload is not written; str() says why."""


async def _tracked(clone_dir: Path, rel: str) -> bool:
    """Whether git tracks `rel` in the clone, in any letter case; `*` and `[` are read as themselves. Raises
    UploadRefused when git cannot tell (any exit but 0 and 1)."""
    proc = await asyncio.create_subprocess_exec(
        "git", "-C", str(clone_dir), "ls-files", "--error-unmatch", "--", f":(icase,literal){rel}",
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    code = await proc.wait()
    if code not in (0, 1):
        raise UploadRefused("git could not tell whether the file is tracked")
    return code == 0


def _in_git(parts: tuple[str, ...]) -> bool:
    return any(part.casefold() == ".git" for part in parts)


async def place_upload(clone_dir: Path, rel: str, body: bytes) -> int:
    """Write `body` to `clone_dir/rel` through a temporary file beside it; the size written. Raises UploadRefused,
    with nothing written, for a path that is not inside the checkout, passes through a symlink, names a tracked file,
    or for a body over MAX_UPLOAD."""
    parts = PurePosixPath(rel).parts
    if not parts or rel.startswith("/") or ".." in parts:
        raise UploadRefused("must be a path inside the repo, without '..'")
    if _in_git(parts):
        raise UploadRefused("not inside .git")
    target = clone_dir.joinpath(*parts)
    root = clone_dir.resolve()
    parent = target.parent.resolve()
    if (parent != root and root not in parent.parents) or target.is_symlink():
        raise UploadRefused("leads outside the checkout")
    if parent != root.joinpath(*parts[:-1]):
        raise UploadRefused("passes through a symbolic link")
    resolved = (parent / target.name).relative_to(root)     # the path as the file system will write it
    if _in_git(resolved.parts):
        raise UploadRefused("not inside .git")
    if await _tracked(clone_dir, rel) or await _tracked(clone_dir, resolved.as_posix()):
        raise UploadRefused("git tracks this file: an upload never replaces a tracked file")
    if len(body) > MAX_UPLOAD:
        raise UploadRefused("larger than 10 MB")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except (FileExistsError, NotADirectoryError):
        raise UploadRefused("a part of the path is a file") from None
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")   # mode 0600
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(body)
        os.replace(temp, target)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise
    return len(body)
