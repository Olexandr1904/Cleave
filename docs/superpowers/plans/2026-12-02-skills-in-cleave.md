# The skills live in Cleave — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cleave ships `fix-this` and `implement-this` as its own plugin, a repo's environment file lives in its Cleave config, and each run of a Cleave skill gets its own assembled copy of both through `--plugin-dir`.

**Architecture:** A plugin directory `plugins/cleave/` in the repo. The config loader learns `skill_flow.environment_file` and the rules for `cleave:` skill names. The runner's `_prepare` assembles `<runs_dir>/<run id>/plugin/` (the plugin plus the repo's environment file), and every turn of such a run passes that directory to the CLI. A run of a repo's own skill is untouched.

**Tech Stack:** Python 3.12, pytest (asyncio mode as in the existing skill-flow tests), the Claude Code CLI as a subprocess (faked in tests).

**Spec:** `docs/superpowers/specs/2026-12-02-skills-in-cleave-design.md`

## Global Constraints

- The repo is public. No real ticket key, company or repo name, tracker host, login or local path in code, tests, docs, plugin files or commit messages. Fixtures use `acme/app`, `ACME-1`, `octo`.
- Every new behaviour starts with a failing test, seen failing for the reason its step names, before any production code. A test marked `# guard` pins behaviour that must not change: it passes before and after, and the report says so.
- Before each commit, grep the staged diff for the private names the dispatch lists; it prints nothing.
- A config that names no Cleave skill (no `cleave:` prefix) behaves exactly as today: the same prompt, the same CLI arguments, no plugin directory.
- `plugins/cleave/skills/fix-this/SKILL.md` and `plugins/cleave/skills/implement-this/SKILL.md` are byte-identical to the source files (sha256 below). Nobody edits them in this plan, not even whitespace.
- The session's deny rules (`DENY`, the `Read` rules for `secret_paths`) are not changed.
- New skill-flow code never imports `workspace`, `orchestrator.pipeline`, `orchestrator.ingest` or `orchestrator.orchestrator`. `config/` never imports `orchestrator`.
- Stop reasons and config errors are plain English strings, like their neighbours (they are not passed through `tr()`).
- Commit after each task, `feat(skillflow): …` or `docs(skillflow): …` in the style of `git log`, with a body that says why.

## Review Focus

1. The environment file disappears after the config was loaded → the run stops before any session with a reason naming the file as the config writes it; Approve prepares again and works once the file is back (Task 3).
2. A prepare that failed half-way, or a second prepare of the same run → the run's plugin directory is replaced whole; a turn never loads a half-made one (Task 3).
3. A run stored with a Cleave skill on a repo whose loaded config no longer has `environment_file`, and a run stored with a bare name on a repo whose config now names Cleave skills → the stored skill decides: the first stops with its reason, the second gets no plugin and the old prompt line (Tasks 3 and 4).
4. `environment_file` given as an absolute path, with `..`, as a directory, as a non-string, or naming a file that does not exist → refused at load with the field `skill_flow.environment_file` (Task 2).
5. A `cleave:` name that Cleave does not have (`cleave:review`, `cleave:`) → refused at load; a name that only looks alike (`Cleave:fix-this`, `acme:fix-this`) is a repo's own skill and loads as today (Task 2).

---

### Task 1: The plugin in the repo

**Files:**
- Create: `plugins/cleave/.claude-plugin/plugin.json`
- Create: `plugins/cleave/skills/fix-this/SKILL.md`, `plugins/cleave/skills/implement-this/SKILL.md` (copied)
- Create: `plugins/cleave/skills/fix-this/environment.example.md` (written new)
- Create: `orchestrator/skillflow/plugin.py`
- Modify: `config/schemas.py` (two names beside `SkillFlowConfig`)
- Test: `tests/unit/test_skillflow_plugin.py`

**Interfaces:**
- Produces, in `config/schemas.py`:
  - `CLEAVE_SKILLS: tuple[str, ...] = ("cleave:fix-this", "cleave:implement-this")`
  - `def is_cleave_skill(name: str) -> bool` — `name.startswith("cleave:")`, case-sensitive.
