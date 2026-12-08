"""The config keys the staged flow read and nothing reads now: named once at the start so the operator can remove
them, never refused."""
from __future__ import annotations

from config.obsolete import obsolete_keys


def write(tmp_path, global_yaml="", project_yaml="project:\n  id: p1\n", repo_yaml=""):
    (tmp_path / "global.yaml").write_text(global_yaml)
    repos = tmp_path / "projects" / "p1" / "repos"
    repos.mkdir(parents=True)
    (tmp_path / "projects" / "p1" / "project.yaml").write_text(project_yaml)
    (repos / "r1.yaml").write_text(repo_yaml)
    (repos / "notes.md").write_text("not a repo")


def test_a_config_without_staged_keys_has_none(tmp_path):
    write(tmp_path, "telegram:\n  language: en\nworkspaces:\n  base_dir: /data\n  min_free_disk_gb: 5\n",
          repo_yaml="ticket_flow: skill\nskill_flow:\n  bug_skill: fix-this\n")
    assert obsolete_keys(str(tmp_path)) == []


def test_each_staged_key_is_named_with_its_file(tmp_path):
    write(tmp_path,
          "os: mac\nworkspaces:\n  base_dir: /data\n  max_age_days: 14\n"
          "defaults:\n  poll_interval_seconds: 300\n  agent_budget:\n    max_cli_turns: 100\n"
          "  max_iterations:\n    fix: 3\nfailure_summarizer:\n  enabled: true\n",
          project_yaml="project:\n  id: p1\ndefaults:\n  max_parallel_tickets: 2\n",
          repo_yaml="ticket_flow: both\npr_description_template: x\nvcs:\n  skip_pre_push_hook: true\n"
                    "architecture:\n  rules_file: docs/a.md\n  protected_files: [a]\n")
    assert obsolete_keys(str(tmp_path)) == [
        "global.yaml: os",
        "global.yaml: workspaces.max_age_days",
        "global.yaml: defaults.max_iterations",
        "global.yaml: defaults.agent_budget",
        "global.yaml: failure_summarizer",
        "projects/p1/project.yaml: defaults.max_parallel_tickets",
        "projects/p1/repos/r1.yaml: ticket_flow",
        "projects/p1/repos/r1.yaml: pr_description_template",
        "projects/p1/repos/r1.yaml: vcs.skip_pre_push_hook",
        "projects/p1/repos/r1.yaml: architecture.rules_file",
    ]


def test_a_file_that_cannot_be_read_names_nothing(tmp_path):
    write(tmp_path, "telegram: [unclosed\n")
    assert obsolete_keys(str(tmp_path)) == []


def test_the_example_config_has_no_obsolete_key():
    from pathlib import Path
    assert obsolete_keys(str(Path(__file__).resolve().parents[2] / "config-live.example")) == []
