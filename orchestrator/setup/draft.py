"""The setup's draft session: one `claude` turn that reads the fresh clone of an untrusted repo with three read tools
and drafts the repo's facts; its prompt, the parser of its reply, and the operator's fields a draft gives."""
from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping
from pathlib import Path

from config.schemas import CLEAVE_SKILLS
from health.validators import CLAUDE_ENV_KEYS
from integrations.config.setup_files import FIELD_DEFAULTS
from orchestrator.reviewer.session import _outcome, _secret_rules
from orchestrator.safety_rules import HARD_SAFETY_RULES
from orchestrator.skillflow.session import TurnOutcome

DRAFT_TOOLS = ("Read", "Glob", "Grep")
DRAFT_TIMEOUT = 1200
DRAFT_MAX_TURNS = 200
SCALAR_FACTS = ("test_all", "test_one", "lint", "build", "notes", "bug_branch", "task_branch", "run_app",
                "plans", "commit", "owns", "base_layer")
YAML_FACTS = ("test_all", "lint", "build", "required_files", "build_env")     # all a repo with its own two skills needs

# Each list fact: its items' keys, the first one required.
_LIST_FACTS = {"required_files": ("path", "why"), "build_env": ("name", "why"), "traps": ("value",)}
# The facts the page draws as one-line inputs, which drop a line break: every run of whitespace in them becomes one
# space, so that no tail hides off an input's right edge.
_ONE_LINE_FACTS = ("test_all", "test_one", "lint", "build", "bug_branch", "task_branch", "plans", "commit")
_ONE_LINE_KEYS = {"required_files": ("path",), "build_env": ("name",), "traps": ()}
_TEXT_LIMIT = 4000
_LIST_LIMIT = 50
# A real reply is a few KB and the normalised draft cannot use more; past these the reply is no draft, and a hostile
# one of nested open objects cannot keep the parser busy.
_REPLY_LIMIT = 200_000
_STARTS_LIMIT = 200
_VAR_NAME = re.compile(r"[A-Z_][A-Z0-9_]*")
# C0 controls but tab and newline, DEL, the C1 range and the bidi controls: the repo's text reaches the operator's
# fields, the environment file and the YAML.
_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
_INSTRUCTIONS = Path(__file__).with_name("draft_instructions.md")


class NotADraft(Exception):
    """The session's reply holds no object with a `facts` object."""


def _unreadable(fact: str) -> str:
    return f"{fact}: the reply's value could not be read"


def _forge(vcs: dict) -> str:
    if vcs.get("provider") == "gitlab":
        gitlab = vcs.get("gitlab") or {}
        return f"GitLab at {gitlab.get('url', '')}, {gitlab.get('project_path', '')}"
    github = vcs.get("github") or {}
    return f"GitHub, {github.get('owner', '')}/{github.get('repo', '')}"


def _shape(both_own: bool) -> str:
    facts = [f for f in (*SCALAR_FACTS, *_LIST_FACTS) if not both_own or f in YAML_FACTS]
    lines = []
    for fact in facts:
        if fact in _LIST_FACTS:
            item = ", ".join(f'"{key}": "..."' for key in _LIST_FACTS[fact])
            lines.append(f'    "{fact}": [{{{item}, "source": "path/in/the/repo"}}]')
        else:
            lines.append(f'    "{fact}": {{"value": "...", "source": "path/in/the/repo"}}')
    return '{\n  "facts": {\n' + ",\n".join(lines) + '\n  },\n  "open": ["what you looked for and did not find"]\n}'


