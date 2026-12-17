"""The skill runner's publish steps: the session commits the change and writes the PR description, the commit is
checked, Cleave's gates run on it (a failing one runs on the base too, and goes back to the session unless the base
fails it the same way), and the commit they passed is pushed and opened as a PR ready for review, with the tracker
writes."""
from __future__ import annotations

import logging
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from orchestrator.pr_writes import pr_title, tracker_writes_for_pr
from orchestrator.quality_gates import GateResult
from orchestrator.skillflow.checkout import CheckoutError
from orchestrator.skillflow.gates import (
    INHERITED_LISTED,
    BaseNotRun,
    BaseRun,
    BaseRuns,
    OnBase,
    base_run,
    failing,
    gate_commands,
    inherited_record,
    on_base,
    run_gate,
    run_gates,
    unfinished,
    worth_comparing,
)
from orchestrator.skillflow.messages import pr_message, relay
from orchestrator.skillflow.models import PUBLISH_PHASES, SkillRun
from orchestrator.skillflow.prompts import CUT_PREFIX, DESCRIPTION_FILE, commit_prompt, fix_prompt
from orchestrator.skillflow.steps import Stop, session_failed
from orchestrator.tg_i18n import tr

if TYPE_CHECKING:
    from orchestrator.skillflow.runner import SkillRepo

logger = logging.getLogger(__name__)

DESCRIPTION_LIMIT = 60000           # characters of the PR body (GitHub takes 65536)
DESCRIPTION_KEPT = 2000             # description characters the record of failing-on-the-base gates never takes
_RECORD_HEADING = "## Gates that fail on the base too"
_FENCE_CLOSE = "\n```"
# How many times the push step gates a branch again that moved since its gates before it stops the run: a gate that
# commits on every run would otherwise gate for ever. Two: one move by hand and one by a gate are both gated.
MAX_REGATES = 2
_GATE_TAIL = 600                    # characters of a failing gate's output in the stop message
_FORGE_REASON = 300
FORGE_ERRORS = (RuntimeError, httpx.HTTPError)    # what the GitHub adapter raises when a request fails


def _gate_detail(failures: list[GateResult]) -> str:
    """Each failing gate's command, exit code and the end of its output, for the stop message."""
    return "\n\n".join(f"{f.name}: `{f.command}` exited {f.exit_code}\n{f.output_tail.rstrip()[-_GATE_TAIL:]}"
                       for f in failures)


def _inherited_section(inherited: list[dict], room: int) -> str:
    """The PR's record of the gates that failed as they fail on the base (SkillRun.inherited), in at most `room`
    characters; "" when none did. Each gate is named, never its command (which may hold a secret), and lists its first
    INHERITED_LISTED findings, fewer when they do not fit (each one whole), then how many more it has (its `count`: a
    record keeps only the findings it lists)."""
    if not inherited:
        return ""
    for listed in range(INHERITED_LISTED, -1, -1):
        parts = [_RECORD_HEADING,
                 ("Cleave's gates below failed on this change with only findings the base already has: the change "
                  "does not add them, and leaves them as they are.")]
        for record in inherited:
            shown = record["findings"][:listed]
            more = record.get("count", len(record["findings"])) - len(shown)
            parts.append(f"`{record['gate']}` on the base {record['base']}:")
            parts += ["\n".join(f"    {finding}" for finding in shown)] if shown else []
            parts += [f"… and {more} more"] if more > 0 else []
        if len(section := "\n\n".join(parts)) <= room:
            return section
    return section[:room].rpartition("\n")[0].rstrip()   # too many gates for the room even with no finding: whole lines


def _open_fence(text: str) -> bool:
    """Whether `text` ends inside a ``` code block: it holds an odd number of lines that start with ```."""
    return sum(line.startswith("```") for line in text.split("\n")) % 2 == 1


def _record_key(inherited: list[dict]) -> list[tuple[str, str]]:
    """What tells two records of gates that fail on the base apart: their gates and the digests of all their findings,
    not the base commit nor the findings they list."""
    return [(record["gate"], record.get("digest", "")) for record in inherited]


