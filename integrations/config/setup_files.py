"""The files a new repo on the skill flow needs, built from the operator's answers as `/add-project` writes them
(`.claude/project-setup-agent.md`: S9 for the environment file, S10's skeletons for the repo's YAML, the skeleton of
`project.yaml` in S10), and the checks of the operator's fields. Pure functions: nothing here reads or writes a file.

Two things only the dashboard's wizard writes, `/add-project` never: an organization's shared forge, a `vcs` block in
`project.yaml` (`ProjectAnswers.forge`), with no token and no GitLab URL in the YAML of a repo on it
(`RepoAnswers.shared_forge`); and a label-free organization's repo, with no `tracker_label` (an empty one)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from config.environment_file import FILL_MARK
from config.schemas import CLEAVE_SKILLS, is_cleave_skill
from integrations.llm.claude_code_adapter import API_KEY_VARS


@dataclass(frozen=True)
class RepoAnswers:
    repo_id: str
    repo_display_name: str
    tracker_label: str                 # "" writes none: a label-free organization's repo
    provider: str                      # "github" | "gitlab"
    token_var: str                     # the variable's name, never a token
    default_branch: str
    owner: str = ""                    # GitHub
    repo_name: str = ""                # GitHub
    gitlab_url: str = ""               # GitLab
    gitlab_project_path: str = ""      # GitLab
    shared_forge: bool = False         # the token, and GitLab's URL, come from the organization's project.yaml
    bug_skill: str = CLEAVE_SKILLS[0]
    task_skill: str = CLEAVE_SKILLS[1]
    bug_types: tuple[str, ...] = ("Bug",)
    required_files: tuple[str, ...] = ()
    build_env: tuple[str, ...] = ()
    test_command: str = ""
    lint_command: str = ""             # several commands already joined with ` && `
    build_command: str = ""


@dataclass(frozen=True)
class ProjectAnswers:
    project_id: str
    display_name: str
    tracker: dict                      # the payload's tracker section without its secrets
    tracker_vars: dict[str, str]       # jira: {"token": NAME}; trello: {"api_key": NAME, "token": NAME}
    bot_token_var: str = ""            # "" leaves telegram.bot_token out
    chat_id: str = ""
    forge: dict | None = None          # {"provider", "url", "token_var"}: the organization's forge, its `vcs` block
    cleave_attribution: bool | None = None   # git.cleave_attribution; None writes no `git` block


@dataclass(frozen=True)
class EnvironmentFacts:
    repo_name: str                     # "acme/app", or the GitLab project path
    tracker: str                       # "Jira at tracker.example.com" | "Trello"
    forge: str                         # "GitHub, acme/app" | "GitLab at gitlab.example.com, acme/app"
    base_branch: str
    bug_branch: str
    task_branch: str
    required_files: tuple[str, ...]
    one_test: str
    all_tests: str
    build: str
    lint: str
    notes: str
    run_app: str
    plans: str
    commit: str
    owns: str
    base_layer: str
    traps: tuple[str, ...]


class UnknownMark(Exception):
    """A `<<FILL: …>>` mark of the template the filler has no value for; str() is the mark's text."""


FIELD_DEFAULTS: dict[str, object] = {
    "bug_types": ["Bug"],
    "bug_branch": "bugfix/<KEY>-<summary>, kebab case",
    "task_branch": "task/<KEY>-<summary>, kebab case",
    "plans": "the path the ticket names, then ai_instructions/<KEY>/",
    "base_layer": "None.",
}


def needs_environment_file(bug_skill: str, task_skill: str) -> bool:
    """An environment file is written when at least one of the two skills is Cleave's (S6)."""
    return is_cleave_skill(bug_skill) or is_cleave_skill(task_skill)


def _q(value: str) -> str:
    """A YAML double-quoted scalar: a JSON string is one, with `"` and `\\` escaped."""
    return json.dumps(value, ensure_ascii=False)


