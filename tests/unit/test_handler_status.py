"""Tests for integrations/telegram/handlers/status.py."""

from __future__ import annotations

from integrations.telegram.handlers.status import StatusHandler


def test_the_summary_has_mode_uptime_and_poll_and_no_workspace_lines():
    text = StatusHandler().format_summary(mode="auto", uptime_seconds=3600, last_poll_ago_seconds=120)
    assert text.splitlines()[:5] == ["Cleave Status", "", "Mode: auto", "Uptime: 1h 0m", "Last Jira poll: 2m ago"]
    assert "Active (" not in text and "Recent" not in text


def test_the_module_has_no_staged_buttons_or_drill_down():
    import integrations.telegram.handlers.status as status
    assert not hasattr(status, "status_buttons") and not hasattr(StatusHandler, "format_drill_down")


def _run(ticket_id, state, **fields):
    from orchestrator.skillflow.models import SkillRun
    return SkillRun(id=f"run-{ticket_id}", scope="acme/app", ticket_id=ticket_id, state=state, retry_at="",
                    created_at="2026-12-05T09:00:00+00:00", updated_at="2026-12-05T09:30:00+00:00", **fields)


class TestSkillRunsBlock:
    """/status counts the skill runs that wait for the operator and those that work; a run with a PR is neither."""

    def test_no_run_no_block(self):
        assert StatusHandler().format_runs([]) == ""

    def test_a_run_with_a_pr_alone_is_no_block(self):
        assert StatusHandler().format_runs([_run("ACME-1", "pr_open", pr_url="https://forge.example.com/pr/1")]) == ""

    def test_each_kind_of_wait_has_its_words(self):
        runs = [_run("ACME-1", "waiting"),
                _run("ACME-2", "stopped", reason="gates still failing after 2 rounds: test"),
                _run("ACME-3", "stopped", outcome="stopped: needs a decision"),
                _run("ACME-4", "interrupted"),
                _run("ACME-5", "no_change", outcome="already done"),
                _run("ACME-6", "pr_open")]
        assert StatusHandler().format_runs(runs) == (
            "Skill runs\n"
            "Waiting for you (5):\n"
            "  ACME-1 — a question\n"
            "  ACME-2 — stopped: gates still failing after 2 rounds: test\n"
            "  ACME-3 — stopped by the skill\n"
            "  ACME-4 — interrupted by a restart\n"
            "  ACME-5 — no change: already done"
        )

    def test_working_runs_take_one_line(self):
        runs = [_run("ACME-1", "queued"), _run("ACME-2", "running"), _run("ACME-3", "gates"),
                _run("ACME-4", "deferred")]
        assert StatusHandler().format_runs(runs) == "Skill runs\nWorking (4): ACME-1, ACME-2, ACME-3, ACME-4"

    def test_both_groups(self):
        runs = [_run("ACME-3", "running"), _run("ACME-1", "waiting"),
                _run("ACME-2", "stopped", reason="gates still failing after 2 rounds: test")]
        assert StatusHandler().format_runs(runs) == (
            "Skill runs\n"
            "Waiting for you (2):\n"
            "  ACME-1 — a question\n"
            "  ACME-2 — stopped: gates still failing after 2 rounds: test\n"
            "Working (1): ACME-3"
        )

    def test_a_no_change_without_an_outcome_has_no_trailing_colon(self):
        block = StatusHandler().format_runs([_run("ACME-1", "no_change")])
        assert block.splitlines()[-1] == "  ACME-1 — no change"

    def test_a_long_reason_is_cut_at_80_characters(self):
        block = StatusHandler().format_runs([_run("ACME-1", "stopped", reason="x" * 100)])
        assert block.splitlines()[-1] == "  ACME-1 — stopped: " + "x" * 80 + "…"

    def test_the_block_in_ukrainian(self):
        from orchestrator.tg_i18n import UKRAINIAN, telegram_language
        runs = [_run("ACME-1", "waiting"), _run("ACME-2", "stopped", reason="gates still failing"),
                _run("ACME-3", "stopped"), _run("ACME-4", "interrupted"),
                _run("ACME-5", "no_change", outcome="already done"), _run("ACME-6", "running")]
        with telegram_language(UKRAINIAN):
            block = StatusHandler().format_runs(runs)
        assert block == (
            "Запуски skill\n"
            "Чекають на вас (5):\n"
            "  ACME-1 — питання\n"
            "  ACME-2 — зупинено: gates still failing\n"
            "  ACME-3 — зупинено самим skill\n"
            "  ACME-4 — перервано перезапуском\n"
            "  ACME-5 — без змін: already done\n"
            "Працюють (1): ACME-6"
        )
