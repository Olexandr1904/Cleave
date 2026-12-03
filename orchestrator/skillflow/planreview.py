"""The plan review's reading: the skill's stop before code, the plan files' hash, the reader's answer and the
author's answers to it."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from orchestrator.skillflow.status import _FENCE, _WRAPPING, _first_line

PLAN_FILES: dict[str, tuple[str, ...]] = {
    "cleave:fix-this": ("INVESTIGATION.md", "PLAN.md"),
    "cleave:implement-this": ("PLAN_CHECK.md", "PLAN.md"),
}
REVIEW_FILE = "PLAN_REVIEW.md"
MAX_FINDINGS = 5

# The skills' closing line `Waiting for "ok"`, with any markup or kind of quote around the "ok".
_STOP = re.compile(r"\bwaiting\s+for\b[\W_]*ok\b", re.IGNORECASE)
# Markup may sit between the parts of a line, not only around it: `**Status:** FINDINGS`, `**1: Fixed** - words`.
_MARKUP = r"[\s`*_~]*"
_STATUS = re.compile(rf"status{_MARKUP}:{_MARKUP}(pass|findings)", re.IGNORECASE)
_FINDING = re.compile(r"^[ \t]*#{1,6}[ \t]+(\d+)[.):][ \t]+(\S.*?)[ \t]*$", re.MULTILINE)
# A line that opens or closes a fenced code block: after any indentation, three or more backticks or tildes.
_FENCE_LINE = re.compile(r"[ \t]*(`{3,}|~{3,})")
_RULE = re.compile(r"-{3,}")
# The line may sit behind a list marker: `- 2: rejected - not so`.
_ANSWER = re.compile(rf"(?:[-+*][ \t]{_MARKUP})?(\d+){_MARKUP}[.):]{_MARKUP}(fixed|rejected)(?![^\W_]){_MARKUP}"
                     rf"(?:[-–—:]{_MARKUP})?(.*)", re.IGNORECASE)


@dataclass(frozen=True)
class Review:
    titles: tuple[str, ...]     # finding i+1's title, as the reader wrote it; empty: no findings
    text: str                   # the reader's whole answer


@dataclass(frozen=True)
class Answer:
    verdict: str                # "fixed" | "rejected"
    text: str                   # the author's words after the verdict; may be ""


def is_plan_stop(text: str) -> bool:
    """Whether `text` ends with the skill's closing line of the stop before code."""
    for raw in reversed(text.splitlines()):
        line = raw.strip()
        if line and not _FENCE.fullmatch(line):
            return _STOP.search(line) is not None
    return False


def plan_files(notes: Path, skill: str) -> list[str]:
    """The names of `skill`'s plan files that can be read in `notes`; none for a skill not Cleave's."""
    return [name for name, _ in _read_plan(notes, skill)]


def plan_hash(notes: Path, skill: str) -> str:
    digest = hashlib.sha256()
    for name, content in _read_plan(notes, skill):
        # The name goes in too: the same text moved to another plan file is another plan.
        digest.update(name.encode() + b"\0" + content + b"\0")
    return digest.hexdigest()


def parse_review(text: str) -> Review | None:
    """The reader's answer; None when its first line is no status or its findings are not numbered 1, 2, 3…"""
    status = _STATUS.fullmatch(_WRAPPING.sub("", _first_line(text)))
    if status is None:
        return None
    if status[1].casefold() == "pass":
        return Review((), text)
    blocks = _headings(text)
    if not blocks or [int(b[1]) for _, b in blocks] != list(range(1, len(blocks) + 1)):
        return None
    # The author answers every finding it is given, and the operator sees each with its answer: no more than
    # MAX_FINDINGS of either.
    if len(blocks) > MAX_FINDINGS:
        text = text[:blocks[MAX_FINDINGS][0]]
    return Review(tuple(b[2] for _, b in blocks[:MAX_FINDINGS]), text)


def split_answer(text: str) -> tuple[dict[int, Answer], str]:
    """The author's answer turn in two at its separator: the answers by finding number, and the session's
    message. No separator, no answer line above it, or nothing after it: no answers, and `text` whole is the
    message."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if _RULE.fullmatch(line.strip()):
            message = "".join(lines[i + 1:])
            answers = {}
            for above in lines[:i]:
                answer = _ANSWER.fullmatch(_WRAPPING.sub("", above))
                if answer:
                    answers[int(answer[1])] = Answer(answer[2].lower(), answer[3])
            # A rule with no answer line above it belongs to the message: a cut there would drop its top.
            if not answers or not message.strip():
                break
            return answers, message
    return {}, text


def _headings(text: str) -> list[tuple[int, re.Match[str]]]:
    """The finding headings of the reader's answer, each with the offset of its line. A line inside a fenced code
    block is none: the evidence may quote code with a line like `# 1. build the key`. The fences count from the
    status line on, so an answer wrapped whole in a fence reads as one that is not."""
    headings, fence, status, offset = [], "", False, 0
    for line in text.split("\n"):
        if not status:
            stripped = line.strip()
            status = bool(stripped) and not _FENCE.fullmatch(stripped)
        elif mark := _FENCE_LINE.match(line):
            if not fence:
                fence = mark[1]
            elif mark[1][0] == fence[0] and len(mark[1]) >= len(fence):
                fence = ""
        elif not fence and (heading := _FINDING.match(line)):
            headings.append((offset, heading))
        offset += len(line) + 1
    return headings


def _read_plan(notes: Path, skill: str) -> list[tuple[str, bytes]]:
    plan = []
    for name in PLAN_FILES.get(skill, ()):
        try:
            if (notes / name).is_file():
                plan.append((name, (notes / name).read_bytes()))
        except OSError:
            continue    # read as a missing file: a plan file in the way must not fail the turn that found the stop
    return plan
