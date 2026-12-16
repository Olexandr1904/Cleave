from __future__ import annotations

import logging
import re

import pytest
import yaml

from config.config_loader import ConfigError, load_config

REPO = {"vcs": {"provider": "github", "github": {"token": "${GITHUB_TOKEN}", "owner": "acme", "repo": "app"}}}

VALID = {"bug_skill": "fix-this", "task_skill": "implement-this", "notes_dir": "ai_instructions/{key}",
         "worktree_dir": ".claude/worktrees/{key}"}


@pytest.fixture(autouse=True)
def _github_token(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")


def load_repo(tmp_path, overrides, global_yaml="os: mac\n", project_yaml="project:\n  id: p1\n"):
    """The repo loaded through the whole hierarchy: a minimal repo YAML with `overrides` as its top-level keys."""
    (tmp_path / "global.yaml").write_text(global_yaml)
    pdir = tmp_path / "projects" / "p1"
    (pdir / "repos").mkdir(parents=True, exist_ok=True)
    (pdir / "project.yaml").write_text(project_yaml)
    (pdir / "repos" / "r1.yaml").write_text(yaml.safe_dump({**REPO, **overrides}))
    _, projects = load_config(str(tmp_path))
    return projects["p1"].repos["r1"]

BOTH = "# Environment\n\n## What this repo owns\nThe app.\n\n## Shared base layer\nNone.\n"

def environment(tmp_path, name="r1.environment.md"):
    """An environment file beside the repo's YAML, with the sections a Cleave skill needs; its name as
    `environment_file` writes it."""
    repos = tmp_path / "projects" / "p1" / "repos"
    repos.mkdir(parents=True, exist_ok=True)
    (repos / name).write_text(BOTH)
    return name


def test_a_repo_without_a_section_is_loaded_and_not_served(tmp_path):
    assert load_repo(tmp_path, {}).skill_flow_set is False
    assert load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": None}).skill_flow_set is False

def test_a_section_is_validated_and_served_whatever_the_flow(tmp_path):
    for flow in ({}, {"ticket_flow": "staged"}, {"ticket_flow": "both"}, {"ticket_flow": "skill"}):
        assert load_repo(tmp_path, {**flow, "skill_flow": VALID}).skill_flow_set is True
        with pytest.raises(ConfigError) as e:
            load_repo(tmp_path, {**flow, "skill_flow": {"notes_dir": "/abs"}})
        assert e.value.field == "skill_flow.notes_dir"

def test_both_parses_the_section(tmp_path):
    repo = load_repo(tmp_path, {"ticket_flow": "both", "skill_flow": {**VALID, "gates": {"test": "./gradlew test"}}})
    assert repo.skill_flow_set and repo.skill_flow.gate_rounds == 2
    assert repo.skill_flow.timeout_seconds == 14400 and repo.skill_flow.bug_types == ["Bug"]

def test_skill_is_a_flow_of_its_own(tmp_path):
    repo = load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": VALID})
    assert repo.ticket_flow == "skill" and repo.skill_flow.bug_skill == VALID["bug_skill"]

@pytest.mark.parametrize("data, field_name", [
    ({"ticket_flow": "skill", "skill_flow": {**VALID, "notes_dir": "notes"}}, "skill_flow.notes_dir"),
    ({"ticket_flow": "neither"}, "ticket_flow"),
])
def test_skill_is_validated_like_both(tmp_path, data, field_name):
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, data)
    assert e.value.field == field_name

