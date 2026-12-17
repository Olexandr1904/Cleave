"""Cleave's own gates for the skill flow: the repo's test, lint and build commands, run in the ticket's worktree
after the session committed and judged by exit code, and the source-reading test check on the changed files. A
command that fails runs on the base too (publish.py), and the findings of the two runs are compared here: a failure
the base already has is not the change's."""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from config.schemas import RepoConfig
from orchestrator.fake_test_detector import detect_source_reading_tests
from orchestrator.quality_gates import GateResult
from orchestrator.reviewer.commands import run_command

GATE_TIMEOUT = 3600.0
_ORDER = ("test", "lint", "build")
_OUTPUT_TAIL = 4000
_TIMEOUT_EXIT = 124   # as timeout(1) and the staged flow's gates report it
FAKE_TESTS = "fake-tests"   # the gate name of the source-reading test check
_FAKE_TESTS_COMMAND = "Cleave's source-reading test check"
_FAKE_TESTS_HEADER = "These tests read source files as text instead of testing behaviour:"
INHERITED_LISTED = 30   # findings the base already has, listed per gate in the PR's record and in the fix prompt
# What a failing command's output names, as (path, message, rule): detekt's findings, the Kotlin compiler's errors
# and Gradle's failed tests. A rule of "" is the line's own.
_FAILED_TEST = re.compile(r"^(?P<path>[\w.$]+) > (?P<message>.+) FAILED$", re.MULTILINE)
_FINDINGS = (
    (re.compile(r"^(?P<path>[^:\n]+):\d+:\d+: (?P<message>.+) \[(?P<rule>[\w.-]+)\]$", re.MULTILINE), ""),
    (re.compile(r"^e: file://(?P<path>[^:\n]+):\d+:\d+ (?P<message>.+)$", re.MULTILINE), "compiler error"),
    (_FAILED_TEST, "test failed"),
)
# A failed Gradle task is a finding too, so a task the base does not fail is new; but an output whose only findings
# are failed tasks counts as not read: one task failing for two different reasons would look the same.
_TASK = re.compile(r"^Execution failed for task '(?P<path>[^'\n]+)'\.$", re.MULTILINE)
_TASK_RULE = "Gradle task"
# Every other line of a failing command's output must be printed by the base too for the gate to be inherited
# (unparsed, on_base), as often, with the worktree's path and every run of digits read as placeholders (a line number,
# a count, a test executor's number). A tool's way of saying what failed is not guessed: a warning that fails the build
# through the tool's own config, a file spotless lists, a task's cause are all lines like any other. A false "not
# inherited" costs the session a round; a false "inherited" publishes a regression. Left out is only the noise below,
# lines that vary with the run's state rather than with the code: Gradle's lines of tasks that did not fail (alone, or
# UP-TO-DATE, FROM-CACHE, NO-SOURCE, SKIPPED; a `> Task :x FAILED` line is compared), its summaries (`BUILD FAILED in
# 1m 12s`, `BUILD SUCCESSFUL in 3s`, `FAILURE: Build failed with an exception.`, `FAILURE: Build completed with 2
# failures.`, `14 actionable tasks: 2 executed, 12 up-to-date`), the daemon's and the configuration cache's status
# lines, and downloads. Nothing else.
_NOISE = re.compile(
    r"^(?:> Task \S+(?: (?:UP-TO-DATE|FROM-CACHE|NO-SOURCE|SKIPPED))?"
    r"|BUILD (?:FAILED|SUCCESSFUL) in .+"
    r"|FAILURE: Build (?:failed with an exception|completed with \d+ failures?)\."
    r"|\d+ actionable tasks?: .+"
    r"|Starting a Gradle Daemon.*"
    r"|Reusing configuration cache\."
    r"|Configuration cache entry .+"
    r"|Calculating task graph.*"
    r"|Download https?://.+)$")
