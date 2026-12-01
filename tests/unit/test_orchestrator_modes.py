"""Tests for orchestrator mode-aware behavior."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import pytest

from orchestrator.orchestrator import Orchestrator
from workspace.workspace import Stage


def _make_workspace(ticket_id, state, previous_state=None):
    ws = MagicMock()
    ws_state = MagicMock()
    ws_state.ticket_id = ticket_id
    ws_state.current_state = state
    ws_state.previous_state = previous_state
    ws_state.company_id = "test"
    ws_state.repo_id = "repo"
    ws_state.stage_iterations = {}
    ws_state.human_input_pending = state in ("AWAITING_APPROVAL", "BLOCKED")
    ws_state.error = None
    ws_state.branch = f"feature/{ticket_id}"
    ws_state.pr_url = None
    ws_state.pr_number = None
    type(ws).state = PropertyMock(return_value=ws_state)
    ws.transition = MagicMock()
    ws.update_state = MagicMock()
    ws.increment_iteration = MagicMock(return_value=1)
    ws.reports_dir = MagicMock()
    return ws


def _make_orchestrator(mode="auto"):
    global_config = MagicMock()
    global_config.telegram.default_chat_id = "12345"
    global_config.defaults.poll_interval_seconds = 300
    global_config.workspaces.max_age_days = 14
    global_config.pipeline.mode = mode

    workflow = MagicMock()
    workspace_manager = MagicMock()
    workspace_manager.discover_workspaces.return_value = []
    workspace_manager.cleanup_old_workspaces.return_value = []

    tracker_mock = AsyncMock()
    orch = Orchestrator(
        global_config=global_config,
        projects={},
        registry=MagicMock(),
        workflow=workflow,
        workspace_manager=workspace_manager,
        agent_runtime=MagicMock(),
        default_model_provider=lambda: "claude-sonnet-4-6",
        trackers={"test": tracker_mock},
        notifier=AsyncMock(),
    )
    orch._tracker_mock = tracker_mock  # keep a handle for test assertions
    return orch


class TestModeAwarePollCycle:
    async def test_manual_mode_skips_jira_polling(self):
        orch = _make_orchestrator(mode="manual")
        orch._mode_handler = MagicMock()
        orch._mode_handler.get_mode.return_value = "manual"
        # Replace tracker with a fresh mock
        new_tracker = AsyncMock()
        orch._trackers = {"test": new_tracker}

        await orch.poll_cycle()
        new_tracker.poll_tickets.assert_not_called()

    async def test_auto_mode_polls_jira(self):
        orch = _make_orchestrator(mode="auto")
        orch._mode_handler = MagicMock()
        orch._mode_handler.get_mode.return_value = "auto"
        orch._projects = {"test": MagicMock()}
        orch._projects["test"].config.tracker.jira.url = "https://jira.example.com"
        orch._tracker_mock.poll_tickets.return_value = []

        await orch.poll_cycle()
        # Tracker is called because mode is auto
        assert orch._tracker_mock.poll_tickets.called


class TestApprovalGates:
    def _manual(self):
        mh = MagicMock()
        mh.get_mode.return_value = "manual"
        return mh

    def _auto(self):
        mh = MagicMock()
        mh.get_mode.return_value = "auto"
        return mh

    def _gate(self, mh, completed, nxt=None):
        from orchestrator.approval_gate import should_approval_gate
        return should_approval_gate(mh, completed, nxt)

    # Legacy single-arg form: gate fires for every gate state in manual mode.
    def test_should_gate_returns_true_for_plan_review_in_manual(self):
        assert self._gate(self._manual(), "PLAN_REVIEW") is True

    def test_analysis_no_longer_gated(self):
        """The plan gate moved to PLAN_REVIEW: the human reviews a vetted plan."""
        assert self._gate(self._manual(), "ANALYSIS") is False

    def test_qa_not_gated(self):
        """QA passed goes on to push and open the PR: the PR is where the operator reviews the code."""
        assert self._gate(self._manual(), "QA") is False

    def test_pr_review_not_gated(self):
        """PR_REVIEW goes straight to DONE — no approval gate."""
        assert self._gate(self._manual(), "PR_REVIEW") is False

    def test_should_gate_returns_false_in_auto(self):
        assert self._gate(self._auto(), "ANALYSIS") is False

    def test_should_gate_returns_false_for_dev(self):
        assert self._gate(self._manual(), "DEV") is False

    # Two-arg form: gate only fires on happy-path transitions.
    def test_gate_plan_review_to_dev_happy_path_fires(self):
        assert self._gate(self._manual(), "PLAN_REVIEW", "dev") is True

    def test_gate_plan_review_to_analysis_bypasses(self):
        """A bounced plan is not a happy path — the gate must NOT fire."""
        assert self._gate(self._manual(), "PLAN_REVIEW", "analysis") is False

    def test_gate_analysis_to_escalate_bypasses(self):
        """Unclear analysis escalates — gate must NOT fire."""
        assert self._gate(self._manual(), "ANALYSIS", "escalate") is False

    def test_gate_qa_to_push_does_not_fire(self):
        assert self._gate(self._manual(), "QA", "push") is False

    def test_gate_qa_to_dev_failure_loop_bypasses(self):
        """QA fail loops back to dev — gate must NOT fire."""
        assert self._gate(self._manual(), "QA", "dev") is False

    def test_gate_pr_review_to_done_does_not_fire(self):
        """PR_REVIEW → DONE is not gated — comments handled = done."""
        assert self._gate(self._manual(), "PR_REVIEW", "done") is False

    def test_gate_pr_review_to_dev_bypasses(self):
        """PR review fix-required goes back to dev — gate must NOT fire."""
        assert self._gate(self._manual(), "PR_REVIEW", "dev") is False


class TestAutoResumeAwaitingApproval:
    """When mode switches manual→auto mid-flight, parked workspaces resume."""

    def _auto_orch(self):
        orch = _make_orchestrator()
        orch._mode_handler = MagicMock()
        orch._mode_handler.get_mode.return_value = "auto"
        return orch

    def _manual_orch(self):
        orch = _make_orchestrator()
        orch._mode_handler = MagicMock()
        orch._mode_handler.get_mode.return_value = "manual"
        return orch

    async def test_auto_mode_resumes_plan_review_gate_to_dev(self):
        orch = self._auto_orch()
        ws = _make_workspace("T-1", "AWAITING_APPROVAL", previous_state="PLAN_REVIEW")
        # Stop recursion — after the first transition, flip state to terminal
        # so the re-entrant advance returns immediately.
        def _transition(new_state):
            ws.state.current_state = new_state
            if new_state == "DEV":
                ws.state.current_state = "DONE"  # short-circuit recursion
        ws.transition.side_effect = _transition

        await orch.advance_workspace(ws)
        ws.transition.assert_any_call("DEV")

    async def test_auto_mode_resumes_qa_gate_to_pushed(self):
        orch = self._auto_orch()
        ws = _make_workspace("T-2", "AWAITING_APPROVAL", previous_state="QA")
        def _transition(new_state):
            ws.state.current_state = "DONE"
        ws.transition.side_effect = _transition

        await orch.advance_workspace(ws)
        ws.transition.assert_any_call("PUSHED")

    async def test_auto_mode_resumes_pr_review_gate_to_done(self):
        orch = self._auto_orch()
        ws = _make_workspace("T-3", "AWAITING_APPROVAL", previous_state="PR_REVIEW")
        def _transition(new_state):
            ws.state.current_state = "DONE"
        ws.transition.side_effect = _transition

        await orch.advance_workspace(ws)
        ws.transition.assert_any_call("DONE")

    async def test_auto_mode_resumes_a_stranded_analysis_gate(self):
        """A workspace parked at the pre-branch ANALYSIS gate must not spin
        forever logging "unknown previous gate ANALYSIS" once plan_review
        merges into the running daemon."""
        orch = self._auto_orch()
        ws = _make_workspace("T-6", "AWAITING_APPROVAL", previous_state="ANALYSIS")
        def _transition(new_state):
            ws.state.current_state = "DONE"
        ws.transition.side_effect = _transition

        await orch.advance_workspace(ws)
        ws.transition.assert_any_call("PLAN_REVIEW")

    async def test_manual_mode_does_not_auto_resume(self):
        orch = self._manual_orch()
        ws = _make_workspace("T-4", "AWAITING_APPROVAL", previous_state="ANALYSIS")
        await orch.advance_workspace(ws)
        ws.transition.assert_not_called()

    async def test_auto_mode_unknown_previous_state_logs_and_holds(self):
        orch = self._auto_orch()
        ws = _make_workspace("T-5", "AWAITING_APPROVAL", previous_state="DEV")
        await orch.advance_workspace(ws)
        ws.transition.assert_not_called()


@pytest.fixture
def orchestrator():
    return _make_orchestrator()


def test_tickets_running_without_switches_is_true(orchestrator):
    assert orchestrator._tickets_running("acme", "app") is True


def test_tickets_running_reads_switches(orchestrator, tmp_path):
    from orchestrator.reviewer.db import connect
    from orchestrator.switches import Switches
    orchestrator.set_switches(Switches(connect(tmp_path / "r.db")))
    assert orchestrator._tickets_running("acme", "app") is False  # first boot: paused


def test_tickets_paused_globally(orchestrator, tmp_path):
    from orchestrator.reviewer.db import connect
    from orchestrator.switches import Switches
    assert orchestrator._tickets_paused_globally() is False  # no switches yet
    switches = Switches(connect(tmp_path / "r.db"))
    orchestrator.set_switches(switches)
    assert orchestrator._tickets_paused_globally() is True  # first boot: paused
    switches.set("tickets", "running")
    switches.set("tickets", "paused", "acme/app")
    assert orchestrator._tickets_paused_globally() is False  # only the repo is paused


async def test_analyze_ticket_ids_passes_both_gates(orchestrator):
    with patch("orchestrator.ingest.analyze_ticket_ids", new=AsyncMock(return_value={})) as impl:
        await orchestrator.analyze_ticket_ids(["ACME-1"])
    kwargs = impl.await_args.kwargs
    assert kwargs["is_repo_running"] == orchestrator._tickets_running
    assert kwargs["tickets_paused_globally"] == orchestrator._tickets_paused_globally


async def test_the_staged_poll_is_given_the_skill_worked_check(orchestrator):
    def worked(project_id, repo_id, ticket_id):
        return False
    orchestrator.set_skill_worked(worked)
    with patch("orchestrator.ingest.poll_and_create_workspaces", new=AsyncMock(return_value=[])) as impl:
        await orchestrator._poll_and_create_workspaces()
    assert impl.await_args.kwargs["skill_worked"] is worked
