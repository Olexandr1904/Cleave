"""The reviewer's Telegram chat: where its lines and messages go, each one a reply anchor."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from integrations.base.notifier import Button
from orchestrator.reviewer.models import POSTABLE_STATES, Job
from orchestrator.reviewer.service import utcnow
from orchestrator.reviewer.store import ReviewerStore
from orchestrator.tg_i18n import current_language
from orchestrator.tg_live import Linked, LiveMessages, LiveRow, Press, poll_subject, pr_subject
from orchestrator.tg_translate import Translator, localize

logger = logging.getLogger(__name__)

_ANCHOR_TRIES = 3
_ANCHOR_WAIT = 0.2  # seconds between two tries of an anchor write
# The kinds of job with a message of their own (JobRunner._deliver). Jobs of different kinds stand
# on one PR at once, each message with buttons that still work: each kind's is a live message.
JOB_KINDS = ("review", "recheck", "address", "findings")


def job_subject(scope: str, number: int, kind: str) -> str:
    """The live message subject of a job's message: its kind on its PR ("acme/app#12/address")."""
    return pr_subject(scope, number) + "/" + kind


def nothing_to_press(buttons: list[Button]) -> bool:
    """Whether a job's message offers no button but Diff: nothing is left to press on it."""
    return all(button.action.startswith("rv_diff") for button in buttons)


