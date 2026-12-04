# tests/unit/test_skillflow_plugin.py
from __future__ import annotations
import json
import re
import pytest
from config.schemas import CLEAVE_SKILLS, REVIEW_SKILL, is_cleave_skill
from orchestrator.skillflow.planreview import PLAN_FILES
from orchestrator.skillflow.plugin import PLUGIN_SOURCE, assemble

SKILLS = PLUGIN_SOURCE / "skills"
TEMPLATE = SKILLS / "fix-this" / "environment.example.md"
PLAN_FILES_OF = {"fix-this": ("INVESTIGATION.md", "PLAN.md"), "implement-this": ("PLAN_CHECK.md", "PLAN.md")}
STATUS_LINE = {
    "fix-this": "<KEY> | fixed / no app fix / stopped: <condition> | tested: full/partial/none | "
                "review: <levels of all passes>, <N> findings | needs user: yes/no",
    "implement-this": "<KEY> | done / stopped: <condition> | gates: N/M | tested: full/partial/none | "
                      "review: <levels of all passes>, <N> findings | needs user: yes/no",
}
_REPO_WORDS = re.compile(r"\b(develop|goldens?|instrumented|gradle|android|emulator|devices?)\b|copilot-instructions|@Ignore",
                         re.IGNORECASE)

def test_the_plugin_is_named_cleave():
    assert json.loads((PLUGIN_SOURCE / ".claude-plugin" / "plugin.json").read_text())["name"] == "cleave"

def test_cleaves_skills_are_the_plugins_skills():          # the plugin holds the reader's skill too
    found = sorted(f"cleave:{d.name}" for d in (PLUGIN_SOURCE / "skills").iterdir() if (d / "SKILL.md").is_file())
    assert found == sorted([*CLEAVE_SKILLS, REVIEW_SKILL])

def test_the_readers_skill_is_no_ticket_skill():
    assert REVIEW_SKILL == "cleave:review-plan" and REVIEW_SKILL not in CLEAVE_SKILLS

def test_the_readers_skill_names_its_answer_format():
    text = (PLUGIN_SOURCE / "skills" / "review-plan" / "SKILL.md").read_text()
    assert text.startswith("---\nname: review-plan\n")
    assert "Status: PASS" in text and "Status: FINDINGS" in text and "### 1. " in text

@pytest.mark.parametrize("skill", ["fix-this", "implement-this", "review-plan"])
def test_a_skill_holds_no_fact_of_a_repo(skill):
    assert [m.group(0) for m in _REPO_WORDS.finditer((SKILLS / skill / "SKILL.md").read_text())] == []

@pytest.mark.parametrize("skill", sorted(STATUS_LINE))
def test_a_ticket_skill_keeps_what_cleave_reads(skill):
    text = (SKILLS / skill / "SKILL.md").read_text()
    assert STATUS_LINE[skill] in text
    for kept in ('Waiting for "ok"', "stopped: no-environment", "ai_instructions/<KEY>/REPORT.md",
                 *(f"ai_instructions/<KEY>/{name}" for name in PLAN_FILES_OF[skill])):
        assert kept in text, kept

def test_the_guards_plan_files_are_the_ones_the_plan_review_reads():
    assert {f"cleave:{skill}": names for skill, names in PLAN_FILES_OF.items()} == PLAN_FILES

def test_every_section_a_skill_names_is_a_heading_of_the_template():
    headings = {line.rstrip() for line in TEMPLATE.read_text().splitlines() if line.startswith("## ")}
    named = {m for skill in STATUS_LINE
             for m in re.findall(r"\(`environment\.md` → ([^)]+)\)", (SKILLS / skill / "SKILL.md").read_text())}
    assert named == {"What this repo owns", "Shared base layer"}
    assert {f"## {name}" for name in named} <= headings

def test_the_template_is_marked_where_it_is_to_be_filled():
    text = TEMPLATE.read_text()
    assert text.count("<<FILL:") >= 10
    assert text.count("<<FILL:") == len(re.findall(r"<<FILL:[^\n]*?>>", text))   # each mark closed on its line
    assert not re.search(r"gradle|android|detekt|installGitHook", text, re.IGNORECASE)

