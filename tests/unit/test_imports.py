"""Every module of the daemon imports: one that still names a module the staged flow's deletion removed fails here,
not at the daemon's start."""
from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGES = ("config", "dashboard", "health", "integrations", "orchestrator")

# Modules the deletion removed: no module may name one again.
DELETED = (
    "orchestrator.pipeline", "orchestrator.orchestrator", "orchestrator.runtime", "orchestrator.pr_creation",
    "orchestrator.ticket_sync", "orchestrator.ingest", "orchestrator.escalation", "orchestrator.escalation_view",
    "orchestrator.approval_gate", "orchestrator.stage_verifier", "orchestrator.agent_failure_summarizer",
    "orchestrator.comment_classifier", "orchestrator.resolution_report", "orchestrator.safeguards",
    "orchestrator.constants", "orchestrator.workflow_router", "orchestrator.ticket_actions", "orchestrator.notify",
    "orchestrator.tg_format", "orchestrator.ticket_announce", "orchestrator.gradle_remediation",
    "orchestrator.tg_uk.pipeline", "orchestrator.skillflow.board", "orchestrator.skillflow.compare_models",
    "orchestrator.skillflow.compare_messages", "orchestrator.skillflow.compare_store", "orchestrator.skillflow.keeper",
    "orchestrator.skillflow.sides", "orchestrator.skillflow.verdict", "dashboard.actions", "dashboard.comparisons_api",
    "integrations.telegram.handlers.approval", "integrations.telegram.handlers.analyze",
    "orchestrator.agent_runtime", "orchestrator.tool_sandbox", "orchestrator.git_ops", "config.resource_registry",
    "workspace",
)


def _modules() -> list[str]:
    names = ["main"]
    for package in PACKAGES:
        for path in sorted((ROOT / package).rglob("*.py")):
            parts = path.relative_to(ROOT).with_suffix("").parts
            names.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return names


@pytest.mark.parametrize("module", _modules())
def test_every_module_imports(module):
    importlib.import_module(module)


def _imported(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names |= {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}
    return names


def test_no_module_names_a_deleted_one():
    paths = [ROOT / "main.py", *(p for package in PACKAGES for p in (ROOT / package).rglob("*.py")),
             *(ROOT / "tests").rglob("*.py")]
    named = sorted(f"{path.relative_to(ROOT)}: {name}" for path in paths if path.name != "test_imports.py"
                   for name in _imported(path)
                   if any(name == gone or name.startswith(gone + ".") for gone in DELETED))
    assert named == []
