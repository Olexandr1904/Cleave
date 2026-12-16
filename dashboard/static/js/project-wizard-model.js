// project-wizard-model.js — the "New Project" wizard's model: its steps, the payload of the form, the server's errors
// sorted to their steps, the draft screen's groups, the restart's outcome. Pure functions of the form and of the
// setup's view (GET /api/projects/setup): no DOM and no fetch, so Node can test them
// (tests/js/project-wizard.test.mjs). project-wizard.js draws the wizard and answers every press beside its button.
// Every string here is data from the operator, a session or the server: nothing builds HTML, the page escapes.

export const STEPS = [{ id: 'project', title: 'Organization' }, { id: 'tracker', title: 'Tracker' },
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
    git: { cleave_attribution: null },     // null: the daemon-wide default (Settings)
  };
}

// The Organization step's "Cleave signs its commits" box: checked as the form has it, else as the daemon-wide
// default is.
export function attributionChecked(form, daemonDefault) {
  return form.git.cleave_attribution ?? daemonDefault;
}

// The form's git.cleave_attribution for the box's state: null while it is the daemon-wide default (nothing is
// written), else the state.
export function attributionValue(checked, daemonDefault) {
  return checked === daemonDefault ? null : checked;
}

export function stepsFor(mode) {
  return mode === 'add_repo' ? STEPS.filter(s => ADD_REPO_STEPS.includes(s.id)) : STEPS.slice();
}

// A setup that is under way opens at Draft (its clone, its session, its fields), a written one at Done.
export function stepOf(setup) {
  if (!setup) return 'project';
  return setup.state === 'written' ? 'done' : 'draft';
}

// The mode and organization the wizard's opening chooses ({mode, projectId}), or null to resume the form as it is:
// `opts` {mode: 'new_project'} is a new organization, {mode: 'add_repo', projectId} a repo added to a listed one. A
// setup under way, or a form already there, is left as it is.
export function preselection(form, projects, setup, opts = {}) {
  if (setup) return null;
  if (opts.mode === 'new_project') return form.mode === 'new_project' ? null : { mode: 'new_project', projectId: '' };
  if (opts.mode !== 'add_repo' || !projects.some(p => p.id === opts.projectId)) return null;
  if (form.mode === 'add_repo' && form.identity.project_id === opts.projectId) return null;
  return { mode: 'add_repo', projectId: opts.projectId };
}

// The line the wizard shows, opening no form, for "+ repo" on an organization it did not list (its config does not
// read), or '': the form it has is left as it is. A setup under way opens at its step, as always.
export function openRefusal(projects, setup, opts = {}) {
  if (setup || opts.mode !== 'add_repo' || projects.some(p => p.id === opts.projectId)) return '';
  return `${opts.projectId}: the wizard cannot read this organization's config.`;
}

// The wizard's title: a new organization, or the organization a repo is added to (its name, else its id); a setup
// under way gives its own mode and organization.
export function wizardTitle(form, projects = [], setup = null) {
  const mode = setup ? setup.mode : form.mode;
  if (mode !== 'add_repo') return 'New organization';
  const id = setup ? setup.project_id : form.identity.project_id;
  return `Add a repo to ${projects.find(p => p.id === id)?.name || id}`;
}

// The Jira check's note (another organization reads the same Jira project), while the URL and the key are the ones
// checked; '' otherwise. `note` is {url, key, text} of the last check, or null.
export function jiraNote(note, jira) {
  return note && note.url === jira.url && note.key === jira.project_key ? note.text : '';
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

const chosen = (form, projects) => projects.find(p => p.id === form.identity.project_id);

// The forge a repo added to an organization takes from it ({provider, url, token_var}), or null: a new organization,
// one made before shared forges, or a repo on the other forge, which brings its own token.
export function sharedForge(form, projects = []) {
  if (form.mode !== 'add_repo') return null;
  const forge = chosen(form, projects)?.forge;
  return forge && forge.provider === form.vcs.provider ? forge : null;
}

// The forge a repo added to `projectId` starts on when the organization is chosen: its shared forge's, else
// `current`. The radios still offer the other forge.
export function startingProvider(projects, projectId, current) {
  return projects.find(p => p.id === projectId)?.forge?.provider || current;
}

// The form's `vcs` on `provider`: a new object, GitLab's URL filled with https://gitlab.com when its field is empty,
// whether the radio or the organization chosen set the forge.
export function withProvider(vcs, provider) {
  const gitlab = provider === 'gitlab' && !vcs.gitlab.url ? { ...vcs.gitlab, url: 'https://gitlab.com' } : vcs.gitlab;
  return { ...vcs, provider, gitlab };
}

// The last part of a forge path ("team/sample-app": "sample-app"), as typed; '' when there is none.
export function lastSegment(path) {
  return path.trim().split('/').filter(Boolean).pop() || '';
}

// A repo id from a path's last part, by the server's rule (^[a-z][a-z0-9-]{0,62}$): lower case, each run of other
// characters one '-', from its first letter, 63 characters at most and no '-' at its end; '' when no letter is left.
export function repoSlug(segment) {
  return segment.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^[^a-z]+/, '').slice(0, 63).replace(/-+$/, '');
}

