# Skills for any repo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cleave's two ticket skills hold no fact of a repo, a repo that names no skill gets them, a repo's own skill has a written contract, and `/add-project` sets a repo up on the skill flow.

**Architecture:** The repo facts left in the two `SKILL.md` move behind references to the repo's environment file, which gains two sections; the plugin's filled example becomes a template with `<<FILL: …>>` marks. One small module judges an environment file's text (the two headings, no mark left) for both the config loader and a new write tool. Two new config tools (`list_repo_skills`, `write_environment_file`) get a one-command JSON front end that the slash command's session runs; the setup agent's prompt gains the skill-flow path.

**Tech Stack:** Python 3.12, pytest, respx (forge fakes), httpx, PyYAML; Markdown prompts.

**Spec:** `docs/superpowers/specs/2026-12-04-skills-for-any-repo-design.md`

## Global Constraints

- The repo is public. No ticket key, tracker host, company or repo name, login or local path of the operator's in any file or commit message. Fixtures use `acme`, `app`, `ACME-1`, `octo`, `tracker.example.com`, `gitlab.example.com`.
- Committed text is English.
- **No change of the skills' method.** In `fix-this/SKILL.md` and `implement-this/SKILL.md` only the lines Task 1 lists change. The phases, the STOP numbers and outcomes, the status lines, the file names under `ai_instructions/<KEY>/`, `Waiting for "ok"` and the sub-skills stay byte for byte.
- `review-plan/SKILL.md` is not edited (it holds none of the guarded words).
- New code imports nothing of the staged flow (`workspace`, `orchestrator.pipeline`, `orchestrator.ingest`, `orchestrator.orchestrator`, `orchestrator.agent_runtime`, `orchestrator.tool_sandbox`). `agents/project-setup-agent.md`'s frontmatter `tools:` list is not changed.
- Never touch `config-live/`, `.env`, the daemon or `~/CleaveData`. Never start a `claude` process. No network in tests: the forges are faked with `respx`.
- Tests run from the worktree with the main checkout's interpreter, under a timeout (pytest can hang after its summary):
  `timeout 900 <main checkout>/.venv/bin/python -m pytest -q -p no:cacheprovider tests/unit`. Four unit tests fail on this host on every branch (`test_health_validators::TestCheckGitIdentity::test_not_a_git_dir` and three in `test_main.py::TestMain`); any other failure is yours.
- A test that reads a source file as text is allowed only for the prompt and skill files this plan names; behaviour is tested by calling the code.
- Exact strings, copied where they are used:
  - headings: `## What this repo owns`, `## Shared base layer`
  - mark: `<<FILL:` … `>>`
  - defaults: `cleave:fix-this`, `cleave:implement-this`
  - loader errors: `skill_flow.environment_file lacks the section '## Shared base layer': app.environment.md` · `skill_flow.environment_file is not filled in: app.environment.md still holds <<FILL: the base branch>>` · `skill_flow.environment_file not read: app.environment.md (UnicodeDecodeError)`
  - start line: `  Skill flow acme/app: bugs cleave:fix-this (Cleave's), tasks implement-this (the repo's own)`
  - the agent's line for a repo without skills: `The repo has no skills of its own (.claude/skills/ on <branch>). Cleave's skills will be used: cleave:fix-this for bugs, cleave:implement-this for tasks.`

## Review Focus

1. **A heading that is almost there.** `## Shared base layer ` with trailing spaces counts; `### Shared base layer`, `## shared base layer` and the words inside a sentence do not. (Task 2)
2. **`.env` lines.** `export NAME=v`, quoted values, a value that holds `=`, a name that is the prefix of another (`GITHUB_TOKEN` and `GITHUB_TOKEN_2`), a commented line: the one name asked for is read, nothing else. (Task 5)
3. **A look that failed is never "none".** A missing branch, a refused token, a rate limit, `.claude/skills` that is a file: each is `success: False`, never an empty list. A branch name with a slash (`release/1.0`) is looked up. (Task 4)
4. **A `skill_flow` of defaults only.** `ticket_flow: skill` with `skill_flow: {notes_dir, worktree_dir}` and no skill names is refused for its missing `environment_file`, by field name, not by a crash. (Task 2)
5. **Two overwrites on one day.** The second backup does not write over the first. (Task 5)

---

### Task 1: The skills hold no fact of a repo

**Files:**
- Modify: `plugins/cleave/skills/fix-this/SKILL.md`
- Modify: `plugins/cleave/skills/implement-this/SKILL.md`
- Modify: `plugins/cleave/skills/fix-this/environment.example.md` (rewritten as the template)
- Test: `tests/unit/test_skillflow_plugin.py`

