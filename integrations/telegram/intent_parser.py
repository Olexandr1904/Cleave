"""Intent parser — classifies free-text Telegram messages via Claude CLI."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from orchestrator.tg_i18n import ENGLISH, current_language, tr

logger = logging.getLogger(__name__)

# Added to the prompt when the chat's Telegram language is not English: the reply is shown as it is written.
_REPLY_LANGUAGES = {"uk": "Ukrainian"}
REPLY_LANGUAGE_LINE = (
    'Write the "reply" field in {language}; keep the JSON keys, the intent names and the params exactly as above.'
)

INTENT_SYSTEM_PROMPT = """\
You are the command parser for Cleave, which takes tickets and works each one with a skill session.
Current state:
- Mode: {mode}
- Skill runs waiting for the operator: {runs_waiting}
- Skill runs working: {runs_working}

Classify the user message into one of these intents:
  status, analyze, set_mode, approve, reject, retry, provide_input, reviewed, unanswered, unknown

Return ONLY valid JSON (no markdown, no code fences):
{{"intent": "...", "params": {{...}}, "reply": "..."}}

Intent param schemas:
- status: params.ticket_id (optional string) for one ticket's skill run
- analyze: params.ticket_ids (required list of strings): take these tickets
- set_mode: params.mode (required, "auto" or "manual")
- approve, reject, retry, provide_input, reviewed, unanswered: params.ticket_id (optional string). These were commands
  of the old pipeline and are gone; classify a message that asks for one of them as that intent, so its answer says so.
  A skill run is answered by a reply to its own message, never by a command.
- unknown: params.raw_text (the original message)

The "reply" field is a natural language confirmation message for the user.\
"""


@dataclass
class ParsedIntent:
    """Result of intent classification."""
    intent: str
    params: dict[str, Any] = field(default_factory=dict)
    reply: str = ""

    @staticmethod
    def from_json(raw: str) -> ParsedIntent:
        """Parse a JSON string into a ParsedIntent, with fallback for malformed input."""
        try:
            data = json.loads(raw)
            return ParsedIntent(
                intent=data.get("intent", "unknown"),
                params=data.get("params", {}),
                reply=data.get("reply", ""),
            )
        except (json.JSONDecodeError, TypeError, AttributeError):
            return ParsedIntent(
                intent="unknown",
                params={"raw_text": raw},
                reply=tr("I didn't understand that. I can do: status, analyze, set_mode."),
            )


_STATUS_WORDS = ("status", "статус")
_KEY = re.compile(r"([A-Za-z][A-Za-z0-9_]*-)?[0-9]+")  # a ticket key, or only its number
_STAGE_ALIASES = {"pushed": "push"}  # the stage's state name where the retry stage's name differs


def parse_fixed_intent(text: str) -> ParsedIntent | None:
    """The intent of a command with a fixed shape, read without the LLM: `status`, `status <key>`, `retry <key>`,
    `retry <key> from <stage>` (a leading "/" and a "/command@bot" suffix allowed; the key as typed, a full key or
    its number). None for anything else, which the LLM reads."""
    words = text.strip().rstrip(".!").split()
    if not words:
        return None
    command = words[0].lower().lstrip("/").partition("@")[0]
    rest = words[1:]
    if rest and not _KEY.fullmatch(rest[0]):
        return None
    if command in _STATUS_WORDS and len(rest) <= 1:
        return ParsedIntent("status", {"ticket_id": rest[0]} if rest else {})
    if command != "retry" or not rest:
        return None
    if len(rest) == 1:
        return ParsedIntent("retry", {"ticket_id": rest[0]})
    if rest[1].lower() != "from" or len(rest) < 3:
        return None
    stage = "_".join(rest[2:]).lower()
    return ParsedIntent("retry", {"ticket_id": rest[0], "from_stage": _STAGE_ALIASES.get(stage, stage)})


class IntentParser:
    """Classifies free-text messages into the daemon's intents using Claude CLI."""

    def __init__(self, llm_adapter: Any, intent_parser_config: Any | None = None) -> None:
        self._llm = llm_adapter
        self._timeout = 5
        if intent_parser_config and hasattr(intent_parser_config, "timeout_seconds"):
            self._timeout = intent_parser_config.timeout_seconds

    async def parse(self, message: str, pipeline_context: dict[str, Any]) -> ParsedIntent:
        """Classify a user message into an intent.

        Args:
            message: Raw text from Telegram.
            pipeline_context: Dict with keys: mode, runs_waiting, runs_working.

        Returns:
            ParsedIntent with intent, params, and reply.
        """
        system = INTENT_SYSTEM_PROMPT.format(
            mode=pipeline_context.get("mode", "auto"),
            runs_waiting=pipeline_context.get("runs_waiting", 0),
            runs_working=pipeline_context.get("runs_working", 0),
        )
        language = current_language()
        if language != ENGLISH and language in _REPLY_LANGUAGES:
            system += "\n" + REPLY_LANGUAGE_LINE.format(language=_REPLY_LANGUAGES[language])

        try:
            raw = await self._llm.quick_query(
                prompt=message,
                system=system,
                timeout=self._timeout,
            )
            return ParsedIntent.from_json(raw)
        except Exception as e:
            logger.error("Intent parsing failed: %s", e)
            return ParsedIntent(
                intent="error",
                params={},
                reply=tr("I'm having trouble understanding right now. Try again in a moment."),
            )
