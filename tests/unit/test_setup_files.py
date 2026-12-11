"""The wizard's config builders: a repo's YAML, project.yaml and the environment file, as `/add-project` writes them."""

from __future__ import annotations

import dataclasses
import re

import pytest
import yaml

from config.config_loader import load_config
from config.environment_file import environment_problem
from integrations.config.setup_files import (
    FIELD_DEFAULTS,
    EnvironmentFacts,
    ProjectAnswers,
    RepoAnswers,
    UnknownMark,
    environment_text,
    field_problems,
    needs_environment_file,
    project_yaml,
    repo_yaml,
)
from tests.unit.test_setup_agent_skeletons import PLACEHOLDER, PROMPT, TEMPLATE, skeleton

SAMPLE = RepoAnswers(repo_id="app", repo_display_name="App", tracker_label="app", provider="github",
                     token_var="GITHUB_TOKEN_VAR", default_branch="main", owner="acme", repo_name="app",
                     bug_types=("Bug", "Defect"), required_files=("local.properties",), build_env=("JAVA_HOME",),
                     test_command="make test", lint_command="make lint", build_command="make build")
GITLAB_SAMPLE = dataclasses.replace(SAMPLE, provider="gitlab", token_var="GITLAB_TOKEN_VAR",
                                    gitlab_url="https://gitlab.example.com", gitlab_project_path="acme/app")

JIRA = ProjectAnswers(
    project_id="acme", display_name="Acme",
    tracker={"provider": "jira", "jira": {
        "url": "https://tracker.example.com", "email": "bot@example.com", "project_key": "ACME",
        "trigger_labels": ["cleave", "app"], "ignore_labels": ["on-hold"],
        "statuses": {"todo": "To Do", "in_progress": "In Progress", "in_review": "In Review", "done": "Done"}}},
    tracker_vars={"token": "JIRA_TOKEN_VAR"}, bot_token_var="TELEGRAM_BOT_TOKEN", chat_id="-100123")
TRELLO = ProjectAnswers(
    project_id="acme", display_name="Acme",
    tracker={"provider": "trello", "trello": {
        "board_id": "board1", "trigger_labels": ["cleave"], "ignore_labels": [],
        "lists": {"todo": "l1", "in_progress": "l2", "in_review": "l3", "done": "l4"}}},
    tracker_vars={"api_key": "TRELLO_KEY_VAR", "token": "TRELLO_TOKEN_VAR"}, bot_token_var="TELEGRAM_BOT_TOKEN")

FACTS = EnvironmentFacts(
    repo_name="acme/app", tracker="Jira at tracker.example.com", forge="GitHub, acme/app", base_branch="main",
    bug_branch=FIELD_DEFAULTS["bug_branch"], task_branch=FIELD_DEFAULTS["task_branch"],
    required_files=("local.properties",), one_test="make test ONE=x", all_tests="make test", build="make build",
    lint="make lint", notes="The suite takes 4 minutes.", run_app="make run", plans=FIELD_DEFAULTS["plans"],
    commit="CONTRIBUTING.md", owns="The app; it talks to the API.", base_layer="None.", traps=())


def _env(monkeypatch):
    for var in ("GITHUB_TOKEN_VAR", "GITLAB_TOKEN_VAR", "JIRA_TOKEN_VAR", "TRELLO_KEY_VAR", "TRELLO_TOKEN_VAR",
                "TELEGRAM_BOT_TOKEN"):
        monkeypatch.setenv(var, "test-token")


def _write_config(tmp_path, project: str, repo: str, environment: str | None):
    (tmp_path / "global.yaml").write_text("os: mac\n")
    repos = tmp_path / "projects" / "acme" / "repos"
    repos.mkdir(parents=True)
    (tmp_path / "projects" / "acme" / "project.yaml").write_text(project)
    (repos / "app.yaml").write_text(repo)
    if environment is not None:
        (repos / "app.environment.md").write_text(environment)
    return repos


def _template() -> str:
    return TEMPLATE.read_text(encoding="utf-8")


# --- repo_yaml ---

@pytest.mark.parametrize("marker, answers", [("skill-github", SAMPLE), ("skill-gitlab", GITLAB_SAMPLE)])
def test_the_repo_yaml_is_the_prompts_skeleton_filled(marker, answers):
    assert repo_yaml(answers) == skeleton(marker)