@pytest.mark.parametrize("change, field", [
    ({"ticket_flow": "both", "skill_flow": {**VALID, "bug_skill": ""}}, "skill_flow.bug_skill"),
    ({"ticket_flow": "both", "skill_flow": {**VALID, "task_skill": "a b"}}, "skill_flow.task_skill"),
    ({"ticket_flow": "both", "skill_flow": {**VALID, "notes_dir": "notes"}}, "skill_flow.notes_dir"),          # no {key}
    ({"ticket_flow": "both", "skill_flow": {**VALID, "notes_dir": "/abs/{key}"}}, "skill_flow.notes_dir"),
    ({"ticket_flow": "both", "skill_flow": {**VALID, "worktree_dir": "../wt/{key}"}}, "skill_flow.worktree_dir"),
    ({"ticket_flow": "both", "skill_flow": {**VALID, "worktree_dir": "{key}/{pr}"}}, "skill_flow.worktree_dir"),
    ({"ticket_flow": "both", "skill_flow": {**VALID, "required_files": ["../x"]}}, "skill_flow.required_files"),
    ({"ticket_flow": "both", "skill_flow": {**VALID, "gates": {"deploy": "x"}}}, "skill_flow.gates"),
    ({"ticket_flow": "both", "skill_flow": {**VALID, "gate_rounds": -1}}, "skill_flow.gate_rounds"),
    ({"ticket_flow": "both", "skill_flow": {**VALID, "timeout_seconds": 0}}, "skill_flow.timeout_seconds"),
    ({"ticket_flow": "both", "skill_flow": {**VALID, "build_env": ["GITHUB_TOKEN"]}}, "skill_flow.build_env"),  # the repo's token variable
    ({"ticket_flow": "both", "skill_flow": {**VALID, "build_env": ["ANTHROPIC_API_KEY"]}}, "skill_flow.build_env"),
    ({"ticket_flow": "both", "skill_flow": {**VALID, "unknown": 1}}, "skill_flow"),
    ({"ticket_flow": "both", "skill_flow": {**VALID, "host_notes": ["No emulator"]}}, "skill_flow.host_notes"),
    ({"ticket_flow": "both", "skill_flow": {**VALID, "effort": 5}}, "skill_flow.effort"),
])
def test_bad_config_names_the_field(tmp_path, change, field):
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, change)
    assert e.value.field == field

def test_both_on_gitlab_loads(tmp_path):
    vcs = {"provider": "gitlab", "gitlab": {"project_id": "acme/app"}}
    assert load_repo(tmp_path, {"ticket_flow": "both", "skill_flow": VALID, "vcs": vcs}).skill_flow_set

def test_skill_is_allowed_on_gitlab(tmp_path):
    vcs = {"provider": "gitlab", "gitlab": {"project_id": "acme/app"}}
    repo = load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": VALID, "vcs": vcs})
    assert repo.ticket_flow == "skill" and repo.vcs.provider == "gitlab"

NO_CLONE_TARGET = {"provider": "gitlab", "gitlab": {"project_id": 123}}   # a numeric id, and no git.clone_url

def test_a_gitlab_repo_with_no_clone_target_stops_the_load(tmp_path):
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": VALID, "vcs": NO_CLONE_TARGET})
    assert e.value.field == "git.clone_url"

def test_a_gitlab_url_left_empty_in_the_yaml_loads_as_gitlab_com(tmp_path):
    vcs = {"provider": "gitlab", "gitlab": {"project_id": "acme/app", "url": None}}
    assert load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": VALID, "vcs": vcs}).ticket_flow == "skill"

def test_a_gitlab_url_with_a_password_stops_the_load_without_quoting_it(tmp_path):
    vcs = {"provider": "gitlab", "gitlab": {"project_id": "acme/app", "url": "https://octo:secret@gitlab.com"}}
    with pytest.raises(ConfigError, match="no user or password") as e:
        load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": VALID, "vcs": vcs})
    assert "secret" not in str(e.value)

def test_a_repo_without_a_section_needs_no_clone_target(tmp_path):
    assert load_repo(tmp_path, {"vcs": NO_CLONE_TARGET}).skill_flow_set is False

def test_a_section_needs_a_clone_target_whatever_the_flow(tmp_path):
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"ticket_flow": "both", "skill_flow": VALID, "vcs": NO_CLONE_TARGET})
    assert e.value.field == "git.clone_url"

def test_bug_types_as_a_bare_string_is_an_error(tmp_path):
    """A bare string would be matched character by character."""
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"ticket_flow": "both", "skill_flow": {**VALID, "bug_types": "Bug"}})
    assert e.value.field == "skill_flow.bug_types"

def test_build_env_refuses_a_variable_the_project_config_reads(tmp_path, monkeypatch):
    """The tracker token is read in project.yaml: the session holds no tracker variable."""
    monkeypatch.setenv("JIRA_TOKEN", "test-jira-token")
    project_yaml = ('project:\n  id: p1\ntracker:\n  provider: jira\n  jira:\n    url: https://acme.example\n'
                    '    token: "${JIRA_TOKEN}"\n')
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"ticket_flow": "both", "skill_flow": {**VALID, "build_env": ["JIRA_TOKEN"]}},
                  project_yaml=project_yaml)
    assert e.value.field == "skill_flow.build_env"

