# tests/unit/test_reviewer_poster.py
from __future__ import annotations
import json
from pathlib import Path
import pytest
from config.schemas import POSTER_PLACEHOLDERS, REPLIES_PLACEHOLDERS, PosterPartConfig
from orchestrator.reviewer.commands import CommandResult, placeholder_values
from orchestrator.reviewer.poster import CommandPoster, PosterError, parsed_run
from orchestrator.reviewer.poster_output import (
    ReviewDryRun, parse_replies_results, parse_replies_steps, parse_review_dry_run,
)
from tests.unit.test_reviewer_poster_output import DRY, RESULTS, STEPS

TOKEN = "ghp_not_real_poster"
# The run's stdout is parsed, so the tool leaves its dump in a file named after its last argument.
DUMP = ("import json, os, sys\nfrom pathlib import Path\n"
        "dump = {'argv': sys.argv, 'cwd': os.getcwd(), 'env': sorted(os.environ)}\n"
        "Path(__file__).with_name('dump' + sys.argv[-1] + '.json').write_text(json.dumps(dump))\n")
CONFIRM_FAILS = "import os, sys\nprint('out', os.environ['GH_TOKEN'])\nprint('err', os.environ['GH_TOKEN'], file=sys.stderr)\nsys.exit(1)\n"
LEAK = "import os, sys\nprint('out', os.environ['GH_TOKEN'])\nprint('err', os.environ['GH_TOKEN'], file=sys.stderr)\n"

def script(tmp_path, body):
    p = tmp_path / "post.py"
    p.write_text(body)
    return str(p)

def review_values(tmp_path, **extra):
    job_dir = tmp_path / "jobs" / "3"
    return placeholder_values(
        POSTER_PLACEHOLDERS, repo="acme-org/acme-app", pr="1712", head9="26c4929c5",
        report=str(job_dir / "report_26c4929c5.md"), plan=str(job_dir / "posting" / "replies_26c4929c5.json"),
        job_dir=str(job_dir), ledger=str(tmp_path / "ledgers" / "posted_26c4929c5.json"), event="APPROVE",
    ) | extra

def dumped(tmp_path, flag):
    return json.loads((tmp_path / f"dump{flag}.json").read_text())

def clone_dir(tmp_path):
    d = tmp_path / "clone"
    d.mkdir()
    return d

async def test_review_argv_dry_and_confirm(tmp_path):
    tool, clone, values = script(tmp_path, DUMP), clone_dir(tmp_path), review_values(tmp_path)
    cfg = PosterPartConfig(review_command=["python3", tool, "{pr}", "--report", "{report}", "--event", "{event}"])
    poster = CommandPoster(cfg, repo="acme-org/acme-app", token=TOKEN)
    dry = await poster.review(clone, values, confirm=False)
    confirm = await poster.review(clone, values, confirm=True)
    assert (dry.returncode, confirm.returncode) == (0, 0)
    dry_out, confirm_out = dumped(tmp_path, "--dry-run"), dumped(tmp_path, "--yes")
    assert dry_out["argv"] == [tool, "1712", "--report", values["report"], "--event", "APPROVE", "--dry-run"]
    assert confirm_out["argv"] == [*dry_out["argv"][:-1], "--yes"]
    assert confirm_out | {"argv": None} == dry_out | {"argv": None}   # nothing else differs
    assert Path(dry_out["cwd"]) == clone.resolve()
    assert "GH_TOKEN" in dry_out["env"]

async def test_poster_output_redacted(tmp_path):
    cfg = PosterPartConfig(review_command=["python3", script(tmp_path, CONFIRM_FAILS), "{pr}"])
    poster = CommandPoster(cfg, repo="acme-org/acme-app", token=TOKEN)
    run = await poster.review(clone_dir(tmp_path), review_values(tmp_path), confirm=True)
    # Booleans only: a failing assertion never prints a text that could hold the token.
    assert (TOKEN in run.unknown, TOKEN in run.failure, TOKEN in run.dry_failure) == (False, False, False)
    assert (run.unknown, run.failure, run.dry_failure) == (
        "unknown line: out ***", "the tool exited 1: err ***", "err ***")
    assert TOKEN not in repr(poster) and "acme-org/acme-app" in repr(poster)

async def test_poster_bad_template(tmp_path):
    poster = CommandPoster(PosterPartConfig(review_command=["python3", "post.py", "{nope}"]),
                           repo="acme-org/acme-app", token=TOKEN)
    with pytest.raises(PosterError, match="^bad command template: "):
        await poster.review(clone_dir(tmp_path), review_values(tmp_path), confirm=False)

