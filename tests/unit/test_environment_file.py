from __future__ import annotations

import pytest

from config.environment_file import REQUIRED_HEADINGS, environment_problem
from orchestrator.skillflow.plugin import PLUGIN_SOURCE

TEMPLATE = PLUGIN_SOURCE / "skills" / "fix-this" / "environment.example.md"
BOTH = "# Environment\n\n## What this repo owns\nThe app.\n\n## Shared base layer\nNone.\n"


def test_a_file_with_both_sections_and_no_mark_is_usable():
    assert environment_problem(BOTH) is None

@pytest.mark.parametrize("heading", REQUIRED_HEADINGS)
def test_a_missing_section_is_named(heading):
    assert environment_problem(BOTH.replace(heading, "## Other")) == f"lacks the section '{heading}'"

@pytest.mark.parametrize("line, there", [("## Shared base layer   ", True), ("### Shared base layer", False),
                                         ("## shared base layer", False), ("See ## Shared base layer below", False)])
def test_a_heading_is_a_line_of_its_own(line, there):
    problem = environment_problem(BOTH.replace("## Shared base layer", line))
    assert (problem is None) is there

def test_the_first_mark_left_is_quoted():
    text = BOTH + "Base: <<FILL: the base branch>> and <<FILL: more>>\n"
    assert environment_problem(text) == "still holds <<FILL: the base branch>>"

def test_a_mark_never_closed_is_cut_at_its_line_and_at_80_characters():
    assert environment_problem(BOTH + "<<FILL: short\nnext") == "still holds <<FILL: short"
    assert environment_problem(BOTH + "<<FILL: " + "x" * 200 + "\nnext") == "still holds <<FILL: " + "x" * 72

def test_a_missing_section_is_told_before_a_mark():
    assert environment_problem("## What this repo owns\n<<FILL: x>>\n") == "lacks the section '## Shared base layer'"

def test_the_plugins_template_holds_both_sections_and_is_not_filled_in():
    problem = environment_problem(TEMPLATE.read_text())
    assert problem is not None and problem.startswith("still holds <<FILL:")
