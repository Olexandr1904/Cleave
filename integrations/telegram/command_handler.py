"""Command handler — dispatches parsed intents to handler modules."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Callable

from integrations.telegram.handlers.mode import ModeHandler
from integrations.telegram.handlers.status import StatusHandler
from integrations.telegram.intent_parser import IntentParser, ParsedIntent, parse_fixed_intent
from integrations.telegram.switch_commands import (
    format_switch_status,
    parse_switch_command,
    resolve_scope,
)
from orchestrator.reviewer.grammar import parse_reply
from orchestrator.skillflow.models import SkillRun
from orchestrator.skillflow.replies import SKILL_OFF
from orchestrator.switches import GLOBAL, switch_scopes
from orchestrator.tg_i18n import ENGLISH, N_, detail, telegram_language, tr

logger = logging.getLogger(__name__)


_REVIEW_STORE_UNREAD = N_("Reply not handled: the reviewer's store could not be read; nothing was done.")
_REVIEWER_OFF = N_("Reviewer mode is off on this daemon: nothing was done.")
_REVIEWER_NOT_A_REPLY = N_("Reply to the reviewer's message to act on it; nothing was done.")
_SKILL_STORE_UNREAD = N_("Reply not handled: the skill-run store could not be read; nothing was done.")
# The staged flow's commands and buttons, gone with it: each is answered, never left unanswered.
GONE_INTENTS = ("approve", "reject", "retry", "provide_input", "reviewed", "unanswered")
_GONE = N_("This command was for the old pipeline and is gone; use the ticket's own message.")
_BUTTON_GONE = N_("This button was for the old pipeline and is gone; nothing was done.")
_UNKNOWN = N_("I didn't understand that. I can do: status, analyze, set_mode.")


class CommandHandler:
    """Routes incoming Telegram messages to the appropriate handler."""

    # The reviewer's replies (has_repos, is_anchor, handle_reply, handle_callback); None: no reviewer on this daemon.
    _reviewer: Any | None = None
    # The skill flow's replies (is_anchor, handle_reply, handle_callback, answer); None: no skill flow on this daemon.
    _skill: Any | None = None
    # Wakes the daemon's loop; main.py sets it. None: nothing to wake.
    _wake_fn: Callable[[], None] | None = None
    # The Telegram language of a project (its id; "" for the global one) and of a chat: a ticket's answers are in its
    # project's, the others in the chat's. English unless the daemon passes them.
    _language_of: Callable[[str], str] = staticmethod(lambda project_id: ENGLISH)
    _chat_language: Callable[[str], str] = staticmethod(lambda chat_id: ENGLISH)

    def __init__(
        self,
        intent_parser: IntentParser,
        notifier: Any,
        mode_handler: ModeHandler,
        jira_base_url: str = "",
        started_at: str = "",
        tracker: Any | None = None,
        get_trackers: Callable[[], dict[str, Any]] | None = None,
        analyze_callback: Callable | None = None,
        allowed_chat_ids: set[str] | None = None,
        event_bus: Any | None = None,
        switches: Any | None = None,
        get_projects: Callable[[], dict[str, Any]] | None = None,
        reviewer: Any | None = None,
        reviewer_chat_ids: set[str] | None = None,
        skill: Any | None = None,
        skill_runs: Callable[[], list[SkillRun]] | None = None,
        language_of: Callable[[str], str] | None = None,
        chat_language: Callable[[str], str] | None = None,
    ) -> None:
        if language_of is not None:
            self._language_of = language_of
        if chat_language is not None:
            self._chat_language = chat_language
        self._switches = switches
        self._reviewer = reviewer
        self._skill = skill
        # The skill runs not ended (a run with a PR among them), oldest first; None: no skill flow on this daemon.
        self._skill_runs = skill_runs
        # The chats the reviewer's replies and taps are read in. Never "every chat": unlike allowed_chat_ids, none
        # (or an empty set) is no chat, so an empty allowlist leaves the reviewer off.
        self._reviewer_chat_ids: set[str] = set(reviewer_chat_ids or ())
        self._get_projects = get_projects or (lambda: {})
        self._intent_parser = intent_parser
        self._notifier = notifier
        self._mode_handler = mode_handler
        self._status_handler = StatusHandler(jira_base_url=jira_base_url)
        self._started_at = started_at
        # Resolver: callers inject a callable that returns the current tracker dict.
        # The legacy `tracker` kwarg is wrapped for back-compat.
        if get_trackers is not None:
            self._get_trackers = get_trackers
        elif tracker is not None:
            self._get_trackers = lambda: {"_legacy": tracker}
        else:
            self._get_trackers = lambda: {}
        self._analyze_callback = analyze_callback
        # None or empty set disables the allowlist — use an empty set to block
        # nobody only if you explicitly want open access. Normal operation
        # should pass the operator's chat_id(s).
        self._allowed_chat_ids = allowed_chat_ids
        self._events = event_bus
        self._last_poll_time: float = time.time()

    def update_last_poll_time(self) -> None:
        """Called by the label scan each time a tracker answers."""
        self._last_poll_time = time.time()

    def set_trackers_resolver(self, get_trackers: Callable[[], dict[str, Any]]) -> None:
        """Set a callable resolver that returns the current tracker dict."""
        self._get_trackers = get_trackers

    def set_tracker(self, tracker) -> None:
        """Deprecated: use set_trackers_resolver instead. Wraps a single tracker
        in a resolver for back-compat."""
        if tracker is None:
            self._get_trackers = lambda: {}
        else:
            self._get_trackers = lambda: {"_legacy": tracker}

    def add_allowed_chat_id(self, chat_id: str) -> None:
        """Extend the chat allowlist with a new id, and the reviewer's chats with it.

        The allowlist is unchanged if the startup allowlist was None ('admit all' semantic preserved).
        """
        self._reviewer_chat_ids.add(chat_id)
        if self._allowed_chat_ids is None:
            return
        self._allowed_chat_ids.add(chat_id)

    async def _reply(self, chat_id: str, text: str, processing_msg_id: int | None) -> None:
        """Send response: edit the processing indicator if present, else send new."""
        if processing_msg_id and hasattr(self._notifier, "edit_message"):
            try:
                await self._notifier.edit_message(chat_id, processing_msg_id, text)
                return
            except Exception:
                logger.debug("Failed to edit processing indicator, sending new message", exc_info=True)
        await self._notifier.send_message(chat_id, text)

    async def handle_message(self, text: str, chat_id: str) -> None:
        """Process an incoming Telegram message, answered in the chat's language."""
        with telegram_language(self._chat_language(chat_id)):
            await self._handle_message(text, chat_id)

    async def _handle_message(self, text: str, chat_id: str) -> None:
        if self._allowed_chat_ids is not None and chat_id not in self._allowed_chat_ids:
            logger.warning(
                "Rejecting command from unauthorized chat_id=%s", chat_id,
            )
            return
        command = parse_switch_command(text) if self._switches is not None else None
        if command is not None:
            await self._handle_switch_command(command, chat_id)
            return
        if self._is_reviewer_command(text):
            await self._notifier.send_message(chat_id, tr(_REVIEWER_NOT_A_REPLY))
            return
        fixed = parse_fixed_intent(text)
        if fixed is not None:  # no model turn and no "Processing..." line: it answers at once
            if fixed.intent == "status":
                await self._handle_status(fixed, chat_id)
            else:
                await self._notifier.send_message(chat_id, tr(_GONE))
            return
        # Send a visible processing message so the user knows we're working
        processing_msg_id = None
        preview = text[:100].replace("\n", " ")
        try:
            processing_msg_id = await self._notifier.send_message(
                chat_id, tr("\u2699\ufe0f Processing... ({preview})", preview=preview),
            )
        except Exception:
            logger.debug("Failed to send processing indicator", exc_info=True)

        intent = await self._intent_parser.parse(text, self._build_context())
        logger.info("Parsed intent: %s (params=%s)", intent.intent, intent.params)
        if self._events:
            self._events.emit("intent_parsed", f"Intent: {intent.intent} (params={intent.params})", data={"intent": intent.intent, "params": intent.params, "raw_text": text[:200]})

        if intent.intent == "status":
            await self._handle_status(intent, chat_id, processing_msg_id)
        elif intent.intent == "set_mode":
            await self._handle_set_mode(intent, chat_id, processing_msg_id)
        elif intent.intent == "analyze":
            await self._handle_analyze(intent, chat_id, processing_msg_id)
        elif intent.intent == "error":
            await self._reply(chat_id, intent.reply, processing_msg_id)
        elif intent.intent in GONE_INTENTS:
            await self._reply(chat_id, tr(_GONE), processing_msg_id)
        else:
            await self._reply(chat_id, intent.reply or tr(_UNKNOWN), processing_msg_id)

    def _is_reviewer_command(self, text: str) -> bool:
        """Whether a message, while a repo is in reviewer mode, is a reviewer command that names a review's numbers
        or is no bare event: sent without Telegram's Reply (or as a reply to a message that is no anchor), it would
        reach the intent parser, which reads "post 1 2 4 approve" as an approval of a ticket. It holds in every
        chat the ticket pipeline admits, not only the reviewer's: those forms are never ticket words. A bare
        "approve" (an event-only post) stays the ticket pipeline's, and with no repo reviewed nothing is held."""
        if self._reviewer is None or not self._reviewer.has_repos():
            return False
        cmd = parse_reply(text)
        if cmd is None:
            return False
        return bool(cmd.numbers) or cmd.all_confirmed or cmd.action != "post"

    def _build_context(self) -> dict[str, Any]:
        """What the intent parser is told: the mode and how many skill runs wait for the operator and work."""
        runs, _ = self._read_runs()
        return {
            "mode": self._mode_handler.get_mode(),
            "runs_waiting": sum(run.state in ("waiting", "stopped", "interrupted", "no_change") for run in runs),
            "runs_working": sum(run.state in ("queued", "running", "gates", "deferred") for run in runs),
        }

    @staticmethod
    def _resolve_key(key: str, keys: list[str], numbered_keys: list[str]) -> tuple[str, str]:
        """The run's ticket a typed key names, and "" — or the key and why no ticket is chosen. A key names a ticket
        in any case, or by its number alone when exactly one of `numbered_keys` ends in it; a key that names none
        comes back upper-cased, for the "not found" answer."""
        keys = list(dict.fromkeys(keys))
        if exact := next((k for k in keys if k.lower() == key.lower()), None):
            return exact, ""
        if key.isdigit():
            ending = [k for k in dict.fromkeys(numbered_keys) if k.rpartition("-")[2] == key]
            if len(ending) == 1:
                return ending[0], ""
            if ending:
                return key, tr("Several tickets end in {number}: {keys}. Send the full key.", number=key,
                               keys=", ".join(ending))
        return key.upper(), ""

    async def _handle_status(self, intent: ParsedIntent, chat_id: str, processing_msg_id: int | None = None) -> None:
        ticket_id = intent.params.get("ticket_id")
        if ticket_id:
            runs, unread = self._read_runs()
            # A run with a PR open never ends: a number alone looks past it, or its key would pile up for ever.
            ticket_id, ambiguous = self._resolve_key(
                ticket_id, [run.ticket_id for run in runs], [run.ticket_id for run in runs if run.state != "pr_open"])
            if ambiguous:
                await self._reply(chat_id, ambiguous, processing_msg_id)
                return
            # The newest run of the ticket (the reader gives the oldest first).
            run = next((run for run in reversed(runs) if run.ticket_id == ticket_id), None)
            if run is not None:
                msg = self._status_handler.format_run(run)
            else:
                msg = tr("No skill run found for {ticket_id}.", ticket_id=ticket_id)
                if unread:
                    msg += "\n\n" + unread
        else:
            msg = self._summary_text()
            if self._switches is not None:
                scopes = switch_scopes(self._get_projects())
                msg = format_switch_status(self._switches.snapshot(scopes)) + "\n\n" + msg
        await self._reply(chat_id, msg, processing_msg_id)

    def _summary_text(self) -> str:
        uptime = 0.0
        if self._started_at:
            try:
                start = datetime.fromisoformat(self._started_at)
                uptime = (datetime.now(timezone.utc) - start).total_seconds()
            except (ValueError, TypeError):
                pass
        text = self._status_handler.format_summary(
            mode=self._mode_handler.get_mode(),
            uptime_seconds=uptime,
            last_poll_ago_seconds=time.time() - self._last_poll_time,
        )
        runs, unread = self._read_runs()
        block = unread or self._status_handler.format_runs(runs)
        return text + "\n\n" + block if block else text

    def _read_runs(self) -> tuple[list[SkillRun], str]:
        """The skill runs for /status, and "" — or none and the line that says they could not be read: a store
        that cannot be read (locked, disk I/O) leaves the rest of the answer as it was."""
        if self._skill_runs is None:
            return [], ""
        try:
            return self._skill_runs(), ""
        except Exception as e:
            logger.warning("/status: the skill runs could not be read (%s)", type(e).__name__)
            return [], tr("Skill runs: not read ({error})", error=type(e).__name__)

    async def _handle_switch_command(self, command: Any, chat_id: str) -> None:
        projects = self._get_projects()
        scopes = switch_scopes(projects)
        if command.kind == "status":
            await self._handle_status(ParsedIntent("status", {}), chat_id)
            return
        scope = GLOBAL
        if command.repo:
            scope, error = resolve_scope(command.repo, scopes[command.mode])
            if scope is None and command.mode == "reviews":
                other, other_error = resolve_scope(command.repo, scopes["tickets"])
                error = (tr("Reviews are not enabled for {scope} (reviewer.enabled in YAML)", scope=other)
                         if other else other_error)
            if scope is None:
                await self._notifier.send_message(chat_id, error)
                return
        self._switches.set(command.mode, command.state, scope, by="telegram")
        await self._notifier.send_message(chat_id, format_switch_status(self._switches.snapshot(scopes)))

    async def _handle_set_mode(self, intent: ParsedIntent, chat_id: str, processing_msg_id: int | None = None) -> None:
        mode = intent.params.get("mode", "")
        try:
            self._mode_handler.set_mode(mode)
            await self._reply(chat_id, intent.reply or tr("Switched to {mode} mode.", mode=mode), processing_msg_id)
        except ValueError as e:
            await self._reply(chat_id, detail(str(e)), processing_msg_id)

    async def _handle_analyze(self, intent: ParsedIntent, chat_id: str, processing_msg_id: int | None = None) -> None:
        ticket_ids = intent.params.get("ticket_ids", [])
        if not ticket_ids:
            await self._reply(chat_id, tr("Please specify ticket IDs to analyze."), processing_msg_id)
            return
        if not self._analyze_callback:
            await self._reply(
                chat_id,
                tr("Analyze is not available — no orchestrator callback configured."),
                processing_msg_id,
            )
            return

        try:
            result = await self._analyze_callback(ticket_ids)
        except Exception as e:
            logger.error("analyze_callback failed: %s", e, exc_info=True)
            await self._reply(chat_id, tr("Analyze failed: {error}", error=detail(str(e))), processing_msg_id)
            return
        # result is expected to be dict with keys: valid (list of ticket IDs),
        # invalid (list of "TICKET: reason" strings). Missing keys default to [].
        valid = list(result.get("valid", [])) if isinstance(result, dict) else []
        invalid = list(result.get("invalid", [])) if isinstance(result, dict) else []
        lines: list[str] = []
        if valid:
            lines.append(tr("Queued {n} ticket(s) for analysis: {tickets}", n=len(valid), tickets=", ".join(valid)))
        if invalid:
            lines.append(tr("Could not queue:"))
            for entry in invalid:
                lines.append(f"  - {detail(entry)}")
        if not lines:
            lines.append(intent.reply or tr("No tickets were queued."))
        await self._reply(chat_id, "\n".join(lines), processing_msg_id)

    async def handle_reply(
        self, reply_to_msg_id: int, text: str, chat_id: str, sent_at: datetime | None = None,
    ) -> bool:
        """Handle a reply to a skill run's message or a reviewer message. Returns True if matched; any other reply goes
        to the intent parser.

        A reply to a skill run's message goes to the skill flow, with `sent_at` for its age limit, before anything
        else: the intent parser would read its "ok" as the approval of a ticket's gate. When the skill-run store
        cannot be read, the reply is answered and kept from the intent parser all the same.

        A reply in one of the reviewer's chats to a reviewer message goes to the reviewer, with `sent_at` (the
        reply's Telegram date) for its age limit. Such a reply never reaches the intent parser, which would read the
        message's hint ("post 1 2 4 approve") as an approval. When the reviewer's store cannot be read, the reply
        is answered and kept from the intent parser all the same. In any other chat the reviewer does not act: a reply there to one of its messages is dropped
        without an answer, and so is one whose anchor lookup fails, so that it never reaches the intent parser.
        """
        if self._allowed_chat_ids is not None and chat_id not in self._allowed_chat_ids:
            return False
        if self._skill is not None:
            try:
                skill_anchored = self._skill.is_anchor(chat_id, reply_to_msg_id)
            except Exception as e:
                logger.warning("Skill-run reply anchor not looked up: %s", type(e).__name__)
                # A dead end, best effort: a reply to it is the skill flow's too; the store may be what failed.
                with telegram_language(self._chat_language(chat_id)):
                    await self._skill.answer(chat_id, reply_to_msg_id, tr(_SKILL_STORE_UNREAD))
                return True
            if skill_anchored:
                await self._skill.handle_reply(chat_id, reply_to_msg_id, text, sent_at=sent_at)
                return True
        if self._reviewer is None:
            return False
        if chat_id not in self._reviewer_chat_ids:
            if self._reviewer_anchor_or_unknown(chat_id, reply_to_msg_id):
                logger.warning(
                    "Reply to reviewer message %s dropped: chat %s is not one of the reviewer's",
                    reply_to_msg_id, chat_id,
                )
                return True
            return False
        try:
            anchored = self._reviewer.is_anchor(chat_id, reply_to_msg_id)
        except Exception as e:
            logger.warning("Reply anchor not looked up: %s", type(e).__name__)
            with telegram_language(self._chat_language(chat_id)):
                message_id = await self._notifier.send_message(chat_id, tr(_REVIEW_STORE_UNREAD))
            try:  # so a reply to the answer is the reviewer's too; the store may be what failed
                self._reviewer.anchor_answer(chat_id, message_id)
            except Exception as anchor_error:
                logger.warning("Reply-not-handled answer not anchored: %s", type(anchor_error).__name__)
            return True
        if not anchored:
            return False
        await self._reviewer.handle_reply(chat_id, reply_to_msg_id, text, sent_at=sent_at)
        return True

    def _reviewer_anchor_or_unknown(self, chat_id: str, message_id: int) -> bool:
        """Whether the message is the reviewer's, or may be: a failed lookup counts as one (fails closed)."""
        try:
            return self._reviewer.is_anchor(chat_id, message_id)
        except Exception as e:
            logger.warning("Reply anchor not looked up: %s", type(e).__name__)
            return True

    def _reviewer_anchor_or_unknown(self, chat_id: str, message_id: int) -> bool:
        """Whether the message is the reviewer's, or may be: a failed lookup counts as one (fails closed)."""
        try:
            return self._reviewer.is_anchor(chat_id, message_id)
        except Exception as e:
            logger.warning("Reply anchor not looked up: %s", type(e).__name__)
            return True

    async def handle_callback(self, action: str, ticket_id: str, chat_id: str, message_id: int) -> None:
        """Handle an inline button press. Bypasses LLM intent parsing. An `sk_` action is the skill flow's and an
        `rv_` action the reviewer's; an `rv_` action is read in the reviewer's chats only. Any other is a button of
        the staged flow's old messages, answered that it is gone."""
        if self._allowed_chat_ids is not None and chat_id not in self._allowed_chat_ids:
            return

        if action.startswith("sk_"):
            if self._skill is None:
                try:
                    with telegram_language(self._chat_language(chat_id)):
                        await self._notifier.send_message(chat_id, tr(SKILL_OFF), reply_to_message_id=message_id)
                except Exception as e:  # the class only: a Telegram error's text can hold the bot token
                    logger.warning("Skill-flow-off answer not sent: %s", type(e).__name__)
            else:
                await self._skill.handle_callback(action, ticket_id, chat_id, message_id)
            return

        if action.startswith("rv_"):
            if chat_id not in self._reviewer_chat_ids:
                return
            if self._reviewer is None:
                with telegram_language(self._chat_language(chat_id)):
                    await self._notifier.send_message(chat_id, tr(_REVIEWER_OFF), reply_to_message_id=message_id)
            else:
                await self._reviewer.handle_callback(action, ticket_id, chat_id, message_id)
            return

        with telegram_language(self._chat_language(chat_id)):
            await self._notifier.send_message(chat_id, tr(_BUTTON_GONE), reply_to_message_id=message_id)