_NUMBER = re.compile(r"\d+")
# A failure that keeps the command from checking all it would, so that what the change breaks may not show on either
# side: a compile failure (a Kotlin `e:` error, a javac `error:`, a failed compile task) hides what depends on the code
# that did not compile, a Gradle build stops at its first failed task unless its command has --continue, and a chained
# command (`a && b`, `a || b`) or one that turns errexit on (`set -e`, `set -euo pipefail`, `set -o errexit`, `bash
# -e`) stops at its first failing step, whatever it runs. Tests that failed without naming themselves (quiet test
# logging: "There were failing tests" and no `> … FAILED` line) cannot tell a new failing test from the base's. Such a
# gate is never inherited (_hides_failures). Inside a script Cleave cannot see: one that stops at its first failing
# step hides the rest the same way.
_COMPILE_FAILURE = re.compile(r"^(?:e: |(?:\S+\.java:\d+: )?error: |Execution failed for task '[^'\n]*:compile\w*'\.$"
                              r"|> Task \S*:compile\w* FAILED$)", re.MULTILINE)
_GRADLE = re.compile(r"^(?:> Task :|FAILURE: |BUILD FAILED\b|Execution failed for task ')", re.MULTILINE)
_CONTINUE = re.compile(r"(?<!\S)--continue(?!\S)")
_CHAIN = re.compile(r"&&|\|\|")
# At the command's start or after a separator, so that `-Pset-env=1` or `-Pbash-e=1` is no errexit.
_ERREXIT = re.compile(r"(?<![^\s;&|('\"/])(?:set(?:\s+-[a-zA-Z]+)*?\s+-[a-zA-Z]*e[a-zA-Z]*|set\s+-o\s+errexit"
                      r"|(?:ba|da|k|z)?sh(?:\s+--?[\w-]+)*?\s+-[a-zA-Z]*e[a-zA-Z]*)(?![^\s;&|)'\"])")
_QUIET_TESTS = re.compile(r"There were failing tests")
_WORKTREE = "<worktree>"    # the worktree's path in a failure line, so that the head's and the base's compare


@dataclass(frozen=True, order=True)
class Finding:
    """One failure a gate's output names, its path relative to the worktree (or a test's class, a Gradle task).
    No line or column: a finding the change only moved is still the base's."""
    path: str
    message: str
    rule: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message} [{self.rule}]"


@dataclass(frozen=True)
class BaseRun:
    """A gate command's run on a base commit (base_run): whether it passed, the findings its output names, and its
    other lines that look like a failure (unparsed)."""
    passed: bool
    findings: Counter[Finding]
    unparsed: Counter[str] = field(default_factory=Counter)


@dataclass(frozen=True)
class OnBase:
    """A failing gate's command, run on the base commit `sha` too: whether it `passed` there and, when every failure
    of the head's was accounted for (`compared`, on_base), the head's findings the base does not have (`new`) and
    those it has (`known`). A gate the base fails with every one of the head's findings is `inherited`: not the
    change's."""
    sha: str
    passed: bool
    compared: bool = False
    new: tuple[Finding, ...] = ()
    known: tuple[Finding, ...] = ()

    @property
    def inherited(self) -> bool:
        return not self.passed and self.compared and not self.new


class BaseNotRun(Exception):
    """A gate's command could not run on the base: its gate is judged as if the base had not been tried."""


class BaseRuns:
    """The base runs of one gates step of a run, by (repo, base commit, command): each made once, and its outcome
    reused by the step's later rounds, a run that could not be made (BaseNotRun) as well. The step makes its own and
    drops it when it ends: a result is never shared with another step or another run, so a flaky base's is not kept,
    and nothing grows for the daemon's life."""

    def __init__(self) -> None:
        self._done: dict[tuple[str, str, str], BaseRun | BaseNotRun] = {}

    async def get(self, key: tuple[str, str, str], make: Callable[[], Awaitable[BaseRun]]) -> BaseRun:
        """`key`'s run, made by `make` the first time; BaseNotRun, each time, when it could not be made."""
        if key not in self._done:
            try:
                self._done[key] = await make()
            except BaseNotRun as e:
                self._done[key] = e
        if isinstance(done := self._done[key], BaseNotRun):
            raise done
        return done


