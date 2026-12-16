# tests/unit/test_skillflow_gates.py
from __future__ import annotations
import asyncio
import os
from collections import Counter
from pathlib import Path
import pytest
from config.schemas import BuildConfig, LintConfig, RepoConfig
from config.schemas import TestConfig as GateTestConfig  # aliased: pytest tries to collect Test*
from orchestrator.quality_gates import GateResult
from orchestrator.skillflow.gates import (
    BaseRun, BaseRuns, Finding, OnBase, failing, findings, gate_commands, on_base, run_gates,
)

ENV = {"PATH": os.environ["PATH"]}

def test_gate_commands_default_to_the_staged_ones():
    cfg = RepoConfig(testing=GateTestConfig("./gradlew test"), linting=LintConfig("./gradlew detekt"),
                     build=BuildConfig(""))
    assert gate_commands(cfg) == {"test": "./gradlew test", "lint": "./gradlew detekt"}
    cfg.skill_flow.gates = {"build": "./gradlew assemble"}
    assert gate_commands(cfg) == {"build": "./gradlew assemble"}

async def test_gates_run_in_the_worktree_and_report_exit_codes(tmp_path):
    results = await run_gates(tmp_path, {"test": "pwd; exit 3", "lint": "true"}, ENV, changed_files=[])
    assert [(r.name, r.exit_code) for r in results] == [("test", 3), ("lint", 0)]
    assert str(tmp_path.resolve()) in results[0].output_tail and [r.name for r in failing(results)] == ["test"]

async def test_gate_sees_only_the_given_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "leak")
    results = await run_gates(tmp_path, {"test": 'test -z "$GITHUB_TOKEN"'}, ENV, changed_files=[])
    assert results[0].exit_code == 0

async def test_timeout_is_a_failure(tmp_path):
    results = await run_gates(tmp_path, {"test": "sleep 5"}, ENV, changed_files=[], timeout=0.2)
    assert results[0].exit_code == 124 and "timed out" in results[0].output_tail

async def test_a_source_reading_test_fails_its_own_gate(tmp_path):
    test_file = tmp_path / "app/src/test/GuardTest.kt"; test_file.parent.mkdir(parents=True)
    test_file.write_text('val text = File("app/src/main/Login.kt").readText()')
    results = await run_gates(tmp_path, {}, ENV, changed_files=["app/src/test/GuardTest.kt"])
    assert [(r.name, r.exit_code) for r in results] == [("fake-tests", 1)]
    assert "app/src/test/GuardTest.kt" in results[0].output_tail

def test_base_in_a_gate_command_is_the_runs_base():
    cfg = RepoConfig()
    cfg.skill_flow.gates = {"test": "./gradlew test -Paffected.baseBranch=origin/{base}",
                            "lint": "CHANGE_TARGET={base} ./detekt.sh {key} {base}"}
    assert gate_commands(cfg, "feature/ACME-1") == {
        "test": "./gradlew test -Paffected.baseBranch=origin/feature/ACME-1",
        "lint": "CHANGE_TARGET=feature/ACME-1 ./detekt.sh {key} feature/ACME-1"}
    assert gate_commands(cfg)["lint"] == "CHANGE_TARGET={base} ./detekt.sh {key} {base}"   # no base given

# --- base-aware gates: what a failing command finds, and how the head's compares with the base's ---

ROOT = Path("/data/skill/repos/acme/app/.claude/worktrees/ACME-1")
BASE_ROOT = Path("/data/skill/repos/acme/app.base/aaaaaaaaaaaa-x1")
CARD = "app/src/main/java/com/acme/shop/ui/HeaderCard.kt"


def detekt_output(root, line=428):
    """A lint gate's output: three detekt findings the base already has, at `line`."""
    return (f"> Task :app:detektDebug\n"
            f"{root}/{CARD}:{line}:34: Argument should be on a separate line (unless all arguments can fit a single "
            f"line) [ArgumentListWrapping]\n"
            f'{root}/{CARD}:{line}:122: Missing newline before ")" [ArgumentListWrapping]\n'
            f"{root}/{CARD}:{line}:1: Exceeded max line length (120) [MaximumLineLength]\n\n"
            f"> Task :app:detektDebug FAILED\n\nFAILURE: Build failed with an exception.\n\n"
            f"* What went wrong:\nExecution failed for task ':app:detektDebug'.\n"
            f"> Analysis failed with 3 weighted issues.\n")


def failed(output, name="lint"):
    return GateResult(name, "./gradlew detekt", 1, True, output[-4000:], output)


def test_detekts_findings_are_read_repo_relative_and_without_line_numbers():
    assert findings(detekt_output(ROOT), ROOT) == Counter({
        Finding(CARD, "Argument should be on a separate line (unless all arguments can fit a single line)",
                "ArgumentListWrapping"): 1,
        Finding(CARD, 'Missing newline before ")"', "ArgumentListWrapping"): 1,
        Finding(CARD, "Exceeded max line length (120)", "MaximumLineLength"): 1,
        Finding(":app:detektDebug", "execution failed", "Gradle task"): 1,
    })
    assert findings(detekt_output(ROOT), ROOT) == findings(detekt_output(BASE_ROOT, line=431), BASE_ROOT)

