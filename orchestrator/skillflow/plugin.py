"""Cleave's own Claude Code plugin, `cleave`, which carries the skills a run of the skill flow can name."""
from __future__ import annotations

from pathlib import Path

# Found from this file, so it holds wherever Cleave's checkout lives: the repo root is two directories up.
PLUGIN_SOURCE: Path = Path(__file__).resolve().parents[2] / "plugins" / "cleave"
