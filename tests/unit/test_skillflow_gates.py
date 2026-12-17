# tests/unit/test_skillflow_gates.py
from __future__ import annotations
import os
from collections import Counter
from pathlib import Path
import pytest
from config.schemas import BuildConfig, LintConfig, RepoConfig
from config.schemas import TestConfig as GateTestConfig  # aliased: pytest tries to collect Test*
from orchestrator.quality_gates import GateResult
from orchestrator.skillflow.gates import (
    FAKE_TESTS, INHERITED_LISTED, BaseNotRun, BaseRun, BaseRuns, Finding, OnBase, base_run, failing, findings,
    gate_commands, inherited_record, on_base, run_gates, unfinished, unparsed, worth_comparing,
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


def failed(output, name="lint", exit_code=1, command="./gradlew detekt --continue"):
    return GateResult(name, command, exit_code, True, output[-4000:], output)

def base(output, passed=False):
    """The command's run on the base, its output as printed in the base worktree."""
    return base_run(failed(output, exit_code=0 if passed else 1), BASE_ROOT)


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
    judged = on_base(failed(detekt_output(ROOT)), ROOT, "a" * 40, base("", passed=True))
    assert (judged.passed, judged.compared, judged.inherited) == (True, False, False)

def test_a_failure_with_only_the_bases_findings_is_inherited():
    judged = on_base(failed(detekt_output(ROOT)), ROOT, "a" * 40, base(detekt_output(BASE_ROOT, line=431)))
    assert (judged.sha, judged.compared, judged.new, judged.inherited) == ("a" * 40, True, (), True)
    assert len(judged.known) == 4

def test_a_finding_the_base_lacks_is_new_and_counted_as_a_multiset():
    extra = f"{ROOT}/app/src/main/Login.kt:7:1: Exceeded max line length (120) [MaximumLineLength]\n"
    twice = f"{ROOT}/{CARD}:9:1: Exceeded max line length (120) [MaximumLineLength]\n"
    judged = on_base(failed(detekt_output(ROOT) + extra + twice), ROOT, "a" * 40, base(detekt_output(BASE_ROOT)))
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
    judged = on_base(failed(head), ROOT, "a" * 40, base_run(failed(base), BASE_ROOT))
    assert (judged.passed, judged.compared, judged.inherited) == (False, False, False)

def test_failing_leaves_out_an_inherited_gate_only():
    lint, test = failed(detekt_output(ROOT)), failed("FAILED LoginTest", name="test")
    inherited = OnBase("a" * 40, passed=False, compared=True, known=(Finding("p", "m", "r"),))
    assert failing([lint, test], {"lint": inherited}) == [test]
    assert failing([lint, test], {"lint": OnBase("a" * 40, passed=False)}) == [lint, test]

# A ktlint finding as its plain reporter prints it: no detekt [Rule] at the end, so no finding Cleave reads.
KTLINT = "{root}/app/src/main/java/com/acme/shop/Login.kt:{line}:5: Unexpected blank line(s) before \"}}\" " \
         "(standard:no-blank-line-before-rbrace)\n"

def test_a_new_failure_line_no_finding_is_read_from_keeps_the_gate_from_being_inherited():
    # The base fails detekt's X and two ktlint rules; the change has X, the base's ktlint lines and one more.
    def debt(root):
        return KTLINT.format(root=root, line=12) + KTLINT.format(root=root, line=40)

    base_side = base(detekt_output(BASE_ROOT) + debt(BASE_ROOT))
    head = failed(detekt_output(ROOT) + debt(ROOT) + KTLINT.format(root=ROOT, line=77))
    judged = on_base(head, ROOT, "a" * 40, base_side)
    assert (judged.passed, judged.compared, judged.inherited) == (False, False, False)
    # Without the new line every failure is accounted for: a finding on both sides, or a line the base prints too.
    same = on_base(failed(detekt_output(ROOT) + debt(ROOT)), ROOT, "a" * 40, base_side)
    assert same.inherited

@pytest.mark.parametrize("line", [
    KTLINT.format(root=ROOT, line=77),
    f"{ROOT}/app/src/main/java/com/acme/shop/Legacy.java:12: error: cannot find symbol\n",
    "e: warnings found and -Werror specified\n",
    'Exception in thread "main" java.lang.IllegalStateException: boom\n',
    "[ERROR] Failed to execute goal on project shop\n",
    "> Task :app:lintDebug FAILED\n",
    f"w: file://{ROOT}/app/src/main/Login.kt:52:41 'OldResult' is deprecated.\n",
    f"{ROOT}/app/src/main/Login.kt:3: warning: [deprecation] OldResult in shop has been deprecated\n",
    "3 tests completed, 1 failed\n",
])
def test_each_kind_of_failure_line_the_base_lacks_makes_the_gate_not_inherited(line):
    judged = on_base(failed(detekt_output(ROOT) + line), ROOT, "a" * 40, base(detekt_output(BASE_ROOT)))
    assert (judged.compared, judged.inherited) == (False, False)
    assert judged.passed is False

@pytest.mark.parametrize("line", [
    "BUILD FAILED in 1m 12s\n",                                     # the base's took 47s
    "FAILURE: Build completed with 2 failures.\n",                  # Gradle's summary: the tasks are compared
    "BUILD SUCCESSFUL in 3s\n",
    "> Task :app:preBuild UP-TO-DATE\n",
    "14 actionable tasks: 2 executed, 12 up-to-date\n",
    "Starting a Gradle Daemon (subsequent builds will be faster)\n",
    "Download https://repo.example.com/maven2/com/acme/shop/1.0/shop-1.0.pom\n",
])
def test_a_noise_line_is_not_held_against_the_gate(line):
    base_side = base(detekt_output(BASE_ROOT) + "BUILD FAILED in 47s\n")
    assert on_base(failed(detekt_output(ROOT) + line), ROOT, "a" * 40, base_side).inherited

def test_the_failure_lines_are_read_with_the_worktrees_path_made_a_placeholder(tmp_path):
    (tmp_path / "real").mkdir(); (tmp_path / "link").symlink_to(tmp_path / "real")
    output = (f"{(tmp_path / 'real').resolve()}/app/A.java:3: error: ';' expected\n"
              f"{tmp_path / 'link'}/app/A.kt:3:1: Exceeded max line length (120) [MaximumLineLength]\n"
              "> Task :app:compileJava FAILED\nExecution failed for task ':app:compileJava'.\nBUILD FAILED in 2s\n")
    assert unparsed(output, tmp_path / "link") == Counter({"<worktree>/app/A.java:<n>: error: ';' expected": 1,
                                                           "> Task :app:compileJava FAILED": 1})

@pytest.mark.parametrize("exit_code, why", [
    (137, "ended by a signal (exit 137)"), (129, "ended by a signal (exit 129)"), (159, "ended by a signal (exit 159)"),
    (-9, "ended by a signal (exit -9)"), (124, "timed out"), (1, ""), (128, ""), (160, ""), (255, "")])
def test_only_an_exit_of_a_signal_means_the_command_did_not_finish(exit_code, why):
    assert unfinished(failed(detekt_output(ROOT), exit_code=exit_code)) == why

def test_an_exit_of_255_is_an_ordinary_failure_compared_with_the_base():
    head = failed(detekt_output(ROOT), exit_code=255)
    assert worth_comparing(head, ROOT) and on_base(head, ROOT, "a" * 40, base(detekt_output(BASE_ROOT))).inherited
    assert not worth_comparing(failed(detekt_output(ROOT), exit_code=137), ROOT)

# The reviewer's case: the base's :core does not compile, so neither side built or checked :app, which the change
# may break; both sides print the same compile failure.
COMPILE_FAILURES = [
    ("> Task :core:compileDebugKotlin FAILED\ne: file://{root}/core/src/main/Session.kt:3:5 Unresolved reference "
     "'x'.\nExecution failed for task ':core:compileDebugKotlin'.\n"),
    "{root}/core/src/main/java/com/acme/shop/Legacy.java:12: error: cannot find symbol\n",
    "Execution failed for task ':core:compileDebugJavaWithJavac'.\n",
    "> Task :core:compileKotlin FAILED\n",
    "e: warnings found and -Werror specified\n",
]

@pytest.mark.parametrize("compile_failure", COMPILE_FAILURES)
def test_a_compile_failure_is_never_inherited_nor_run_on_the_base(compile_failure):
    head = failed(detekt_output(ROOT) + compile_failure.format(root=ROOT))
    base_side = base(detekt_output(BASE_ROOT) + compile_failure.format(root=BASE_ROOT))
    judged = on_base(head, ROOT, "a" * 40, base_side)
    assert (judged.compared, judged.inherited, worth_comparing(head, ROOT)) == (False, False, False)

def test_a_gradle_build_is_compared_only_when_its_command_has_continue():
    without = failed(detekt_output(ROOT), command="./gradlew detekt")       # stops at its first failed task
    judged = on_base(without, ROOT, "a" * 40, base(detekt_output(BASE_ROOT)))
    assert (judged.compared, judged.inherited, worth_comparing(without, ROOT)) == (False, False, False)
    with_continue = failed(detekt_output(ROOT), command="./gradlew --continue detekt")
    assert on_base(with_continue, ROOT, "a" * 40, base(detekt_output(BASE_ROOT))).inherited
    # Not a Gradle build (no task line, no Gradle failure): nothing to continue.
    plain = "".join(line + "\n" for line in detekt_output(ROOT).splitlines() if line.startswith(str(ROOT)))
    plain_base = "".join(line + "\n" for line in detekt_output(BASE_ROOT).splitlines()
                         if line.startswith(str(BASE_ROOT)))
    assert on_base(failed(plain, command="./detekt.sh"), ROOT, "a" * 40, base(plain_base)).inherited

WARNING = "w: file://{root}/app/src/main/Login.kt:52:41 'OldResult' is deprecated.\n"

def test_warnings_are_compared_like_any_other_line():
    assert unparsed(WARNING.format(root=ROOT), ROOT) == Counter(
        {"w: file://<worktree>/app/src/main/Login.kt:<n>:<n> 'OldResult' is deprecated.": 1})
    head = failed(detekt_output(ROOT) + WARNING.format(root=ROOT) + "e: warnings found and -Werror specified\n")
    base_side = base(detekt_output(BASE_ROOT) + "e: warnings found and -Werror specified\n")
    assert not on_base(head, ROOT, "a" * 40, base_side).inherited

def test_the_record_of_an_inherited_gate_names_no_command():
    lint = failed(detekt_output(ROOT), command="TOKEN=s3cr3t-value ./gradlew detekt --continue")
    judged = on_base(lint, ROOT, "a" * 40, base(detekt_output(BASE_ROOT)))
    [record] = inherited_record([lint], {"lint": judged}, str)
    assert set(record) == {"gate", "base", "findings", "count", "digest"} and "s3cr3t-value" not in repr(record)

@pytest.mark.parametrize("head, worth", [
    (failed(detekt_output(ROOT)), True),
    (failed(detekt_output(ROOT), exit_code=137), False),                    # killed: it checked nothing to the end
    (failed(detekt_output(ROOT), exit_code=-9), False),
    (failed(detekt_output(ROOT), exit_code=127), False),                    # could not run
    (failed("something broke\n"), False),                                    # no finding read: the base cannot help
    (failed("Execution failed for task ':app:detektDebug'.\n"), False),     # a failed task alone is not read
    (failed(detekt_output(ROOT), name=FAKE_TESTS), False),                  # no command
])
def test_only_a_finished_command_whose_findings_are_read_is_worth_running_on_the_base(head, worth):
    assert worth_comparing(head, ROOT) is worth

async def test_a_base_run_is_made_once_per_repo_commit_and_command_and_kept_by_its_cache_only():
    made = []

    async def make():
        made.append(1)
        return BaseRun(passed=False, findings=Counter())

    base_runs = BaseRuns()
    first = await base_runs.get(("acme/app", "a" * 40, "./gradlew detekt"), make)
    assert await base_runs.get(("acme/app", "a" * 40, "./gradlew detekt"), make) is first and made == [1]
    for key in [("acme/web", "a" * 40, "./gradlew detekt"), ("acme/app", "b" * 40, "./gradlew detekt"),
                ("acme/app", "a" * 40, "./gradlew test")]:
        await base_runs.get(key, make)
    assert made == [1] * 4
    await BaseRuns().get(("acme/app", "a" * 40, "./gradlew detekt"), make)     # another step's: its own run
    assert made == [1] * 5

async def test_a_base_run_that_could_not_run_is_not_tried_again_by_its_cache():
    made = []

    async def make():
        made.append(1)
        raise BaseNotRun("timed out")

    base_runs = BaseRuns()
    for _ in range(2):
        with pytest.raises(BaseNotRun, match="timed out"):
            await base_runs.get(("acme/app", "a" * 40, "./gradlew detekt"), make)
    assert made == [1]

async def test_an_error_that_is_no_base_not_run_is_not_kept():
    answers = [RuntimeError("bug"), BaseRun(passed=True, findings=Counter())]

    async def make():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    base_runs = BaseRuns()
    with pytest.raises(RuntimeError):
        await base_runs.get(("acme/app", "a" * 40, "./gradlew detekt"), make)
    assert (await base_runs.get(("acme/app", "a" * 40, "./gradlew detekt"), make)).passed and answers == []

async def test_run_gates_keep_the_whole_output(tmp_path):
    [result] = await run_gates(tmp_path, {"lint": "seq 1 3000; exit 1"}, ENV, changed_files=[])
    assert result.output.startswith("1\n2\n") and len(result.output_tail) == 4000

# --- round 3: chained commands, Gradle's causes and summaries, the stored record ---

@pytest.mark.parametrize("command", ["./gradlew detekt --continue && ./gradlew testDebugUnitTest",
                                     "./gradlew detekt --continue || (echo lint failed; exit 1)"])
def test_a_chained_command_is_never_compared_with_the_base(command):
    # The reviewer's case: detekt fails alike on both sides, so the tests after && ran on neither.
    head = failed(detekt_output(ROOT), command=command)
    judged = on_base(head, ROOT, "a" * 40, base(detekt_output(BASE_ROOT)))
    assert (judged.compared, judged.inherited, worth_comparing(head, ROOT)) == (False, False, False)

LOGIN = "com.acme.shop.LoginTest > a 401 signs the user out"
CART = "com.acme.shop.CartTest > an empty cart has no total"
TESTS_FAILED = "> There were failing tests. See the report at: file://{root}/app/build/reports/tests/index.html"
EXECUTOR = "> Process 'Gradle Test Executor {n}' finished with non-zero exit value 1"

def gradle_output(root, tests, cause):
    """`./gradlew detektDebug testDebugUnitTest --continue`: detekt's findings, the failing tests, and Gradle's account
    of the two failed tasks, the test task's cause last."""
    found = "".join(line + "\n" for line in detekt_output(root).splitlines() if line.startswith(str(root)))
    return (f"> Task :app:detektDebug FAILED\n{found}> Task :app:testDebugUnitTest\n"
            + "".join(f"{test} FAILED\n" for test in tests) + "> Task :app:testDebugUnitTest FAILED\n\n"
            "FAILURE: Build completed with 2 failures.\n\n1: Task failed with an exception.\n-----------\n"
            "* What went wrong:\nExecution failed for task ':app:detektDebug'.\n> Analysis failed with 3 weighted "
            "issues.\n\n* Try:\n> Run with --stacktrace option to get the stack trace.\n\n"
            "2: Task failed with an exception.\n-----------\n* What went wrong:\n"
            f"Execution failed for task ':app:testDebugUnitTest'.\n{cause.format(root=root)}\n\n"
            "* Try:\n> Run with --stacktrace option to get the stack trace.\n\nBUILD FAILED in 1m 3s\n")

def gradle(output):
    return failed(output, command="./gradlew detektDebug testDebugUnitTest --continue")

def test_a_task_that_failed_for_another_reason_than_on_the_base_is_not_inherited():
    # The reviewer's case: the base's tests fail; the change's test JVM crashed, which ran fewer of them.
    base_side = base(gradle_output(BASE_ROOT, [LOGIN, CART], TESTS_FAILED))
    head = gradle(gradle_output(ROOT, [LOGIN], EXECUTOR.format(n=1)))
    assert not on_base(head, ROOT, "a" * 40, base_side).inherited
    # The same cause on both sides, its numbers aside: the base's.
    base_side = base(gradle_output(BASE_ROOT, [LOGIN], EXECUTOR.format(n=3)))
    assert on_base(head, ROOT, "a" * 40, base_side).inherited

def test_gradles_summary_of_fewer_failed_tasks_is_no_failure_line():
    # The reviewer's case: the base fails detekt and the tests; the change fails only detekt, as the base does.
    base_side = base(gradle_output(BASE_ROOT, [LOGIN], TESTS_FAILED))
    assert on_base(gradle(detekt_output(ROOT)), ROOT, "a" * 40, base_side).inherited

def many_findings(root, names):
    return "".join(f"{root}/app/src/main/{name}.kt:1:1: Function too long [LongMethod]\n" for name in names)

def test_the_stored_record_keeps_the_first_findings_their_count_and_a_digest_of_them_all():
    names = [f"F{n:04}" for n in range(3000)]
    base_side = base(many_findings(BASE_ROOT, names + ["G2999"]))

    def record(head_names):
        lint = failed(many_findings(ROOT, head_names), command="./detekt.sh")
        [stored] = inherited_record([lint], {"lint": on_base(lint, ROOT, "a" * 40, base_side)}, str)
        return stored

    first = record(names)
    assert (len(first["findings"]), first["count"], len(first["digest"])) == (INHERITED_LISTED, 3000, 12)
    assert first["findings"][0] == "app/src/main/F0000.kt: Function too long [LongMethod]"
    other = record(names[:-1] + ["G2999"])                  # differs past the listed part only
    assert other["findings"] == first["findings"] and other["digest"] != first["digest"]

# --- round 4: every line of the change's output is the base's too, but for noise ---

def spotless_output(root, files):
    """`./gradlew detekt spotlessCheck --continue`: detekt's findings, then spotless's account of the files it would
    format, each indented, with its diff."""
    found = "".join(line + "\n" for line in detekt_output(root).splitlines() if line.startswith(str(root)))
    listed = "".join(f"      src/main/java/com/acme/shop/{name}.kt\n          @@ -1,3 +1,3 @@\n"
                     f"          -import com.acme.a\n          +import com.acme.b\n" for name in files)
    return (f"> Task :app:detektDebug FAILED\n{found}> Task :app:spotlessKotlinCheck FAILED\n\n"
            "FAILURE: Build completed with 2 failures.\n\n1: Task failed with an exception.\n-----------\n"
            "* What went wrong:\nExecution failed for task ':app:detektDebug'.\n> Analysis failed with 3 weighted "
            "issues.\n\n2: Task failed with an exception.\n-----------\n* What went wrong:\n"
            "Execution failed for task ':app:spotlessKotlinCheck'.\n> The following files had format violations:\n"
            f"{listed}  Run './gradlew :app:spotlessApply' to fix these violations.\n\nBUILD FAILED in 41s\n")

def lint_output(root, warnings):
    """`./gradlew detekt lintDebug --continue` with lint's warningsAsErrors: its warnings fail the task."""
    found = "".join(line + "\n" for line in detekt_output(root).splitlines() if line.startswith(str(root)))
    lines = "".join(f"{root}/app/src/main/java/com/acme/shop/{name}.kt:{n}: Warning: Hardcoded string "
                    f"\"Hi\", should use @string resource [HardcodedText]\n" for name, n in warnings)
    return (f"> Task :app:detektDebug FAILED\n{found}> Task :app:lintDebug FAILED\n{lines}"
            "Lint found errors in the project; aborting build.\n\nFAILURE: Build completed with 2 failures.\n"
            "\n* What went wrong:\nExecution failed for task ':app:lintDebug'.\n"
            "> Lint found errors in the project; aborting build.\n\nBUILD FAILED in 1m 2s\n")

@pytest.mark.parametrize("make, base_items, head_items", [
    (spotless_output, ["OldFile"], ["OldFile", "NewFile"]),                 # a file the change made unformatted
    (lint_output, [("Old", 5)], [("Old", 7), ("New", 9)]),                # a warning the change added
])
def test_a_line_of_the_changes_the_base_does_not_print_keeps_the_gate_from_being_inherited(make, base_items,
                                                                                         head_items):
    command = "./gradlew detekt spotlessCheck lintDebug --continue"
    head = failed(make(ROOT, head_items), command=command)
    assert not on_base(head, ROOT, "a" * 40, base(make(BASE_ROOT, base_items))).inherited
    same = failed(make(ROOT, base_items), command=command)               # the base's own, moved or not: inherited
    assert on_base(same, ROOT, "a" * 40, base(make(BASE_ROOT, base_items))).inherited

def test_a_noisy_pair_of_gradle_outputs_with_the_same_findings_is_inherited():
    def build(root, line, noise):
        found = "".join(f"{root}/{CARD}:{line}:{col}: {message}\n" for col, message in [
            (34, ("Argument should be on a separate line (unless all arguments can fit a single line) "
                  "[ArgumentListWrapping]")), (1, "Exceeded max line length (120) [MaximumLineLength]")])
        return (f"{noise[0]}> Task :app:preBuild {noise[1]}\n> Task :app:compileDebugKotlin {noise[1]}\n"
                f"> Task :app:detektDebug FAILED\n{found}\nFAILURE: Build failed with an exception.\n\n"
                "* What went wrong:\nExecution failed for task ':app:detektDebug'.\n"
                f"> Analysis failed with {noise[2]} weighted issues.\n\n* Try:\n"
                "> Run with --stacktrace option to get the stack trace.\n\n"
                f"BUILD FAILED in {noise[3]}\n{noise[4]}\n{noise[5]}\n")

    head = build(ROOT, 428, ("", "UP-TO-DATE", 2, "9s", "14 actionable tasks: 2 executed, 12 up-to-date",
                             "Reusing configuration cache."))
    started = ("Starting a Gradle Daemon (subsequent builds will be faster)\n"
               "Download https://repo.example.com/maven2/com/acme/a/1.0/a-1.0.pom\n"
               "Calculating task graph as no cached configuration is available for tasks: detektDebug\n")
    base_side = build(BASE_ROOT, 431, (started, "FROM-CACHE", 2, "1m 12s", "14 actionable tasks: 14 executed",
                                       "Configuration cache entry stored."))
    assert on_base(failed(head), ROOT, "a" * 40, base(base_side)).inherited

def test_one_more_line_of_a_text_the_base_prints_is_still_the_changes():
    once = lint_output(BASE_ROOT, [("Old", 5)])
    twice = lint_output(ROOT, [("Old", 5)]).replace("Lint found errors in the project; aborting build.\n\n",
                                                    "Lint found errors in the project; aborting build.\n" * 2 + "\n",
                                                    1)
    assert not on_base(failed(twice), ROOT, "a" * 40, base(once)).inherited

def test_failing_tests_that_name_no_test_are_neither_compared_nor_run_on_the_base():
    # Quiet test logging: Gradle says tests failed, but which ones does not show.
    quiet = gradle_output(ROOT, [], TESTS_FAILED)
    head = gradle(quiet)
    judged = on_base(head, ROOT, "a" * 40, base(gradle_output(BASE_ROOT, [], TESTS_FAILED)))
    assert (judged.compared, judged.inherited, worth_comparing(head, ROOT)) == (False, False, False)
    assert worth_comparing(gradle(gradle_output(ROOT, [LOGIN], TESTS_FAILED)), ROOT)

@pytest.mark.parametrize("command, compared", [
    ("set -e\n./gradlew detekt --continue\n./gradlew testDebugUnitTest --continue", False),
    ("set -euo pipefail; ./gradlew detekt --continue", False),
    ("set -o errexit\n./gradlew detekt --continue", False),
    ("bash -e ./gates.sh --continue", False),
    ("sh -ec ./gates.sh --continue", False),
    ("bash -c 'set -e; ./gradlew detekt --continue; ./gradlew test --continue' --continue", False),
    ("./gradlew detekt --continue -Pset-env=1", True),                   # the letters alone are no errexit
    ("./gradlew detekt --continue -Pbash-e=1 -Pmy.sh-e=1", True),
])
def test_a_command_that_turns_errexit_on_is_never_compared(command, compared):
    head = failed(detekt_output(ROOT), command=command)
    judged = on_base(head, ROOT, "a" * 40, base(detekt_output(BASE_ROOT)))
    assert (judged.compared, judged.inherited, worth_comparing(head, ROOT)) == (compared, compared, compared)