def draft_prompt(answers: dict, *, clone_dir: Path, both_own: bool) -> str:
    """The session's prompt: the instruction text, what the form knows, the clone's path and the reply's shape;
    with `both_own` (both skills the repo's own) only the facts the repo's YAML takes."""
    vcs = answers.get("vcs") or {}
    skills = answers.get("skills") or {}
    known = [f"- Forge and repo: {_forge(vcs)}", f"- Default branch: {vcs.get('default_branch', '')}"]
    if (answers.get("tracker") or {}).get("provider"):
        known.append(f"- Tracker: {answers['tracker']['provider']}")
    known += [f"- Skill for bugs: {skills.get('bug_skill') or CLEAVE_SKILLS[0]}",
              f"- Skill for tasks: {skills.get('task_skill') or CLEAVE_SKILLS[1]}"]
    which = (f"Find only these facts: {', '.join(YAML_FACTS)}. Both skills are the repo's own, so the rest is not "
             "needed." if both_own else "Find every fact of the list.")
    return (
        f"{_INSTRUCTIONS.read_text(encoding='utf-8').strip()}\n\n"
        "## What the form knows\n\n" + "\n".join(known) + "\n\n"
        "## The repo's clone\n\n"
        f"The repo is cloned at {clone_dir}, checked out at its default branch. Read it there; your working "
        "directory is not the repo.\n\n"
        "## The reply's shape\n\n"
        f"{which} Leave out a fact you did not find and list it in `open`. Reply with one JSON object of this "
        f"shape:\n\n{_shape(both_own)}\n"
    )


def draft_settings_json(clone_dir: Path, deny: list[Path]) -> dict:
    """Cleave's own settings file for the session: a Read deny for each secret path (and its symlink's target), and no
    read outside the working directories (the session directory and the clone)."""
    return {"permissions": {"deny": [f"Read({rule})" for rule in _secret_rules(deny)],
                            "blockReadsOutsideWorkingDirectories": True}}


async def run_draft(
    llm, *, clone_dir: Path, session_dir: Path, prompt: str, model: str, deny: list[Path],
    environ: Mapping[str, str],
) -> TurnOutcome:
    """Run the draft turn and classify how it ended; never raises for a failed run. Its working directory is the
    session directory, the clone an added directory; only Read, Glob and Grep; nothing of the clone loaded as the
    session's configuration (--safe-mode, --restricted, no MCP server); a few host variables and no secret."""
    session_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    settings = session_dir / "settings.json"
    settings.write_text(json.dumps(draft_settings_json(clone_dir, deny), indent=2) + "\n", encoding="utf-8")
    try:
        response = await llm.execute_in_workspace(
            prompt=prompt,
            cwd=str(session_dir),
            model=model,
            timeout=DRAFT_TIMEOUT,
            max_turns=DRAFT_MAX_TURNS,
            system=HARD_SAFETY_RULES,
            env={k: environ[k] for k in CLAUDE_ENV_KEYS if k in environ},
            session_id=str(uuid.uuid4()),
            resume=False,
            resume_fallback=False,
            add_dirs=[str(clone_dir)],
            raw_allowed_tools=list(DRAFT_TOOLS),
            # --tools takes several values: another flag must follow it.
            extra_args=["--tools", ",".join(DRAFT_TOOLS), "--settings", str(settings), "--strict-mcp-config",
                        "--safe-mode", "--restricted"],
            progress_log_path=session_dir / "progress.log",
            raw_stream_path=session_dir / "stream.jsonl",
        )
    except Exception as e:
        o = _outcome(e)
        return TurnOutcome(o.kind, error=o.error, retry_at=o.retry_at, cost_usd=o.cost_usd, turns=o.turns)
    return TurnOutcome("ok", text=response.content, cost_usd=response.cost_usd, turns=response.num_turns,
                       tokens_in=response.input_tokens, tokens_out=response.output_tokens)


def _is_draft(value) -> bool:
    return isinstance(value, dict) and isinstance(value.get("facts"), dict)


def _find_draft(text: str) -> dict:
    text = text[:_REPLY_LIMIT]
    try:
        whole = json.loads(text)
    except (ValueError, RecursionError):
        whole = None
    if _is_draft(whole):
        return whole
    decoder = json.JSONDecoder()
    start, tries = text.find("{"), 0
    while start != -1 and tries < _STARTS_LIMIT:
        tries += 1
        try:
            value, _ = decoder.raw_decode(text, start)
        except (ValueError, RecursionError):
            value = None
        if _is_draft(value):
            return value
        start = text.find("{", start + 1)
    raise NotADraft("the reply holds no object with a facts object")


def _text(value: str) -> str:
    return _CONTROL.sub("", value).strip()[:_TEXT_LIMIT]


