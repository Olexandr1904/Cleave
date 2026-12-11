"""Commit attribution on the dashboard: global.yaml's git.cleave_attribution, read and written by the Settings view."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from starlette.applications import Starlette
from starlette.testclient import TestClient

from config.config_loader import load_config
from dashboard.commit_attribution import build_attribution_routes
from dashboard.telegram_language import YamlEditError, set_yaml_value

GLOBAL = """\
# the daemon's config
os: mac

logging:
  level: INFO
"""
JSON = {"Content-Type": "application/json"}
URL = "/api/settings/commit-attribution"


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


# --- The YAML edit -------------------------------------------------------------------------------------------------

def test_appends_a_git_block_keeping_everything_else(tmp_path):
    path = _write(tmp_path / "global.yaml", GLOBAL)
    set_yaml_value(path, "git", "cleave_attribution", False, "false")
    assert path.read_text(encoding="utf-8") == GLOBAL + "git:\n  cleave_attribution: false\n"


def test_replaces_the_value_and_keeps_its_comment(tmp_path):
    path = _write(tmp_path / "global.yaml", GLOBAL + "git:\n  cleave_attribution: false   # the forge wants mine\n")
    set_yaml_value(path, "git", "cleave_attribution", True, "true")
    assert path.read_text(encoding="utf-8") == GLOBAL + "git:\n  cleave_attribution: true   # the forge wants mine\n"


def test_refuses_a_flow_style_git_block_and_leaves_the_file(tmp_path):
    text = GLOBAL + "git: {cleave_attribution: true}\n"
    path = _write(tmp_path / "global.yaml", text)
    with pytest.raises(YamlEditError, match="the git section is not a block"):
        set_yaml_value(path, "git", "cleave_attribution", False, "false")
    assert path.read_text(encoding="utf-8") == text


# --- Routes ---------------------------------------------------------------------------------------------------------

@pytest.fixture
def config(tmp_path):
    _write(tmp_path / "global.yaml", GLOBAL)
    repos = tmp_path / "projects" / "acme" / "repos"
    repos.mkdir(parents=True)
    _write(tmp_path / "projects" / "acme" / "project.yaml", "project:\n  id: acme\n")
    _write(repos / "app.yaml", "repo:\n  id: app\n")
    global_config, _ = load_config(str(tmp_path))
    return tmp_path, global_config


def _client(config) -> TestClient:
    config_dir, global_config = config
    return TestClient(Starlette(routes=build_attribution_routes(global_config, str(config_dir))))


def test_get_reads_the_default(config):
    assert _client(config).get(URL).json() == {"enabled": True}


def test_put_writes_global_yaml_and_the_next_load_takes_it(config):
    config_dir, global_config = config
    client = _client(config)
    r = client.put(URL, json={"enabled": False}, headers=JSON)
    assert r.status_code == 200 and r.json() == {"enabled": False}
    assert (config_dir / "global.yaml").read_text(encoding="utf-8") == GLOBAL + "git:\n  cleave_attribution: false\n"
    assert global_config.cleave_attribution is False and client.get(URL).json() == {"enabled": False}
    reloaded, projects = load_config(str(config_dir))
    assert reloaded.cleave_attribution is False and projects["acme"].repos["app"].git.cleave_attribution is False
    assert client.put(URL, json={"enabled": True}, headers=JSON).json() == {"enabled": True}
    assert yaml.safe_load((config_dir / "global.yaml").read_text(encoding="utf-8"))["git"] == {
        "cleave_attribution": True}


@pytest.mark.parametrize("body", [{}, {"enabled": "false"}, {"enabled": 0}, {"enabled": None}, [True]])
def test_put_refuses_what_is_not_true_or_false(config, body):
    config_dir, global_config = config
    r = _client(config).put(URL, json=body, headers=JSON)
    assert r.status_code == 400 and "enabled" in r.json()["error"]
    assert (config_dir / "global.yaml").read_text(encoding="utf-8") == GLOBAL and global_config.cleave_attribution


def test_put_refuses_a_cross_site_request(config):
    config_dir, global_config = config
    client = _client(config)
    assert client.put(URL, content='{"enabled": false}', headers={"Content-Type": "text/plain"}).status_code == 403
    assert client.put(URL, json={"enabled": False}, headers={**JSON, "Origin": "https://evil.example"}).status_code == 403
    assert (config_dir / "global.yaml").read_text(encoding="utf-8") == GLOBAL and global_config.cleave_attribution


def test_put_refuses_a_git_section_it_cannot_edit(config):
    config_dir, global_config = config
    text = GLOBAL + "git: {cleave_attribution: true}\n"
    _write(config_dir / "global.yaml", text)
    r = _client(config).put(URL, json={"enabled": False}, headers=JSON)
    assert r.status_code == 409 and r.json()["error"].startswith("global.yaml: the git section is not a block")
    assert (config_dir / "global.yaml").read_text(encoding="utf-8") == text and global_config.cleave_attribution


def test_the_dashboard_serves_the_route(config):
    from dashboard.web import create_app
    config_dir, global_config = config
    app = create_app(bus=None, store=None, global_config=global_config, projects={}, config_dir=str(config_dir))
    assert TestClient(app).get(URL).json() == {"enabled": True}


def test_fills_an_empty_git_block_that_ends_the_file_without_a_newline(tmp_path):
    path = _write(tmp_path / "global.yaml", GLOBAL + "git:")
    set_yaml_value(path, "git", "cleave_attribution", False, "false")
    assert path.read_text(encoding="utf-8") == GLOBAL + "git:\n  cleave_attribution: false\n"
