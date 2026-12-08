"""The daemon builds the wizard's setup service, and the wizard's old path through the staged flow is gone."""
from __future__ import annotations

import inspect
from pathlib import Path

import pytest

import main
from config.schemas import GlobalConfig, TelegramConfig
from dashboard.web import create_app

ROOT = Path(__file__).resolve().parents[2]


def global_config(*, chat: str) -> GlobalConfig:
    return GlobalConfig(telegram=TelegramConfig(default_chat_id=chat))


def test_the_service_is_built_beside_the_skill_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    svc = main._setup_service(global_config(chat="1"), config_dir="config",
                              skill_dir=tmp_path / "data" / "skill",
                              llm=object(), read_model=lambda: "m", secret_paths=[])
    assert svc.view() is None
    assert svc.store.dir_of("acme", "app") == tmp_path / "data" / "setup" / "acme" / "app"
    assert svc._config_dir == Path(tmp_path / "config").absolute()     # as the restart's check takes it


def test_create_app_has_no_atlas_argument():
    assert not {"atlas_fn", "rescan", "env_path"} & set(inspect.signature(create_app).parameters)


def test_the_old_modules_are_gone():
    # The repo's files, not find_spec: the venv's editable install finds a module in the checkout it was made from.
    for name in ("dashboard.project_create", "dashboard.atlas_runner", "dashboard.setup_workspace"):
        assert not ROOT.joinpath(*name.split(".")).with_suffix(".py").exists()


def test_the_prompt_has_no_orchestrator_mode():
    text = (ROOT / ".claude" / "project-setup-agent.md").read_text()
    assert "orchestrator mode)" not in text.split("## Operation: List")[0].split("### The skill flow")[1]
    assert "meta/input.md" not in text


@pytest.mark.parametrize("dry_run, recovered", [(False, 1), (True, 0)])
def test_a_dry_run_settles_no_setup(tmp_path, monkeypatch, dry_run, recovered):
    """recover() writes the record a restart cut: a dry run writes nothing."""
    from orchestrator.setup.service import SetupService
    from tests.unit.test_main_skillflow import _run_main

    calls: list[str] = []
    monkeypatch.setattr(SetupService, "recover", lambda self: calls.append("recover"))
    _run_main(tmp_path, monkeypatch, dry_run=dry_run)
    assert len(calls) == recovered
