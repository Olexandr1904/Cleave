"""The forge's name and a PR's reference in the reviewer's texts: "GitHub" and "#12", or "GitLab" and "!12".

Where a repo's work starts, forge_texts() makes its forge (RepoContext.forge.name) the current one, a ContextVar
like the Telegram language (orchestrator/tg_i18n.py): each asyncio task has its own. reviewer_texts() sets both for
a block. A text made outside any such block names GitHub. The word "PR" stays on every forge.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from orchestrator.tg_i18n import telegram_language

GITHUB = "GitHub"
GITLAB = "GitLab"

_forge: ContextVar[str] = ContextVar("forge_name", default=GITHUB)


@contextmanager
def forge_texts(name: str) -> Iterator[None]:
    """Make `name` the current forge until the block ends."""
    token = _forge.set(name)
    try:
        yield
    finally:
        _forge.reset(token)


@contextmanager
def reviewer_texts(language: str, forge: str) -> Iterator[None]:
    """The Telegram language and the forge of a repo's texts, until the block ends."""
    with telegram_language(language), forge_texts(forge):
        yield


def forge_name() -> str:
    return _forge.get()


def pr_sign(name: str) -> str:
    """The sign before a PR's number on forge `name`: "!" on GitLab, "#" on any other."""
    return "!" if name == GITLAB else "#"


def pr_ref(number: int) -> str:
    """A PR's reference as the current forge writes it: "!12" on GitLab, "#12" on any other."""
    return f"{pr_sign(_forge.get())}{number}"