def test_the_plugin_carries_an_example_and_no_environment_file():
    assert (PLUGIN_SOURCE / "skills" / "fix-this" / "environment.example.md").is_file()
    assert not (PLUGIN_SOURCE / "skills" / "fix-this" / "environment.md").exists()

@pytest.mark.parametrize("name, cleaves", [("cleave:fix-this", True), ("cleave:other", True), ("cleave:", True),
                                           ("fix-this", False), ("Cleave:fix-this", False), ("acme:fix-this", False)])
def test_a_cleave_skill_is_told_by_its_prefix(name, cleaves):
    assert is_cleave_skill(name) is cleaves

def make_source(tmp_path):
    # Beside the destinations, never their parent: a copy of tmp_path would hold its own destination.
    source = tmp_path / "source"
    for rel in (".claude-plugin/plugin.json", "skills/fix-this/SKILL.md", "skills/implement-this/SKILL.md"):
        (source / rel).parent.mkdir(parents=True, exist_ok=True)
        (source / rel).write_text(f"{rel}\n")
    return source

def test_the_assembled_plugin_is_the_source_with_the_environment_file(tmp_path):
    source, env = make_source(tmp_path), tmp_path / "app.environment.md"
    env.write_text("base branch: main\n")
    assemble(env, tmp_path / "run" / "plugin", source=source)
    dest = tmp_path / "run" / "plugin"
    assert (dest / ".claude-plugin" / "plugin.json").read_text() == (source / ".claude-plugin" / "plugin.json").read_text()
    assert (dest / "skills" / "implement-this" / "SKILL.md").is_file()
    assert (dest / "skills" / "fix-this" / "environment.md").read_text() == "base branch: main\n"
    assert not (source / "skills" / "fix-this" / "environment.md").exists()      # the source is not written to

def test_a_second_assembly_replaces_the_first_whole(tmp_path):
    source, env, dest = make_source(tmp_path), tmp_path / "e.md", tmp_path / "run" / "plugin"
    env.write_text("one\n"); assemble(env, dest, source=source)
    (dest / "skills" / "fix-this" / "environment.md").write_text("a trap the session wrote\n")
    (dest / "stray.txt").write_text("x")
    env.write_text("two\n"); assemble(env, dest, source=source)
    assert (dest / "skills" / "fix-this" / "environment.md").read_text() == "two\n" and not (dest / "stray.txt").exists()

def test_a_missing_environment_file_leaves_no_plugin(tmp_path):
    source, dest = make_source(tmp_path), tmp_path / "run" / "plugin"
    assemble_ok = tmp_path / "e.md"; assemble_ok.write_text("one\n"); assemble(assemble_ok, dest, source=source)
    with pytest.raises(OSError):
        assemble(tmp_path / "gone.md", dest, source=source)
    assert not dest.exists() and list((tmp_path / "run").iterdir()) == []

def test_the_leftover_of_a_copy_that_died_is_removed(tmp_path):                  # guard
    source, env, dest = make_source(tmp_path), tmp_path / "e.md", tmp_path / "run" / "plugin"
    env.write_text("one\n")
    leftover = dest.with_name("plugin.new")
    leftover.mkdir(parents=True); (leftover / "junk").write_text("x")
    assemble(env, dest, source=source)
    assert (dest / "skills" / "fix-this" / "environment.md").read_text() == "one\n" and not leftover.exists()

def test_the_real_plugin_assembles(tmp_path):
    env = tmp_path / "e.md"; env.write_text("x\n")
    assemble(env, tmp_path / "plugin")
    assert (tmp_path / "plugin" / "skills" / "fix-this" / "SKILL.md").read_bytes() == (PLUGIN_SOURCE / "skills" / "fix-this" / "SKILL.md").read_bytes()

def test_a_runs_copy_of_the_plugin_has_no_readers_skill(tmp_path):
    env = tmp_path / "app.environment.md"; env.write_text("base branch: main\n")
    assemble(env, tmp_path / "run" / "plugin")                 # the real plugin
    skills = sorted(d.name for d in (tmp_path / "run" / "plugin" / "skills").iterdir())
    assert skills == ["fix-this", "implement-this"]
    assert (PLUGIN_SOURCE / "skills" / "review-plan" / "SKILL.md").is_file()     # the source keeps it
