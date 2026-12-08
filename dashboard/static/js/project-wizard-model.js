// project-wizard-model.js — the "New Project" wizard's model: its steps, the payload of the form, the server's errors
// sorted to their steps, the draft screen's groups, the restart's outcome. Pure functions of the form and of the
// setup's view (GET /api/projects/setup): no DOM and no fetch, so Node can test them
// (tests/js/project-wizard.test.mjs). project-wizard.js draws the wizard and answers every press beside its button.
// Every string here is data from the operator, a session or the server: nothing builds HTML, the page escapes.

export const STEPS = [{ id: 'project', title: 'Project' }, { id: 'tracker', title: 'Tracker' },
  { id: 'repo', title: 'Repository' }, { id: 'telegram', title: 'Notifications' }, { id: 'draft', title: 'Draft' },
  { id: 'done', title: 'Done' }];

const ADD_REPO_STEPS = ['project', 'repo', 'draft', 'done'];
const CLEAVE_SKILLS = { bug_skill: 'cleave:fix-this', task_skill: 'cleave:implement-this' };
const RESTART_WAIT_MS = 120000;

export function emptyForm() {
  return {
    mode: 'new_project',
    identity: { project_id: '', display_name: '', repo_id: '', repo_display_name: '' },
    tracker: {
      provider: 'jira',
      jira: {
        url: '', project_key: '', email: '', token: '',
        statuses: { todo: 'To Do', in_progress: 'In Progress', in_review: 'In Review', done: 'Done' },
        trigger_labels: [], ignore_labels: [],
      },
      trello: {
        api_key: '', token: '', board_id: '', trigger_labels: [], ignore_labels: [],
        lists: { todo: '', in_progress: '', in_review: '', done: '' },
        _detected_lists: [],
      },
    },
    vcs: {
      provider: 'github', github: { owner: '', repo: '' }, gitlab: { url: '', project_path: '' },
      default_branch: '', tracker_label: '', token: '', token_from_repo: '',
    },
    skills: { ...CLEAVE_SKILLS },
    telegram: { bot_token: '', chat_id: '', language: '' },
  };
}

export function stepsFor(mode) {
  return mode === 'add_repo' ? STEPS.filter(s => ADD_REPO_STEPS.includes(s.id)) : STEPS.slice();
}

// A setup that is under way opens at Draft (its clone, its session, its fields), a written one at Done.
export function stepOf(setup) {
  if (!setup) return 'project';
  return setup.state === 'written' ? 'done' : 'draft';
}

// The step whose Next is "Clone and draft".
export function lastFormStep(mode) {
  return mode === 'add_repo' ? 'repo' : 'telegram';
}

function trackerSection(tracker) {
  if (tracker.provider === 'trello') {
    const { _detected_lists, ...trello } = tracker.trello;
    return { provider: 'trello', trello: { ...trello, trigger_labels: [...trello.trigger_labels],
      ignore_labels: [...trello.ignore_labels], lists: { ...trello.lists } } };
  }
  const jira = tracker.jira;
  return { provider: 'jira', jira: { ...jira, statuses: { ...jira.statuses }, trigger_labels: [...jira.trigger_labels],
    ignore_labels: [...jira.ignore_labels] } };
}

// The payload of POST /api/projects/setup (dashboard/project_create_payload.py). A repo added to a project that exists
// takes the project's tracker and Telegram, and may borrow a token of one of its repos instead of giving one.
export function buildPayload(form) {
  const add = form.mode === 'add_repo';
  const { identity, vcs } = form;
  const payload = {
    mode: form.mode,
    identity: add
      ? { project_id: identity.project_id, repo_id: identity.repo_id, repo_display_name: identity.repo_display_name }
      : { project_id: identity.project_id, display_name: identity.display_name, repo_id: identity.repo_id,
        repo_display_name: identity.repo_display_name },
  };
  if (!add) payload.tracker = trackerSection(form.tracker);
  const forge = vcs.provider === 'gitlab'
    ? { gitlab: { url: vcs.gitlab.url, project_path: vcs.gitlab.project_path } }
    : { github: { owner: vcs.github.owner, repo: vcs.github.repo } };
  const token = add && vcs.token_from_repo ? { token_from_repo: vcs.token_from_repo } : { token: vcs.token };
  payload.vcs = { provider: vcs.provider, ...forge, default_branch: vcs.default_branch,
    tracker_label: vcs.tracker_label, ...token };
  payload.skills = { bug_skill: form.skills.bug_skill, task_skill: form.skills.task_skill };
  if (!add) {
    payload.telegram = Object.fromEntries(
      ['bot_token', 'chat_id', 'language'].filter(k => form.telegram[k]).map(k => [k, form.telegram[k]]));
  }
  return payload;
}

