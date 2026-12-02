# tests/unit/test_skillflow_plugin.py
from __future__ import annotations
import hashlib, json
import pytest
from config.schemas import CLEAVE_SKILLS, is_cleave_skill
from orchestrator.skillflow.plugin import PLUGIN_SOURCE

SHA = {"fix-this": "d4fe8f51615a43503b3c87244947c8da227e944ace2bcd4f69f7bae922fa3d77",
       "implement-this": "7d4e9e6c3b8b024dafd1f05de07bbae35356e87970746d9e586e3be284eb370b"}

def test_the_plugin_is_named_cleave():
    assert json.loads((PLUGIN_SOURCE / ".claude-plugin" / "plugin.json").read_text())["name"] == "cleave"

def test_cleaves_skills_are_the_plugins_skills():
    found = sorted(f"cleave:{d.name}" for d in (PLUGIN_SOURCE / "skills").iterdir() if (d / "SKILL.md").is_file())
    assert found == sorted(CLEAVE_SKILLS)

@pytest.mark.parametrize("skill", sorted(SHA))
def test_a_skills_text_is_the_one_that_was_moved(skill):
    assert hashlib.sha256((PLUGIN_SOURCE / "skills" / skill / "SKILL.md").read_bytes()).hexdigest() == SHA[skill]

def test_the_plugin_carries_an_example_and_no_environment_file():
    assert (PLUGIN_SOURCE / "skills" / "fix-this" / "environment.example.md").is_file()
    assert not (PLUGIN_SOURCE / "skills" / "fix-this" / "environment.md").exists()

@pytest.mark.parametrize("name, cleaves", [("cleave:fix-this", True), ("cleave:other", True), ("cleave:", True),
                                           ("fix-this", False), ("Cleave:fix-this", False), ("acme:fix-this", False)])
def test_a_cleave_skill_is_told_by_its_prefix(name, cleaves):
    assert is_cleave_skill(name) is cleaves