@pytest.mark.parametrize("answers", [SAMPLE, GITLAB_SAMPLE])
def test_a_repo_yaml_loads(tmp_path, monkeypatch, answers):
    _env(monkeypatch)
    _write_config(tmp_path, project_yaml(JIRA), repo_yaml(answers), environment_text(_template(), FACTS))
    repo = load_config(str(tmp_path))[1]["acme"].repos["app"]
    assert repo.ticket_flow == "skill" and repo.vcs.provider == answers.provider
    assert repo.skill_flow.environment_file == "app.environment.md"
    assert repo.skill_flow.gates == {"test": "make test", "lint": "make lint", "build": "make build"}
    assert repo.skill_flow.required_files == ["local.properties"] and repo.skill_flow.build_env == ["JAVA_HOME"]


def test_no_gate_drops_gates():
    text = repo_yaml(dataclasses.replace(SAMPLE, test_command="", lint_command="", build_command=""))
    assert "gates" not in yaml.safe_load(text)["skill_flow"]
    assert "gates:" not in text


def test_one_gate_keeps_only_its_line():
    text = repo_yaml(dataclasses.replace(SAMPLE, test_command="", build_command=""))
    assert yaml.safe_load(text)["skill_flow"]["gates"] == {"lint": "make lint"}
    assert "test:" not in text and "build:" not in text


def test_own_skills_drop_the_environment_file_line(tmp_path, monkeypatch):
    _env(monkeypatch)
    text = repo_yaml(dataclasses.replace(SAMPLE, bug_skill="fix-bug", task_skill="do-task"))
    assert "environment_file" not in text
    _write_config(tmp_path, project_yaml(JIRA), text, None)
    repo = load_config(str(tmp_path))[1]["acme"].repos["app"]
    assert (repo.skill_flow.bug_skill, repo.skill_flow.task_skill) == ("fix-bug", "do-task")
    assert repo.skill_flow.environment_file == ""


def test_one_cleave_skill_keeps_the_environment_file_line():
    assert needs_environment_file("fix-bug", "cleave:implement-this")
    assert needs_environment_file("cleave:fix-this", "do-task")
    assert not needs_environment_file("fix-bug", "do-task")
    assert "environment_file" in repo_yaml(dataclasses.replace(SAMPLE, bug_skill="fix-bug"))


def test_repo_yaml_with_a_shared_forge_has_no_token_or_url():
    text = repo_yaml(dataclasses.replace(GITLAB_SAMPLE, shared_forge=True, gitlab_project_path="team/app"))
    assert "token" not in text and "url:" not in text
    assert 'project_id: "team/app"' in text
    assert yaml.safe_load(text)["vcs"] == {"provider": "gitlab",
                                           "gitlab": {"project_id": "team/app", "default_branch": "main"}}
    github = yaml.safe_load(repo_yaml(dataclasses.replace(SAMPLE, shared_forge=True)))["vcs"]
    assert github == {"provider": "github", "github": {"owner": "acme", "repo": "app", "default_branch": "main"}}


def test_repo_yaml_without_a_label_has_no_tracker_label_line():
    text = repo_yaml(dataclasses.replace(SAMPLE, tracker_label=""))
    assert "tracker_label" not in text
    assert '  enabled: true\n\nvcs:\n  provider: "github"\n' in text


def test_a_quote_and_a_backslash_in_a_command_round_trip():
    command = 'grep "a\\b" x'
    text = repo_yaml(dataclasses.replace(SAMPLE, test_command=command, repo_display_name='The "App"'))
    raw = yaml.safe_load(text)
    assert raw["skill_flow"]["gates"]["test"] == command
    assert raw["repo"]["name"] == 'The "App"'


# --- project_yaml ---

def test_project_yaml_for_jira_loads_without_the_staged_blocks(tmp_path, monkeypatch):
    _env(monkeypatch)
    text = project_yaml(JIRA)
    raw = yaml.safe_load(text)
    assert "parallelism" not in raw and "defaults" not in raw
    _write_config(tmp_path, text, repo_yaml(SAMPLE), environment_text(_template(), FACTS))
    project = load_config(str(tmp_path))[1]["acme"]
    assert project.config.tracker.provider == "jira" and "app" in project.repos


def test_project_yaml_for_trello_loads(tmp_path, monkeypatch):
    _env(monkeypatch)
    text = project_yaml(TRELLO)
    assert yaml.safe_load(text)["telegram"]["default_chat_id"] == ""
    _write_config(tmp_path, text, repo_yaml(SAMPLE), environment_text(_template(), FACTS))
    project = load_config(str(tmp_path))[1]["acme"]
    assert project.config.tracker.provider == "trello" and "app" in project.repos