const STEP_OF_SECTION = { identity: 'project', mode: 'project', tracker: 'tracker', vcs: 'repo', skills: 'repo',
  telegram: 'telegram' };

// A validation_failed body's fields, each under the step that shows it; a path of no form step (the draft's fields,
// the build values) goes to Draft.
export function fieldErrors(body) {
  const out = {};
  for (const [path, text] of Object.entries(body?.fields || {})) {
    const step = STEP_OF_SECTION[path.split('.')[0]] || 'draft';
    (out[step] ||= {})[path] = text;
  }
  return out;
}

const where = (file, field) => {
  const named = [file, field].filter(Boolean).join(', ');
  return named ? ` (${named})` : '';
};

// One line for a refusal of the setup's routes or of the restart.
export function refusalText(status, body) {
  const b = body || {};
  switch (b.error) {
    case 'busy':
      return `Another setup is in progress: ${b.project_id}/${b.repo_id} (${b.state}).`;
    case 'project_exists': return 'The project is already on disk.';
    case 'repo_exists': return 'The repo is already on disk in this project.';
    case 'env_var_conflict': return `.env already holds ${(b.vars || []).join(', ')}.`;
    case 'state': return b.state ? `Not now: the setup is ${b.state}.` : 'Not now: the setup is being discarded.';
    case 'no_setup': return 'No setup is in progress.';
    case 'upload': return `Upload refused: ${b.text}`;
    case 'write': return `Not written${where(b.file, b.field)}: ${b.text}`;
    case 'live': return `Not restarted: still live: ${(b.live || []).join(', ')}.`;
    case 'config': return `Not restarted, the config check failed${where(b.file, b.field)}: ${b.text}`;
    case 'unsupervised': return String(b.text ?? '');
    case 'validation_failed': return 'Some fields were refused: they are marked on their steps.';
    default: return b.error ? `Refused (${status}): ${b.error}` : `The server answered ${status}.`;
  }
}

const NOTE = 'Cleave runs the test, lint and build commands as gates after every session, on the host, as the ' +
  'daemon\'s user.';
// The facts a repo with its own two skills needs (orchestrator/setup/draft.py's YAML_FACTS), and the issue types.
const BOTH_OWN_KEYS = ['test_all', 'lint', 'build', 'required_files', 'build_env', 'bug_types'];

const GROUPS = [
  ['Commands', NOTE, [['test_all', 'All tests', 'text'], ['test_one', 'One test', 'text'], ['lint', 'Lint', 'text'],
    ['build', 'Build', 'text'], ['notes', 'Notes', 'area']]],
  ['Files a build needs', null, [['required_files', 'Files a build needs', 'files']]],
  ['Variables a build needs', null, [['build_env', 'Variables a build needs', 'variables']]],
  ['Tickets', null, [['bug_types', 'Issue types that are bugs', 'list'], ['bug_branch', 'Branch for a bug', 'text'],
    ['task_branch', 'Branch for a task', 'text']]],
  ['The repo', null, [['owns', 'What the repo owns', 'area'], ['base_layer', 'Shared base layer', 'area'],
    ['run_app', 'How to run the app', 'area'], ['plans', 'Where plans are kept', 'text'],
    ['commit', 'Commit convention', 'text'], ['traps', 'Traps', 'list']]],
  ['Open', null, [['open', 'What the session did not find', 'list']]],
];

// Where a fact was found: its file, '' as "the session named no file", absent as "not found in the repo".
function sourceText(sources, key) {
  if (!sources || !Object.hasOwn(sources, key)) return 'not found in the repo';
  return sources[key] === '' ? 'the session named no file' : sources[key];
}