- Produces, in `orchestrator/skillflow/plugin.py`:
  - `PLUGIN_SOURCE: Path` — the absolute path of `plugins/cleave` in Cleave's own checkout, found from the module's `__file__`.

The two `SKILL.md` files and the host's environment file are private sources that the dispatch names; they are not in this repo. Checksums of the two skill files:

```
d4fe8f51615a43503b3c87244947c8da227e944ace2bcd4f69f7bae922fa3d77  fix-this/SKILL.md        (19555 bytes)
7d4e9e6c3b8b024dafd1f05de07bbae35356e87970746d9e586e3be284eb370b  implement-this/SKILL.md  (13028 bytes)
```

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_skillflow_plugin.py`

```python
import hashlib, json
import pytest
from config.schemas import CLEAVE_SKILLS, is_cleave_skill
from orchestrator.skillflow.plugin import PLUGIN_SOURCE

SHA = {"fix-this": "d4fe8f51615a43503b3c87244947c8da227e944ace2bcd4f69f7bae922fa3d77",
       "implement-this": "7d4e9e6c3b8b024dafd1f05de07bbae35356e87970746d9e586e3be284eb370b"}

def test_the_plugin_is_named_cleave():
    assert json.loads((PLUGIN_SOURCE / ".claude-plugin" / "plugin.json").read_text())["name"] == "cleave"

def test_cleaves_skills_are_the_plugins_skills():
    found = sorted(f"cleave:{d.name}" for d in (PLUGIN_SOURCE / "skills").iterdir() if (d / "SKILL.md").is_file())
    assert found == sorted(CLEAVE_SKILLS)

@pytest.mark.parametrize("skill", sorted(SHA))
def test_a_skills_text_is_the_one_that_was_moved(skill):
    assert hashlib.sha256((PLUGIN_SOURCE / "skills" / skill / "SKILL.md").read_bytes()).hexdigest() == SHA[skill]

def test_the_plugin_carries_an_example_and_no_environment_file():
    assert (PLUGIN_SOURCE / "skills" / "fix-this" / "environment.example.md").is_file()
    assert not (PLUGIN_SOURCE / "skills" / "fix-this" / "environment.md").exists()

@pytest.mark.parametrize("name, cleaves", [("cleave:fix-this", True), ("cleave:other", True), ("cleave:", True),
                                           ("fix-this", False), ("Cleave:fix-this", False), ("acme:fix-this", False)])
def test_a_cleave_skill_is_told_by_its_prefix(name, cleaves):
    assert is_cleave_skill(name) is cleaves
```

- [ ] **Step 2: Run them, see them fail** — `ImportError` for `orchestrator.skillflow.plugin` / the two names.
- [ ] **Step 3: Add the two names to `config/schemas.py` and `PLUGIN_SOURCE` to the new module.**
- [ ] **Step 4: Create the plugin.** `plugin.json`: `{"name": "cleave", "description": "The skills Cleave runs on a ticket", "version": "1.0.0"}`. Copy both `SKILL.md` files with `cp` from the source directory the dispatch names; check `shasum -a 256` against the values above.
- [ ] **Step 5: Write `environment.example.md`** from the host's environment file the dispatch names: the same sections and the same kind of facts, written for a Cleave host, with every private name and every local path replaced (`acme/app`, `ACME-1`, `tracker.example.com`, `com.acme.app`, `<path on the host>`). Its first lines say what the file is: the example of a repo's environment file, copied beside the repo's YAML and named in `skill_flow.environment_file`.
- [ ] **Step 6: Run the tests, see them pass.** Then `grep -rniE "<each private name the dispatch lists>" plugins/` prints nothing.
- [ ] **Step 7: Commit** — `feat(skillflow): Cleave's own plugin with the two ticket skills`

---

### Task 2: `environment_file` and the Cleave skill names in the config

**Files:**
- Modify: `config/schemas.py` (`SkillFlowConfig`)
- Modify: `config/config_loader.py` (`_parse_skill_flow`)
- Test: `tests/unit/test_config_skill_flow.py`

