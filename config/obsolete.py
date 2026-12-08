"""The config keys only the staged flow read. The loader still takes them, so a config written for the staged flow
loads; the daemon names them once at its start (main), so the operator can remove them when convenient."""
from __future__ import annotations

from pathlib import Path

import yaml

# Dotted paths, at any level of the config (global, project, repo), in the order they are named.
OBSOLETE = (
    "os",
    "workspaces.max_age_days",
    "workspaces.max_workspace_size_gb",
    "defaults.max_iterations",
    "defaults.max_parallel_tickets",
    "defaults.pr_comment_fetch_delay_minutes",
    "defaults.agent_budget",
    "defaults.agent_budget_overrides",
    "failure_summarizer",
    "dashboard.terminal_command",
    "ticket_flow",                  # every repo is on the skill flow: only a value other than "skill" is named
    "pr_description_template",
    "vcs.skip_pre_push_hook",
    "architecture.rules_file",
)


def _has(data: object, path: str) -> bool:
    for part in path.split("."):
        if not isinstance(data, dict) or part not in data:
            return False
        data = data[part]
    return True


def obsolete_keys(config_dir: str) -> list[str]:
    """"<file>: <key>" for each obsolete key the config's YAML files set, the file relative to `config_dir`. A file
    that cannot be read names nothing: the loader reports it."""
    root = Path(config_dir)
    files = [root / "global.yaml", *sorted(root.glob("projects/*/project.yaml")),
             *sorted(root.glob("projects/*/repos/*.yaml"))]
    found: list[str] = []
    for path in files:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        for key in OBSOLETE:
            if not _has(data, key) or (key == "ticket_flow" and data["ticket_flow"] == "skill"):
                continue
            found.append(f"{path.relative_to(root)}: {key}")
    return found
