"""Tests for integrations/telegram/intent_parser.py."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest

from integrations.telegram.intent_parser import IntentParser, ParsedIntent, parse_fixed_intent


class TestParsedIntent:
    def test_from_valid_json(self):
        raw = '{"intent": "status", "params": {}, "reply": "Here is the status"}'
        intent = ParsedIntent.from_json(raw)
        assert intent.intent == "status"
        assert intent.params == {}
        assert intent.reply == "Here is the status"

    def test_from_invalid_json(self):
        intent = ParsedIntent.from_json("not json at all")
        assert intent.intent == "unknown"
        assert intent.reply != ""

    def test_from_missing_fields(self):
        raw = '{"intent": "status"}'
        intent = ParsedIntent.from_json(raw)
        assert intent.intent == "status"
        assert intent.params == {}
        assert intent.reply == ""

    def test_intent_parser_recognizes_unanswered(self):
        raw = '{"intent": "unanswered", "params": {"ticket_id": ""}, "reply": "Showing pending comments"}'
        parsed = ParsedIntent.from_json(raw)
        assert parsed.intent == "unanswered"
        assert parsed.params.get("ticket_id") == ""

    def test_intent_parser_recognizes_unanswered_with_ticket(self):
        raw = '{"intent": "unanswered", "params": {"ticket_id": "T-1"}, "reply": "ok"}'
        parsed = ParsedIntent.from_json(raw)
        assert parsed.intent == "unanswered"
        assert parsed.params.get("ticket_id") == "T-1"

    def test_intent_parser_prompt_lists_unanswered(self):
        """Sanity check that the LLM prompt mentions 'unanswered' as a valid intent."""
        from integrations.telegram import intent_parser
        import inspect
        src = inspect.getsource(intent_parser)
        assert "unanswered" in src


class TestIntentParser:
    @pytest.fixture
    def mock_adapter(self):
        adapter = AsyncMock()
        adapter.quick_query = AsyncMock(return_value=json.dumps({
            "intent": "status",
            "params": {},
            "reply": "Here is the pipeline status",
        }))
        return adapter

    @pytest.fixture
    def parser(self, mock_adapter):
        return IntentParser(llm_adapter=mock_adapter, intent_parser_config=None)

    async def test_parse_returns_parsed_intent(self, parser):
        result = await parser.parse("what's going on", pipeline_context={})
        assert result.intent == "status"

    async def test_parse_passes_context_in_system_prompt(self, parser, mock_adapter):
        await parser.parse("yes", pipeline_context={"mode": "manual", "runs_waiting": 3, "runs_working": 7})
        system_prompt = mock_adapter.quick_query.call_args.kwargs.get("system") \
            or mock_adapter.quick_query.call_args[0][1]
        assert "Mode: manual" in system_prompt
        assert "waiting for the operator: 3" in system_prompt and "working: 7" in system_prompt

    async def test_the_prompt_names_the_gone_commands_and_no_workspace(self, parser, mock_adapter):
        await parser.parse("approve", pipeline_context={})
        system_prompt = mock_adapter.quick_query.call_args.kwargs.get("system") \
            or mock_adapter.quick_query.call_args[0][1]
        assert "are gone" in system_prompt and "workspace" not in system_prompt.lower()

    async def test_parse_handles_adapter_error(self, mock_adapter):
        mock_adapter.quick_query = AsyncMock(side_effect=RuntimeError("CLI unavailable"))
        parser = IntentParser(llm_adapter=mock_adapter, intent_parser_config=None)
        result = await parser.parse("hello", pipeline_context={})
        assert result.intent == "error"
        assert "trouble" in result.reply.lower()

    async def test_parse_handles_malformed_response(self, mock_adapter):
        mock_adapter.quick_query = AsyncMock(return_value="not json")
        parser = IntentParser(llm_adapter=mock_adapter, intent_parser_config=None)
        result = await parser.parse("hello", pipeline_context={})
        assert result.intent == "unknown"


class TestFixedIntent:
    """The commands with a fixed shape are read without the LLM (it took seconds of a model turn each)."""

    @pytest.mark.parametrize("text", ["/status", "status", "Status", "статус", "/status@CleaveBot", "/status."])
    def test_status(self, text):
        assert parse_fixed_intent(text) == ParsedIntent("status", {})

    @pytest.mark.parametrize("text", ["/status ACME-12", "status acme-12", "статус ACME-12"])
    def test_status_of_a_ticket(self, text):
        assert parse_fixed_intent(text) == ParsedIntent("status", {"ticket_id": text.split()[1]})

    def test_status_of_a_number(self):
        assert parse_fixed_intent("status 12") == ParsedIntent("status", {"ticket_id": "12"})

    @pytest.mark.parametrize("text", ["retry ACME-12", "/retry ACME-12", "Retry ACME-12"])
    def test_retry(self, text):
        assert parse_fixed_intent(text) == ParsedIntent("retry", {"ticket_id": "ACME-12"})

    @pytest.mark.parametrize("text, stage", [
        ("retry ACME-12 from qa", "qa"),
        ("retry ACME-12 from SCOPE_CHECK", "scope_check"),
        ("retry ACME-12 from scope check", "scope_check"),
        ("retry ACME-12 from pushed", "push"),
        ("retry ACME-12 from push", "push"),
        ("retry 12 from plan_review", "plan_review"),
    ])
    def test_retry_from_a_stage(self, text, stage):
        assert parse_fixed_intent(text).params == {"ticket_id": text.split()[1], "from_stage": stage}

    def test_an_unknown_stage_is_passed_on_for_the_handler_to_refuse(self):
        assert parse_fixed_intent("retry ACME-12 from nowhere").params["from_stage"] == "nowhere"

    @pytest.mark.parametrize("text", [
        "retry", "status please", "what's going on", "retry ACME-12 now", "retry ACME-12 from",
        "the status is weird", "approve ACME-12",
    ])
    def test_anything_else_is_the_llm_s(self, text):
        assert parse_fixed_intent(text) is None
