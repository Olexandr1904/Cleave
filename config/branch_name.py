"""A plain branch name: what a base rule may give as a run's base or branch (skill_flow.base_rules). Both go into
the gates' shell commands and the session's prompt."""
from __future__ import annotations

import re

_PLAIN = re.compile(r"[A-Za-z0-9._/-]+")


def not_plain(name: str) -> str:
    """Why `name` is not a plain branch name; "" when it is one."""
    if not _PLAIN.fullmatch(name):
        return "only letters, digits, '.', '_', '/' and '-' are taken"
    if name.startswith(("-", "/")):
        return f"it starts with {name[0]!r}"
    for part in ("..", "//"):
        if part in name:
            return f"it holds {part!r}"
    for end in ("/", ".lock", "."):
        if name.endswith(end):
            return f"it ends with {end!r}"
    # As git check-ref-format has it for each part between the slashes.
    for part in name.split("/"):
        if part.startswith("."):
            return "a part of it starts with '.'"
        if part.endswith(".lock"):
            return "a part of it ends with '.lock'"
    return ""