**Interfaces:**
- Consumes: `CLEAVE_SKILLS`, `is_cleave_skill` (Task 1).
- Produces, on `SkillFlowConfig`:
  - `environment_file: str = ""` — as the YAML writes it.
  - `environment_path: str = field(default="", init=False)` — set by the loader, never by the YAML: the absolute path of the file when `environment_file` is set and valid, else `""`. Not an `__init__` argument, so a YAML key of that name is refused as an unknown field, as today.

Rules, checked where the section is validated today (flow `both` or `skill`, repo enabled), each a `ConfigError` through the local `fail(message, field)`. The name rule goes inside the existing loop over `bug_skill` / `task_skill`, after its shape check; the other rules go after all the existing checks of the section (the `notes_dir` rule relies on the existing check that it is a string), in this order:

| Condition | Field | Message |
|---|---|---|
| `bug_skill` / `task_skill` passes `is_cleave_skill` and is not in `CLEAVE_SKILLS` | `skill_flow.<name>` | `skill_flow.<name>: Cleave has no skill '<value>' (it has cleave:fix-this and cleave:implement-this)` |
| `environment_file` is not a string | `skill_flow.environment_file` | `skill_flow.environment_file must be a path beside the repo's YAML, without '..' (got <repr>)` |
| non-empty and absolute or holds `..` (`_repo_relative`) | same | same message |
| non-empty and the path, resolved against the directory of the repo's YAML, is not a regular file (`Path.is_file()`) | same | `skill_flow.environment_file names no file: <value as written>` |
| a Cleave skill is named and `environment_file` is empty | same | `skill_flow.environment_file is needed when a skill is Cleave's` |
| a Cleave skill is named and `posixpath.normpath(notes_dir) != "ai_instructions/{key}"` | `skill_flow.notes_dir` | `skill_flow.notes_dir must be 'ai_instructions/{key}' when a skill is Cleave's (got <repr>)` |

`environment_file` set while no Cleave skill is named is valid (the file must still exist). The file's name must not end in `.yaml` in the `repos` directory itself, since the loader reads every `*.yaml` there as a repo; that is documented (Task 5), not checked.

- [ ] **Step 1: Write the failing tests** (the file's `load_repo(tmp_path, overrides)` writes the YAML to `tmp_path/projects/p1/repos/r1.yaml`; write the environment file beside it before loading — add a small helper `environment(tmp_path, name="r1.environment.md")` that creates the `repos` directory if needed, writes the file and returns its name; give `load_repo`'s own `mkdir` `exist_ok=True`; add `import re`)

```python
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

def test_a_staged_repo_is_not_checked(tmp_path):
    repo = load_repo(tmp_path, {"skill_flow": {**CLEAVE, "environment_file": "missing.md"}})   # flow is staged
    assert repo.skill_flow.environment_path == ""
```

- [ ] **Step 2: Run, see them fail** — `TypeError`/`ConfigError` "Invalid fields in 'skill_flow'" for `environment_file`.
- [ ] **Step 3: Add the two fields and the rules.** `environment_path` is assigned only once the checks passed, so a staged or disabled repo keeps `""`.
- [ ] **Step 4: Run `tests/unit/test_config_skill_flow.py` and `tests/unit/test_config_loader.py`, see them pass.**
- [ ] **Step 5: Commit** — `feat(skillflow): environment_file and Cleave's skill names in the repo config`

---

### Task 3: A run's own copy of the plugin, made at prepare

**Files:**
- Modify: `orchestrator/skillflow/plugin.py`
- Modify: `orchestrator/skillflow/runner.py` (`SkillRunner.__init__`, `_prepare`)
- Modify: `tests/unit/skillflow_rig.py` (the rig can make a Cleave-skill run)
- Test: `tests/unit/test_skillflow_plugin.py`, `tests/unit/test_skillflow_runner.py`

