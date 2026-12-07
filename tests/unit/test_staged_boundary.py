"""The boundary between the code that stays and the staged flow's modules, which will be deleted.

GOING_* name the staged and comparison modules. STILL_REACHED records, for each module that stays, the going
modules it still imports today; the untangling shrinks it entry by entry. A new reach fails the test, and so does
a listed reach that is gone, so the list never lies.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCANNED_DIRS = ("config", "dashboard", "health", "integrations", "orchestrator", "workspace")

GOING_PACKAGES = ("orchestrator.pipeline", "workspace")

GOING_MODULES = {
    *(
        f"orchestrator.{name}"
        for name in (
            "orchestrator", "runtime", "agent_runtime", "tool_sandbox", "pr_creation", "ticket_sync", "ingest",
            "escalation", "escalation_view", "approval_gate", "stage_verifier", "agent_failure_summarizer",
            "comment_classifier", "resolution_report", "safeguards", "git_ops", "constants", "workflow_router",
            "ticket_actions", "notify", "tg_format", "ticket_announce", "gradle_remediation", "tg_uk.pipeline",
        )
    ),
    "dashboard.actions",
    "integrations.telegram.handlers.approval",
    *(
        f"orchestrator.skillflow.{name}"
        for name in ("board", "compare_models", "compare_messages", "compare_store", "keeper", "sides", "verdict")
    ),
    "dashboard.comparisons_api",
}

STILL_REACHED = {
    # Stage names for the staged cards; the staged action routes; the comparison routes.
    "dashboard.web": {"workspace.workspace", "dashboard.actions", "dashboard.comparisons_api"},
    # Staged approve/reject/retry/skip/answer commands, their messages, escalations and the gradle fix.
    "integrations.telegram.command_handler": {
        "integrations.telegram.handlers.approval", "orchestrator.tg_format", "orchestrator.ticket_actions",
        "workspace.workspace", "orchestrator.escalation_view", "orchestrator.gradle_remediation"},
    # The staged Orchestrator and its runtime, workspaces, workflow, summarizer, announcer; the comparison wiring.
    "main": {
        "workspace.workspace", "workspace.workspace_manager", "orchestrator.agent_runtime",
        "orchestrator.orchestrator", "orchestrator.workflow_router", "orchestrator.agent_failure_summarizer",
        "orchestrator.ticket_announce", "orchestrator.skillflow.board", "orchestrator.skillflow.compare_store",
        "orchestrator.skillflow.keeper", "orchestrator.skillflow.sides"},
    # COMPARED_MARKS: the comparison's PR marks.
    "orchestrator.reviewer.jobs": {"orchestrator.pr_creation"},
    # The comparison store, for actions on a compared ticket.
    "orchestrator.skillflow.actions": {"orchestrator.skillflow.compare_store"},
    # PR_COMMENTS, the ticket files and Stage of the staged workspace; the comparison store for `both`.
    "orchestrator.skillflow.intake": {
        "orchestrator.pr_creation", "orchestrator.ticket_sync", "orchestrator.skillflow.compare_store",
        "workspace.workspace"},
    # SKILL_MARK, pr_title and tracker_writes_for_pr, shared with the staged PR creation.
    "orchestrator.skillflow.publish": {"orchestrator.pr_creation"},
    # Replies about a comparison: its models, verdict names and store.
    "orchestrator.skillflow.replies": {
        "orchestrator.skillflow.compare_messages", "orchestrator.skillflow.compare_models",
        "orchestrator.skillflow.compare_store"},
    # The comparison store, to show compared runs.
    "orchestrator.skillflow.runs_board": {"orchestrator.skillflow.compare_store"},
    # HARD_SAFETY_RULES, kept in the staged agent runtime.
    "orchestrator.skillflow.session": {"orchestrator.agent_runtime"},
    # The staged pipeline's Ukrainian texts, loaded with the rest of the catalogue.
    "orchestrator.tg_uk": {"orchestrator.tg_uk.pipeline"},
}

STAGED_MEMBERS = {
    "set_mode_handler", "set_switches", "set_skill_intake", "set_comparisons", "set_skill_worked",
    "set_poll_listener", "set_reviewed_repos", "get_active_workspaces", "get_recent_completions",
    "compared_tickets", "analyze_ticket_ids", "_get_chat_id",
}

# Task 6 empties this
SHELL_MEMBERS_STILL_ON_ORCHESTRATOR = {
    "run", "build_slot", "_wake_event", "_trackers", "register_tracker", "register_repo_vcs",
    "get_tracker_for_project",
}


def _module_file(module: str) -> Path | None:
    """The repo file a dotted module name names, or None when it names none."""
    base = ROOT.joinpath(*module.split("."))
    for path in (base.with_suffix(".py"), base / "__init__.py"):
        if path.is_file():
            return path
    return None


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _is_going(module: str) -> bool:
    return module in GOING_MODULES or any(
        module == package or module.startswith(package + ".") for package in GOING_PACKAGES)


def _imports() -> dict[str, set[str]]:
    """For each module that stays, the going modules it imports anywhere in its body."""
    files = [ROOT / "main.py"] + [path for d in SCANNED_DIRS for path in sorted((ROOT / d).rglob("*.py"))]
    reaches: dict[str, set[str]] = {}
    for path in files:
        importer = _module_name(path)
        if _is_going(importer):
            continue
        named: set[str] = set()
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            if isinstance(node, ast.Import):
                named.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                named.add(node.module)
                named.update(f"{node.module}.{alias.name}" for alias in node.names)
        going = {module for module in named if _module_file(module) and _is_going(module)}
        if going:
            reaches[importer] = going
    return reaches


def test_code_that_stays_reaches_going_code_only_where_listed():
    assert _imports() == STILL_REACHED


def test_every_going_module_exists():
    # A name on the list that matches no file would make the list lie.
    missing = sorted(name for name in (*GOING_MODULES, *GOING_PACKAGES) if _module_file(name) is None)
    assert missing == []


def test_main_asks_the_orchestrator_only_for_what_is_staged():
    tree = ast.parse((ROOT / "main.py").read_text())
    used = {node.attr for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "orchestrator"}
    assert used == STAGED_MEMBERS | SHELL_MEMBERS_STILL_ON_ORCHESTRATOR
