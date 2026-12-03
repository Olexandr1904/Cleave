"""Cleave's own Claude Code plugin, `cleave`, which carries the skills a run of the skill flow can name."""
from __future__ import annotations

import shutil
from pathlib import Path

from config.schemas import is_cleave_skill
from orchestrator.skillflow.models import SkillRun

# Found from this file, so it holds wherever Cleave's checkout lives: the repo root is two directories up.
PLUGIN_SOURCE: Path = Path(__file__).resolve().parents[2] / "plugins" / "cleave"


def assemble(environment: Path, dest: Path, *, source: Path = PLUGIN_SOURCE) -> None:
    """`dest` becomes a copy of `source` with `environment` as fix-this's environment.md, where both skills read
    it, and without the reader's skill: the author's session loads this copy and must not run it on its own plan.
    Built beside `dest` and moved into place, so `dest` is never half-made; an OSError leaves neither."""
    new = dest.with_name(dest.name + ".new")
    for old in (dest, new):     # an earlier assembly, and the leftover of one that failed
        if old.exists():
            shutil.rmtree(old)
    skills = source / "skills"
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, new, ignore=lambda d, names: ["review-plan"] if Path(d) == skills else [])
        shutil.copyfile(environment, new / "skills" / "fix-this" / "environment.md")
        new.rename(dest)
    except OSError:
        shutil.rmtree(new, ignore_errors=True)
        raise


def plugin_dir(runs_dir: Path, run: SkillRun) -> Path | None:
    """The run's own copy of the plugin; None for a run of a repo's own skill. The run's stored skill decides, not
    the config of the moment."""
    return runs_dir / run.id / "plugin" if is_cleave_skill(run.skill) else None