**Interfaces:**
- Produces: the template `environment.example.md` with the headings `## Network`, `## Tracker`, `## Git host`, `## Branch, base and worktree`, `## Build, test, linter`, `## Running the app`, ``## Plans (used by `implement-this`)``, `## Commit message (only when the user asks)`, `## What this repo owns`, `## Shared base layer`, `## Traps`, and marks `<<FILL: what goes here>>` wherever a value is the repo's or the host's. Tasks 2, 5 and 6 read it.

- [ ] **Step 1: Replace the sha256 pin with the three guards (failing)**

Delete `SHA`, `test_a_skills_text_is_the_one_that_was_moved` and the `hashlib` import they alone used. Add:

```python
import re
SKILLS = PLUGIN_SOURCE / "skills"
TEMPLATE = SKILLS / "fix-this" / "environment.example.md"
PLAN_FILES_OF = {"fix-this": ("INVESTIGATION.md", "PLAN.md"), "implement-this": ("PLAN_CHECK.md", "PLAN.md")}
STATUS_LINE = {
    "fix-this": "<KEY> | fixed / no app fix / stopped: <condition> | tested: full/partial/none | "
                "review: <levels of all passes>, <N> findings | needs user: yes/no",
    "implement-this": "<KEY> | done / stopped: <condition> | gates: N/M | tested: full/partial/none | "
                      "review: <levels of all passes>, <N> findings | needs user: yes/no",
}
_REPO_WORDS = re.compile(r"\b(develop|goldens?|instrumented|gradle|android|emulator|devices?)\b|copilot-instructions|@Ignore",
                         re.IGNORECASE)

@pytest.mark.parametrize("skill", ["fix-this", "implement-this", "review-plan"])
def test_a_skill_holds_no_fact_of_a_repo(skill):
    assert [m.group(0) for m in _REPO_WORDS.finditer((SKILLS / skill / "SKILL.md").read_text())] == []

@pytest.mark.parametrize("skill", sorted(STATUS_LINE))
def test_a_ticket_skill_keeps_what_cleave_reads(skill):
    text = (SKILLS / skill / "SKILL.md").read_text()
    assert STATUS_LINE[skill] in text
    for kept in ('Waiting for "ok"', "stopped: no-environment", "ai_instructions/<KEY>/REPORT.md",
                 *(f"ai_instructions/<KEY>/{name}" for name in PLAN_FILES_OF[skill])):
        assert kept in text, kept

def test_every_section_a_skill_names_is_a_heading_of_the_template():
    headings = {line.rstrip() for line in TEMPLATE.read_text().splitlines() if line.startswith("## ")}
    named = {m for skill in STATUS_LINE
             for m in re.findall(r"\(`environment\.md` → ([^)]+)\)", (SKILLS / skill / "SKILL.md").read_text())}
    assert named == {"What this repo owns", "Shared base layer"}
    assert {f"## {name}" for name in named} <= headings

def test_the_template_is_marked_where_it_is_to_be_filled():
    text = TEMPLATE.read_text()
    assert text.count("<<FILL:") >= 10 and text.count("<<FILL:") == text.count(">>")
    assert not re.search(r"gradle|android|detekt|installGitHook", text, re.IGNORECASE)
```

`PLAN_FILES_OF` must equal `orchestrator.skillflow.planreview.PLAN_FILES` without the `cleave:` prefix: assert that in a fifth test instead of trusting the copy.

- [ ] **Step 2: Run them, see them fail**

Run: `timeout 300 <venv python> -m pytest -q -p no:cacheprovider tests/unit/test_skillflow_plugin.py`
Expected: the new tests FAIL (`develop`, `device`, `copilot-instructions` found; no `→` reference; no mark); if `ai_instructions/<KEY>/REPORT.md` or a plan file is written in another form in a skill today, change the guard to the form the skill has, not the skill.

- [ ] **Step 3: Change `fix-this/SKILL.md`, these lines and no other**

A reference to a section of the environment file is written in exactly this form, in parentheses, with backticks
around the file's name only; the guard of Step 1 reads it:

```
(`environment.md` → What this repo owns)
(`environment.md` → Shared base layer)
```

Two of the lines below are wrapped over two lines in the file ("Note app version,⏎ device, OS…", lines 73–74, and
"FIX DONE, not run on⏎device…", lines 280–281): read the file before editing.

