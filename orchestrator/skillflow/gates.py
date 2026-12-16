"""Cleave's own gates for the skill flow: the repo's test, lint and build commands, run in the ticket's worktree
after the session committed and judged by exit code, and the source-reading test check on the changed files. A
command that fails runs on the base too (publish.py), and the findings of the two runs are compared here: a failure
the base already has is not the change's."""
from __future__ import annotations

import asyncio
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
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
# What a failing command's output names, as (path, message, rule): detekt's findings, the Kotlin compiler's errors
# and Gradle's failed tests. A rule of "" is the line's own.
_FINDINGS = (
    (re.compile(r"^(?P<path>[^:\n]+):\d+:\d+: (?P<message>.+) \[(?P<rule>[\w.-]+)\]$", re.MULTILINE), ""),
    (re.compile(r"^e: file://(?P<path>[^:\n]+):\d+:\d+ (?P<message>.+)$", re.MULTILINE), "compiler error"),
    (re.compile(r"^(?P<path>[\w.$]+) > (?P<message>.+) FAILED$", re.MULTILINE), "test failed"),
)
# A failed Gradle task is a finding too, so a task the base does not fail is new; but an output whose only findings
# are failed tasks counts as not read: one task failing for two different reasons would look the same.
_TASK = re.compile(r"^Execution failed for task '(?P<path>[^'\n]+)'\.$", re.MULTILINE)
_TASK_RULE = "Gradle task"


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
    """A gate command's run on a base commit: whether it passed, and the findings its output names."""
    passed: bool
    findings: Counter[Finding]


@dataclass(frozen=True)
class OnBase:
    """A failing gate's command, run on the base commit `sha` too: whether it `passed` there and, when the findings
    were read on both sides (`compared`), the head's findings the base does not have (`new`) and those it has
    (`known`). A gate the base fails with every one of the head's findings is `inherited`: not the change's."""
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
    """Each gate command's run on a base commit, made once per (sha, command) for the daemon's lifetime: runs of
    several tickets on one base share it, and a request made while it is under way waits for it. A run that raised
    is not kept: the next request makes it again."""

    def __init__(self) -> None:
        self._done: dict[tuple[str, str], BaseRun] = {}
        self._locks: dict[tuple[str, str], asyncio.Lock] = {}

    async def get(self, sha: str, command: str, make: Callable[[], Awaitable[BaseRun]]) -> BaseRun:
        key = (sha, command)
        async with self._locks.setdefault(key, asyncio.Lock()):
            if key not in self._done:
                self._done[key] = await make()
            return self._done[key]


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


def on_base(head: GateResult, root: Path, sha: str, base: BaseRun) -> OnBase:
    """The failing gate `head`, run in the worktree at `root`, against its command's run on the base commit `sha`."""
    if base.passed:
        return OnBase(sha, passed=True)
    mine = findings(head.output, root)
    if not (_read(mine) and _read(base.findings)):
        return OnBase(sha, passed=False)
    new = mine - base.findings
    return OnBase(sha, passed=False, compared=True, new=tuple(new.elements()),
                  known=tuple((mine - new).elements()))


def inherited_record(results: list[GateResult], bases: Mapping[str, OnBase]) -> list[dict]:
    """SkillRun.inherited: each gate whose failure is the base's, as {gate, command, base, findings}."""
    return [{"gate": r.name, "command": r.command, "base": bases[r.name].sha,
             "findings": [str(f) for f in bases[r.name].known]}
            for r in results if not r.passed and r.name in bases and bases[r.name].inherited]


def _read(found: Counter[Finding]) -> bool:
    return any(f.rule != _TASK_RULE for f in found)


def _configured(commands: dict[str, str]) -> dict[str, str]:
    return {name: command for name, command in commands.items() if command.strip()}