def test_project_yaml_writes_the_org_forge_and_empty_labels():
    tracker = {"provider": "jira", "jira": {**JIRA.tracker["jira"], "trigger_labels": []}}
    text = project_yaml(dataclasses.replace(JIRA, tracker=tracker, forge={
        "provider": "gitlab", "url": "https://gitlab.example.com", "token_var": "INITECH_GITLAB_TOKEN"}))
    assert "    trigger_labels: []\n" in text
    assert ('vcs:\n  provider: gitlab\n  gitlab:\n    url: "https://gitlab.example.com"\n'
            '    token: "${INITECH_GITLAB_TOKEN}"\n') in text
    assert text.index("tracker:") < text.index("vcs:") < text.index("telegram:")
    github = project_yaml(dataclasses.replace(JIRA, forge={"provider": "github", "url": "",
                                                           "token_var": "ACME_GITHUB_TOKEN"}))
    assert '\n\nvcs:\n  provider: github\n  github:\n    token: "${ACME_GITHUB_TOKEN}"\n\ntelegram:\n' in github


def _step_28(provider: str, answers: ProjectAnswers) -> dict:
    text = PROMPT.read_text(encoding="utf-8")
    after = text.split(f"For {provider.capitalize()} projects, emit:", 1)[1]
    block = re.search(r"^```yaml\n(.*?)^```", after, re.M | re.S)[1]
    section = answers.tracker[provider]
    values = {"project_id": answers.project_id, "display_name": answers.display_name,
              "trigger_labels": ", ".join(f'"{x}"' for x in section["trigger_labels"]),
              "ignore_labels": ", ".join(f'"{x}"' for x in section["ignore_labels"])}
    if provider == "jira":
        values |= {"jira_url": section["url"], "jira_email": section["email"],
                   "project_key": section["project_key"],
                   **{f"status_{k}": v for k, v in section["statuses"].items()}}
    else:
        values |= {"board_id": section["board_id"], **{f"list_id_{k}": v for k, v in section["lists"].items()}}
    filled = PLACEHOLDER.sub(lambda m: values[m[1]], block)
    return yaml.safe_load(filled)


@pytest.mark.parametrize("provider, answers", [("jira", JIRA), ("trello", TRELLO)])
def test_project_yaml_matches_the_prompts_step_28(provider, answers):
    raw = yaml.safe_load(project_yaml(answers))
    assert {"project": raw["project"], "tracker": raw["tracker"]} == _step_28(provider, answers)


@pytest.mark.parametrize("var, expected", [("ACME_TELEGRAM_BOT_TOKEN", "${ACME_TELEGRAM_BOT_TOKEN}"),
                                           ("TELEGRAM_BOT_TOKEN", "${TELEGRAM_BOT_TOKEN}"), ("", None)])
def test_the_three_shapes_of_the_bot_token(var, expected):
    telegram = yaml.safe_load(project_yaml(dataclasses.replace(JIRA, bot_token_var=var)))["telegram"]
    assert telegram.get("bot_token") == expected
    assert ("bot_token" in telegram) == bool(var)
    assert telegram["default_chat_id"] == "-100123"


# --- environment_text ---

def test_the_template_holds_exactly_the_marks_the_filler_knows():
    text = environment_text(_template(), FACTS)
    assert environment_problem(text) is None
    assert "<<FILL:" not in text


def test_a_new_mark_in_the_template_raises_unknown_mark():
    with pytest.raises(UnknownMark) as caught:
        environment_text(_template() + "\n<<FILL: something new>>\n", dataclasses.replace(FACTS, traps=("x",)))
    assert str(caught.value) == "<<FILL: something new>>"


def test_the_facts_land_where_the_table_says():
    text = environment_text(_template(), FACTS)
    assert text.startswith("# Environment — acme/app on the Cleave host\n")
    assert "\nJira at tracker.example.com. Read-only" in text
    assert "\nGitHub, acme/app.\n" in text
    assert "- **Base branch:** main.\n" in text
    assert f"- **Branch name:** {FIELD_DEFAULTS['bug_branch']}\n" in text
    assert f"  for `fix-this`, {FIELD_DEFAULTS['task_branch']}\n" in text
    assert "- **Worktree path:** .claude/worktrees/<KEY>.\n" in text
    assert "git worktree add --no-track -b <branch> .claude/worktrees/<KEY> origin/main\n" in text
    assert "**Copy into the worktree before building:** local.properties.\n" in text
    assert "- One test class or file: make test ONE=x\n- All tests: make test\n- Build: make build\n" in text
    assert "- Linter: make lint\n- The suite takes 4 minutes.\n" in text
    assert "## Running the app\n\nmake run\n" in text
    assert f"In this order: {FIELD_DEFAULTS['plans']}.\n" in text
    assert "\nCONTRIBUTING.md. Cleave asks\n" in text
    assert "## What this repo owns\n\nThe app; it talks to the API.\n" in text
    assert "## Shared base layer\n\nNone.\n" in text