def _list(items) -> str:
    return "[" + ", ".join(_q(item) for item in items) + "]"


def repo_yaml(a: RepoAnswers) -> str:
    """The repo's YAML: S10's skeleton of its forge, filled."""
    token = [] if a.shared_forge else [f"    token: {_q('${' + a.token_var + '}')}"]
    if a.provider == "github":
        vcs = ['  provider: "github"', "  github:", *token, f"    owner: {_q(a.owner)}",
               f"    repo: {_q(a.repo_name)}"]
    elif a.provider == "gitlab":
        url = [] if a.shared_forge else [f"    url: {_q(a.gitlab_url)}"]
        vcs = ['  provider: "gitlab"', "  gitlab:", *token, *url, f"    project_id: {_q(a.gitlab_project_path)}"]
    else:
        raise ValueError(f"unknown forge {a.provider!r}")
    label = [f"tracker_label: {_q(a.tracker_label)}", ""] if a.tracker_label else []
    lines = [
        "repo:",
        f"  id: {_q(a.repo_id)}",
        f"  name: {_q(a.repo_display_name)}",
        "  enabled: true",
        "",
        *label,
        "vcs:",
        *vcs,
        f"    default_branch: {_q(a.default_branch)}",
        "",
        "git:",
        '  commit_author_name: "Cleave Bot"',
        '  commit_author_email: "cleave@pipeline.local"',
        "",
        "ticket_flow: skill",
        "skill_flow:",
        f"  bug_skill: {_q(a.bug_skill)}",
        f"  task_skill: {_q(a.task_skill)}",
    ]
    if needs_environment_file(a.bug_skill, a.task_skill):
        lines.append(f"  environment_file: {_q(a.repo_id + '.environment.md')}")
    lines += [
        f"  bug_types: {_list(a.bug_types)}",
        '  notes_dir: "ai_instructions/{key}"',
        '  worktree_dir: ".claude/worktrees/{key}"',
        f"  required_files: {_list(a.required_files)}",
        f"  build_env: {_list(a.build_env)}",
    ]
    gates = [(name, command) for name, command in
             (("test", a.test_command), ("lint", a.lint_command), ("build", a.build_command)) if command]
    if gates:
        lines.append("  gates:")
        lines += [f"    {name}: {_q(command)}" for name, command in gates]
    return "\n".join(lines) + "\n"


def project_yaml(a: ProjectAnswers) -> str:
    """`project.yaml` of a new project: the skeleton's `project` and `tracker` sections, the organization's `vcs`
    when it has one, its `git.cleave_attribution` when it sets one, then `telegram:`."""
    provider = a.tracker["provider"]
    t = a.tracker[provider]
    lines = [
        "project:",
        f"  id: {_q(a.project_id)}",
        f"  name: {_q(a.display_name)}",
        "  enabled: true",
        "",
        "tracker:",
        f"  provider: {provider}",
        f"  {provider}:",
    ]
    if provider == "jira":
        lines += [f"    url: {_q(t['url'])}",
                  f"    token: {_q('${' + a.tracker_vars['token'] + '}')}",
                  f"    email: {_q(t['email'])}",
                  f"    project_key: {_q(t['project_key'])}"]
        states, states_key = t["statuses"], "statuses"
    elif provider == "trello":
        lines += [f"    api_key: {_q('${' + a.tracker_vars['api_key'] + '}')}",
                  f"    token: {_q('${' + a.tracker_vars['token'] + '}')}",
                  f"    board_id: {_q(t['board_id'])}"]
        states, states_key = t["lists"], "lists"
    else:
        raise ValueError(f"unknown tracker {provider!r}")
    lines += [f"    trigger_labels: {_list(t['trigger_labels'])}",
              f"    ignore_labels: {_list(t.get('ignore_labels') or [])}",
              f"    {states_key}:"]
    lines += [f"      {state}: {_q(states[state])}" for state in ("todo", "in_progress", "in_review", "done")]
    if a.forge:
        forge = a.forge["provider"]
        lines += ["", "vcs:", f"  provider: {forge}", f"  {forge}:"]
        if forge == "gitlab":
            lines.append(f"    url: {_q(a.forge['url'])}")
        lines.append(f"    token: {_q('${' + a.forge['token_var'] + '}')}")
    if a.cleave_attribution is not None:
        lines += ["", "git:", f"  cleave_attribution: {'true' if a.cleave_attribution else 'false'}"]
    lines += ["", "telegram:"]
    if a.bot_token_var:
        lines.append(f"  bot_token: {_q('${' + a.bot_token_var + '}')}")
    lines.append(f"  default_chat_id: {_q(a.chat_id)}")
    return "\n".join(lines) + "\n"


