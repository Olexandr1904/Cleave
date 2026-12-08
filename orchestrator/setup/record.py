"""The setup's record: one JSON file per setup of the dashboard's wizard, at <root>/<project_id>/<repo_id>/record.json.
Only one record that is not done exists at a time."""
from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from orchestrator.reviewer.service import utcnow

logger = logging.getLogger(__name__)

STATES = ("cloning", "clone_failed", "drafting", "draft_failed", "review", "written", "done")
CUT = "cut by a restart"
_CUT_TO = {"cloning": "clone_failed", "drafting": "draft_failed"}
_FILE = "record.json"


@dataclass
class SetupRecord:
    project_id: str
    repo_id: str
    mode: str                      # "new_project" | "add_repo"
    state: str
    answers: dict                  # the wizard's payload, every secret replaced by its variable's name
    token_var: str
    made_clone: bool = False
    draft: dict | None = None      # the normalised draft
    draft_reply: str = ""          # the session's reply as returned, cut to 100 000 characters
    draft_cost_usd: float = 0.0
    draft_turns: int = 0
    fields: dict = field(default_factory=dict)
    uploads: list[dict] = field(default_factory=list)       # {"path", "size", "at"}
    env_added: list[str] = field(default_factory=list)      # names written to .env at Clone and draft
    build_env_added: list[str] = field(default_factory=list)
    files_written: list[str] = field(default_factory=list)
    error: str = ""
    created_at: str = ""
    updated_at: str = ""


class SetupBusy(Exception):
    """Another setup is not done; .record is that setup."""

    def __init__(self, record: SetupRecord) -> None:
        super().__init__(f"the setup of {record.project_id}/{record.repo_id} is not done")
        self.record = record


class SetupStore:
    def __init__(self, root: Path, *, now: Callable[[], datetime] = utcnow) -> None:
        self._root = root
        self._now = now

    def dir_of(self, project_id: str, repo_id: str) -> Path:
        return self._root / project_id / repo_id

    def create(self, record: SetupRecord) -> None:
        busy = self.active()
        if busy is not None:
            raise SetupBusy(busy)
        record.created_at = self._now().isoformat()
        self.save(record)

    def save(self, record: SetupRecord) -> None:
        if record.state not in STATES:
            raise ValueError(f"unknown setup state {record.state!r}")
        record.updated_at = self._now().isoformat()
        directory = self.dir_of(record.project_id, record.repo_id)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory.chmod(0o700)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".record.", suffix=".tmp")  # mode 0600
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(asdict(record), f, indent=2)
                f.flush()
                os.fsync(f.fileno())     # a power cut after the rename never leaves an empty or a short record
            os.replace(tmp, directory / _FILE)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        dir_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dir_fd)             # and the rename itself is on disk
        finally:
            os.close(dir_fd)

    def active(self) -> SetupRecord | None:
        return next((r for r in self._records() if r.state != "done"), None)

    def get(self, project_id: str, repo_id: str) -> SetupRecord | None:
        path = self.dir_of(project_id, repo_id) / _FILE
        return self._load(path) if path.is_file() else None

    def remove(self, record: SetupRecord) -> None:
        shutil.rmtree(self.dir_of(record.project_id, record.repo_id), ignore_errors=True)

    def recover(self) -> list[SetupRecord]:
        """A record in cloning or drafting at the daemon's start was cut by a restart: it becomes the failed state."""
        cut = []
        for record in self._records():
            if record.state in _CUT_TO:
                record.state, record.error = _CUT_TO[record.state], CUT
                self.save(record)
                cut.append(record)
        return cut

    def _records(self) -> Iterator[SetupRecord]:
        for path in sorted(self._root.glob(f"*/*/{_FILE}")):
            record = self._load(path)
            if record is not None:
                yield record

    @staticmethod
    def _load(path: Path) -> SetupRecord | None:
        try:
            return SetupRecord(**json.loads(path.read_text(encoding="utf-8")))
        except (ValueError, TypeError) as e:
            logger.warning("Setup record %s does not parse (%s); skipped", path, type(e).__name__)
            return None