def test_compiler_errors_and_failed_tests_are_findings_and_warnings_are_not():
    output = (f"w: file://{ROOT}/app/src/main/Login.kt:52:41 'OldResult' is deprecated.\n"
              f"e: file://{ROOT}/app/src/main/Login.kt:12:5 Unresolved reference 'token'.\n"
              "com.acme.shop.LoginTest > a 401 signs the user out FAILED\n"
              "    java.lang.AssertionError at LoginTest.kt:40\n")
    assert sorted(findings(output, ROOT)) == [
        Finding("app/src/main/Login.kt", "Unresolved reference 'token'.", "compiler error"),
        Finding("com.acme.shop.LoginTest", "a 401 signs the user out", "test failed"),
    ]

def test_a_path_through_a_symlink_is_made_relative_too(tmp_path):
    (tmp_path / "real").mkdir(); (tmp_path / "link").symlink_to(tmp_path / "real")
    output = f"{(tmp_path / 'real').resolve()}/app/A.kt:3:1: Exceeded max line length (120) [MaximumLineLength]\n"
    assert list(findings(output, tmp_path / "link")) == [
        Finding("app/A.kt", "Exceeded max line length (120)", "MaximumLineLength")]

def test_a_base_that_passes_leaves_the_failure_the_changes_own():
    judged = on_base(failed(detekt_output(ROOT)), ROOT, "a" * 40, BaseRun(passed=True, findings=Counter()))
    assert (judged.passed, judged.compared, judged.inherited) == (True, False, False)

def test_a_failure_with_only_the_bases_findings_is_inherited():
    base = BaseRun(passed=False, findings=findings(detekt_output(BASE_ROOT, line=431), BASE_ROOT))
    judged = on_base(failed(detekt_output(ROOT)), ROOT, "a" * 40, base)
    assert (judged.sha, judged.compared, judged.new, judged.inherited) == ("a" * 40, True, (), True)
    assert len(judged.known) == 4

def test_a_finding_the_base_lacks_is_new_and_counted_as_a_multiset():
    extra = f"{ROOT}/app/src/main/Login.kt:7:1: Exceeded max line length (120) [MaximumLineLength]\n"
    twice = f"{ROOT}/{CARD}:9:1: Exceeded max line length (120) [MaximumLineLength]\n"
    base = BaseRun(passed=False, findings=findings(detekt_output(BASE_ROOT), BASE_ROOT))
    judged = on_base(failed(detekt_output(ROOT) + extra + twice), ROOT, "a" * 40, base)
    assert not judged.inherited and sorted(judged.new) == [
        Finding("app/src/main/Login.kt", "Exceeded max line length (120)", "MaximumLineLength"),
        Finding(CARD, "Exceeded max line length (120)", "MaximumLineLength")]
    assert len(judged.known) == 4

@pytest.mark.parametrize("head, base", [
    ("FAILED LoginTest", "FAILED LoginTest"),
    (detekt_output(ROOT), "Could not resolve all files for configuration ':app:detekt'."),
    ("Execution failed for task ':app:compileDebugJavaWithJavac'.\nerror: cannot find symbol",
     "Execution failed for task ':app:compileDebugJavaWithJavac'.\nerror: cannot find symbol"),
])
def test_a_failure_whose_findings_are_not_read_on_both_sides_is_never_inherited(head, base):
    judged = on_base(failed(head), ROOT, "a" * 40, BaseRun(passed=False, findings=findings(base, BASE_ROOT)))
    assert (judged.passed, judged.compared, judged.inherited) == (False, False, False)

def test_failing_leaves_out_an_inherited_gate_only():
    lint, test = failed(detekt_output(ROOT)), failed("FAILED LoginTest", name="test")
    inherited = OnBase("a" * 40, passed=False, compared=True, known=(Finding("p", "m", "r"),))
    assert failing([lint, test], {"lint": inherited}) == [test]
    assert failing([lint, test], {"lint": OnBase("a" * 40, passed=False)}) == [lint, test]

async def test_a_command_runs_once_on_a_base_however_many_ask_at_once():
    runs, release = [], asyncio.Event()

    async def make():
        runs.append(1)
        await release.wait()
        return BaseRun(passed=False, findings=Counter())

    base_runs = BaseRuns()
    asks = [asyncio.create_task(base_runs.get("a" * 40, "./gradlew detekt", make)) for _ in range(3)]
    await asyncio.sleep(0)
    release.set()
    assert len({id(outcome) for outcome in await asyncio.gather(*asks)}) == 1 and runs == [1]
    await base_runs.get("a" * 40, "./gradlew detekt", make)
    await base_runs.get("b" * 40, "./gradlew detekt", make)
    await base_runs.get("a" * 40, "./gradlew test", make)
    assert runs == [1, 1, 1]

async def test_a_base_run_that_raised_is_made_again():
    answers = [RuntimeError("worktree not made"), BaseRun(passed=True, findings=Counter())]

    async def make():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    base_runs = BaseRuns()
    with pytest.raises(RuntimeError):
        await base_runs.get("a" * 40, "./gradlew detekt", make)
    assert (await base_runs.get("a" * 40, "./gradlew detekt", make)).passed and answers == []

async def test_run_gates_keep_the_whole_output(tmp_path):
    [result] = await run_gates(tmp_path, {"lint": "seq 1 3000; exit 1"}, ENV, changed_files=[])
    assert result.output.startswith("1\n2\n") and len(result.output_tail) == 4000