def _source(value, clone_dir: Path | None) -> str | None:
    """The item's source, "" when it names no file of the clone; None when it is not a string."""
    if value is None:
        return ""
    if not isinstance(value, str):
        return None
    source = _text(value)
    if clone_dir is None or not source:
        return source
    root = clone_dir.resolve()
    if Path(source).is_absolute():
        return ""
    try:
        path = (root / source).resolve()
        return source if path.is_relative_to(root) and path.is_file() else ""
    except (OSError, ValueError, RuntimeError):     # a null byte, a name too long, a symlink loop
        return ""


def _item(value, keys: tuple[str, ...], clone_dir: Path | None, one_line: tuple[str, ...] = ()) -> dict | None:
    """One fact or list item: its keys and its source, every string stripped and cut, the `one_line` keys on one
    line; None for a wrong shape."""
    if not isinstance(value, dict) or not isinstance(value.get(keys[0]), str):
        return None
    item = {}
    for key in keys:
        if not isinstance(value.get(key, ""), str):
            return None
        item[key] = _text(value.get(key, ""))
        if key in one_line:
            item[key] = " ".join(item[key].split())
    source = _source(value.get("source"), clone_dir)
    if source is None:
        return None
    return {**item, "source": source}


def parse_draft(text: str, *, clone_dir: Path | None = None) -> dict:
    """The session's reply as a normalised draft, `{"facts": {...}, "open": [...]}`: the reply as JSON, else the
    first object in it that has a `facts` object; raises NotADraft when there is none. One bad fact or item is dropped and named in `open`, never raised.
    With `clone_dir`, a source that is not a repo-relative path of a file in the clone becomes ""."""
    raw = _find_draft(text)
    open_ = [_text(o) for o in raw.get("open", []) if isinstance(o, str)] if isinstance(raw.get("open"), list) else []
    open_ = open_[:_LIST_LIMIT]
    notes: list[str] = []
    facts: dict = {}
    for fact, value in raw["facts"].items():
        if fact in SCALAR_FACTS:
            item = _item({"value": value} if isinstance(value, str) else value, ("value",), clone_dir,
                         ("value",) if fact in _ONE_LINE_FACTS else ())
            if item is None:
                notes.append(_unreadable(fact))
            else:
                facts[fact] = item
        elif fact in _LIST_FACTS:
            if not isinstance(value, list):
                notes.append(_unreadable(fact))
                continue
            items = [_item(v, _LIST_FACTS[fact], clone_dir, _ONE_LINE_KEYS[fact]) for v in value]
            if None in items:
                notes.append(_unreadable(fact))
            kept = []
            for item in (i for i in items if i is not None):
                if fact == "build_env" and not _VAR_NAME.fullmatch(item["name"]):
                    notes.append(f"build_env: '{item['name']}' is not one variable name")
                elif fact == "required_files" and item["path"].endswith("/"):
                    notes.append(f"required_files: '{item['path']}' is a directory")
                else:
                    kept.append(item)
            facts[fact] = kept[:_LIST_LIMIT]
    return {"facts": facts, "open": open_ + notes}


def fields_from_draft(draft: dict, *, both_own: bool) -> dict:
    """The operator's fields a draft gives: a scalar is the draft's value, else FIELD_DEFAULTS's, else ""; with
    `both_own` only `bug_types` and the facts the repo's YAML takes."""
    facts = draft["facts"]

    def scalar(key: str) -> str:
        return (facts.get(key) or {}).get("value") or str(FIELD_DEFAULTS.get(key, ""))

    fields = {
        "bug_types": list(FIELD_DEFAULTS["bug_types"]),
        **{key: scalar(key) for key in ("test_all", "test_one", "lint", "build", "notes")},
        "required_files": [{"path": i["path"], "why": i["why"]} for i in facts.get("required_files", [])],
        "build_env": [i["name"] for i in facts.get("build_env", [])],
        **{key: scalar(key) for key in ("bug_branch", "task_branch", "run_app", "plans", "commit", "owns",
                                        "base_layer")},
        "traps": [i["value"] for i in facts.get("traps", [])],
    }
    if both_own:
        return {key: value for key, value in fields.items() if key == "bug_types" or key in YAML_FACTS}
    return fields