async def test_poster_fills_only_its_placeholders(tmp_path):
    """Each command gets exactly its set (POSTER_PLACEHOLDERS, REPLIES_PLACEHOLDERS), whatever else the values
    hold: what config validation accepts is what the runtime fills."""
    tool, clone = script(tmp_path, DUMP), clone_dir(tmp_path)
    cfg = PosterPartConfig(review_command=["python3", tool, "{worktree}"],
                           replies_command=["python3", tool, "--plan", "{plan}", "{report}"])
    poster = CommandPoster(cfg, repo="acme-org/acme-app", token=TOKEN)
    with pytest.raises(PosterError, match="worktree"):
        await poster.review(clone, review_values(tmp_path, worktree="/w"), confirm=False)
    with pytest.raises(PosterError, match="report"):
        await poster.replies(clone, review_values(tmp_path), confirm=False)
    poster = CommandPoster(PosterPartConfig(replies_command=["python3", tool, "--plan", "{plan}", "{repo}"]),
                           repo="acme-org/acme-app", token=TOKEN)
    values = placeholder_values(REPLIES_PLACEHOLDERS, **review_values(tmp_path))
    await poster.replies(clone, values, confirm=False)
    await poster.replies(clone, values, confirm=True)
    dry, confirm = dumped(tmp_path, "--dry-run"), dumped(tmp_path, "--yes")
    assert dry["argv"] == [tool, "--plan", values["plan"], "acme-org/acme-app", "--dry-run"]
    assert confirm["argv"] == [*dry["argv"][:-1], "--yes"]


def printing(tmp_path, text, code=0):
    return script(tmp_path, f"import sys\nsys.stdout.write({text!r})\nsys.exit({code})\n")

async def test_review_dry_run_is_parsed(tmp_path):
    cfg = PosterPartConfig(review_command=["python3", printing(tmp_path, DRY), "{pr}"])
    run = await CommandPoster(cfg, repo="acme-org/acme-app", token=TOKEN).review(
        clone_dir(tmp_path), review_values(tmp_path), confirm=False)
    assert isinstance(run.parsed, ReviewDryRun) and run.parsed == parse_review_dry_run(DRY)
    assert (run.unknown, run.failure, run.dry_failure, run.timed_out, run.returncode) == ("", "", "", False, 0)

async def test_review_output_not_understood(tmp_path):
    cfg = PosterPartConfig(review_command=["python3", printing(tmp_path, "garbage\n"), "{pr}"])
    run = await CommandPoster(cfg, repo="acme-org/acme-app", token=TOKEN).review(
        clone_dir(tmp_path), review_values(tmp_path), confirm=False)
    assert run.parsed is None and run.unknown and "garbage" not in run.failure

async def test_confirm_output_is_parsed_whatever_the_exit(tmp_path):
    out = "Posted batch 1/1: https://github.com/acme-org/acme-app/pull/1712#pullrequestreview-9\n"
    cfg = PosterPartConfig(review_command=["python3", printing(tmp_path, out, 1), "{pr}"])
    run = await CommandPoster(cfg, repo="acme-org/acme-app", token=TOKEN).review(
        clone_dir(tmp_path), review_values(tmp_path), confirm=True)
    assert run.parsed == [(1, 1, out.split(": ")[1].strip())] and run.returncode == 1
    assert (run.unknown, run.failure) == ("", "the tool exited 1")

async def test_failed_dry_run_is_not_parsed(tmp_path):
    cfg = PosterPartConfig(review_command=["python3", printing(tmp_path, DRY, 2), "{pr}"])
    run = await CommandPoster(cfg, repo="acme-org/acme-app", token=TOKEN).review(
        clone_dir(tmp_path), review_values(tmp_path), confirm=False)
    assert (run.parsed, run.unknown, run.dry_failure) == (None, "", "exit 2")

async def test_timed_out_run_texts(tmp_path):
    cfg = PosterPartConfig(review_command=["python3", script(tmp_path, "import time\ntime.sleep(30)\n"), "{pr}"])
    poster = CommandPoster(cfg, repo="acme-org/acme-app", token=TOKEN, dry_timeout=300.0, confirm_timeout=900.0)
    run = parsed_run(CommandResult(-9, "", "", True, 300.0), parse_review_dry_run, False)
    assert (run.timed_out, run.failure, run.dry_failure, run.parsed, run.unknown) == (
        True, "the tool timed out", "timed out after 300 s", None, "")
    poster._dry_timeout = 1.0
    live = await poster.review(clone_dir(tmp_path), review_values(tmp_path), confirm=False)
    assert (live.timed_out, live.failure, live.dry_failure) == (True, "the tool timed out", "timed out after 1 s")

async def test_replies_pick_their_parsers(tmp_path):
    """The dry run's output is the steps, the confirm run's the results: swapping them refuses every reply post."""
    steps_tool = printing(tmp_path, STEPS)
    cfg = PosterPartConfig(replies_command=["python3", steps_tool, "--plan", "{plan}"])
    poster = CommandPoster(cfg, repo="acme-org/acme-app", token=TOKEN)
    dry = await poster.replies(clone_dir(tmp_path), review_values(tmp_path), confirm=False)
    assert (dry.parsed, dry.unknown) == (parse_replies_steps(STEPS), "")
    other = tmp_path / "results"
    other.mkdir()
    cfg = PosterPartConfig(replies_command=["python3", printing(other, RESULTS), "--plan", "{plan}"])
    poster = CommandPoster(cfg, repo="acme-org/acme-app", token=TOKEN)
    confirm = await poster.replies(clone_dir(tmp_path / "results"), review_values(tmp_path), confirm=True)
    assert (confirm.parsed, confirm.unknown) == (parse_replies_results(RESULTS), "")