**Interfaces:**
- Consumes: `PLUGIN_SOURCE`, `is_cleave_skill`, `SkillFlowConfig.environment_file` / `environment_path`.
- Produces, in `orchestrator/skillflow/plugin.py`:
  - `def assemble(environment: Path, dest: Path, *, source: Path = PLUGIN_SOURCE) -> None` — `dest` becomes a copy of `source` with `environment` copied to `dest/skills/fix-this/environment.md`. `dest`'s parent is created when missing. An existing `dest` and a leftover of an earlier failed call are removed first; the copy is built in the sibling directory `dest.with_name(dest.name + ".new")` and moved into place, so `dest` is never half-made. Raises `OSError` (a missing or unreadable `environment` included) and then leaves neither `dest` nor the sibling.
  - `def plugin_dir(runs_dir: Path, run: SkillRun) -> Path | None` — `runs_dir / run.id / "plugin"` when `is_cleave_skill(run.skill)`, else `None`. (Task 4 uses it for the turn.)
- Produces, on `SkillRunner.__init__`: keyword `plugin_source: Path = PLUGIN_SOURCE`.
- In `_prepare`, after `checkout.write_ticket(...)` and before the host facts, for a run whose `plugin_dir` is not `None`:
  - `flow.environment_path == ""` → `Stop(f"no environment_file in the repo's config for the skill {run.skill}")`
  - `Path(flow.environment_path)` is not a regular file → `Stop(f"environment file not found: {flow.environment_file}")`
  - `assemble` raises `OSError` → `Stop(f"Cleave's skills not copied for the run: {type(e).__name__}")` (the plugin's own files or the run's directory failed, not the repo's file)

- [ ] **Step 1: Write the failing tests for `assemble`** (`tests/unit/test_skillflow_plugin.py`; a helper `make_source(tmp_path)` builds a tiny plugin in `tmp_path / "source"` — never in `tmp_path` itself, the copy would hold its own destination — with `.claude-plugin/plugin.json`, `skills/fix-this/SKILL.md`, `skills/implement-this/SKILL.md`, and returns it)

```python
def test_the_assembled_plugin_is_the_source_with_the_environment_file(tmp_path):
    source, env = make_source(tmp_path), tmp_path / "app.environment.md"
    env.write_text("base branch: main\n")
    assemble(env, tmp_path / "run" / "plugin", source=source)
    dest = tmp_path / "run" / "plugin"
    assert (dest / ".claude-plugin" / "plugin.json").read_text() == (source / ".claude-plugin" / "plugin.json").read_text()
    assert (dest / "skills" / "implement-this" / "SKILL.md").is_file()
    assert (dest / "skills" / "fix-this" / "environment.md").read_text() == "base branch: main\n"
    assert not (source / "skills" / "fix-this" / "environment.md").exists()      # the source is not written to

def test_a_second_assembly_replaces_the_first_whole(tmp_path):
    source, env, dest = make_source(tmp_path), tmp_path / "e.md", tmp_path / "run" / "plugin"
    env.write_text("one\n"); assemble(env, dest, source=source)
    (dest / "skills" / "fix-this" / "environment.md").write_text("a trap the session wrote\n")
    (dest / "stray.txt").write_text("x")
    env.write_text("two\n"); assemble(env, dest, source=source)
    assert (dest / "skills" / "fix-this" / "environment.md").read_text() == "two\n" and not (dest / "stray.txt").exists()

def test_a_missing_environment_file_leaves_no_plugin(tmp_path):
    source, dest = make_source(tmp_path), tmp_path / "run" / "plugin"
    assemble_ok = tmp_path / "e.md"; assemble_ok.write_text("one\n"); assemble(assemble_ok, dest, source=source)
    with pytest.raises(OSError):
        assemble(tmp_path / "gone.md", dest, source=source)
    assert not dest.exists() and list((tmp_path / "run").iterdir()) == []

def test_the_real_plugin_assembles(tmp_path):
    env = tmp_path / "e.md"; env.write_text("x\n")
    assemble(env, tmp_path / "plugin")
    assert (tmp_path / "plugin" / "skills" / "fix-this" / "SKILL.md").read_bytes() == (PLUGIN_SOURCE / "skills" / "fix-this" / "SKILL.md").read_bytes()
```

- [ ] **Step 2: Run, see them fail** — `ImportError: cannot import name 'assemble'`.
- [ ] **Step 3: Implement `assemble` and `plugin_dir`.**
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Write the failing runner tests** (`tests/unit/test_skillflow_runner.py`). Give `Rig` a keyword `cleave: bool = False`. With it, the runs the rig adds are stored with the skill `cleave:fix-this`, the repo's `skill_flow.environment_file` is `app.environment.md` and its `environment_path` a file the rig writes in `tmp_path` and exposes as `rig.environment`, and the runner is built with the rig's small plugin source (a directory in `tmp_path`, exposed as `rig.plugin_source`) as `plugin_source`. The test file needs `import shutil` if it has none. The config's `bug_skill` / `task_skill` stay bare names either way: the tests must show that the run's stored skill decides. Without the keyword nothing about the rig changes, and `plugin_source` is not passed.

```python
async def test_a_cleave_skill_run_gets_its_own_plugin_before_the_session(tmp_path):
    rig = Rig(tmp_path, cleave=True, texts=["ACME-1 | no app fix | needs user: no"])
    run = await rig.go()
    plugin = rig.runs_dir / run.id / "plugin"
    assert (plugin / "skills" / "fix-this" / "environment.md").read_text() == rig.environment.read_text()
    assert (plugin / "skills" / "implement-this" / "SKILL.md").is_file()
    assert seen == [True] and run.state == "no_change"    # the plugin was whole when the session started
    # `seen`: set rig.llm.on_call before rig.go() to append whether
    # <runs_dir>/<the one run's id>/plugin/skills/fix-this/environment.md exists at the call.

async def test_a_run_of_the_repos_own_skill_gets_no_plugin(tmp_path):            # guard
    rig = Rig(tmp_path, texts=["ACME-1 | no app fix | needs user: no"])
    run = await rig.go()
    assert not (rig.runs_dir / run.id / "plugin").exists()

async def test_a_bare_name_run_gets_no_plugin_on_a_repo_that_now_names_cleaves_skills(tmp_path):   # guard
    rig = Rig(tmp_path, texts=["ACME-1 | no app fix | needs user: no"])
    rig.repo.cfg.skill_flow.bug_skill = "cleave:fix-this"          # the config changed after the run was stored
    run = await rig.go()
    # Not stopped: an implementation that went by the config would stop here for want of an environment file.
    assert (run.skill, run.state) == ("fix-this", "no_change") and len(rig.llm.calls) == 1
    assert not (rig.runs_dir / run.id / "plugin").exists()

@pytest.mark.parametrize("break_it, reason", [
    (lambda r: r.environment.unlink(), "environment file not found: app.environment.md"),
    (lambda r: setattr(r.repo.cfg.skill_flow, "environment_path", ""),
     "no environment_file in the repo's config for the skill cleave:fix-this"),
    (lambda r: shutil.rmtree(r.plugin_source), "Cleave's skills not copied for the run: FileNotFoundError"),
])
async def test_a_cleave_skill_run_without_its_environment_file_stops_before_any_session(tmp_path, break_it, reason):
    rig = Rig(tmp_path, cleave=True); break_it(rig)
    run = await rig.go()
    assert run.state == "stopped" and run.reason == reason and rig.llm.calls == [] and run.session_id == ""
    assert not (rig.runs_dir / run.id / "plugin").exists()

async def test_approve_after_the_file_is_back_prepares_again(tmp_path):
    # as test_approve_after_a_failed_prepare_prepares_again_and_starts_the_session does for a required file:
    # unlink the environment file, run to the stop, write it back with new text, approve, and assert the session
    # started and the run's plugin holds the new text.
```

(Write the last test in full, modelled on the existing one at `test_approve_after_a_failed_prepare_prepares_again_and_starts_the_session`.)

- [ ] **Step 6: Run, see them fail** — the Cleave rig's tests fail with `TypeError: … unexpected keyword argument 'plugin_source'` (the rig passes it only with `cleave=True`, so every other test of the rig stays green); the two guards pass.
- [ ] **Step 7: Implement the `_prepare` step and the constructor keyword.**
- [ ] **Step 8: Run `tests/unit/test_skillflow_runner.py`, `tests/unit/test_skillflow_plugin.py`, `tests/unit/test_skillflow_publish.py`, `tests/unit/test_main_skillflow.py`, see them pass.**
- [ ] **Step 9: Commit** — `feat(skillflow): a run of a Cleave skill gets its own copy of the plugin`

---

### Task 4: The session loads the plugin, and the prompt names whose skill it is

**Files:**
- Modify: `orchestrator/skillflow/session.py` (`run_turn`)
- Modify: `orchestrator/skillflow/runner.py` (`_turn`)
- Modify: `orchestrator/skillflow/prompts.py` (`first_prompt`)
- Test: `tests/unit/test_skillflow_session.py`, `tests/unit/test_skillflow_runner.py`, `tests/unit/test_skillflow_prompts.py`

**Interfaces:**
- Consumes: `plugin_dir(runs_dir, run)` (Task 3), `is_cleave_skill`.
- Produces: `run_turn(..., plugin_dir: Path | None = None)` — when given, `extra_args` is `["--settings", <settings>, "--strict-mcp-config", "--plugin-dir", str(plugin_dir)]`; when `None`, exactly today's list.
- `first_prompt`: the first line is ``Run Cleave's skill `{run.skill}` with the Skill tool. Arguments: `{args}` `` when `is_cleave_skill(run.skill)`, else today's ``Run this repo's skill …``. Nothing else in the prompts changes.

- [ ] **Step 1: Write the failing tests**

```python
# test_skillflow_session.py — `turn()` gets an optional plugin_dir it passes on
async def test_a_turn_loads_the_runs_plugin(tmp_path):
    llm = FakeLLM([Response("ok")])                   # the file's own helper
    await turn(llm, tmp_path, resume=True, plugin_dir=tmp_path / "plugin")
    args = llm.calls[-1]["extra_args"]
    assert args[args.index("--plugin-dir") + 1] == str(tmp_path / "plugin") and "--strict-mcp-config" in args

async def test_a_turn_without_a_plugin_passes_none(tmp_path):                # guard
    llm = FakeLLM([Response("ok")])
    await turn(llm, tmp_path, resume=False)
    assert "--plugin-dir" not in llm.calls[-1]["extra_args"] and len(llm.calls[-1]["extra_args"]) == 3

# test_skillflow_prompts.py — add `from dataclasses import replace`
def test_the_first_prompt_names_cleaves_skill_as_cleaves():
    run = replace(run_(unattended=True), skill="cleave:fix-this")
    assert first_prompt(run, CFG, FACTS).startswith(
        "Run Cleave's skill `cleave:fix-this` with the Skill tool. Arguments: `ACME-1 unattended`")

def test_the_rest_of_the_first_prompt_is_the_same_for_both_kinds():
    mine, cleaves = first_prompt(run_(), CFG, FACTS), first_prompt(replace(run_(), skill="cleave:fix-this"), CFG, FACTS)
    assert mine.split("\n", 1)[1] == cleaves.split("\n", 1)[1]

# test_skillflow_runner.py
async def test_every_turn_of_a_cleave_skill_run_loads_its_plugin(tmp_path):
    # a manual-mode Cleave rig whose first turn asks a question, then an answer: two turns, the second resumed
    ...
    assert [call["extra_args"][-2:] for call in rig.llm.calls] == [["--plugin-dir", str(rig.runs_dir / run.id / "plugin")]] * 2
    assert rig.llm.calls[0]["prompt"].startswith("Run Cleave's skill `cleave:fix-this`") and rig.llm.calls[1]["resume"] is True

async def test_a_bare_name_run_loads_no_plugin_whatever_the_config_names_now(tmp_path):     # guard
    rig = Rig(tmp_path, texts=["ACME-1 | no app fix | needs user: no"])
    rig.repo.cfg.skill_flow.bug_skill = "cleave:fix-this"
    await rig.go()
    assert all("--plugin-dir" not in call["extra_args"] for call in rig.llm.calls)
    assert rig.llm.calls[0]["prompt"].startswith("Run this repo's skill `fix-this`")
```

(The rig's `FakeLLM` records the keyword arguments of `execute_in_workspace`, `extra_args` among them. Write the two-turn test in full, modelled on an existing manual-mode test with a reply.)

- [ ] **Step 2: Run, see them fail** — `run_turn() got an unexpected keyword argument 'plugin_dir'`; the prompt starts with "Run this repo's skill".
- [ ] **Step 3: Implement.** `_turn` passes `plugin_dir=plugin_dir(self._runs_dir, run)`.
- [ ] **Step 4: Run the three test files and `tests/unit/test_skillflow_publish.py` (the commit and gate-fix turns go through `_turn`), see them pass.**
- [ ] **Step 5: Commit** — `feat(skillflow): a Cleave skill's session loads the run's plugin`

---

### Task 5: Documentation and the example config

**Files:**
- Modify: `docs/skill-flow.md`, `deploy/README.md`, `docs/README.md` (only if it describes where the skills come from)
- Modify: `config-live.example/projects/example-project/repos/example-repo.yaml` (its `skill_flow` example is commented out and stays so)

No new test. `tests/unit/test_config_reviewer.py` loads `config-live.example`: run it before and after.

- [ ] **Step 1: `docs/skill-flow.md`.** Every statement must be true of the code after Tasks 1–4, and every quoted message must match it word for word.
  - Configuration: the example uses `cleave:fix-this`, `cleave:implement-this` and `environment_file`; table rows for `environment_file` (relative to the YAML's directory, its refusals with their messages, a name that must not end in `.yaml` since every `*.yaml` in `repos/` is read as a repo, may stay set with a repo's own skills, read at each run's start so an edit needs no restart, given to the session whole: no secret in it) and for `bug_skill` / `task_skill` (a `cleave:` name is one of Cleave's two; any other name is a skill of the repo or of a plugin installed for the host user, as before; with a Cleave skill `notes_dir` must be `ai_instructions/{key}`).
  - A new short section "Cleave's skills": where they are in the repo, that a run copies them with the repo's environment file to `<runs_dir>/<run id>/plugin/` and keeps that copy to its end (a change of a skill or of the environment file reaches runs that start later), that the stored skill of a run decides and not the config of the moment, the three stop reasons word for word and that Approve prepares again. The same three reasons are added to the list under "What parks a run", and the assembly to the paragraph that describes the prepare step. Sentences elsewhere in the doc that say the session runs "the repo's own skill" are made true for both kinds (the doc's opening among them).
  - Where things live on the host: the run's `plugin/` directory; the environment file in the config directory.
  - Security: unchanged in substance. One sentence: the environment file is copied to the run's directory because the session's Read tool is refused the config directory; the session's Bash can still read what the host user can.
  - Known limits: the skills' text assumes the notes directory `ai_instructions/<KEY>/`, a base branch named `develop` (`implement-this`) and `.github/copilot-instructions.md` for the shared base-layer list; the skills tell the session to write a trap it finds into `environment.md`: with Cleave's skills that file is the run's copy (`<runs_dir>/<run id>/plugin/skills/fix-this/environment.md`), so no later run reads the note, and the operator copies what he wants into the config's file (whether the CLI lets a session write there at all has not been checked on a host: say so); Cleave does not check that the plugins the skills call are installed.
- [ ] **Step 2: `deploy/README.md`.** In the skill-flow host checks (and wherever the guide says a run uses the repo's own skills): the checkout needs no environment file when the repo uses Cleave's skills (only the build's `required_files`); a new prerequisite — the `superpowers` plugin installed for the host user (the code review skill comes with the CLI); the "list the skills" check gets a second form for Cleave's skills, the same command with `--plugin-dir <Cleave's checkout>/plugins/cleave`, whose good result lists `cleave:fix-this` and `cleave:implement-this`.
- [ ] **Step 3: The example config.** The commented `skill_flow` example names the two Cleave skills and `environment_file: example-repo.environment.md`, with a comment that the file does not exist in the example and is to be created beside the YAML as a copy of `plugins/cleave/skills/fix-this/environment.example.md` filled in for the repo, and that a name without `cleave:` is the repo's own skill.
- [ ] **Step 4: Check.** Run `tests/unit/test_config_reviewer.py` and `tests/unit/test_config_skill_flow.py`. Compare each message quoted in the changed docs with the code.
- [ ] **Step 5: Commit** — `docs(skillflow): Cleave's own skills and a repo's environment file in its config`