def test_build_env_refuses_every_variable_a_config_string_reads(tmp_path, monkeypatch):
    """Not only the first ${VAR} of a string: the token here is its second."""
    monkeypatch.setenv("GH_USER", "octo"); monkeypatch.setenv("GH_TOKEN", "test-gh-token")
    git = {"clone_url": "https://${GH_USER}:${GH_TOKEN}@github.com/acme/app.git"}
    with pytest.raises(ConfigError, match="must not pass GH_TOKEN") as e:
        load_repo(tmp_path, {"git": git, "ticket_flow": "both", "skill_flow": {**VALID, "build_env": ["GH_TOKEN"]}})
    assert e.value.field == "skill_flow.build_env"

@pytest.mark.parametrize("level", ["global", "project"])
def test_build_env_refuses_a_later_variable_of_the_global_or_project_config(tmp_path, monkeypatch, level):
    monkeypatch.setenv("FIRST", "a"); monkeypatch.setenv("SECOND", "b")
    yaml_text = 'telegram:\n  bot_token: "${FIRST}:${SECOND}"\n'
    kwargs = ({"global_yaml": "os: mac\n" + yaml_text} if level == "global"
              else {"project_yaml": "project:\n  id: p1\n" + yaml_text})
    with pytest.raises(ConfigError, match="must not pass SECOND"):
        load_repo(tmp_path, {"ticket_flow": "both", "skill_flow": {**VALID, "build_env": ["SECOND"]}}, **kwargs)

@pytest.mark.parametrize("notes_dir, worktree_dir", [
    ("work/{key}", "work/{key}"),                                   # one directory
    ("work/{key}", "work/{key}/tree"),                              # the worktree inside the notes
    (".claude/worktrees/{key}/notes", ".claude/worktrees/{key}"),   # the notes inside the worktree
    ("Work/{key}", "work/{key}/"),                                  # the same on the host's APFS
])
def test_notes_and_worktree_directories_that_overlap_are_an_error(tmp_path, notes_dir, worktree_dir):
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"ticket_flow": "both",
                             "skill_flow": {**VALID, "notes_dir": notes_dir, "worktree_dir": worktree_dir}})
    assert "skill_flow.notes_dir" in str(e.value) and "skill_flow.worktree_dir" in str(e.value)

def test_notes_and_worktree_directories_side_by_side_are_fine(tmp_path):
    repo = load_repo(tmp_path, {"ticket_flow": "both", "skill_flow": {
        **VALID, "notes_dir": "work/{key}-notes", "worktree_dir": "work/{key}"}})
    assert repo.skill_flow.worktree_dir == "work/{key}"