def gate_commands(repo_cfg: RepoConfig, base: str = "") -> dict[str, str]:
    """skill_flow.gates, else the staged flow's commands; an empty command is not configured. With `base` (the
    run's base branch), each {base} in a command is that branch."""
    staged = {"test": repo_cfg.testing.run_command, "lint": repo_cfg.linting.run_command,
              "build": repo_cfg.build.check_command}
    commands = _configured(repo_cfg.skill_flow.gates) or _configured(staged)
    if not base:
        return commands
    # Not str.format: a shell command holds other braces.
    return {name: command.replace("{base}", base) for name, command in commands.items()}


async def run_gates(worktree: Path, commands: dict[str, str], env: dict[str, str], *,
                    changed_files: list[str], timeout: float = GATE_TIMEOUT) -> list[GateResult]:
    """Run each configured command in the worktree (test, lint, build; all hard) with exactly env, then check
    the changed files for tests that read source text."""
    results: list[GateResult] = []
    for name in _ORDER:
        command = commands.get(name, "")
        if not command.strip():
            continue
        results.append(await run_gate(worktree, name, command, env, timeout=timeout))
    if offenders := detect_source_reading_tests(worktree, changed_files):
        results.append(GateResult(name=FAKE_TESTS, command=_FAKE_TESTS_COMMAND, exit_code=1, hard_gate=True,
                                  output_tail="\n".join([_FAKE_TESTS_HEADER, *offenders])))
    return results


async def run_gate(worktree: Path, name: str, command: str, env: dict[str, str], *,
                   timeout: float = GATE_TIMEOUT) -> GateResult:
    """One gate's command in the worktree, with exactly env."""
    result = await run_command(["/bin/sh", "-c", command], cwd=worktree, env=env, timeout=timeout)
    if result.timed_out:
        exit_code, output = _TIMEOUT_EXIT, f"gate '{name}' timed out after {timeout:g} s"
    else:
        exit_code, output = result.returncode, result.stdout + result.stderr
    return GateResult(name=name, command=command, exit_code=exit_code, hard_gate=True,
                      output_tail=output[-_OUTPUT_TAIL:], output=output)


def unfinished(result: GateResult) -> str:
    """Why the gate's command did not finish its check; "" when it did. It could not run (GateResult.could_not_run),
    or a signal ended it: the shell reports that as 128 plus the signal's number, 129 to 159 (137: killed, as the
    kernel kills a build when memory runs out), Python as an exit below 0. Such a run says nothing of what it did not
    reach. Any other exit, 255 among them, is an ordinary failure."""
    if why := result.could_not_run:
        return why
    if 128 < result.exit_code < 160 or result.exit_code < 0:    # 128 + a signal from 1 to 31; 255 is no signal
        return f"ended by a signal (exit {result.exit_code})"
    return ""


def worth_comparing(head: GateResult, root: Path) -> bool:
    """Whether the failing gate `head`, run in the worktree at `root`, is worth running on the base: only a command
    that finished (unfinished), whose failure hides none of the change's (_hides_failures) and whose output names a
    finding Cleave reads can be found inherited, so the base's run could change no other gate's verdict."""
    return (head.name != FAKE_TESTS and not unfinished(head) and not _hides_failures(head)
            and _read(findings(head.output, root)))


def failing(results: list[GateResult], bases: Mapping[str, OnBase] | None = None) -> list[GateResult]:
    """The gates that failed, but for those whose failure `bases` (by gate name) has as inherited."""
    bases = bases or {}
    return [r for r in results if not r.passed and not (r.name in bases and bases[r.name].inherited)]


def findings(output: str, root: Path) -> Counter[Finding]:
    """The findings `output` names, of a command run in the worktree at `root`."""
    roots = (f"{root}/", f"{root.resolve()}/")
    found: Counter[Finding] = Counter()
    for pattern, rule in _FINDINGS:
        for m in pattern.finditer(output):
            path = next((m["path"][len(r):] for r in roots if m["path"].startswith(r)), m["path"])
            found[Finding(path, m["message"], rule or m["rule"])] += 1
    for m in _TASK.finditer(output):
        found[Finding(m["path"], "execution failed", _TASK_RULE)] += 1
    return found