def test_empty_notes_drop_their_line_and_no_traps_drop_the_section():
    text = environment_text(_template(), dataclasses.replace(FACTS, notes="", traps=()))
    assert "- Linter: make lint\n- Iterate on one test" in text
    assert "## Traps" not in text and "Drop this section" not in text
    assert text.endswith("## Shared base layer\n\nNone.\n")


def test_traps_keep_the_section_without_its_drop_line():
    text = environment_text(_template(), dataclasses.replace(FACTS, traps=("Gradle needs JDK 17.", "No emulator.")))
    assert text.endswith("## Traps\n\nGradle needs JDK 17.\nNo emulator.\n")
    assert "Drop this section" not in text


def test_the_templates_own_paragraph_is_dropped():
    text = environment_text(_template(), FACTS)
    assert "The template of a repo's environment file" not in text
    assert "on the Cleave host\n\nThis checkout is Cleave's skill checkout." in text


def test_commands_not_given_are_written_none_and_no_files_nothing():
    text = environment_text(_template(), dataclasses.replace(
        FACTS, one_test="", all_tests="", build="", lint="", required_files=()))
    assert "- One test class or file: none\n- All tests: none\n- Build: none\n- Linter: none\n" in text
    assert "**Copy into the worktree before building:** nothing.\n" in text


def test_several_files_are_comma_separated():
    text = environment_text(_template(), dataclasses.replace(FACTS, required_files=("a.properties", "b/c.json")))
    assert "**Copy into the worktree before building:** a.properties, b/c.json.\n" in text


def test_no_run_app_and_no_commit_have_their_texts():
    text = environment_text(_template(), dataclasses.replace(FACTS, run_app="", commit=""))
    assert ("## Running the app\n\nIt cannot be run on this host, so the step is skipped and reported as not run "
            "(tested: partial)\n") in text
    assert "\nThe repo states no convention. Cleave asks\n" in text


# --- field_problems ---

GOOD = {
    "bug_types": ["Bug"], "test_all": "make test", "test_one": "make test ONE=x", "lint": "make lint",
    "build": "make build", "notes": "", "required_files": [{"path": "local.properties", "why": "the SDK path"}],
    "build_env": ["JAVA_HOME"], "bug_branch": FIELD_DEFAULTS["bug_branch"], "task_branch": FIELD_DEFAULTS["task_branch"],
    "run_app": "", "plans": FIELD_DEFAULTS["plans"], "commit": "", "owns": "The app.", "base_layer": "None.",
    "traps": ["No emulator."],
}
SECRETS = frozenset({"GITHUB_TOKEN_VAR", "TELEGRAM_BOT_TOKEN"})


def _with(**changes) -> dict:
    return {**GOOD, **changes}


@pytest.mark.parametrize("fields, name, text", [
    (_with(required_files=[{"path": "/etc/passwd", "why": ""}]), "required_files.0.path",
     "must be a path inside the repo, without '..'"),
    (_with(required_files=[{"path": "a/../../b", "why": ""}]), "required_files.0.path",
     "must be a path inside the repo, without '..'"),
    (_with(required_files=[{"path": "a", "why": ""}, {"path": "", "why": ""}]), "required_files.1.path",
     "must be a path inside the repo, without '..'"),
    (_with(required_files=[{"path": ".git/config", "why": ""}]), "required_files.0.path", "not inside .git"),
    (_with(required_files=[{"path": "sub/.GiT/hooks/pre-commit", "why": ""}]), "required_files.0.path",
     "not inside .git"),
    (_with(build_env=["java_home"]), "build_env.java_home", "is not an environment variable name"),
    (_with(build_env=["1JAVA"]), "build_env.1JAVA", "is not an environment variable name"),
    (_with(build_env=["GITHUB_TOKEN_VAR"]), "build_env.GITHUB_TOKEN_VAR", "Cleave's config reads a secret from it"),
    (_with(build_env=["ANTHROPIC_API_KEY"]), "build_env.ANTHROPIC_API_KEY", "with it claude bills an API key"),
    (_with(owns=""), "owns", "required"),
    (_with(base_layer="  "), "base_layer", "required"),
    (_with(test_all="make <<FILL: x>>"), "test_all", "holds a template mark"),
    (_with(traps=["ok", "<<FILL: the traps>>"]), "traps.1", "holds a template mark"),
    (_with(required_files=[{"path": "<<FILL: x>>", "why": ""}]), "required_files.0.path", "holds a template mark"),
    (_with(bug_types=[]), "bug_types", "must hold at least one name"),
    (_with(bug_types=[" "]), "bug_types", "must hold at least one name"),
])
def test_field_problems(fields, name, text):
    assert field_problems(fields, secret_vars=SECRETS) == {name: text}