function rowValue(setup, key, sources) {
  const fields = setup.fields || {};
  switch (key) {
    case 'required_files':
      return (setup.files || []).map((file, i) => ({ key: `required_files.${i}.path`, path: file.path, why: file.why,
        present: file.present, uploaded: file.uploaded, source: sourceText(sources, file.path) }));
    case 'build_env':
      return (setup.variables || []).map(v => ({ key: `build_env.${v.name}`, name: v.name, set: v.set,
        source: sourceText(sources, v.name) }));
    case 'traps':
      return (fields.traps || []).map((value, i) => ({ key: `traps.${i}`, value, source: sourceText(sources, value) }));
    case 'bug_types':
      return (fields.bug_types || []).map((value, i) => ({ key: `bug_types.${i}`, value }));
    case 'open':
      return (setup.open || []).map((value, i) => ({ key: `open.${i}`, value }));
    default:
      return fields[key] ?? '';
  }
}

// The issue types and the session's open list are not facts the session looks for in the repo: they name no file.
const NO_SOURCE = ['bug_types', 'open'];
const LIST_FACTS = ['required_files', 'build_env', 'traps'];

function row(setup, [key, label, kind]) {
  const sources = setup.sources || {};
  let source = null;
  if (!NO_SOURCE.includes(key)) {
    // A list fact the draft gave names its file item by item.
    source = LIST_FACTS.includes(key) && Object.hasOwn(sources, key) ? null : sourceText(sources, key);
  }
  const itemSources = LIST_FACTS.includes(key) ? sources[key] || {} : sources;
  return { key, label, kind, value: rowValue(setup, key, itemSources), source };
}

// The draft screen's groups, in order; with the repo's own two skills only the facts its YAML takes and the issue
// types. A group with no row is left out.
export function draftGroups(setup) {
  if (!setup) return [];
  const keep = setup.both_own ? key => BOTH_OWN_KEYS.includes(key) : () => true;
  const groups = [];
  for (const [title, note, rows] of GROUPS) {
    const shown = rows.filter(([key]) => keep(key)).map(r => row(setup, r));
    if (!shown.length) continue;
    groups.push(note ? { title, note, rows: shown } : { title, rows: shown });
  }
  return groups;
}

const filled = value => typeof value === 'string' && value.trim() !== '';

// Write config: in review, with what the environment file cannot do without (none when the repo has both skills).
export function canWrite(setup) {
  if (!setup || setup.state !== 'review') return false;
  const fields = setup.fields || {};
  return Boolean(setup.both_own) || (filled(fields.owns) && filled(fields.base_layer));
}

// The build variables the daemon's environment lacks: each gets a value field.
export function buildValuesNeeded(setup) {
  return (setup?.variables || []).filter(v => !v.set).map(v => v.name);
}

// A file row's status by the path it has now: a path typed since the last save is not in the checkout.
export function fileStatus(setup, path) {
  const known = (setup?.files || []).find(f => f.path === path);
  return { present: Boolean(known?.present), uploaded: known?.uploaded || null };
}

// The variables a run would miss: not in the daemon's environment and no value typed (`typed`: name -> value). A row
// whose name is not typed yet names no variable.
export function unsetVariablesLine(setup, typed) {
  const n = buildValuesNeeded(setup).filter(name => name.trim() && !typed?.[name]).length;
  return n ? `${n} variable(s) are not set in the daemon's environment and have no value here: a run stops on a ` +
    'missing variable. Give a value or remove the row.' : '';
}

export function progressLine(setup) {
  switch (setup?.state) {
    case 'cloning': return 'Cloning the repo…';
    case 'drafting': return 'A session is reading the repo…';
    case 'clone_failed': return `The clone failed: ${setup.error}`;
    case 'draft_failed': return `The draft failed: ${setup.error}`;
    case 'review': return setup.error || '';      // a write that failed, or one a restart cut
    default: return '';
  }
}

// Whether the daemon serves the repo `scope` ("<project>/<repo>"), from GET /api/daemon/started.
export function servedLine(started, scope) {
  const entry = started?.served?.[scope];
  if (!entry) return 'Not served: the daemon did not list this repo';
  return entry.served ? `Served: bugs ${entry.bugs}, tasks ${entry.tasks}` : `Not served: ${entry.reason}`;
}

// Whether the daemon serves the repo: only then is a written setup done.
export function isServed(started, scope) {
  return Boolean(started?.served?.[scope]?.served);
}

// The restart's page: `before` is the daemon's start time before the restart, `started` the last answer of
// GET /api/daemon/started (null while the daemon does not answer).
export function restartOutcome(before, started, elapsedMs) {
  const then = Date.parse(before);
  const now = Date.parse(started?.started_at);
  if (now > then) return 'back';       // false when either time is not one
  return elapsedMs >= RESTART_WAIT_MS ? 'timeout' : 'waiting';
}