| Line today (start) | Becomes |
|---|---|
| after the Overview paragraph that ends "…offered, never posted." | a new paragraph: `**"The app" in this skill is whatever this repo builds**: a client app, a service, a library, a command-line tool. The environment file says which, and what the app only talks to` followed by the first reference of the block above and a full stop |
| `\| 2 \| **Not an app bug** — backend, infrastructure, device or configuration is the cause \|` | `\| 2 \| **Not an app bug** — the cause is outside what this repo owns` + the first reference + `: a service it only talks to, infrastructure, the machine it runs on, or configuration \|` (the two cells after it unchanged) |
| `\| 6 \| … any file on the list in ` `` `.github/copilot-instructions.md` `` ` → Reviewer Rules → Architecture Rules → Shared base layer, and this ticket is not that change alone \|` | `… any file on the shared base layer list` + the second reference + `, and this ticket is not that change alone. When that section says there is none, this STOP never applies \|` |
| `"The response arrives from a backend the app does not own"` … `"The backend returns the wrong value…"` | `a service this repo does not own` … `"The service returns the wrong value…"` |
| `Note app version, device, OS, and any restart in the log.` | `Note the app's version, the platform it ran on, and any restart in the log.` |
| `which users, which screens, drawn from the consumer table` | `which users, which parts of the app, drawn from the consumer table` |
| `"FIX DONE, not run on device…"` | `"FIX DONE, the app not run…"` |
| `Unit tests do not show the screen opens.` | `Unit tests do not show the app works.` |

- [ ] **Step 4: Change `implement-this/SKILL.md`, these lines and no other**

