"""The skill runner's plan review step: a manual run's stop before code of a Cleave skill is held, and a reader reads
the plan before the operator gets the stop."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from config.schemas import is_cleave_skill
from orchestrator.skillflow.messages import (
    READER_FAILED,
    READER_UNREADABLE,
    review_not_made,
    review_passed,
    waiting_message,
)
from orchestrator.skillflow.models import SkillRun
from orchestrator.skillflow.planreview import REVIEW_FILE, Review, parse_review, plan_files
from orchestrator.skillflow.plugin import plugin_dir
from orchestrator.skillflow.prompts import reader_prompt
from orchestrator.skillflow.reader import run_reader

if TYPE_CHECKING:
    from orchestrator.skillflow.runner import SkillRepo


class ReviewSteps:
    """The plan review step of SkillRunner (a mixin): it uses the host's _save, _park, _defer, _notes_rel, _llm,
    _runs_dir, _secret_paths, _environ, _plugin_source and _from_deferred."""

    def _reviewable(self, repo: SkillRepo, run: SkillRun) -> bool:
        """Whether the run's stop before code is read by a reader before the operator gets it."""
        return is_cleave_skill(run.skill) and not run.unattended and repo.cfg.skill_flow.plan_review

    async def _review(self, repo: SkillRepo, run: SkillRun) -> None:
        """The plan review of the held stop, from its step on. Until the park that sends the operator its message
        the run stays in the phase review with that message held, and the author's session gets nothing."""
        notes = repo.checkout.path / self._notes_rel(repo, run)
        if run.review.get("step", "read") == "read":
            found = await self._reader(repo, run, notes)
            if isinstance(found, Review) and found.titles:
                run.review = {**run.review, "titles": list(found.titles), "text": found.text, "step": "answer"}
                self._save(run)
            else:
                held = run.review["held"]
                block = review_passed() if isinstance(found, Review) else review_not_made(found)
                # A review not made marks no plan reviewed: the same plan is read again at its next stop.
                reviewed = {"reviewed": run.review["hash"]} if isinstance(found, Review) else {}
                # On the object only: the park's one save carries the phase, the review state and the message.
                run.review = {**run.review, "held": "", "stop_sent": True, **reviewed}
                run.phase = "work"
                await self._park(run, "waiting", "", lambda r: waiting_message(r, held, notes, block), buttons=True)
                return
        raise NotImplementedError("the author's answer to the plan review's findings")

    async def _reader(self, repo: SkillRepo, run: SkillRun, notes: Path) -> Review | str:
        """The reader's review of the held stop, its answer written to the notes. A reader that fails, or whose
        answer cannot be read or kept, runs once more; then the reason none was had. A usage limit or a failing
        login defers the run (Deferred) in its review step. Outside the build slot: the reader builds nothing."""
        # The run's own copy of the repo's environment file: a run prepared before the copy existed has none.
        environment = plugin_dir(self._runs_dir, run) / "skills" / "fix-this" / "environment.md"
        found_env = environment.is_file()
        prompt = reader_prompt(run, notes_rel=self._notes_rel(repo, run), files=plan_files(notes, run.skill),
                               base_branch=repo.checkout.base_branch, environment=environment if found_env else None,
                               stop=run.review["held"])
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
            found = parse_review(outcome.text) if outcome.kind == "ok" else None
            reason = READER_UNREADABLE if outcome.kind == "ok" else READER_FAILED
            if found is not None:
                run.deferrals = 0
                self._from_deferred = False     # as after an ok turn: a new deferral in this job is told
                try:
                    (notes / REVIEW_FILE).write_text(found.text, encoding="utf-8")
                    return found
                except OSError:
                    reason = READER_FAILED
            run.review = {**run.review, "attempts": run.review.get("attempts", 0) + 1}
            self._save(run)
            if run.review["attempts"] >= 2:
                return reason