// The repo id and the repo name a forge path gives (GitLab's project path, GitHub's repo): its last part, as a slug
// and as typed. The wizard does not ask for either.
export function repoFromPath(path) {
  const name = lastSegment(path);
  return { repo_id: repoSlug(name), repo_display_name: name };
}

// The form on `provider` (withProvider), its repo id and repo name taken again from the path that forge shows: the
// other forge's path may name another repo, or none; their errors in `errors` (the step's), which were the other
// path's, are dropped. Every change of the forge goes through it (the radio, the mode, the organization chosen).
export function setProvider(form, provider, errors = {}) {
  Object.assign(form.vcs, withProvider(form.vcs, provider));
  const v = form.vcs;
  Object.assign(form.identity, repoFromPath(v.provider === 'gitlab' ? v.gitlab.project_path : v.github.repo));
  delete errors['identity.repo_id'];
  delete errors['identity.repo_display_name'];
}

// The host of a URL, never its user or password.
function hostOf(url) {
  try {
    return new URL(url).host;
  } catch {
    return url.split('@').pop();
  }
}

// The repo step's line for a shared forge, or ''.
export function sharedForgeLine(form, projects = []) {
  const forge = sharedForge(form, projects);
  if (!forge) return '';
  const name = chosen(form, projects).name;
  return forge.provider === 'gitlab' ? `Uses ${name}'s GitLab token (${forge.token_var}) at ${hostOf(forge.url)}.`
    : `Uses ${name}'s GitHub token (${forge.token_var}) at github.com.`;
}

// A label-free organization takes no repo label: a new one on Jira with no trigger label, or the chosen one.
export function isLabelFree(form, projects = []) {
  if (form.mode === 'add_repo') return Boolean(chosen(form, projects)?.label_free);
  return form.tracker.provider === 'jira' && !form.tracker.jira.trigger_labels.length;
}

// The token of the forge's live check: the organization's, a borrowed one, or the one typed.
export function vcsCheckToken(form, projects = []) {
  const { identity, vcs } = form;
  if (sharedForge(form, projects)) return { token_from: { project_id: identity.project_id } };
  if (form.mode === 'add_repo' && vcs.token_from_repo) {
    return { token_from: { project_id: identity.project_id, repo_id: vcs.token_from_repo } };
  }
  return { token: vcs.token };
}

// The payload of POST /api/projects/setup (dashboard/project_create_payload.py). A repo added to a project that exists
// takes the project's tracker and Telegram, and its forge when it has one and the repo is on it (with no token); else
// it may borrow a token of one of its repos instead of giving one. A repo of a label-free organization sends no label.
// A new organization sends git.cleave_attribution only when its box is not the daemon-wide default.
export function buildPayload(form, projects = []) {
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
  const shared = sharedForge(form, projects);
  const forge = vcs.provider === 'gitlab'
    ? { gitlab: { url: shared ? shared.url : vcs.gitlab.url, project_path: vcs.gitlab.project_path } }
    : { github: { owner: vcs.github.owner, repo: vcs.github.repo } };
  let token = { token: vcs.token };
  if (shared) token = {};
  else if (add && vcs.token_from_repo) token = { token_from_repo: vcs.token_from_repo };
  const label = isLabelFree(form, projects) ? {} : { tracker_label: vcs.tracker_label };
  payload.vcs = { provider: vcs.provider, ...forge, default_branch: vcs.default_branch, ...label, ...token };
  payload.skills = { bug_skill: form.skills.bug_skill, task_skill: form.skills.task_skill };
  if (!add) {
    payload.telegram = Object.fromEntries(
      ['bot_token', 'chat_id', 'language'].filter(k => form.telegram[k]).map(k => [k, form.telegram[k]]));
    if (typeof form.git.cleave_attribution === 'boolean') {
      payload.git = { cleave_attribution: form.git.cleave_attribution };
    }
  }
  return payload;
}

const STEP_OF_SECTION = { identity: 'project', mode: 'project', git: 'project', tracker: 'tracker', vcs: 'repo',
  skills: 'repo', telegram: 'telegram' };
// The repo id and the repo name are asked on the Repository step, the rest of identity on the Organization step.
const STEP_OF_PATH = { 'identity.repo_id': 'repo', 'identity.repo_display_name': 'repo' };

// A validation_failed body's fields, each under the step that shows it; a path of no form step (the draft's fields,
// the build values) goes to Draft.
export function fieldErrors(body) {
  const out = {};
  for (const [path, text] of Object.entries(body?.fields || {})) {
    const step = STEP_OF_PATH[path] || STEP_OF_SECTION[path.split('.')[0]] || 'draft';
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
    case 'project_exists': return 'The organization is already on disk.';
    case 'repo_exists': return 'The repo is already on disk in this organization.';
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