| Line today | Becomes |
|---|---|
| after the Overview paragraph that ends "The tracker is read-only." | a new paragraph: the "The app" sentence of `fix-this`, then `` **`<base>` in this skill is the base branch `environment.md` names**; `origin/<base>` is its remote-tracking ref. `` |
| every `origin/develop` (STOP 2, Phase 1 steps 0, 2, 3) | `origin/<base>` |
| `git fetch origin develop` | `git fetch origin <base>` |
| `committed on develop` · `all in develop` (the stop's message) | `committed on <base>` · `all in <base>` |
| `` `git switch develop` `` (red flag) | `` `git switch <base>` `` |
| STOP 5's `any file on the list in .github/copilot-instructions.md → …Shared base layer, and this ticket is not that change alone.` | as `fix-this` STOP 6, keeping the cell's last sentence ("A plan that puts one inside a feature ticket counts too") before the new one |
| `baseline (goldens, a test harness, an API)` | `baseline (recorded outputs, a test harness, an API)` |
| `- no re-recording goldens/baselines on the feature branch,` | `- no re-recording of a recorded baseline (snapshots, approved outputs) on the feature branch,` |
| ``- no `@Ignore`, no edited assertion in a test you did not write.`` | `- no disabled or skipped test, no edited assertion in a test you did not write.` |
| `(instrumented, golden, anchor suites — quote the pass counts)` | `(quote the pass counts)` |
| `"The golden must be stale — re-record it" \| The golden is the spec.` | `"The baseline must be stale — re-record it" \| The baseline is the spec.` |

- [ ] **Step 5: Rewrite `environment.example.md` as the template**

Keep the two opening paragraphs' sense (how to use the file; "This checkout is Cleave's skill checkout… the host notes outrank…"), with the first now saying: every `<<FILL: …>>` must be replaced, `add-project` fills the file, and Cleave refuses a file with a mark left. Sections and their text, per the spec's table ("The skills without a repo's facts"): fixed text stays as the example has it today, minus anything of one build tool or one host; every value of the repo or the host is a mark that says what goes there (`<<FILL: the base branch, e.g. main>>`). `## Shared base layer` holds one mark whose words offer the three forms (the list; where in the repo the list is; `None.`). `## Traps` holds one mark and the line that the section is dropped when there are none. The worktree commands keep `<branch>` and `<KEY>` (not marks) and take the base from a mark.

- [ ] **Step 6: Run the file's tests, then the whole unit suite**

Expected: `test_skillflow_plugin.py` PASS; the suite shows only the four known failures.

- [ ] **Step 7: Commit**

`git commit -m "feat(skills): the ticket skills read every repo fact from the environment file"`

---

### Task 2: The environment file is judged, and the skills default to Cleave's

**Files:**
- Create: `config/environment_file.py`
- Modify: `config/schemas.py` (`SkillFlowConfig`), `config/config_loader.py` (`_parse_skill_flow`), `config-live.example/projects/example-project/repos/example-repo.yaml` (the comment: the two names may be left out)
- Test: `tests/unit/test_environment_file.py` (new), `tests/unit/test_config_skill_flow.py`

**Interfaces:**
- Produces:
  ```python
  # config/environment_file.py
  REQUIRED_HEADINGS: tuple[str, ...] = ("## What this repo owns", "## Shared base layer")
  FILL_MARK = "<<FILL:"
  def environment_problem(text: str) -> str | None:
      """None for a usable file. Else the first of: "lacks the section '## What this repo owns'" (the headings in
      REQUIRED_HEADINGS order), "still holds <<FILL: the base branch>>" (the first mark, to its `>>` or its line's
      end, at most 80 characters)."""
  ```
  A heading is there when a line, right-stripped, equals it.
- The loader's message from a problem: one that starts with `lacks` gives
  `skill_flow.environment_file {problem}: {name}`; one that starts with `still holds` gives
  `skill_flow.environment_file is not filled in: {name} {problem}` (`name` as the config writes it).
- `SkillFlowConfig.bug_skill` defaults to `CLEAVE_SKILLS[0]`, `task_skill` to `CLEAVE_SKILLS[1]`.

- [ ] **Step 1: Failing tests of `environment_problem`**

```python
from orchestrator.skillflow.plugin import PLUGIN_SOURCE
TEMPLATE = PLUGIN_SOURCE / "skills" / "fix-this" / "environment.example.md"
BOTH = "# Environment\n\n## What this repo owns\nThe app.\n\n## Shared base layer\nNone.\n"

def test_a_file_with_both_sections_and_no_mark_is_usable():
    assert environment_problem(BOTH) is None

@pytest.mark.parametrize("heading", REQUIRED_HEADINGS)
def test_a_missing_section_is_named(heading):
    assert environment_problem(BOTH.replace(heading, "## Other")) == f"lacks the section '{heading}'"

@pytest.mark.parametrize("line, there", [("## Shared base layer   ", True), ("### Shared base layer", False),
                                         ("## shared base layer", False), ("See ## Shared base layer below", False)])
def test_a_heading_is_a_line_of_its_own(line, there):
    problem = environment_problem(BOTH.replace("## Shared base layer", line))
    assert (problem is None) is there

def test_the_first_mark_left_is_quoted():
    text = BOTH + "Base: <<FILL: the base branch>> and <<FILL: more>>\n"
    assert environment_problem(text) == "still holds <<FILL: the base branch>>"

def test_a_mark_never_closed_is_cut_at_its_line_and_at_80_characters():
    assert environment_problem(BOTH + "<<FILL: short\nnext") == "still holds <<FILL: short"
    assert environment_problem(BOTH + "<<FILL: " + "x" * 200 + "\nnext") == "still holds <<FILL: " + "x" * 72

def test_a_missing_section_is_told_before_a_mark():
    assert environment_problem("## What this repo owns\n<<FILL: x>>\n") == "lacks the section '## Shared base layer'"

def test_the_plugins_template_holds_both_sections_and_is_not_filled_in():
    problem = environment_problem(TEMPLATE.read_text())
    assert problem is not None and problem.startswith("still holds <<FILL:")
```

- [ ] **Step 2: Run, see them fail** (`ModuleNotFoundError: config.environment_file`).

- [ ] **Step 3: Implement `config/environment_file.py`**, then run: PASS.

- [ ] **Step 4: Failing loader tests** in `test_config_skill_flow.py`. Define `BOTH` there too (the same text), make the helper `environment()` write it (a Cleave skill now needs the sections), then add:

```python
SKILL_ONLY_DIRS = {"notes_dir": "ai_instructions/{key}", "worktree_dir": ".claude/worktrees/{key}"}

def test_a_repo_that_names_no_skill_gets_cleaves(tmp_path):
    environment(tmp_path)
    flow = load_repo(tmp_path, {"ticket_flow": "skill",
                                "skill_flow": {**SKILL_ONLY_DIRS, "environment_file": "r1.environment.md"}}).skill_flow
    assert (flow.bug_skill, flow.task_skill) == ("cleave:fix-this", "cleave:implement-this")

def test_the_default_skills_need_the_environment_file(tmp_path):                      # Review Focus 4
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
    # bytes b"\xff\xfe\x00" in the file -> "skill_flow.environment_file not read: r1.environment.md (UnicodeDecodeError)"

def test_a_repos_own_skills_environment_file_is_not_judged(tmp_path):                 # guard
    # VALID (bare names) + environment_file naming a file that holds "# Environment\n": loads
```

(`CLEAVE` is the file's existing dict of Cleave skill names with `environment_file`.)

- [ ] **Step 5: Run, see them fail**, then implement: the two defaults in `SkillFlowConfig`; in `_parse_skill_flow`, inside the existing `if is_cleave_skill(…) or is_cleave_skill(…)` block after the "is needed" check, read `environment_path` as UTF-8 and raise the three errors with the field `skill_flow.environment_file` and the name as the config writes it. Run: PASS. Tests elsewhere in the suite that relied on a missing skill name being refused now fail: change them to the new rule and name each in your report.

- [ ] **Step 6: Whole unit suite**, only the four known failures. Confirm with `grep -rn "is_cleave_skill" --include="*.py" .` that no call is reached for a repo on `staged` (the defaults now make every `SkillFlowConfig` name Cleave's skills); report what you found.

- [ ] **Step 7: Commit** `feat(config): a repo that names no skill gets Cleave's, and their environment file is judged at load`

---

### Task 3: A start line says whose skill runs which tickets

**Files:**
- Modify: `main.py` (`_skill_repos`)
- Test: `tests/unit/test_main_skillflow.py`

**Interfaces:**
- Consumes: `is_cleave_skill` from `config.schemas`.
- Produces: one stdout line per repo `_skill_repos` returns, in the order it returns them, printed inside `_skill_repos`.

- [ ] **Step 1: Failing test**

```python
@pytest.mark.parametrize("bug, task, line", [
    ("cleave:fix-this", "cleave:implement-this",
     "  Skill flow acme/app: bugs cleave:fix-this (Cleave's), tasks cleave:implement-this (Cleave's)\n"),
    ("cleave:fix-this", "implement-this",
     "  Skill flow acme/app: bugs cleave:fix-this (Cleave's), tasks implement-this (the repo's own)\n"),
    ("fix-this", "tools:implement", "  Skill flow acme/app: bugs fix-this (the repo's own), tasks tools:implement (the repo's own)\n"),
])
def test_a_served_repo_gets_a_line_that_names_its_skills(tmp_path, capsys, bug, task, line):
    # projects with one served repo acme/app whose skill_flow has bug_skill=bug, task_skill=task (the file's helpers)
    [repo] = _skill_repos(projects, adapters_for(projects), tmp_path, dry_run=False, telegram=True)
    assert line in capsys.readouterr().out

def test_a_repo_that_is_not_served_gets_no_skills_line(tmp_path, capsys):   # no forge token -> skipped
    assert "Skill flow acme/app: bugs" not in capsys.readouterr().out
```

- [ ] **Step 2: Run, fail. Step 3: Implement** (print where a repo is appended to the result). **Step 4: Run the file and the suite.** Existing tests that assert the whole stdout of a served repo get the new line added to what they expect. One is `test_a_both_repo_that_cannot_be_served_keeps_its_lines[unique id]`, which expects `""` today: there `beta/app` is served, so its line appears (with the skills that test's config gives the repo).
- [ ] **Step 5: Commit** `feat(skillflow): a start line names each served repo's skills`

---

### Task 4: `list_repo_skills`

**Files:**
- Modify: `integrations/config/config_tools.py`
- Test: `tests/unit/test_config_tools.py`

**Interfaces:**
- Produces:
  ```python
  async def list_repo_skills(provider: str, token: str, *, branch: str, owner: str = "", repo: str = "",
                             project_id: str = "", url: str = "https://gitlab.com") -> dict[str, Any]:
      """The repo's own skills at `branch`: the names, sorted, of the directories under `.claude/skills/` that hold
      a `SKILL.md`. {"success": True, "skills": [...]} — an empty list only when the forge showed that the branch
      is there and holds no such directory. {"success": False, "error": str, "status"?: int} for every look that
      failed. `provider`: "github" (owner, repo) or "gitlab" (project_id: a path or a numeric id; url)."""
  ```
- The forge calls are yours; check them against the forges' API documentation before writing (GitHub REST "Get repository content" with `ref`; GitLab "List repository tree" with `path`, `ref`, `recursive`, `per_page`, and its pagination). Path segments and the branch are URL-encoded as the validators beside it encode theirs; headers and timeouts as `validate_github` / `validate_gitlab`.

- [ ] **Step 1: Failing tests** (respx; for each forge):

| Test | Forge answers | Result |
|---|---|---|
| `…_lists_the_directories_that_hold_a_skill` | `fix-this/SKILL.md`, `implement-this/SKILL.md`, `notes/readme.md`, `group/nested/SKILL.md` (one level too deep), a file `README.md` directly under `.claude/skills` | `{"success": True, "skills": ["fix-this", "implement-this"]}` |
| `…_a_repo_without_the_directory_has_none` | the directory is not found; the branch is there | `{"success": True, "skills": []}` |
| `…_a_missing_branch_is_not_none` | the directory is not found; the branch is not found | `success` False, the error names the branch |
| `…_a_refused_token_is_not_none` | 401 (and 403) | `success` False, `status` 401 (403) |
| `…_a_rate_limit_is_not_none` (GitHub) | 403 with `x-ratelimit-remaining: 0` | `success` False, `status` 429 |
| `…_a_forge_that_does_not_answer_is_not_none` | timeout; `httpx.ConnectError` | `success` False, no `status` |
| `…_skills_that_is_a_file_is_not_none` | `.claude/skills` is a file (GitLab may answer such a tree request with 200 and `[]`: git holds no empty directory, so an empty listing of a path that was found is this case, never "none") | `success` False |
| `…_a_branch_with_a_slash_is_looked_up` | branch `release/1.0`, one skill | that skill; the request's decoded `ref` parameter equals `release/1.0` (and a branch written into a URL path is percent-encoded) |
| `…_every_page_is_read` (GitLab) | two pages of the tree, a skill on each | both names |
| `test_list_repo_skills_refuses_an_unknown_provider` | — | `success` False, no request made |

Each asserts the returned dict; none asserts on the token, and one test per forge asserts the token is in no returned value (`"test-token" not in json.dumps(result)`).

- [ ] **Step 2: Run, fail. Step 3: Implement. Step 4: Run the file and the suite. Step 5: Commit** `feat(setup): list a repo's own skills through its forge`

---

### Task 5: `write_environment_file` and the one-command front end

**Files:**
- Modify: `integrations/config/config_tools.py`
- Create: `integrations/config/setup_cli.py`
- Test: `tests/unit/test_config_tools.py`, `tests/unit/test_setup_cli.py` (new)

**Interfaces:**
- Consumes: `environment_problem` (Task 2), `list_repo_skills` (Task 4), `PROJECT_ID_PATTERN`.
- Produces:
  ```python
  def write_environment_file(config_dir: str, project_id: str, repo_id: str, content: str,
                             overwrite: bool = False) -> dict[str, Any]:
      """Write projects/<project_id>/repos/<repo_id>.environment.md. ValueError for a bad id, as the writers beside
      it. {"success": False, "path", "error"} for a text environment_problem refuses (the error is its words) and
      for a file already there without `overwrite` ("already there: write over it only after the operator's yes").
      With `overwrite`, the old file is first copied to <name>.bak-<YYYY-MM-DD> (the local date, date.today();
      then -2, -3… when that name is taken) and the result carries "backup": its path.
      {"success": True, "path", "backup": None | str}. The ids are checked with fullmatch: "app\n" is a bad id."""

  # integrations/config/setup_cli.py — python -m integrations.config.setup_cli <command> …
  def read_env_value(path: Path, name: str) -> str | None   # the one name's value in a .env file; None when absent
  def main(argv: list[str] | None = None) -> int             # prints one JSON object; 0 when its "success" is true
  ```
  Commands:
  - `list-repo-skills --provider github --owner acme --repo app --branch main --token-var GITHUB_TOKEN [--env-file .env]`
  - `list-repo-skills --provider gitlab --project-id group/app [--url https://gitlab.example.com] --branch main --token-var GITLAB_TOKEN [--env-file .env]`
  - `write-environment-file --config config-live --project acme --repo app --content-file <path> [--overwrite]`
- The token: the value of `--token-var` in the process environment; when unset or empty there, the value of that one name in `--env-file` (default `.env` in the working directory), read by `read_env_value` with the line forms of `health.runner._load_dotenv` (`NAME=v`, `export NAME=v`, one pair of quotes dropped, `#` lines skipped). A name written twice in the file: the last line wins, as for the daemon, whose start script sources the file. Neither: `{"success": false, "error": "GITHUB_TOKEN is set neither in the environment nor in .env"}`. `--token-var` must match `[A-Za-z_][A-Za-z0-9_]*`. The output never holds the token.
- `main` never lets a traceback out: a `ValueError` of a tool is `{"success": false, "error": <its words>}`, any other exception `{"success": false, "error": "internal error (<class name>)"}`, the class name alone (an exception's text may quote a request). Exit 1 for both.

- [ ] **Step 1: Failing tests of `write_environment_file`**

```python
def test_the_file_is_written_beside_the_repos_yaml(tmp_path):
    result = write_environment_file(str(tmp_path), "acme", "app", BOTH)
    path = tmp_path / "projects" / "acme" / "repos" / "app.environment.md"
    assert result == {"success": True, "path": str(path), "backup": None} and path.read_text() == BOTH

@pytest.mark.parametrize("project, repo", [("../x", "app"), ("acme", "a/b"), ("", "app"), ("acme", "app\n")])
def test_a_bad_id_is_refused(tmp_path, project, repo):            # ValueError, nothing written under tmp_path

@pytest.mark.parametrize("text, error", [("## What this repo owns\n", "lacks the section '## Shared base layer'"),
                                         (BOTH + "<<FILL: x>>", "still holds <<FILL: x>>")])
def test_a_text_that_is_no_environment_file_is_refused(tmp_path, text, error):   # success False, error, no file

def test_a_file_that_is_there_is_not_written_over(tmp_path):      # second call without overwrite: success False, old text kept

def test_with_overwrite_the_old_file_is_kept_as_a_dated_copy(tmp_path):
    # backup named app.environment.md.bak-<today>, holds the old text; the file holds the new

def test_a_second_overwrite_on_one_day_keeps_both_copies(tmp_path):              # Review Focus 5: .bak-<today>-2
```

- [ ] **Step 2: Run, fail. Step 3: Implement the function. Run: PASS.**

- [ ] **Step 4: Failing tests of the front end** (`main` called with argv; stdout read with `capsys`; `list_repo_skills` reached through respx or replaced by a recording fake):

```python
@pytest.mark.parametrize("line", ["GITHUB_TOKEN=abc", "export GITHUB_TOKEN=abc", 'GITHUB_TOKEN="abc"', " GITHUB_TOKEN = abc "])
def test_the_one_name_is_read_from_env_lines(tmp_path, line): ...       # read_env_value(...) == "abc"

def test_a_names_prefix_a_comment_and_an_equals_sign(tmp_path):         # Review Focus 2
    # "#GITHUB_TOKEN=no\nGITHUB_TOKEN_2=two\nGITHUB_TOKEN=a=b\n" -> "a=b"; a name not in the file -> None; no file -> None

def test_a_name_written_twice_gives_its_last_value(tmp_path):           # "GITHUB_TOKEN=old\nGITHUB_TOKEN=new\n" -> "new"
def test_an_error_of_a_tool_is_one_json_object_without_a_traceback(...)  # a bad id; a fake that raises RuntimeError("Bearer abc")
                                                                         # -> "internal error (RuntimeError)", "abc" nowhere

def test_the_token_comes_from_the_environment_first(...)                 # env set and .env set: the fake got the env's
def test_the_token_comes_from_env_file_when_the_environment_has_none(...)
def test_no_token_anywhere_is_said(...)   # exit 1, {"success": False, "error": "GITHUB_TOKEN is set neither in the environment nor in .env"}
def test_the_output_never_holds_the_token(...)                           # success and failure outputs, stdout and stderr
def test_a_token_variable_that_is_no_name_is_refused(...)                # --token-var 'A B' -> exit 1, no request
def test_write_environment_file_command(...)                             # content file -> written; second run without --overwrite: exit 1
def test_the_command_prints_one_json_object(...)                         # json.loads(stdout) for every command
```

- [ ] **Step 5: Run, fail. Step 6: Implement `setup_cli.py`. Step 7: Run the files and the suite. Step 8: Commit** `feat(setup): write a repo's environment file, and one command for the setup tools`

---

### Task 6: add-project for the skill flow

**Files:**
- Modify: `agents/project-setup-agent.md`, `.claude/commands/add-project.md`
- Test: `tests/unit/test_setup_agent_skeletons.py` (new)

**Interfaces:**
- Consumes: the template (Task 1), the loader's rules (Task 2), the commands of Task 5.
- Produces: in the prompt, two YAML skeletons of a repo on `skill`, each the first fenced `yaml` block after its marker line `<!-- skeleton: skill-github -->` / `<!-- skeleton: skill-gitlab -->`. Placeholders are `{lower_snake}` as in the staged skeleton; `{key}` is Cleave's own and stays; tokens are `${UPPER_VAR}` references. A list's brackets are in the skeleton, as the staged one writes `[{protected_files}]`; `SAMPLE` holds what goes between them.

- [ ] **Step 1: Failing test: the skeletons load**

```python
SAMPLE = {...}   # one value per placeholder the two skeletons use ("default_branch": "main"); a list's value is what goes between its brackets
def skeleton(marker):                      # the first ```yaml block after the marker; KeyError-free fill of SAMPLE
    ...; assert re.findall(r"(?<!\$)\{([a-z_]+)\}", filled) in ([], ["key"], ["key", "key"]), "a placeholder SAMPLE lacks"

@pytest.mark.parametrize("marker, provider", [("skill-github", "github"), ("skill-gitlab", "gitlab")])
def test_a_skill_repos_skeleton_loads(tmp_path, monkeypatch, marker, provider):
    # global.yaml "os: mac", project.yaml {project: {id: acme}}, repos/app.yaml = the filled skeleton,
    # repos/app.environment.md = the template with every <<FILL: …>> replaced by "x"; the token variables set
    raw = yaml.safe_load(filled)                       # the names are written out, not left to the defaults
    assert (raw["skill_flow"]["bug_skill"], raw["skill_flow"]["task_skill"]) == ("cleave:fix-this", "cleave:implement-this")
    repo = load_config(str(tmp_path))[1]["acme"].repos["app"]
    assert repo.ticket_flow == "skill" and repo.vcs.provider == provider
    assert repo.vcs.default_branch == SAMPLE["default_branch"] == "main"      # not the loader's "develop"
    assert (repo.skill_flow.bug_skill, repo.skill_flow.task_skill) == ("cleave:fix-this", "cleave:implement-this")
    assert set(repo.skill_flow.gates) == {"test", "lint", "build"}
    assert repo.skill_flow.environment_file == "app.environment.md"
```

- [ ] **Step 2: Run, fail** (no marker in the prompt).

- [ ] **Step 3: Rewrite the Add flow of `agents/project-setup-agent.md`** to the spec's section "add-project for the skill flow", keeping the staged path's questions and skeleton as they are:
  - Phase 1: for a project id that exists, a fourth choice, "add a repo to it": no tracker questions, no `project.yaml`; ask the repo id and its `tracker_label`; refuse at once a repo id any project has (a repo's id is its file's stem: compare with the stems of `projects/*/repos/*.yaml`), and a label another repo of the project routes by; when the label is not one of the project's trigger labels, say what a ticket must carry.
  - The flow question, `skill` (default) or `staged`, comes right after "GitHub or GitLab?" and before that forge's own questions (the spec's "after the forge questions" means this: the answers depend on it). On `staged` the forge questions and the clone URL of today's steps 11–13 are unchanged. On `skill` with GitLab: ask the project's path (`group/app`), not a numeric id. On `skill`, either forge: today's step 13 is not run, and no clone URL with a token in it is written (`config/skill_forge.py` has the rules; read it; write `git.clone_url` only when the loader demands one).
  - Both skill names are written out in the YAML even at Cleave's default, so the file shows what runs.
  - "Mandatory health checks" names the staged path only. On `skill`: the `list-repo-skills` result is the forge check, and a look that failed is reported, not fatal; the tracker check is offered to skip as today for a new project and is not run when a repo is added to a project; `validate_git_identity` is not run (its workspace root is the staged flow's).
  - The staged path's questions and its YAML skeletons are not edited.
  - The skill path: look for the repo's skills with the `list-repo-skills` command; say what was found with the exact line of Global Constraints for none; for some, the names, the two questions with Cleave's skill as the default, the pointer to `docs/skill-flow.md` "A repo's own skill", and that a repo's own skill gets no plan review; for a failed look, the reason and the two questions, never "none".
  - The facts, asked once each (spec, step 3 and the template's table); the staged-only questions (CI, the rules file, the protected files, the hard gates) are not asked on `skill`.
  - Write, after the summary and the operator's yes: `project.yaml` (a new project only), the repo's YAML from the skeleton, and, when a skill is Cleave's, the environment file: fill `plugins/cleave/skills/fix-this/environment.example.md` yourself, save the text to a scratch file, run `write-environment-file`; `--overwrite` only after the operator's yes to that file by name.
  - The last message: the path the skill checkout is cloned to (`<directory of reviewer.db>/skill/repos/<project_id>/<repo_id>`), the files to place in it, `deploy/README.md` → "Skill flow: host prerequisites", and that the repo is served after a restart.
  - Constraints: never read `.env` (the command reads the one variable itself); never print a token.
  - Orchestrator mode: one sentence, an input that names no flow is the staged flow's, as today.
  - The frontmatter's `outputs:` gains the environment file; `tools:` stays.
  Which staged sections a `skill` repo's YAML must still carry is found with Step 1's test: start from `repo`, `tracker_label`, `vcs`, `git`, `ticket_flow`, `skill_flow`, add a section only when the loader demands it, and say in your report which it demanded.
- [ ] **Step 4: `.claude/commands/add-project.md`**: add the two commands in full (as in Task 5's Interfaces, run with the checkout's `.venv/bin/python`), and the rule about `.env`.
- [ ] **Step 5: Run the test and the suite. Step 6: Commit** `feat(setup): add-project sets a repo up on the skill flow`

---

### Task 7: Documentation

**Files:**
- Modify: `docs/skill-flow.md`, `deploy/README.md`, `docs/features/project-setup-agent.md`, `docs/dashboard.md`, `docs/README.md` (only if it lists sections that change)

No test. Each statement is checked against the code of Tasks 1–6 as merged in the worktree; where the code and the spec differ, the documentation says what the code does and the report names the difference.

- [ ] **Step 1: `docs/skill-flow.md`**
  - Configuration: `bug_skill`, `task_skill` default to Cleave's; `environment_file`'s row gains the two headings, the mark, and the three errors word for word; the start line.
  - "Cleave's skills": the template and what `add-project` does with it; what the two new sections hold.
  - A new section "A repo's own skill", the spec's eight lines, each verified in the code (`orchestrator/skillflow/prompts.py` for the call and the commit turn, `status.py` for a turn's end, `publish.py` for the commit check). Linked from the `bug_skill` row.
  - Known limits: no plan review for a repo's own skill (there already: keep); Cleave does not check that a named skill exists.
- [ ] **Step 2: `deploy/README.md`**, "Skill flow: host prerequisites": `/add-project` as the way to write a new repo's config and environment file, before step 1; a hand-made environment file starts from the template and must lose every mark; GitLab on `skill` is covered by fakes only.
- [ ] **Step 3: `docs/features/project-setup-agent.md`** (the skill path, the two tools, the command, a change-log row) and **`docs/dashboard.md`** (the wizard writes the staged flow's config only).
- [ ] **Step 4: Grep the diff for the private strings of Global Constraints. Commit** `docs(skillflow): skills for any repo`

---

## After the tasks (the controller's, not a task)

1. Whole-branch review, one fix wave, re-review.
2. **Host checks** (spec, "Checks on the host before the merge"), real sessions on copies, at the controller's hand:
   the Android repo's kept bug and task run again with the changed skills and the live environment file plus its two sections; both skills on a copy of Cleave's own repo with an environment file written for it; `/add-project`'s Add flow twice into a scratch config directory.
3. **Rollout**, each step at the operator's word: the live environment file gains the two sections (a dated backup first), then the merge, the restart, the push.