VAR_REF = "the config replaces ${NAME} with the variable's value: write $NAME"


@pytest.mark.parametrize("fields, name", [
    (_with(test_all="make test ${ACME_GITLAB_TOKEN}"), "test_all"),
    (_with(lint="make lint ${X}"), "lint"),
    (_with(build="make ${X}"), "build"),
    (_with(required_files=[{"path": "conf/${X}.json", "why": ""}]), "required_files.0.path"),
    (_with(bug_types=["Bug", "${X}"]), "bug_types"),
])
def test_a_variable_reference_the_config_would_resolve_is_refused(fields, name):
    assert field_problems(fields, secret_vars=SECRETS) == {name: VAR_REF}


def test_a_dollar_name_without_braces_is_not_refused():
    assert field_problems(_with(test_all="make test HOME=$HOME", build="echo $X"), secret_vars=SECRETS) == {}


@pytest.mark.parametrize("fields, name", [
    *[(_with(**{key: "make x\nmake y"}), key)
      for key in ("test_all", "test_one", "lint", "build", "bug_branch", "task_branch", "plans", "commit")],
    (_with(test_all="make test\r"), "test_all"),
    (_with(lint="make lint\u2028rm -rf ."), "lint"),
    (_with(commit="feat: x\u2029"), "commit"),
    (_with(required_files=[{"path": "a.json\nb.json", "why": ""}]), "required_files.0.path"),
    (_with(build_env=["JAVA_HOME\n"]), "build_env.JAVA_HOME\n"),
    (_with(bug_types=["Bug\nTask"]), "bug_types"),
])
def test_a_line_break_in_a_one_line_field_is_refused(fields, name):
    assert field_problems(fields, secret_vars=SECRETS) == {name: "must be one line"}


def test_a_line_break_in_a_text_field_is_kept():
    assert field_problems(_with(notes="a\nb", owns="x\ny", run_app="1\n2"), secret_vars=SECRETS) == {}


def test_a_required_file_that_names_a_directory_is_refused():
    fields = _with(required_files=[{"path": "config-local/", "why": ""}])
    assert field_problems(fields, secret_vars=SECRETS) == {"required_files.0.path": "must be a file, not a directory"}


def test_good_fields_have_no_problem():
    assert field_problems(GOOD, secret_vars=SECRETS) == {}


def test_a_repo_with_its_own_skills_has_fewer_fields():
    own = {k: GOOD[k] for k in ("bug_types", "test_all", "lint", "build", "required_files", "build_env")}
    assert field_problems(own, secret_vars=SECRETS) == {}


def test_the_defaults_are_the_global_constraints_texts():
    assert FIELD_DEFAULTS == {
        "bug_types": ["Bug"],
        "bug_branch": "bugfix/<KEY>-<summary>, kebab case",
        "task_branch": "task/<KEY>-<summary>, kebab case",
        "plans": "the path the ticket names, then ai_instructions/<KEY>/",
        "base_layer": "None.",
    }


# --- git.cleave_attribution ---

def test_project_yaml_writes_no_git_block_unless_the_attribution_is_set():
    assert "git:" not in project_yaml(JIRA)
    assert project_yaml(dataclasses.replace(JIRA, cleave_attribution=None)) == project_yaml(JIRA)


@pytest.mark.parametrize("value, written", [(False, "false"), (True, "true")])
def test_project_yaml_writes_the_attribution_before_telegram(value, written):
    text = project_yaml(dataclasses.replace(JIRA, cleave_attribution=value))
    assert f"\n\ngit:\n  cleave_attribution: {written}\n\ntelegram:\n" in text
    assert yaml.safe_load(text)["git"] == {"cleave_attribution": value}
