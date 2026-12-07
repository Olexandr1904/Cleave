"""Tests for orchestrator.safety_rules."""
from __future__ import annotations

from orchestrator.safety_rules import HARD_SAFETY_RULES


def test_hard_rules_name_the_operator_as_the_only_exception():
    assert "Operator Replies" in HARD_SAFETY_RULES
    assert "Rules 2 and 3" in HARD_SAFETY_RULES