class PublishSteps:
    """The commit, gates and push steps of SkillRunner (a mixin): it uses the host's _turn, _save, _park, _emit,
    _env, _worktree, _notes_rel, _base, _base_gone, _check_base, _slot, _from_deferred, _tracker_for and
    _stamp."""

    async def _publish(self, repo: SkillRepo, run: SkillRun) -> None:
        """The commit, gates and push steps, from run.phase on. A step that passes moves the run to the next and
        saves it; one that does not stops the run (Stop, Deferred) in the step Approve continues it from. Any
        other phase, work among them (it is _work's), fails the run: nothing falls through to the push."""
        if run.phase not in PUBLISH_PHASES:
            raise ValueError(f"unknown phase {run.phase!r}")
        # Before any turn: a base gone from the forge, or one stored before Cleave checked base names (it goes into
        # the gate commands), stops the step.
        await self._check_base(repo, run)
        if run.phase == "commit":
            await self._commit(repo, run)
        elif run.phase == "gates":
            await self._gates_again(repo, run)
        passed = await self._gates(repo, run) if run.phase == "gates" else None
        await self._push(repo, run, passed)

    async def _commit(self, repo: SkillRepo, run: SkillRun) -> None:
        """The session commits the change and writes the PR description; once that passes the commit check, the
        gates start with all their rounds."""
        text = await self._publish_turn(repo, run, commit_prompt(self._description_path(repo, run)))
        await self._check_commit(repo, run, text)
        run.phase, run.gate_round = "gates", 0

    async def _gates_again(self, repo: SkillRepo, run: SkillRun) -> None:
        """The gates step of a run taken up again. The tree is checked first: a fix turn that did not end ok, or a
        hand, may have changed it since. Approve gives gates that still failed their rounds again."""
        if run.id not in self._from_deferred:
            run.gate_round = 0
        await self._check_commit(repo, run, "")

    async def _gates(self, repo: SkillRepo, run: SkillRun) -> list[GateResult]:
        """Cleave's gates on the checked tree. A failing gate goes back to the session, at most gate_rounds times,
        and its fix is checked and gated again; then the run goes on to the push with the commit they passed: the
        head read before they ran, so a commit made while they ran is gated again by the push step. A gate that
        fails as it fails on the base (_on_base) does not go back: the run records it for its PR."""
        if run.state != "gates":    # a re-gate of the push step finds the run in its gates already
            run.state_at = self._stamp()
        run.state = "gates"
        self._save(run)
        self._emit(run)
        base_runs = BaseRuns()      # this step's runs on the base: its rounds reuse them, and they end with it
        while True:
            judged = await self._head(repo, run)
            results = await self._run_gates(repo, run)
            bases = await self._on_base(repo, run, failing(results), base_runs)
            if not (failures := failing(results, bases)):
                break
            if run.gate_round >= repo.cfg.skill_flow.gate_rounds:
                names = ", ".join(f.name for f in failures)
                raise Stop(f"gates still failing after {run.gate_round} rounds: {names}",
                           repo.checkout.redact(_gate_detail(failures)))
            run.gate_round += 1
            prompt = fix_prompt(failures, self._description_path(repo, run), bases)
            text = await self._publish_turn(repo, run, prompt)
            await self._check_commit(repo, run, text)
        run.inherited = inherited_record(results, bases, repo.checkout.redact)
        run.gated_sha = judged
        run.phase = "push"
        self._save(run)
        return results

    async def _run_gates(self, repo: SkillRepo, run: SkillRun) -> list[GateResult]:
        """The gates once, in the slot, with the session's own environment: no token reaches a gate command."""
        env, worktree = await self._env(repo), self._worktree(repo, run)
        try:
            changed = await repo.checkout.changed_files(worktree, self._base(repo, run))
        except CheckoutError as e:
            raise Stop(f"changed files not read: {e}") from None
        async with self._slot:
            return await run_gates(worktree, gate_commands(repo.cfg, self._base(repo, run)), env,
                                   changed_files=changed)

    async def _on_base(self, repo: SkillRepo, run: SkillRun, failures: list[GateResult],
                       base_runs: BaseRuns) -> dict[str, OnBase]:
        """Each failing gate's command, run on the base too (by gate name), with base_aware_gates on: on the commit
        the branch left the run's own base at (_base), in a worktree of its own, with the gates' environment and in
        the slot, once per gates step, repo, base commit and command (`base_runs`). Only a gate worth it
        (worth_comparing): not the fake-tests check, which has no command, a gate that did not finish, or one whose
        output names no finding Cleave reads. A base that cannot be checked leaves its gate out: it fails as it is."""
        if not repo.cfg.skill_flow.base_aware_gates:
            return {}
        worktree = self._worktree(repo, run)
        if not (commands := [f for f in failures if worth_comparing(f, worktree)]):
            return {}
        env = await self._env(repo)
        try:
            sha = await repo.checkout.merge_base(worktree, self._base(repo, run))
        except CheckoutError as e:
            logger.warning("%s: the gates' base not read: %s", run.ticket_id, e)
            return {}
        bases = {}
        for gate in commands:
            make = partial(self._run_on_base, repo, sha, gate.name, gate.command, env)
            try:
                base = await base_runs.get((repo.scope, sha, gate.command), make)
            except BaseNotRun as e:
                logger.warning("%s: gate %s not run on the base %s: %s", run.ticket_id, gate.name, sha, e)
                continue
            bases[gate.name] = on_base(gate, worktree, sha, base)
        return bases

    async def _run_on_base(self, repo: SkillRepo, sha: str, name: str, command: str,
                           env: dict[str, str]) -> BaseRun:
        """The gate's command in a worktree of the base commit `sha`; only the command holds the slot. BaseNotRun
        when it could not be checked there: no worktree, or a command that did not finish (unfinished)."""
        try:
            async with repo.checkout.base_worktree(sha, repo.cfg.skill_flow.required_files) as path:
                async with self._slot:
                    result = await run_gate(path, name, command, env)
                if why := unfinished(result):
                    raise BaseNotRun(why)
                return base_run(result, path)
        except CheckoutError as e:
            raise BaseNotRun(str(e)) from None

    async def _push(self, repo: SkillRepo, run: SkillRun, passed: list[GateResult] | None) -> None:
        """Push the commit the gates passed, then take the branch's open PR or open one; the run ends as pr_open, a
        run released once its tracker writes are made. The commit is checked first, and a branch that
        moved since its gates (a hand, between a stop and Approve, or a gate that commits) is gated again before
        anything is pushed, at most MAX_REGATES times."""
        regated = 0
        while True:
            await self._check_commit(repo, run, "")
            if await self._head(repo, run) == run.gated_sha:
                break
            if regated == MAX_REGATES:
                raise Stop(f"the branch kept moving: it moved each of the {MAX_REGATES} times its gates ran again")
            regated += 1
            # Back in the gates step: a stop in them is a stop there, and Approve gives their rounds again.
            run.phase = "gates"
            self._save(run)
            passed = await self._gates(repo, run)
        # Saved before git runs: a push that raises, or is cut by a restart, may have landed, and the branch it
        # put on the forge is still this run's own.
        run.push_branch = run.branch
        self._save(run)
        try:
            await repo.checkout.push(run.branch, run.gated_sha, self._base(repo, run))
        except CheckoutError as e:
            raise Stop(f"push failed: {e}") from None
        # Saved at once: whatever ends the run from here (a PR not opened, an internal error that parks the stored
        # row), a Drop must not tell the operator nothing was pushed.
        run.pushed = True
        self._save(run)
        # After the push, never instead of it: a PR open for the branch since an earlier try shows this commit too.
        if (found := await repo.vcs.find_pr_by_branch(run.branch)) is None:
            number, url, opened = await self._open_pr(repo, run)
            found = (number, url)
            if opened:
                # Its body holds the record. A restart between the PR's making and the save below posts the record
                # again, as a comment: accepted.
                run.pr_record = {"pr": number, "sha": run.gated_sha, "inherited": run.inherited}
            # A PR found after a failed open may hold the record in its body already (its POST landed, the answer was
            # lost), but find_pr_by_branch gives no body to tell: it gets the record as a comment too, which may then
            # show twice. Accepted, rather than one more forge call.
        run.pr_number, run.pr_url = found
        self._save(run)  # the PR stands: kept even when its message cannot be built
        await self._post_inherited(repo, run)
        # Only a run whose gates passed, but for those that fail as they fail on the base (run.inherited), reaches
        # this step. On a retry their results are gone with the job that ran them: the configured gates stand for
        # them, each as passed, and pr_message names those of run.inherited as failing as on the base.
        commands = gate_commands(repo.cfg, self._base(repo, run))
        gates = passed if passed is not None else [GateResult(name, command, 0, True, "")
                                                    for name, command in commands.items()]
        tracker, cut = await self._tracker_writes(repo, run)
        # Nothing keeps the worktree once the PR stands: the sweep removes it.
        run.released = True
        # Writes left to the operator make it no live message: the reviewer's first message for the
        # PR would delete their only notice.
        await self._park(run, "pr_open", "", lambda r: pr_message(r, gates, tracker=tracker, cut=cut,
                                                                  reviewed=repo.reviewed),
                         live=not (tracker or cut))

    async def _tracker_writes(self, repo: SkillRepo, run: SkillRun) -> tuple[list[str] | None, bool]:
        """A run's tracker writes for its PR, made once: pr_message's `tracker` lines and `cut`. They are
        marked tried, and saved, before they start: a push step that finds them tried (Approve after a restart cut the
        step once they had started) makes none, since whether they landed is not known. A project with no tracker
        has none to make, whatever was tried."""
        if (tracker := self._tracker_for(repo.project_id)) is None:
            return None, False
        if run.tracker_tried:
            return [tr("the writes were cut by a restart; check the ticket")], True
        run.tracker_tried = True
        self._save(run)
        return await tracker_writes_for_pr(tracker, repo.cfg, run.ticket_id, run.pr_url), False

    async def _post_inherited(self, repo: SkillRepo, run: SkillRun) -> None:
        """Keep the record of the gates that fail on the base too up to date on a PR the run did not open with it, in
        a comment (a merge request note on GitLab): the gated commit's record when the PR's last one (pr_record) is
        another, or, when the PR has a record of an earlier commit and this one has none, that the gates all pass.
        Once per gated commit: pr_record is saved before the comment is made, so neither a retry nor a restart posts
        it twice. A comment the forge refuses leaves it to the PR message, and the daemon's log says so."""
        # A record another PR got (one closed since, the branch's open PR another) is none for this one.
        posted = run.pr_record if run.pr_record.get("pr") == run.pr_number else {}
        if posted.get("sha") == run.gated_sha:
            return
        if run.inherited and _record_key(run.inherited) != _record_key(posted.get("inherited", [])):
            body = _inherited_section(run.inherited, DESCRIPTION_LIMIT)
        elif not run.inherited and posted.get("inherited"):
            body = (f"{_RECORD_HEADING}\n\nCleave's gates all pass on `{run.gated_sha[:7]}`: the earlier note on gates "
                    "that fail on the base no longer applies.")
        else:
            body = ""       # the PR's record, or its lack of one, holds for this commit too
        run.pr_record = {"pr": run.pr_number, "sha": run.gated_sha, "inherited": run.inherited}
        self._save(run)
        if not body:
            return
        try:
            await repo.vcs.comment_on_pr(run.pr_number, repo.checkout.redact(body))
        except FORGE_ERRORS as e:
            # Redacted before it is cut, so a token straddling the cut cannot leak in part.
            text = " ".join(repo.checkout.redact(str(e)).split())[:_FORGE_REASON]
            logger.warning("%s: the record of the gates that fail on the base too not posted on PR #%d: %s",
                           run.ticket_id, run.pr_number, text)

    async def _open_pr(self, repo: SkillRepo, run: SkillRun) -> tuple[int, str, bool]:
        """(number, url, opened): `opened` when the PR was made with this body, not found after a failed open."""
        title = pr_title(run.ticket_id, run.summary)
        base = self._base(repo, run)
        # First, and the record below leaves it room, so no cut drops it; only a run of a repo with base rules has a
        # reason to give.
        note = f"Base branch: `{base}` ({run.facts['base_reason']})\n\n" if run.facts.get("base_reason") else ""
        # The record of the gates that fail on the base too goes last, capped so that it leaves the note and
        # DESCRIPTION_KEPT characters of the description their room; the description is cut to what is left.
        room = DESCRIPTION_LIMIT - len(note) - DESCRIPTION_KEPT - len("\n\n")
        if inherited := repo.checkout.redact(_inherited_section(run.inherited, room)):
            inherited = "\n\n" + inherited
        text = repo.checkout.redact(note + self._description(repo, run))[:DESCRIPTION_LIMIT - len(inherited)]
        # A description cut inside a code block (or left open by its writer) would show what follows as code: the
        # block is closed first, within the room.
        if _open_fence(text):
            text = text[:DESCRIPTION_LIMIT - len(inherited) - len(_FENCE_CLOSE)]
            text += _FENCE_CLOSE if _open_fence(text) else ""
        body = text + inherited
        try:
            # Ready for review, and with no draft argument: GitLab's open_pr has none.
            number, url = await repo.vcs.open_pr(title, body, run.branch, base)
            return number, url, True
        except FORGE_ERRORS as e:
            # The PR may stand all the same (an answer lost to a timeout, its retry told "already exists"), and
            # the first find_pr_by_branch answers None also when its own request failed.
            if (found := await repo.vcs.find_pr_by_branch(run.branch)) is not None:
                return *found, False
            # Redacted before it is cut, so a token straddling the cut cannot leak in part.
            text = " ".join(repo.checkout.redact(str(e)).split())[:_FORGE_REASON]
            raise Stop(f"pull request not opened: {text}") from None

    async def _publish_turn(self, repo: SkillRepo, run: SkillRun, prompt: str) -> str:
        """A commit or fix turn of the session, which holds the change: its final text. After a turn that did not
        end ok the prompt says it may repeat one."""
        outcome = await self._turn(repo, run, CUT_PREFIX + prompt if run.cut else prompt, resume=True)
        if outcome.kind == "failed":
            raise session_failed(repo.checkout, outcome)
        return outcome.text

    async def _check_commit(self, repo: SkillRepo, run: SkillRun, text: str) -> None:
        """The commit check. A problem stops the run in the commit step with the session's answer, `text`: Approve
        asks for the commit again."""
        branch, problem = await self._commit_problem(repo, run)
        if problem:
            run.phase = "commit"
            raise Stop(f"commit check failed: {problem}", relay(text, run.ticket_id))
        run.branch = branch
        self._save(run)  # the gates and the push go by it

    async def _commit_problem(self, repo: SkillRepo, run: SkillRun) -> tuple[str, str]:
        """(branch, problem): the change on a branch Cleave may push (none already on the forge but the one this
        run's last push went to), everything committed and past the base, and the PR description written; the
        problem is "" when there is none."""
        base = self._base(repo, run)
        try:
            if gone := await self._base_gone(repo, run):
                return "", gone
            worktree = self._worktree(repo, run)
            branch, problem = await repo.checkout.commit_state(worktree, base)
            # A branch already on the forge is someone else's (a colleague's that carries the key, a release
            # branch): the push would fast-forward it under the operator's account. Only the branch this run's own
            # push may have put there is its own, landed or not as far as Cleave knows.
            own = branch == run.push_branch
            foreign = bool(branch) and not own and await repo.checkout.on_forge(branch)
            # A worktree made from the checkout, which stays on the default branch, is not built on the run's own
            # base (base_sha: origin/<base> at the prepare).
            sha = run.facts.get("base_sha")
            off_base = await repo.checkout.base_problem(worktree, base, sha) if sha else ""
        except CheckoutError as e:
            return "", str(e)
        # Neither a base (the default branch or the run's own) nor the staged flow's own branch: a push there would
        # land on someone else's work.
        if branch and branch in (repo.checkout.base_branch, base, run.facts.get("staged_branch")):
            return branch, f"the change is on {branch}, which Cleave never pushes"
        if foreign:
            return branch, f"the change is on {branch}, which is already on the forge and is not this run's"
        if problem:
            return branch, problem
        if off_base:
            return branch, off_base
        if self._description_path(repo, run).is_symlink():
            return branch, "the PR description file is a symlink"
        if not self._description(repo, run).strip():
            return branch, "the PR description file is missing"
        return branch, ""

    def _description(self, repo: SkillRepo, run: SkillRun) -> str:
        """The PR description the session wrote in the main checkout; "" when there is none. A symlink is never
        read: it can lead to any file the daemon can read, and the text is published."""
        path = self._description_path(repo, run)
        if path.is_symlink():
            return ""
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def _description_path(self, repo: SkillRepo, run: SkillRun) -> Path:
        return repo.checkout.path / self._notes_rel(repo, run) / DESCRIPTION_FILE

    async def _head(self, repo: SkillRepo, run: SkillRun) -> str:
        try:
            return await repo.checkout.head(self._worktree(repo, run))
        except CheckoutError as e:
            raise Stop(f"commit not read: {e}") from None