_MARK = re.compile(re.escape(FILL_MARK) + r".*?(?:>>|$)", re.MULTILINE)
_TEMPLATE_PARAGRAPH = re.compile(r"^The template of a repo's environment file.*?\n\n", re.MULTILINE | re.DOTALL)
_NOTES_MARK = "free notes on these commands: how long they take, what the host needs; or drop this line"
_TRAPS_SECTION = re.compile(r"^## Traps\n.*?(?=^## |\Z)", re.MULTILINE | re.DOTALL)
_TRAPS_DROP_LINE = re.compile(r"\n*^Drop this section when there are none\.\n?", re.MULTILINE)
_NO_RUN_APP = "It cannot be run on this host, so the step is skipped and reported as not run (tested: partial)"
_NO_COMMIT = "The repo states no convention"
_WORKTREE_DIR = ".claude/worktrees"


def _mark_values(f: EnvironmentFacts) -> dict[str, str]:
    """S9's table: the text inside each mark of the template, and what replaces the mark."""
    return {
        "the repo's name, e.g. acme/app": f.repo_name,
        "the tracker's kind and host, e.g. Jira at tracker.example.com": f.tracker,
        "the forge and the repo's name on it, e.g. GitHub, acme/app": f.forge,
        "the base branch, e.g. main": f.base_branch,
        "the base branch, as above": f.base_branch,
        "the branch name pattern for fix-this, e.g. bugfix/<KEY>-<summary>, kebab case": f.bug_branch,
        "the branch name pattern for implement-this, e.g. task/<KEY>-<summary>, kebab case": f.task_branch,
        "the worktree directory inside this checkout, e.g. .claude/worktrees": _WORKTREE_DIR,
        "the worktree directory, as above": _WORKTREE_DIR,
        'the untracked files a build needs, or "nothing"': ", ".join(f.required_files) or "nothing",
        "the command that runs one test class or file": f.one_test or "none",
        "the command that runs every test": f.all_tests or "none",
        "the build command": f.build or "none",
        "the linter command(s), one call each": f.lint or "none",
        _NOTES_MARK: f.notes,
        "how to run the app on this host; or that it cannot be run here, so the step is skipped and reported as "
        "not run (tested: partial)": f.run_app or _NO_RUN_APP,
        "where plans are kept, e.g. the path the ticket names, then ai_instructions/<KEY>/": f.plans,
        "the file of the repo that holds the commit convention, or the convention in a line": f.commit or _NO_COMMIT,
        "what is built from this repo, and what it only talks to: the services, the back ends, the hardware": f.owns,
        "the list of files whose change is a ticket of its own; or where in the repo that list is kept; or None.":
            f.base_layer,
        "the traps of this host or this build, one per line": "\n".join(f.traps),
    }


def environment_text(template: str, f: EnvironmentFacts) -> str:
    """The repo's environment file: every mark of the plugin's template replaced as S9's table says."""
    text = _TEMPLATE_PARAGRAPH.sub("", template, count=1)
    if not f.notes:
        text = re.sub(r"^.*" + re.escape(FILL_MARK + " " + _NOTES_MARK + ">>") + r".*\n", "", text, flags=re.M)
    if f.traps:
        text = _TRAPS_DROP_LINE.sub("\n", text)
    else:
        text = _TRAPS_SECTION.sub("", text)
    values = _mark_values(f)

    def fill(mark: re.Match) -> str:
        inside = mark.group()[len(FILL_MARK):].removesuffix(">>").strip()
        if inside not in values:
            raise UnknownMark(mark.group())
        return values[inside]

    return _MARK.sub(fill, text).rstrip("\n") + "\n"


