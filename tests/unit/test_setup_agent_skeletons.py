"""The setup agent's prompt carries a YAML skeleton of a repo on the skill flow for each forge; filled, each loads."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from config.config_loader import load_config

ROOT = Path(__file__).resolve().parents[2]
PROMPT = ROOT / ".claude" / "project-setup-agent.md"
TEMPLATE = ROOT / "plugins" / "cleave" / "skills" / "fix-this" / "environment.example.md"

# One value per placeholder of the two skeletons; a list's value is what goes between its brackets.
SAMPLE = {
    "repo_id": "app",
    "repo_display_name": "App",
    "repo_label": "app",
    "owner": "acme",
    "repo_name": "app",
    "gitlab_url": "https://gitlab.example.com",
    "gitlab_project_path": "acme/app",
    "default_branch": "main",
    "bug_skill": "cleave:fix-this",
    "task_skill": "cleave:implement-this",
    "bug_types": '"Bug", "Defect"',
    "required_files": '"local.properties"',
    "build_env": '"JAVA_HOME"',
    "test_command": "make test",
    "lint_command": "make lint",
    "build_command": "make build",
}

PLACEHOLDER = re.compile(r"(?<!\$)\{([a-z_]+)\}")


def skeleton(marker: str) -> str:
    """The first ```yaml block after the marker line, its placeholders filled from SAMPLE ({key} is Cleave's)."""
    text = PROMPT.read_text(encoding="utf-8")
    line = f"<!-- skeleton: {marker} -->"
    assert line in text, f"no {line} in the prompt"
    block = re.search(r"^```yaml\n(.*?)^```", text.split(line, 1)[1], re.M | re.S)
    assert block, f"no yaml block after {line}"
    filled = PLACEHOLDER.sub(lambda m: SAMPLE.get(m[1], m[0]), block[1])
    assert PLACEHOLDER.findall(filled) in ([], ["key"], ["key", "key"]), "a placeholder SAMPLE lacks"
    return filled


@pytest.mark.parametrize("marker, provider", [("skill-github", "github"), ("skill-gitlab", "gitlab")])
def test_a_skill_repos_skeleton_loads(tmp_path, monkeypatch, marker, provider):
    filled = skeleton(marker)
    monkeypatch.setenv("GITHUB_TOKEN_VAR", "test-token")
    monkeypatch.setenv("GITLAB_TOKEN_VAR", "test-token")
    (tmp_path / "global.yaml").write_text("os: mac\n")
    repos = tmp_path / "projects" / "acme" / "repos"
    repos.mkdir(parents=True)
    (tmp_path / "projects" / "acme" / "project.yaml").write_text(yaml.safe_dump({"project": {"id": "acme"}}))
    (repos / "app.yaml").write_text(filled)
    template = TEMPLATE.read_text(encoding="utf-8")
    (repos / "app.environment.md").write_text(re.sub(r"<<FILL:.*?>>", "x", template))

    raw = yaml.safe_load(filled)                       # the names are written out, not left to the defaults
    assert (raw["skill_flow"]["bug_skill"], raw["skill_flow"]["task_skill"]) == ("cleave:fix-this",
                                                                                 "cleave:implement-this")
    assert raw["ticket_flow"] == "skill"
    repo = load_config(str(tmp_path))[1]["acme"].repos["app"]
    assert repo.ticket_flow == "skill" and repo.vcs.provider == provider
    assert repo.vcs.default_branch == SAMPLE["default_branch"] == "main"      # not the loader's "develop"
    assert (repo.skill_flow.bug_skill, repo.skill_flow.task_skill) == ("cleave:fix-this", "cleave:implement-this")
    assert set(repo.skill_flow.gates) == {"test", "lint", "build"}
    assert repo.skill_flow.environment_file == "app.environment.md"
    assert repo.skill_flow.bug_types == ["Bug", "Defect"]


def _own_skills_without_environment_file(filled: str) -> str:
    """Both skills the repo's own: the prompt deletes the `environment_file` line."""
    filled = filled.replace('"cleave:fix-this"', '"fix-bug"').replace('"cleave:implement-this"', '"do-task"')
    return re.sub(r"^  environment_file: .*\n", "", filled, flags=re.M)


def _no_gates(filled: str) -> str:
    """No gate command given: the prompt deletes each gate's line and `gates:` too."""
    return re.sub(r"^  gates:\n(    .*\n)*", "", filled, flags=re.M)


@pytest.mark.parametrize("marker", ["skill-github", "skill-gitlab"])
@pytest.mark.parametrize("fill", [_own_skills_without_environment_file, _no_gates])
def test_the_other_fills_of_a_skeleton_load(tmp_path, monkeypatch, marker, fill):
    filled = fill(skeleton(marker))
    monkeypatch.setenv("GITHUB_TOKEN_VAR", "test-token")
    monkeypatch.setenv("GITLAB_TOKEN_VAR", "test-token")
    (tmp_path / "global.yaml").write_text("os: mac\n")
    repos = tmp_path / "projects" / "acme" / "repos"
    repos.mkdir(parents=True)
    (tmp_path / "projects" / "acme" / "project.yaml").write_text(yaml.safe_dump({"project": {"id": "acme"}}))
    (repos / "app.yaml").write_text(filled)
    if fill is _no_gates:
        template = TEMPLATE.read_text(encoding="utf-8")
        (repos / "app.environment.md").write_text(re.sub(r"<<FILL:.*?>>", "x", template))

    repo = load_config(str(tmp_path))[1]["acme"].repos["app"]
    assert repo.ticket_flow == "skill"
    if fill is _no_gates:
        assert "gates:" not in filled and repo.skill_flow.gates == {}
    else:
        assert "environment_file" not in filled and not (repos / "app.environment.md").exists()
        assert (repo.skill_flow.bug_skill, repo.skill_flow.task_skill) == ("fix-bug", "do-task")
        assert repo.skill_flow.environment_file == ""
