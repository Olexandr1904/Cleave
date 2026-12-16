"""The skill runner's plan review step: a manual run's stop before code of a Cleave skill is held, a reader reads the
plan, and its findings go to the plan's author once; then the operator gets the stop with the findings and the
author's answers."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from config.schemas import is_cleave_skill
from orchestrator.skillflow.messages import (
    READER_FAILED,
    READER_NOT_KEPT,
    READER_UNREADABLE,
    review_findings,
    review_not_made,
    review_passed,
    waiting_message,
)
from orchestrator.skillflow.models import SkillRun
from orchestrator.skillflow.planreview import (
    PLAN_FILES,
    REVIEW_FILE,
    Review,
    parse_review,
    plan_files,
    plan_hash,
    split_answer,
)
from orchestrator.skillflow.plugin import plugin_dir
from orchestrator.skillflow.prompts import CUT_PREFIX, reader_prompt, review_answer_prompt
from orchestrator.skillflow.reader import run_reader
from orchestrator.skillflow.steps import session_failed

if TYPE_CHECKING:
    from orchestrator.skillflow.runner import SkillRepo

logger = logging.getLogger(__name__)


class ReviewSteps:
    """The plan review step of SkillRunner (a mixin): it uses the host's _turn, _read_turn, _save, _park, _defer,
    _notes_rel, _base, _check_base, _llm, _runs_dir, _secret_paths, _environ, _plugin_source and _from_deferred."""

    def _reviewable(self, repo: SkillRepo, run: SkillRun) -> bool:
        """Whether the run's stop before code is read by a reader before the operator gets it."""
        return is_cleave_skill(run.skill) and not run.unattended and repo.cfg.skill_flow.plan_review

    async def _review(self, repo: SkillRepo, run: SkillRun) -> None:
        """The plan review of the held stop, from its step on: the reader, the author's answer to its findings, and
        that answer read as the turn's end. Until the park that sends the operator its message the run stays in the
        phase review with that message held, and the author's session gets nothing but the findings."""
        notes = repo.checkout.path / self._notes_rel(repo, run)
        await self._check_base(repo, run)    # before the reader's prompt names the base, and before any turn
        if run.review.get("step", "read") == "read":
            found = await self._reader(repo, run, notes)
            if isinstance(found, Review) and found.titles:
                run.review = {**run.review, "titles": list(found.titles), "text": found.text, "step": "answer"}
                self._save(run)
            else:
                held = run.review["held"]
                block = review_passed() if isinstance(found, Review) else review_not_made(*found)
                # A review not made marks no plan reviewed: the same plan is read again at its next stop.
                reviewed = {"reviewed": run.review["hash"]} if isinstance(found, Review) else {}
                # On the object only: the park's one save carries the phase, the review state and the message.
                run.review = {**run.review, "held": "", "stop_sent": True, **reviewed}
                # The deferrals in a row count from naught again: a reader's limit and the author's next one are not
                # in a row.
                run.phase, run.deferrals = "work", 0
                await self._park(run, "waiting", "", lambda r: waiting_message(r, held, notes, block), buttons=True)
                return
        if run.review["step"] == "answer":
            await self._answer(repo, run)
        # No session call from here on: a failure or a restart while the answer is read reads the stored one again.
        answers, message = split_answer(run.review["answer"])
        block = review_findings(run.review["titles"], answers, notes / REVIEW_FILE)
        await self._read_turn(repo, run, message, review=block)

    async def _answer(self, repo: SkillRepo, run: SkillRun) -> None:
        """The author's answer to the reader's findings: one turn of its session, resumed, in the build slot. A
        failed turn stops the run in this step; the answer is kept, still in the phase review, before it is read."""
        prompt = review_answer_prompt(run.review["text"], self._notes_rel(repo, run), PLAN_FILES[run.skill])
        outcome = await self._turn(repo, run, CUT_PREFIX + prompt if run.cut else prompt, resume=True)
        if outcome.kind == "failed":
            raise session_failed(repo.checkout, outcome)
        # A restart before this save repeats the turn: the author answers the same findings again, which is harmless.
        run.review = {**run.review, "answer": outcome.text, "step": "relay"}
        self._save(run)

    def _review_relayed(self, run: SkillRun, notes: Path, phase: str) -> None:
        """The review's end once the author's answer is read, on the run object only: the park that follows saves it
        with the operator's message, in one save. The plan as the author left it counts as reviewed."""
        run.review = {**run.review, "held": "", "answer": "", "stop_sent": True,
                      "reviewed": plan_hash(notes, run.skill)}
        run.phase, run.deferrals = phase, 0

    async def _reader(self, repo: SkillRepo, run: SkillRun, notes: Path) -> Review | tuple[str, Path | None]:
        """The reader's review of the held stop, its answer written to the notes. A reader that fails, or whose
        answer cannot be read or kept, runs once more; then the reason none was had, with the file that keeps a last
        answer that could not be read (None when there is none). Each failed reader leaves a warning in the log. A
        usage limit or a failing login defers the run (Deferred) in its review step. Outside the build slot: the
        reader builds nothing."""
        # The run's own copy of the repo's environment file: a run prepared before the copy existed has none.
        environment = plugin_dir(self._runs_dir, run) / "skills" / "fix-this" / "environment.md"
        try:
            found_env = environment.is_file()
        except OSError as e:
            # is_file raises, rather than answering False, when a directory on the path cannot be searched: the
            # reader goes without the file rather than the run without its held plan.
            self._warn(run, "the run's environment file not checked for the reader: %s", type(e).__name__)
            found_env = False
        prompt = reader_prompt(run, notes_rel=self._notes_rel(repo, run), files=plan_files(notes, run.skill),
                               base_branch=self._base(repo, run), environment=environment if found_env else None,
                               stop=run.review["held"], default_branch=repo.checkout.base_branch)
        while True:
            # Saved before the session starts: each reader has its own stream file, a restart's next one too.
            run.review = {**run.review, "readers": run.review.get("readers", 0) + 1}
            self._save(run)
            outcome = await run_reader(
                self._llm, checkout_dir=repo.checkout.path, session_dir=self._runs_dir / run.id / "reader",
                prompt=prompt, model=run.model, effort=repo.cfg.skill_flow.effort, secret_paths=self._secret_paths,
                environ=self._environ, plugin_source=self._plugin_source,
                add_dirs=[environment.parent] if found_env else [], number=run.review["readers"],
            )
            run.reader_cost_usd += outcome.cost_usd
            run.cost_usd = run.session_cost_usd + run.reader_cost_usd
            run.turns += outcome.turns
            run.tokens_in += outcome.tokens_in
            run.tokens_out += outcome.tokens_out
            if outcome.kind in ("quota", "login"):
                await self._defer(run, outcome)
            number = run.review["readers"]
            found = parse_review(outcome.text) if outcome.kind == "ok" else None
            if outcome.kind != "ok":
                reason = READER_FAILED
                self._warn(run, "reader %d failed: %s", number, outcome.error)
            elif found is None:
                reason = READER_UNREADABLE
                self._warn(run, "reader %d's answer cannot be read: %s", number, " ".join(outcome.text.split())[:300])
            else:
                run.deferrals = 0
                self._from_deferred.discard(run.id)     # as after an ok turn: a new deferral in this job is told
                try:
                    (notes / REVIEW_FILE).write_text(found.text, encoding="utf-8")
                    return found
                except OSError as e:
                    reason = READER_NOT_KEPT
                    self._warn(run, "reader %d's answer not written to %s: %s", number, REVIEW_FILE, e)
            run.review = {**run.review, "attempts": run.review.get("attempts", 0) + 1}
            self._save(run)
            if run.review["attempts"] >= 2:
                kept = self._keep_unreadable(run, notes, number, outcome.text) if reason == READER_UNREADABLE else None
                return reason, kept

    def _keep_unreadable(self, run: SkillRun, notes: Path, number: int, answer: str) -> Path | None:
        """The last reader's answer that could not be read, kept where the operator looks; None when it cannot be."""
        try:
            (notes / REVIEW_FILE).write_text(answer, encoding="utf-8")
        except OSError as e:
            self._warn(run, "reader %d's answer not written to %s: %s", number, REVIEW_FILE, e)
            return None
        return notes / REVIEW_FILE

    def _warn(self, run: SkillRun, what: str, *args) -> None:
        # The daemon's log only: it stays on the host, so it may hold the error's text and paths.
        logger.warning("Skill run %s (%s %s): " + what, run.id, run.scope, run.ticket_id, *args)