@dataclass
class ReviewerChat:
    notifier: Any  # send_message(chat_id, text, buttons=, reply_to_message_id=) -> the Telegram message id
    chat_id: str
    store: ReviewerStore | None = None
    now: Callable[[], datetime] = utcnow
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    translator: Translator | None = None  # the model-written texts' (None: they stay as they are)
    live: LiveMessages | None = None  # the live messages' layer (None: no message is live)

    async def translations(self, texts: list[str]) -> dict[str, str]:
        """The model-written `texts` in the current Telegram language, those that were translated; {} in English,
        without a translator, or when the translation fails."""
        if self.translator is None or not texts:
            return {}
        return await self.translator.translations(texts, current_language())

    async def localize(self, text: str) -> str:
        """`text` with its model-written texts in the current language: done before a text is split into parts, so
        a mark is never cut in two."""
        return await localize(text, self.translator)

    async def send(
        self,
        text: str,
        *,
        job_id: str = "",
        scope: str = "",
        number: int = 0,
        reply_to: int | None = None,
        buttons: list[Button] | None = None,
    ) -> int:
        """Send one plain-text message and return its Telegram message id; a failed send raises. With a store,
        the message becomes a reply anchor pointing at the job, else at the PR (scope and number) or the repo
        (scope). The anchor write is tried _ANCHOR_TRIES times, _ANCHOR_WAIT apart, and never raises: the message
        is out. When it still fails, a reply to the message is not recognised: that is logged at ERROR and noted
        in the job's run."""
        message_id = await self.notifier.send_message(
            self.chat_id, text, buttons=buttons, reply_to_message_id=reply_to)
        if self.store is not None:
            await self._anchor(message_id, job_id, scope, number)
        return message_id

    async def _anchor(self, message_id: int, job_id: str, scope: str, number: int) -> None:
        for attempt in range(1, _ANCHOR_TRIES + 1):
            try:
                self.store.add_anchor(self.chat_id, message_id, job_id, self.now().isoformat(),
                                      scope=scope, number=number)
                return
            except Exception as e:
                if attempt < _ANCHOR_TRIES:
                    await self.sleep(_ANCHOR_WAIT)
                    continue
                logger.error("Reviewer message %d in chat %s (job %s) not anchored after %d tries: %s",
                             message_id, self.chat_id, job_id or "none", _ANCHOR_TRIES, type(e).__name__)
        if job_id:
            try:
                run = self.store.run(job_id)
                if run is not None:
                    run.notes.append(f"message {message_id} is not registered; replies to it are not recognised")
                    self.store.save_run(run)
            except Exception as e:
                logger.warning("Reviewer note on message %d not written: %s", message_id, type(e).__name__)

    async def card(self, job: Job, message_ids: list[int], parts: list[str],
                   buttons: list[Button] | None, short: str) -> None:
        """The job's message, every part out, becomes the live message of its kind on the PR. It
        replaces the PR's own message (a turn line) and the message of every other kind with nothing
        to press: one that waits for a press stays beside it. The layer decides that under its lock,
        so a message adopted meanwhile is judged as it is then. Once adopted, the run is marked
        live. Never raises: the message is out."""
        if self.live is None:
            return
        replaces = [pr_subject(job.scope, job.number)] + [
            job_subject(job.scope, job.number, kind) for kind in JOB_KINDS if kind != job.kind]
        if not await self.live.adopt(self.chat_id, _subject(job), message_ids, parts, buttons,
                                     owner=_owner(job), short=short, replaces=replaces,
                                     take=_takes):
            return
        try:
            run = self.store.run(job.id)
            run.live = True
            self.store.save_run(run)
        except Exception as e:
            logger.warning("Reviewer run of job %s not marked live: %s", job.id, type(e).__name__)

    async def is_live(self, job: Job) -> bool:
        """Whether the live message of the job's kind on its PR is the job's own."""
        if self.live is None:
            return False
        row = self.live.row(self.chat_id, _subject(job))
        return row is not None and row.owner == _owner(job)

    async def press(self, job: Job, label: str) -> Press | None:
        """A press's entry in the job's own live message (LiveMessages.begin). None when the job's
        message is not the live one: the press is then answered as before, all of it."""
        if self.live is None:
            return None
        return await self.live.begin(self.chat_id, _subject(job), label, owner=_owner(job))

    async def note(self, job: Job, text: Linked | str) -> bool:
        """A one-line entry in the job's own live message; whether the message shows it. False when
        the job's message is not the live one."""
        if self.live is None:
            return False
        return await self.live.note(self.chat_id, _subject(job), text, owner=_owner(job))

    async def set_buttons(self, job: Job, message_id: int, buttons: list[Button] | None) -> None:
        """The keyboard of the job's message (`message_id` its last part): through the live layer
        while it is the live one; none once a newer message took its place (it was deleted, or
        reads "Moved"); else, its subject without a row (never adopted, or the row pruned or not
        read while the message is still there), on the message itself. A failed set on the
        message raises."""
        if self.live is not None:
            row = self.live.row(self.chat_id, _subject(job))
            if row is not None:
                if row.owner == _owner(job):
                    await self.live.set_buttons(self.chat_id, _subject(job), _owner(job), buttons)
                return
        await self.notifier.set_buttons(self.chat_id, message_id, buttons)

    async def collapse(self, job: Job) -> None:
        """The job's own live message shrinks to its short text; another's stays as it is."""
        if self.live is not None:
            await self.live.collapse(self.chat_id, _subject(job), _owner(job))

    async def turn(self, scope: str, number: int, state: str, line: str, *,
                   quiet: bool = False) -> None:
        """The PR's turns changed (LiveMessages.turn): `state` goes to the PR's most recently
        touched run message or message of a job that still takes a command (_carries), and the
        PR's other messages lose theirs, so the PR shows its turns once. Without such a message
        `line` is sent as the PR's line, anchored to the repo as today. A turn that is not `quiet`
        (a turn went, others stand) and that the layer could not show, `line` never sent, is sent
        as a message: a later poll does not see it new again. Nothing without a live layer: the
        service sends the new turns' lines itself."""
        sent = False

        async def send(text: str) -> int:
            nonlocal sent
            sent = True
            return await self.send(text, scope=scope)

        if self.live is None:
            return
        subjects = _pr_subjects(scope, number)
        touched = [(row.touched_at, subject) for subject in subjects
                   if (row := self.live.row(self.chat_id, subject)) is not None
                   and self._carries(row)]
        target = max(touched)[1] if touched else pr_subject(scope, number)
        # The others first: a card adopted meanwhile carries the target's state, and a clear after
        # the turn would take it from there.
        for subject in subjects:
            if subject != target:
                await self.live.clear_turn(self.chat_id, subject)
        shown = await self.live.turn(self.chat_id, target, state, line, send, quiet=quiet)
        if not (shown or quiet or sent):
            await send(line)

    def _carries(self, row: LiveRow) -> bool:
        """Whether the row's message may carry the PR's turn: a run's message, or a job's whose
        job still takes a command. A superseded job's message moved to the bottom would offer
        buttons that no longer act; a job that cannot be read counts as such."""
        if row.family != "job":
            return row.family == "run"
        try:
            job = self.store.job(row.owner.removeprefix("job:"))
        except Exception as e:
            logger.warning("Reviewer job of %s not read: %s", row.subject, type(e).__name__)
            return False
        return job is not None and job.state in POSTABLE_STATES

    async def clear_turn(self, scope: str, number: int) -> None:
        """The PR's last line turn went: its line goes, its job and run messages lose their
        state."""
        if self.live is not None:
            for subject in _pr_subjects(scope, number):
                await self.live.clear_turn(self.chat_id, subject)

    async def close(self, scope: str, number: int, state: str) -> None:
        """The PR left the board: its line goes, each of its job messages shows `state`, loses its
        buttons for good and collapses. A run's message keeps its text and buttons (its Approve
        and Drop still act on the run) and loses its turn: none stands on a PR off the board."""
        if self.live is not None:
            for subject in _pr_subjects(scope, number):
                await self.live.close(self.chat_id, subject, state, family="job")
            await self.live.clear_turn(self.chat_id, pr_subject(scope, number))

    async def poll_line(self, scope: str, line: str) -> None:
        """A poll-failed or readiness-failed line of the repo, anchored to it: with a live layer it
        replaces the repo's last such line, so a line never repeats. It is translated first, out of
        the layer's lock (a translation can take a model turn), and the row keeps the text sent. A
        line the layer did not send is sent as without it."""
        sent = False

        async def send(text: str) -> int:
            nonlocal sent
            sent = True
            return await self.send(text, scope=scope)

        if self.live is None:
            await send(line)
            return
        line = await self.localize(line)
        if not await self.live.line(self.chat_id, poll_subject(scope), line, send) and not sent:
            await send(line)

    def moved(self, chat_id: str, owner: str, old_ids: list[int], new_ids: list[int]) -> None:
        """The job family's move handler (LiveMessages.on_move): the job's message was sent again
        as `new_ids`. Each new part becomes a reply anchor to the job and the run keeps the new
        ids, so a tap or a reply on them finds the job. Raises when the job or its run is gone, or
        the store fails: the layer then undoes the move."""
        job_id = owner.removeprefix("job:")
        run = self.store.run(job_id)
        if self.store.job(job_id) is None or run is None:
            raise LookupError(f"job {job_id} is gone")
        for message_id in new_ids:
            self.store.add_anchor(chat_id, message_id, job_id, self.now().isoformat())
        run.message_ids = list(new_ids)
        self.store.save_run(run)


def _subject(job: Job) -> str:
    return job_subject(job.scope, job.number, job.kind)


def _pr_subjects(scope: str, number: int) -> list[str]:
    """Every subject of a PR's messages: its own (a line, a run's message) and its job kinds'."""
    return [pr_subject(scope, number)] + [job_subject(scope, number, kind) for kind in JOB_KINDS]


def _owner(job: Job) -> str:
    """The owner of a job's live message."""
    return f"job:{job.id}"


def _takes(row: LiveRow) -> bool:
    """Whether a job's message takes the row over: a turn line or a run's message as the layer's
    family rule has it, another job's message only with nothing left to press."""
    return row.family != "job" or nothing_to_press(row.buttons)