_ENV_NAME = re.compile(r"[A-Z_][A-Z0-9_]*")
_TEXT_FIELDS = ("test_all", "test_one", "lint", "build", "notes", "bug_branch", "task_branch", "run_app", "plans",
                "commit", "owns", "base_layer")
# The page draws these as one-line inputs, which drop a line break: a tail after one is not seen.
_ONE_LINE_FIELDS = ("test_all", "test_one", "lint", "build", "bug_branch", "task_branch", "plans", "commit")
# Written to the repo's YAML, where the config loader replaces ${NAME} with the variable's value.
_YAML_COMMANDS = ("test_all", "lint", "build")
_ONE_LINE = "must be one line"
_VAR_REF = "the config replaces ${NAME} with the variable's value: write $NAME"


def _multiline(value: str) -> bool:
    """A line break of any kind, U+2028 and U+2029 included."""
    return bool(value) and value.splitlines() != [value]


def _path_problem(path: str) -> str | None:
    parts = PurePosixPath(path).parts
    if not path.strip() or path.startswith("/") or ".." in parts:
        return "must be a path inside the repo, without '..'"
    if any(part.lower() == ".git" for part in parts):
        return "not inside .git"
    if _multiline(path):
        return _ONE_LINE
    if "${" in path:
        return _VAR_REF
    if path.endswith("/"):
        return "must be a file, not a directory"
    return None


def field_problems(fields: dict, *, secret_vars: frozenset[str]) -> dict[str, str]:
    """{field key: what is wrong} for the operator's fields; {} when they can be written. A key is a scalar field's
    name, `required_files.<index>.path`, `build_env.<NAME>` or `traps.<index>`."""
    problems: dict[str, str] = {}
    if "bug_types" in fields:
        if not any(name.strip() for name in fields["bug_types"]):
            problems["bug_types"] = "must hold at least one name"
        elif any(_multiline(name) for name in fields["bug_types"]):
            problems["bug_types"] = _ONE_LINE
        elif any("${" in name for name in fields["bug_types"]):
            problems["bug_types"] = _VAR_REF
        elif any(FILL_MARK in name for name in fields["bug_types"]):
            problems["bug_types"] = "holds a template mark"
    for key in _TEXT_FIELDS:
        if key not in fields:
            continue
        if key in ("owns", "base_layer") and not fields[key].strip():
            problems[key] = "required"
        elif key in _ONE_LINE_FIELDS and _multiline(fields[key]):
            problems[key] = _ONE_LINE
        elif key in _YAML_COMMANDS and "${" in fields[key]:
            problems[key] = _VAR_REF
        elif FILL_MARK in fields[key]:
            problems[key] = "holds a template mark"
    for index, item in enumerate(fields.get("required_files", [])):
        problem = _path_problem(item["path"]) or ("holds a template mark" if FILL_MARK in item["path"] else None)
        if problem:
            problems[f"required_files.{index}.path"] = problem
    for name in fields.get("build_env", []):
        if _multiline(name):
            problems[f"build_env.{name}"] = _ONE_LINE
        elif not _ENV_NAME.fullmatch(name):
            problems[f"build_env.{name}"] = "is not an environment variable name"
        elif name in secret_vars:
            problems[f"build_env.{name}"] = "Cleave's config reads a secret from it"
        elif name in API_KEY_VARS:
            problems[f"build_env.{name}"] = "with it claude bills an API key"
    for index, trap in enumerate(fields.get("traps", [])):
        if FILL_MARK in trap:
            problems[f"traps.{index}"] = "holds a template mark"
    return problems