def unparsed(output: str, root: Path) -> Counter[str]:
    """Each line of `output`, of a command run in the worktree at `root`, that is no finding Cleave reads and no noise
    (_NOISE), blank lines aside: stripped, with the worktree's path and every run of digits made placeholders."""
    # The longer path first: one may hold the other.
    paths = sorted({str(root), str(root.resolve())}, key=len, reverse=True)
    found: Counter[str] = Counter()
    for line in output.split("\n"):      # as findings() reads it
        if not line.strip() or any(pattern.match(line) for pattern, _ in _FINDINGS) or _TASK.match(line):
            continue
        if _NOISE.match(line := line.strip()):
            continue
        for path in paths:
            line = line.replace(path, _WORKTREE)
        found[_NUMBER.sub("<n>", line)] += 1
    return found


def base_run(result: GateResult, root: Path) -> BaseRun:
    """The gate command's run on the base, in the worktree at `root`, as on_base compares it."""
    return BaseRun(result.passed, findings(result.output, root), unparsed(result.output, root))


def on_base(head: GateResult, root: Path, sha: str, base: BaseRun) -> OnBase:
    """The failing gate `head`, run in the worktree at `root`, against its command's run on the base commit `sha`.
    Compared only when its failure hides none of the change's (_hides_failures) and every failure of the head's is
    accounted for: its findings read on both sides, and each of its other lines that look like a failure printed by the
    base too, the worktree's path aside (unparsed)."""
    if base.passed:
        return OnBase(sha, passed=True)
    mine = findings(head.output, root)
    if (_hides_failures(head) or not (_read(mine) and _read(base.findings))
            or unparsed(head.output, root) - base.unparsed):
        return OnBase(sha, passed=False)
    new = mine - base.findings
    return OnBase(sha, passed=False, compared=True, new=tuple(new.elements()),
                  known=tuple((mine - new).elements()))


def inherited_record(results: list[GateResult], bases: Mapping[str, OnBase],
                     redact: Callable[[str], str]) -> list[dict]:
    """SkillRun.inherited: each gate whose failure is the base's, as {gate, base, findings, count, digest}: its first
    INHERITED_LISTED findings, passed through `redact` (the checkout's), how many it has, and the first 12 hex digits of
    the sha256 of them all, sorted, which tells two records apart past their listed findings. The run is saved often:
    not every finding is kept. No command: the record is published (the PR, Telegram), and a command can hold a secret
    the config resolved, which `redact` does not know."""
    records = []
    for r in results:
        if r.passed or r.name not in bases or not bases[r.name].inherited:
            continue
        found = [redact(str(f)) for f in bases[r.name].known]
        digest = hashlib.sha256("\n".join(sorted(found)).encode()).hexdigest()[:12]
        records.append({"gate": r.name, "base": bases[r.name].sha, "findings": found[:INHERITED_LISTED],
                        "count": len(found), "digest": digest})
    return records


def _hides_failures(head: GateResult) -> bool:
    """Whether the failing gate may hide failures of the change's: a chained command or one that turns errexit on, a
    compile failure, tests that failed without naming themselves, or a Gradle build whose command lacks --continue
    (_CHAIN, _ERREXIT, _COMPILE_FAILURE, _QUIET_TESTS, _GRADLE)."""
    command, output = head.command, head.output
    return bool(_CHAIN.search(command) or _ERREXIT.search(command) or _COMPILE_FAILURE.search(output)
                or _QUIET_TESTS.search(output) and not _FAILED_TEST.search(output)
                or _GRADLE.search(output) and not _CONTINUE.search(command))


def _read(found: Counter[Finding]) -> bool:
    return any(f.rule != _TASK_RULE for f in found)


def _configured(commands: dict[str, str]) -> dict[str, str]:
    return {name: command for name, command in commands.items() if command.strip()}