def test_build_env_refuses_a_variable_the_global_config_reads(tmp_path, monkeypatch):
    """The Telegram bot token is read in global.yaml: the session holds no Telegram variable."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-bot-token")
    global_yaml = 'os: mac\ntelegram:\n  bot_token: "${TELEGRAM_BOT_TOKEN}"\n'
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"ticket_flow": "both", "skill_flow": {**VALID, "build_env": ["TELEGRAM_BOT_TOKEN"]}},
                  global_yaml=global_yaml)
    assert e.value.field == "skill_flow.build_env"

CLEAVE = {**VALID, "bug_skill": "cleave:fix-this", "task_skill": "cleave:implement-this",
          "environment_file": "r1.environment.md"}

def test_cleaves_skills_load_with_their_environment_file(tmp_path):
    environment(tmp_path)
    flow = load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": CLEAVE}).skill_flow
    assert flow.environment_file == "r1.environment.md"
    assert flow.environment_path == str(tmp_path / "projects" / "p1" / "repos" / "r1.environment.md")

def test_one_cleave_skill_and_one_of_the_repos_load(tmp_path):
    environment(tmp_path)
    flow = load_repo(tmp_path, {"ticket_flow": "both", "skill_flow": {**CLEAVE, "task_skill": "implement-this"}}).skill_flow
    assert (flow.bug_skill, flow.task_skill) == ("cleave:fix-this", "implement-this")

def test_the_environment_file_may_stay_while_no_skill_is_cleaves(tmp_path):
    environment(tmp_path)
    flow = load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": {**VALID, "environment_file": "r1.environment.md"}}).skill_flow
    assert flow.environment_path.endswith("r1.environment.md")

def test_a_repos_own_skills_need_no_environment_file(tmp_path):                  # guard
    flow = load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": VALID}).skill_flow
    assert (flow.environment_file, flow.environment_path) == ("", "")

def test_the_yaml_cannot_set_the_resolved_path(tmp_path):                        # guard: an unknown field, as today
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": {**VALID, "environment_path": "/x"}})
    assert e.value.field == "skill_flow"

def test_an_environment_file_that_is_set_must_exist_whoever_the_skills_are(tmp_path):
    with pytest.raises(ConfigError, match=re.escape("names no file: missing.md")) as e:
        load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": {**VALID, "environment_file": "missing.md"}})
    assert e.value.field == "skill_flow.environment_file"

@pytest.mark.parametrize("name", ["Cleave:fix-this", "acme:fix-this"])
def test_a_name_that_only_looks_like_cleaves_is_the_repos_own(tmp_path, name):   # guard
    assert load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": {**VALID, "bug_skill": name}}).skill_flow.bug_skill == name

@pytest.mark.parametrize("change, field, message", [
    ({"bug_skill": "cleave:review"}, "skill_flow.bug_skill", "Cleave has no skill 'cleave:review'"),
    ({"task_skill": "cleave:"}, "skill_flow.task_skill", "Cleave has no skill 'cleave:'"),
    ({"environment_file": ""}, "skill_flow.environment_file", "is needed when a skill is Cleave's"),
    ({"bug_skill": "fix-this", "environment_file": ""},                        # guard: only task_skill is Cleave's
     "skill_flow.environment_file", "is needed when a skill is Cleave's"),
    ({"environment_file": "missing.md"}, "skill_flow.environment_file", "names no file: missing.md"),
    ({"environment_file": "../r1.environment.md"}, "skill_flow.environment_file", "without '..'"),
    ({"environment_file": "/etc/hosts"}, "skill_flow.environment_file", "without '..'"),
    ({"environment_file": ["r1.environment.md"]}, "skill_flow.environment_file", "without '..'"),
    ({"environment_file": "adir"}, "skill_flow.environment_file", "names no file: adir"),
    ({"notes_dir": "notes/{key}"}, "skill_flow.notes_dir", "must be 'ai_instructions/{key}' when a skill is Cleave's"),
])
def test_a_cleave_skill_config_is_refused(tmp_path, change, field, message):
    environment(tmp_path)
    (tmp_path / "projects" / "p1" / "repos" / "adir").mkdir()
    with pytest.raises(ConfigError, match=re.escape(message)) as e:
        load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": {**CLEAVE, **change}})
    assert e.value.field == field

def test_a_staged_repo_is_checked_too(tmp_path):
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"ticket_flow": "staged", "skill_flow": {**CLEAVE, "environment_file": "missing.md"}})
    assert e.value.field == "skill_flow.environment_file"

def test_plan_review_is_on_by_default(tmp_path):
    assert load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": VALID}).skill_flow.plan_review is True

def test_plan_review_can_be_turned_off(tmp_path):
    flow = load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": {**VALID, "plan_review": False}}).skill_flow
    assert flow.plan_review is False

@pytest.mark.parametrize("value, shown", [("no", "'no'"), (1, "1")])
def test_plan_review_must_be_true_or_false(tmp_path, value, shown):
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": {**VALID, "plan_review": value}})
    assert str(e.value).startswith(f"skill_flow.plan_review must be true or false (got {shown})")
    assert e.value.field == "skill_flow.plan_review"

def test_base_aware_gates_are_on_by_default_and_can_be_turned_off(tmp_path):
    assert load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": VALID}).skill_flow.base_aware_gates is True
    flow = load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": {**VALID, "base_aware_gates": False}}).skill_flow
    assert flow.base_aware_gates is False

def test_base_aware_gates_must_be_true_or_false(tmp_path):
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": {**VALID, "base_aware_gates": "yes"}})
    assert str(e.value).startswith("skill_flow.base_aware_gates must be true or false (got 'yes')")
    assert e.value.field == "skill_flow.base_aware_gates"

@pytest.mark.parametrize("name", ["bug_skill", "task_skill"])
def test_the_readers_skill_is_no_ticket_skill(tmp_path, name):                  # guard
    environment(tmp_path)
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": {**CLEAVE, name: "cleave:review-plan"}})
    assert str(e.value).startswith(f"skill_flow.{name}: Cleave has no skill 'cleave:review-plan'")
    assert e.value.field == f"skill_flow.{name}"

SKILL_ONLY_DIRS = {"notes_dir": "ai_instructions/{key}", "worktree_dir": ".claude/worktrees/{key}"}

def test_a_repo_that_names_no_skill_gets_cleaves(tmp_path):
    environment(tmp_path)
    flow = load_repo(tmp_path, {"ticket_flow": "skill",
                                "skill_flow": {**SKILL_ONLY_DIRS, "environment_file": "r1.environment.md"}}).skill_flow
    assert (flow.bug_skill, flow.task_skill) == ("cleave:fix-this", "cleave:implement-this")

def test_the_default_skills_need_the_environment_file(tmp_path):
    with pytest.raises(ConfigError, match="is needed when a skill is Cleave's") as e:
        load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": SKILL_ONLY_DIRS})
    assert e.value.field == "skill_flow.environment_file"

def test_an_empty_skill_name_is_still_refused(tmp_path):                              # guard
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": {**VALID, "bug_skill": ""}})
    assert e.value.field == "skill_flow.bug_skill"

@pytest.mark.parametrize("text, message", [
    ("## What this repo owns\n", "skill_flow.environment_file lacks the section '## Shared base layer': r1.environment.md"),
    (BOTH + "<<FILL: the base branch>>\n",
     "skill_flow.environment_file is not filled in: r1.environment.md still holds <<FILL: the base branch>>"),
])
def test_a_cleave_skills_environment_file_must_be_usable(tmp_path, text, message):
    (tmp_path / "projects" / "p1" / "repos").mkdir(parents=True)
    (tmp_path / "projects" / "p1" / "repos" / "r1.environment.md").write_text(text)
    with pytest.raises(ConfigError, match=re.escape(message)) as e:
        load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": {**CLEAVE}})
    assert e.value.field == "skill_flow.environment_file"

def test_an_environment_file_that_is_no_text_is_not_read(tmp_path):
    (tmp_path / "projects" / "p1" / "repos").mkdir(parents=True)
    (tmp_path / "projects" / "p1" / "repos" / "r1.environment.md").write_bytes(b"\xff\xfe\x00")
    message = "skill_flow.environment_file not read: r1.environment.md (UnicodeDecodeError)"
    with pytest.raises(ConfigError, match=re.escape(message)) as e:
        load_repo(tmp_path, {"ticket_flow": "skill", "skill_flow": CLEAVE})
    assert e.value.field == "skill_flow.environment_file"

def test_a_repos_own_skills_environment_file_is_not_judged(tmp_path):                 # guard
    repos = tmp_path / "projects" / "p1" / "repos"
    repos.mkdir(parents=True)
    (repos / "r1.environment.md").write_text("# Environment\n")
    flow = load_repo(tmp_path, {"ticket_flow": "skill",
                                "skill_flow": {**VALID, "environment_file": "r1.environment.md"}}).skill_flow
    assert flow.environment_path == str(repos / "r1.environment.md")


# --- base_rules ---

def test_base_rules_default_to_none(tmp_path):
    assert load_repo(tmp_path, {"skill_flow": VALID}).skill_flow.base_rules == []

def test_base_rules_load(tmp_path):
    rules = [{"labels": ["FeatureTest"], "base": "feature/{key}", "branch": "{key}"},
             {"branch_exists": "feature/{key}", "base": "feature/{key}", "branch": "{key}"},
             {"mr_in_ticket": True, "base": "{mr_branch}"},
             {"mr_in_ticket": True, "mr_names": True, "base": "{mr_branch}"},
             {"types": ["Bug", "Sub-bug"], "priorities": ["Urgent", "Blocker"], "base": "stage"}]
    assert load_repo(tmp_path, {"skill_flow": {**VALID, "base_rules": rules}}).skill_flow.base_rules == rules

@pytest.mark.parametrize("rules, message", [
    ({"base": "stage"}, "skill_flow.base_rules must be a list of rules"),
    (["stage"], "skill_flow.base_rules[0] must be a mapping"),
    ([{"labels": ["X"], "base": "stage", "target": "x"}], "skill_flow.base_rules[0]: unknown key 'target'"),
    ([{"base": "stage"}], "skill_flow.base_rules[0] needs a condition"),
    ([{"labels": ["X"]}], "skill_flow.base_rules[0] needs a base"),
    ([{"labels": ["X"], "base": ""}], "skill_flow.base_rules[0] needs a base"),
    ([{"labels": "X", "base": "stage"}], "skill_flow.base_rules[0].labels must be a list of names"),
    ([{"types": [], "base": "stage"}], "skill_flow.base_rules[0].types must be a list of names"),
    ([{"mr_in_ticket": "yes", "base": "stage"}], "skill_flow.base_rules[0].mr_in_ticket must be true"),
    ([{"branch_exists": "", "base": "stage"}], "skill_flow.base_rules[0].branch_exists must be a branch name"),
    ([{"labels": ["X"], "base": "{mr_branch}"}],
     "skill_flow.base_rules[0].base: {mr_branch} is filled only with mr_in_ticket"),
    ([{"labels": ["X"], "base": "{nope}"}], "skill_flow.base_rules[0].base: unknown placeholder {nope}"),
    ([{"mr_in_ticket": True, "base": "stage", "branch": "{mr_branch}"}],
     "skill_flow.base_rules[0].branch: unknown placeholder {mr_branch}"),
    ([{"labels": ["X"], "base": "stage"}, {"labels": ["X"]}], "skill_flow.base_rules[1] needs a base"),
    ([{"mr_in_ticket": True, "mr_names": "yes", "base": "stage"}], "skill_flow.base_rules[0].mr_names must be true"),
    ([{"labels": ["X"], "mr_names": True, "base": "stage"}],
     "skill_flow.base_rules[0].mr_names is read only with mr_in_ticket: true"),
    ([{"labels": ["X"], "base": "feature/{key}", "branch": "feature/{key}"}],
     "skill_flow.base_rules[0].branch must not be its base: Cleave never pushes a run's base"),
    ([{"labels": ["X"], "base": "release/{key};x"}],
     ("skill_flow.base_rules[0].base is not a plain branch name once filled (only letters, digits, '.', '_', '/' and "
      "'-' are taken): 'release/{key};x'")),
    ([{"mr_in_ticket": True, "base": "{mr_branch}/"}],
     "skill_flow.base_rules[0].base is not a plain branch name once filled (it ends with '/'): '{mr_branch}/'"),
    ([{"labels": ["X"], "base": "stage", "branch": "-{key}"}],
     "skill_flow.base_rules[0].branch is not a plain branch name once filled (it starts with '-'): '-{key}'"),
    ([{"branch_exists": "feature//{key}", "base": "stage"}],
     "skill_flow.base_rules[0].branch_exists is not a plain branch name once filled (it holds '//')"),
    ([{"labels": ["X"], "base": "stage", "branch": "develop"}],
     "skill_flow.base_rules[0].branch must not be vcs.default_branch ('develop'): Cleave never pushes it"),
])
def test_a_malformed_base_rule_is_refused(tmp_path, rules, message):
    with pytest.raises(ConfigError) as e:
        load_repo(tmp_path, {"skill_flow": {**VALID, "base_rules": rules}})
    assert message in str(e.value) and e.value.field.startswith("skill_flow.base_rules")

def test_an_mr_rule_without_mr_names_is_told_at_load(tmp_path, caplog):
    rules = [{"mr_in_ticket": True, "base": "{mr_branch}"}, {"labels": ["X"], "base": "stage"},
             {"mr_in_ticket": True, "mr_names": True, "base": "{mr_branch}"}]
    with caplog.at_level(logging.WARNING, logger="config.config_loader"):
        load_repo(tmp_path, {"skill_flow": {**VALID, "base_rules": rules}})
    told = [r.getMessage() for r in caplog.records if "mr_names" in r.getMessage()]
    assert len(told) == 1 and "skill_flow.base_rules[0]" in told[0] and "r1.yaml" in told[0]
    assert "a bare MR-<n> is not matched without mr_names: true" in told[0]
