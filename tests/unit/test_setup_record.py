"""The setup's record: one JSON file per setup, kept on disk while a setup moves through its states."""
import logging
import stat
from datetime import datetime, timezone

import pytest

from orchestrator.setup.record import CUT, SetupBusy, SetupRecord, SetupStore

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)


def _store(root):
    return SetupStore(root / "setup", now=lambda: NOW)


def _record(project_id="acme", repo_id="app", state="cloning"):
    return SetupRecord(project_id=project_id, repo_id=repo_id, mode="new_project", state=state,
                       answers={"repo": "acme/app", "token": "ACME_TOKEN"}, token_var="ACME_TOKEN")


def test_create_then_active_gives_the_record_back(tmp_path):
    store = _store(tmp_path)
    record = _record()
    store.create(record)
    got = store.active()
    assert got == record
    assert got.created_at == NOW.isoformat()
    assert got.updated_at == NOW.isoformat()
    assert store.get("acme", "app") == record
    assert store.get("acme", "other") is None


def test_the_directory_is_0700_and_the_file_0600(tmp_path):
    store = _store(tmp_path)
    store.create(_record())
    directory = store.dir_of("acme", "app")
    assert directory == tmp_path / "setup" / "acme" / "app"
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE((directory / "record.json").stat().st_mode) == 0o600
    assert [p.name for p in directory.iterdir()] == ["record.json"]


def test_a_second_setup_is_refused_while_one_is_not_done(tmp_path):
    store = _store(tmp_path)
    first = _record()
    store.create(first)
    with pytest.raises(SetupBusy) as caught:
        store.create(_record(repo_id="web"))
    assert caught.value.record == first
    assert store.get("acme", "web") is None


def test_a_done_record_does_not_block_and_is_written_over(tmp_path):
    store = _store(tmp_path)
    old = _record(state="done")
    old.error = "old"
    store.create(old)
    assert store.active() is None
    fresh = _record()
    store.create(fresh)
    assert store.get("acme", "app") == fresh
    assert store.get("acme", "app").error == ""
    assert store.active() == fresh


def test_save_refuses_a_state_it_does_not_know(tmp_path):
    store = _store(tmp_path)
    record = _record()
    store.create(record)
    record.state = "lost"
    with pytest.raises(ValueError):
        store.save(record)
    assert store.get("acme", "app").state == "cloning"


def test_save_stamps_updated_at(tmp_path):
    clock = [NOW]
    store = SetupStore(tmp_path / "setup", now=lambda: clock[0])
    record = _record()
    store.create(record)
    clock[0] = datetime(2026, 12, 8, 11, 0, tzinfo=timezone.utc)
    record.state = "drafting"
    store.save(record)
    got = store.get("acme", "app")
    assert got.created_at == NOW.isoformat()
    assert got.updated_at == "2026-12-08T11:00:00+00:00"


def test_recover_fails_a_cut_clone_and_a_cut_draft(tmp_path):
    store = _store(tmp_path)
    store.create(_record(state="cloning"))
    recovered = store.recover()
    assert [(r.repo_id, r.state, r.error) for r in recovered] == [("app", "clone_failed", CUT)]
    assert store.get("acme", "app").state == "clone_failed"
    assert store.get("acme", "app").error == CUT

    record = store.get("acme", "app")
    record.state, record.error = "drafting", ""
    store.save(record)
    recovered = store.recover()
    assert [(r.state, r.error) for r in recovered] == [("draft_failed", CUT)]
    assert store.get("acme", "app").state == "draft_failed"
    assert CUT == "cut by a restart"


def test_recover_leaves_review_and_written_alone(tmp_path):
    store = _store(tmp_path)
    for state in ("review", "written"):
        store.create(_record(state=state))
        assert store.recover() == []
        assert store.get("acme", "app").state == state
        assert store.get("acme", "app").error == ""
        record = store.get("acme", "app")
        record.state = "done"
        store.save(record)


def test_remove_deletes_only_the_records_directory(tmp_path):
    store = _store(tmp_path)
    sibling = _record(repo_id="web", state="done")
    store.create(sibling)
    record = _record()
    store.create(record)
    (store.dir_of("acme", "app") / "session").mkdir()
    store.remove(record)
    assert not store.dir_of("acme", "app").exists()
    assert store.get("acme", "web") == sibling
    assert (tmp_path / "setup" / "acme").is_dir()
    assert store.active() is None


def test_a_record_that_does_not_parse_is_skipped(tmp_path, caplog):
    store = _store(tmp_path)
    broken = store.dir_of("acme", "broken")
    broken.mkdir(parents=True)
    (broken / "record.json").write_text("{not json")
    store.create(_record(repo_id="app", state="drafting"))
    with caplog.at_level(logging.WARNING, logger="orchestrator.setup.record"):
        assert store.active().repo_id == "app"
        assert [r.repo_id for r in store.recover()] == ["app"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 2
    assert all(str(broken / "record.json") in w and "JSONDecodeError" in w for w in warnings)


def test_save_syncs_the_file_before_the_rename_then_the_directory(tmp_path, monkeypatch):
    from orchestrator.setup import record as record_module
    calls = []
    real_fsync, real_replace = record_module.os.fsync, record_module.os.replace

    def fsync(fd):
        calls.append(("fsync", "dir" if stat.S_ISDIR(record_module.os.fstat(fd).st_mode) else "file"))
        real_fsync(fd)

    def replace(src, dst):
        calls.append(("replace", "file"))
        real_replace(src, dst)

    monkeypatch.setattr(record_module.os, "fsync", fsync)
    monkeypatch.setattr(record_module.os, "replace", replace)
    _store(tmp_path).create(_record())
    assert calls == [("fsync", "file"), ("replace", "file"), ("fsync", "dir")]
