"""Whether a repo's environment file, the one Cleave's skills read, is usable: its sections are there and no mark of
the plugin's template is left in it."""
from __future__ import annotations

import re

REQUIRED_HEADINGS: tuple[str, ...] = ("## What this repo owns", "## Shared base layer")
FILL_MARK = "<<FILL:"
# A mark runs to the first `>>` on its line, single `<` and `>` inside it included; unclosed, to its line's end.
_MARK = re.compile(re.escape(FILL_MARK) + r".*?(?:>>|$)", re.MULTILINE)
_QUOTED = 80


def environment_problem(text: str) -> str | None:
    """None for a usable file. Else the first of: "lacks the section '## What this repo owns'" (the headings in
    REQUIRED_HEADINGS order), "still holds <<FILL: the base branch>>" (the first mark, to its `>>` or its line's
    end, at most 80 characters)."""
    lines = {line.rstrip() for line in text.splitlines()}
    for heading in REQUIRED_HEADINGS:
        if heading not in lines:
            return f"lacks the section '{heading}'"
    mark = _MARK.search(text)
    if mark:
        return f"still holds {mark.group()[:_QUOTED]}"
    return None
