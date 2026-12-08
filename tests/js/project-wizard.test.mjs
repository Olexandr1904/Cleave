// The "New Project" wizard's model (dashboard/static/js/project-wizard-model.js): its steps, the payload, the
// errors sorted to their steps, the draft screen's groups, the restart's outcome.
// Run: node --test tests/js/*.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';

const W = await import('../../dashboard/static/js/project-wizard-model.js');

const HOSTILE = ['<script>alert(1)</script>', '"><img src=x onerror=alert(1)>'];

const ids = steps => steps.map(s => s.id);

function newProjectForm() {
  const form = W.emptyForm();
  Object.assign(form.identity, { project_id: 'acme', display_name: 'Acme', repo_id: 'app', repo_display_name: 'App' });
  Object.assign(form.tracker.jira, { url: 'https://tracker.example.com', project_key: 'ACME', email: 'bot@example.com',
    token: 'jira-secret-1', trigger_labels: ['ai-pipeline'] });
  Object.assign(form.vcs, { default_branch: 'main', tracker_label: 'app', token: 'forge-secret-1' });
  Object.assign(form.vcs.github, { owner: 'acme', repo: 'app' });
  Object.assign(form.telegram, { chat_id: '-100', language: 'en' });
  return form;
}

function addRepoForm() {
  const form = newProjectForm();
  form.mode = 'add_repo';
  form.identity.repo_id = 'web';
  form.vcs.tracker_label = 'web';
  return form;
}

function setup(over = {}) {
  return {
    project_id: 'acme', repo_id: 'app', mode: 'new_project', state: 'review', error: '', answers: {},
    both_own: false,
    sources: {
      test_all: 'package.json', test_one: '', lint: 'package.json', build: 'Makefile', notes: 'README.md',
      run_app: 'README.md', plans: '', commit: 'CONTRIBUTING.md', owns: 'README.md', base_layer: '',
      required_files: { 'config/local.json': 'README.md', 'app/key.pem': '' },
      build_env: { NPM_TOKEN: '.npmrc' },
      traps: { 'Run the tests serially': 'README.md' },
    },
    open: ['the lint command'],
    fields: {
      bug_types: ['Bug', 'Defect'], test_all: 'npm test', test_one: 'npm test -- <file>', lint: 'npm run lint',
      build: 'make', notes: 'Node 20', required_files: [{ path: 'config/local.json', why: 'local config' },
        { path: 'app/key.pem', why: 'signing' }],
      build_env: ['NPM_TOKEN', 'CI'], bug_branch: 'bugfix/<KEY>-<summary>, kebab case',
      task_branch: 'task/<KEY>-<summary>, kebab case', run_app: 'npm start',
      plans: 'the path the ticket names, then ai_instructions/<KEY>/', commit: 'conventional', owns: 'the web app',
      base_layer: 'None.', traps: ['Run the tests serially'],
    },
    files: [{ path: 'config/local.json', why: 'local config', present: false, uploaded: null },
      { path: 'app/key.pem', why: 'signing', present: true, uploaded: { size: 10, at: '2026-12-08T10:00:00Z' } }],
    variables: [{ name: 'NPM_TOKEN', set: false }, { name: 'CI', set: true }],
    checkout: 'workspaces/acme/app', files_written: [], env_added: [], left_on_host: [],
    draft_cost_usd: 0.1, draft_turns: 3, ...over,
  };
}

const rowsOf = groups => groups.flatMap(g => g.rows);
const row = (groups, key) => rowsOf(groups).find(r => r.key === key);

test('STEPS: the six steps of the wizard', () => {
  assert.deepEqual(W.STEPS, [{ id: 'project', title: 'Project' }, { id: 'tracker', title: 'Tracker' },
    { id: 'repo', title: 'Repository' }, { id: 'telegram', title: 'Notifications' }, { id: 'draft', title: 'Draft' },
    { id: 'done', title: 'Done' }]);
});

test('emptyForm: a new project with Cleave\'s two skills and Jira\'s default statuses', () => {
  const form = W.emptyForm();
  assert.equal(form.mode, 'new_project');
  assert.deepEqual(form.skills, { bug_skill: 'cleave:fix-this', task_skill: 'cleave:implement-this' });
  assert.equal(form.tracker.provider, 'jira');
  assert.deepEqual(form.tracker.jira.statuses,
    { todo: 'To Do', in_progress: 'In Progress', in_review: 'In Review', done: 'Done' });
  assert.notEqual(W.emptyForm().identity, form.identity, 'each call gives a form of its own');
});

test('stepsFor: a repo in a project that exists skips the tracker and the notifications', () => {
  assert.deepEqual(ids(W.stepsFor('new_project')), ['project', 'tracker', 'repo', 'telegram', 'draft', 'done']);
  assert.deepEqual(ids(W.stepsFor('add_repo')), ['project', 'repo', 'draft', 'done']);
  assert.equal(W.lastFormStep('new_project'), 'telegram');
  assert.equal(W.lastFormStep('add_repo'), 'repo');
});

test('stepOf: a setup under way opens at Draft, a written one at Done, none at Project', () => {
  for (const state of ['cloning', 'clone_failed', 'drafting', 'draft_failed', 'review']) {
    assert.equal(W.stepOf(setup({ state })), 'draft', state);
  }
  assert.equal(W.stepOf(setup({ state: 'written' })), 'done');
  assert.equal(W.stepOf(null), 'project');
});

test('buildPayload: a new project carries tracker and telegram; an added repo neither', () => {
  const p = W.buildPayload(newProjectForm());
  assert.equal(p.mode, 'new_project');
  assert.deepEqual(p.identity, { project_id: 'acme', display_name: 'Acme', repo_id: 'app', repo_display_name: 'App' });
  assert.equal(p.tracker.provider, 'jira');
  assert.equal(p.tracker.jira.token, 'jira-secret-1');
  assert.deepEqual(p.tracker.jira.trigger_labels, ['ai-pipeline']);
  assert.equal(p.tracker.trello, undefined, 'only the chosen tracker');
  assert.deepEqual(p.vcs, { provider: 'github', github: { owner: 'acme', repo: 'app' }, default_branch: 'main',
    tracker_label: 'app', token: 'forge-secret-1' });
  assert.deepEqual(p.skills, { bug_skill: 'cleave:fix-this', task_skill: 'cleave:implement-this' });
  assert.deepEqual(p.telegram, { chat_id: '-100', language: 'en' }, 'an empty bot token is left out');

  const a = W.buildPayload(addRepoForm());
  assert.equal(a.mode, 'add_repo');
  assert.equal('tracker' in a, false);
  assert.equal('telegram' in a, false);
  assert.deepEqual(a.identity, { project_id: 'acme', repo_id: 'web', repo_display_name: 'App' });
});

test('buildPayload: a borrowed token sends token_from_repo and no token', () => {
  const form = addRepoForm();
  form.vcs.token_from_repo = 'app';
  const p = W.buildPayload(form);
  assert.equal(p.vcs.token_from_repo, 'app');
  assert.equal('token' in p.vcs, false);

  form.vcs.token_from_repo = '';
  const own = W.buildPayload(form);
  assert.equal(own.vcs.token, 'forge-secret-1');
  assert.equal('token_from_repo' in own.vcs, false);

  const fresh = newProjectForm();
  fresh.vcs.token_from_repo = 'app';    // left over from add_repo: a new project has no repo to borrow from
  const np = W.buildPayload(fresh);
  assert.equal(np.vcs.token, 'forge-secret-1');
  assert.equal('token_from_repo' in np.vcs, false);
});

test('buildPayload: GitLab sends url and project_path', () => {
  const form = newProjectForm();
  form.vcs.provider = 'gitlab';
  Object.assign(form.vcs.gitlab, { url: 'https://gitlab.example.com', project_path: 'acme/app' });
  const p = W.buildPayload(form);
  assert.deepEqual(p.vcs.gitlab, { url: 'https://gitlab.example.com', project_path: 'acme/app' });
  assert.equal('github' in p.vcs, false);
});

test('buildPayload: Trello sends its section without the detected lists', () => {
  const form = newProjectForm();
  form.tracker.provider = 'trello';
  Object.assign(form.tracker.trello, { api_key: 'k', token: 't', board_id: 'b', trigger_labels: ['ai'],
    lists: { todo: '1', in_progress: '2', in_review: '3', done: '4' }, _detected_lists: [{ id: '1' }] });
  const p = W.buildPayload(form);
  assert.equal(p.tracker.provider, 'trello');
  assert.equal('jira' in p.tracker, false);
  assert.equal('_detected_lists' in p.tracker.trello, false);
  assert.deepEqual(p.tracker.trello.lists, { todo: '1', in_progress: '2', in_review: '3', done: '4' });
});

test('fieldErrors: paths are sorted to their steps', () => {
  const got = W.fieldErrors({ error: 'validation_failed', fields: {
    'identity.repo_id': 'taken', mode: 'bad', 'tracker.jira.url': 'required', tracker: 'not here',
    'vcs.token': 'required', 'skills.bug_skill': 'bad name', 'telegram.chat_id': 'No chat', fields: 'not an object',
  } });
  assert.deepEqual(got, {
    project: { 'identity.repo_id': 'taken', mode: 'bad' },
    tracker: { 'tracker.jira.url': 'required', tracker: 'not here' },
    repo: { 'vcs.token': 'required', 'skills.bug_skill': 'bad name' },
    telegram: { 'telegram.chat_id': 'No chat' },
    draft: { fields: 'not an object' },
  });
  assert.deepEqual(W.fieldErrors({ error: 'validation_failed' }), {});
  assert.deepEqual(W.fieldErrors(null), {});
});

test('refusalText: every code has a line that names what the server named', () => {
  const cases = [
    [409, { error: 'busy', project_id: 'acme', repo_id: 'app', state: 'drafting' }, ['acme/app', 'drafting']],
    [409, { error: 'project_exists' }, ['project']],
    [409, { error: 'repo_exists' }, ['repo']],
    [409, { error: 'env_var_conflict', vars: ['ACME_JIRA_TOKEN', 'ACME_GITHUB_TOKEN'] },
      ['ACME_JIRA_TOKEN, ACME_GITHUB_TOKEN', '.env']],
    [409, { error: 'state', state: 'cloning' }, ['cloning']],
    [404, { error: 'no_setup' }, ['No setup']],
    [400, { error: 'upload', text: 'not one of the listed files' }, ['not one of the listed files']],
    [413, { error: 'upload', text: 'larger than 10 MB' }, ['larger than 10 MB']],
    [400, { error: 'write', text: 'the config check failed', fields: {}, file: 'repos/app.yaml', field: 'vcs' },
      ['the config check failed', 'repos/app.yaml', 'vcs']],
    [409, { error: 'live', live: ['a skill run of ACME-1', 'a reviewer job'] },
      ['a skill run of ACME-1, a reviewer job']],
    [409, { error: 'config', text: 'bad yaml', file: 'global.yaml', field: 'telegram' },
      ['bad yaml', 'global.yaml', 'telegram']],
    [409, { error: 'unsupervised', text: 'Nothing would start the daemon again: restart it by hand.' },
      ['Nothing would start the daemon again: restart it by hand.']],
  ];
  for (const [status, body, names] of cases) {
    const line = W.refusalText(status, body);
    assert.equal(typeof line, 'string');
    assert.ok(!line.includes('\n'), `${body.error}: one line`);
    for (const name of names) assert.ok(line.includes(name), `${body.error}: ${line} names ${name}`);
  }
  assert.ok(W.refusalText(500, null).includes('500'));
  assert.ok(W.refusalText(400, { error: 'invalid_json' }).includes('invalid_json'));
  assert.ok(!W.refusalText(400, { error: 'write', text: 'refused', file: null, field: null }).includes('null'));
  assert.ok(W.refusalText(409, { error: 'state', state: '' }).length > 0);
});

test('draftGroups: the order of the groups and of the rows', () => {
  const groups = W.draftGroups(setup());
  assert.deepEqual(groups.map(g => g.title),
    ['Commands', 'Files a build needs', 'Variables a build needs', 'Tickets', 'The repo', 'Open']);
  assert.deepEqual(groups.map(g => g.rows.map(r => r.key)), [
    ['test_all', 'test_one', 'lint', 'build', 'notes'],
    ['required_files'],
    ['build_env'],
    ['bug_types', 'bug_branch', 'task_branch'],
    ['owns', 'base_layer', 'run_app', 'plans', 'commit', 'traps'],
    ['open'],
  ]);
  assert.equal(groups[0].note,
    'Cleave runs the test, lint and build commands as gates after every session, on the host, as the daemon\'s user.');
  assert.deepEqual(row(groups, 'test_all'),
    { key: 'test_all', label: 'All tests', kind: 'text', value: 'npm test', source: 'package.json' });
  assert.equal(row(groups, 'required_files').kind, 'files');
  assert.equal(row(groups, 'build_env').kind, 'variables');
  assert.equal(row(groups, 'traps').kind, 'list');
  assert.equal(row(groups, 'open').kind, 'list');
  assert.deepEqual(row(groups, 'open').value, [{ key: 'open.0', value: 'the lint command' }]);
  for (const r of rowsOf(groups)) {
    assert.ok(['text', 'area', 'list', 'files', 'variables'].includes(r.kind), r.key);
    assert.equal(typeof r.label, 'string');
    assert.ok(r.label.length > 0, r.key);
  }
});

test('draftGroups: a fact without a value says not found in the repo', () => {
  const s = setup();
  delete s.sources.run_app;
  delete s.sources.traps;
  const groups = W.draftGroups(s);
  assert.equal(row(groups, 'run_app').source, 'not found in the repo');
  assert.equal(row(groups, 'traps').source, 'not found in the repo');
  assert.equal(row(groups, 'owns').source, 'README.md');
});

test('draftGroups: a fact with a value and no file says the session named no file', () => {
  const groups = W.draftGroups(setup());
  assert.equal(row(groups, 'test_one').source, 'the session named no file');
  const files = row(groups, 'required_files').value;
  assert.equal(files[1].source, 'the session named no file');
  assert.equal(files[0].source, 'README.md');
});

test('draftGroups: a repo with its own two skills shows only the YAML facts', () => {
  const s = setup({ both_own: true });
  s.fields = { bug_types: ['Bug'], test_all: 'npm test', lint: 'npm run lint', build: 'make',
    required_files: s.fields.required_files, build_env: s.fields.build_env };
  const groups = W.draftGroups(s);
  assert.deepEqual(groups.map(g => [g.title, g.rows.map(r => r.key)]), [
    ['Commands', ['test_all', 'lint', 'build']],
    ['Files a build needs', ['required_files']],
    ['Variables a build needs', ['build_env']],
    ['Tickets', ['bug_types']],
  ]);
});

test('draftGroups: list items carry the keys a refused write names', () => {
  const groups = W.draftGroups(setup());
  assert.deepEqual(row(groups, 'required_files').value, [
    { key: 'required_files.0.path', path: 'config/local.json', why: 'local config', present: false, uploaded: null,
      source: 'README.md' },
    { key: 'required_files.1.path', path: 'app/key.pem', why: 'signing', present: true,
      uploaded: { size: 10, at: '2026-12-08T10:00:00Z' }, source: 'the session named no file' },
  ]);
  assert.deepEqual(row(groups, 'build_env').value, [
    { key: 'build_env.NPM_TOKEN', name: 'NPM_TOKEN', set: false, source: '.npmrc' },
    { key: 'build_env.CI', name: 'CI', set: true, source: 'not found in the repo' },
  ]);
  assert.deepEqual(row(groups, 'traps').value,
    [{ key: 'traps.0', value: 'Run the tests serially', source: 'README.md' }]);
  assert.deepEqual(row(groups, 'bug_types').value,
    [{ key: 'bug_types.0', value: 'Bug' }, { key: 'bug_types.1', value: 'Defect' }]);
});

test('canWrite: needs what the repo owns and the shared base layer', () => {
  assert.equal(W.canWrite(setup()), true);
  assert.equal(W.canWrite(setup({ state: 'drafting' })), false);
  assert.equal(W.canWrite(null), false);
  for (const key of ['owns', 'base_layer']) {
    const s = setup();
    s.fields[key] = '   ';
    assert.equal(W.canWrite(s), false, key);
    delete s.fields[key];
    assert.equal(W.canWrite(s), false, `${key} missing`);
  }
  assert.equal(W.canWrite(setup({ both_own: true, fields: { bug_types: ['Bug'] } })), true);
});

test('buildValuesNeeded: only the variables the daemon lacks', () => {
  assert.deepEqual(W.buildValuesNeeded(setup()), ['NPM_TOKEN']);
  assert.deepEqual(W.buildValuesNeeded(setup({ variables: [] })), []);
});

test('progressLine: the clone, the session, or the failed step with its error', () => {
  assert.equal(W.progressLine(setup({ state: 'cloning' })), 'Cloning the repo…');
  assert.equal(W.progressLine(setup({ state: 'drafting' })), 'A session is reading the repo…');
  const clone = W.progressLine(setup({ state: 'clone_failed', error: 'ACME_GITHUB_TOKEN is not set' }));
  assert.ok(clone.includes('clone') && clone.includes('ACME_GITHUB_TOKEN is not set'), clone);
  const draft = W.progressLine(setup({ state: 'draft_failed', error: 'the usage limit' }));
  assert.ok(draft.includes('draft') && draft.includes('the usage limit'), draft);
  assert.equal(W.progressLine(setup({ state: 'review' })), '');
});

test('servedLine: served, not served with the reason, not listed', () => {
  const started = { started_at: '2026-12-08T10:00:00+00:00', served: {
    'acme/app': { served: true, bugs: 'cleave:fix-this', tasks: 'cleave:implement-this' },
    'acme/web': { served: false, reason: 'no Telegram chat' },
  } };
  assert.equal(W.servedLine(started, 'acme/app'), 'Served: bugs cleave:fix-this, tasks cleave:implement-this');
  assert.equal(W.servedLine(started, 'acme/web'), 'Not served: no Telegram chat');
  assert.equal(W.servedLine(started, 'acme/api'), 'Not served: the daemon did not list this repo');
  assert.equal(W.servedLine({ started_at: 'x' }, 'acme/app'), 'Not served: the daemon did not list this repo');
});

test('restartOutcome: back only with a later start time; timeout after two minutes', () => {
  const before = '2026-12-08T10:00:00.123456+00:00';
  const same = { started_at: before, served: {} };
  const later = { started_at: '2026-12-08T10:01:00.000001+00:00', served: {} };
  const earlier = { started_at: '2026-12-08T09:00:00+00:00', served: {} };
  assert.equal(W.restartOutcome(before, null, 5000), 'waiting');
  assert.equal(W.restartOutcome(before, same, 5000), 'waiting');
  assert.equal(W.restartOutcome(before, earlier, 5000), 'waiting');
  assert.equal(W.restartOutcome(before, later, 5000), 'back');
  assert.equal(W.restartOutcome(before, later, 130000), 'back');
  assert.equal(W.restartOutcome(before, same, 119999), 'waiting');
  assert.equal(W.restartOutcome(before, same, 120000), 'timeout');
  assert.equal(W.restartOutcome(before, null, 120000), 'timeout');
});

test('no model function returns markup for hostile text', () => {
  for (const evil of HOSTILE) {
    const s = setup({ error: evil, open: [evil], state: 'review' });
    for (const key of Object.keys(s.fields)) {
      if (typeof s.fields[key] === 'string') s.fields[key] = evil;
    }
    s.fields.traps = [evil];
    s.sources.test_all = evil;
    s.files[0].path = evil;
    s.variables[0].name = evil;
    const groups = W.draftGroups(s);
    assert.equal(row(groups, 'test_all').value, evil);
    assert.equal(row(groups, 'test_all').source, evil);
    assert.equal(row(groups, 'owns').value, evil);
    assert.equal(row(groups, 'traps').value[0].value, evil);
    assert.equal(row(groups, 'open').value[0].value, evil);
    assert.equal(row(groups, 'required_files').value[0].path, evil);
    assert.equal(row(groups, 'build_env').value[0].name, evil);
    assert.equal(row(groups, 'build_env').value[0].key, `build_env.${evil}`);
    assert.ok(W.progressLine(setup({ state: 'draft_failed', error: evil })).endsWith(evil));
    assert.ok(W.refusalText(400, { error: 'upload', text: evil }).endsWith(evil));
    assert.ok(W.refusalText(409, { error: 'live', live: [evil] }).includes(evil));
    assert.ok(W.refusalText(409, { error: 'busy', project_id: evil, repo_id: 'app', state: 'review' }).includes(evil));
    assert.equal(W.servedLine({ served: { 'acme/app': { served: false, reason: evil } } }, 'acme/app'),
      `Not served: ${evil}`);
    assert.deepEqual(W.fieldErrors({ fields: { 'vcs.token': evil } }), { repo: { 'vcs.token': evil } });
    const all = JSON.stringify([groups, W.progressLine(setup({ state: 'clone_failed', error: evil })),
      W.refusalText(409, { error: 'config', text: evil, file: evil, field: evil })]);
    assert.ok(!all.includes('&lt;') && !all.includes('&quot;'), 'nothing is escaped: the page escapes');
  }
});

test('draftGroups: no setup gives no groups', () => {
  assert.deepEqual(W.draftGroups(null), []);
});

test('progressLine: a review with an error shows the error', () => {
  const cut = 'the write was cut by a restart: press Write config again';
  assert.equal(W.progressLine(setup({ state: 'review', error: cut })), cut);
  assert.equal(W.progressLine(setup({ state: 'review', error: '' })), '');
});

// The api.js helpers of the wizard and the restart, over a stubbed fetch.
const API = await import('../../dashboard/static/js/api.js');

function stubFetch(status, text) {
  const calls = [];
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url, method: init.method || 'GET', headers: init.headers || {}, body: init.body });
    return new Response(text, { status });
  };
  return calls;
}

const HELPERS = [
  ['loadSetup', [], 'GET', '/api/projects/setup', undefined],
  ['startSetup', [{ mode: 'new_project' }], 'POST', '/api/projects/setup', { mode: 'new_project' }],
  ['retrySetup', [], 'POST', '/api/projects/setup/retry', {}],
  ['redraftSetup', [], 'POST', '/api/projects/setup/redraft', {}],
  ['saveSetupFields', [{ owns: 'the app' }], 'PUT', '/api/projects/setup/fields', { fields: { owns: 'the app' } }],
  ['loadSetupPreview', [], 'GET', '/api/projects/setup/preview', undefined],
  ['writeSetup', [{ NPM_TOKEN: 'x y' }], 'POST', '/api/projects/setup/write', { build_values: { NPM_TOKEN: 'x y' } }],
  ['discardSetup', [], 'POST', '/api/projects/setup/discard', {}],
  ['closeSetup', [], 'POST', '/api/projects/setup/close', {}],
  ['restartDaemon', [], 'POST', '/api/daemon/restart', {}],
  ['loadDaemonStarted', [], 'GET', '/api/daemon/started', undefined],
];

for (const [name, args, method, url, body] of HELPERS) {
  test(`api.${name}: ${method} ${url}, answers {status, body}`, async () => {
    const calls = stubFetch(409, JSON.stringify({ error: 'busy' }));
    const answer = await API[name](...args);
    assert.deepEqual(answer, { status: 409, body: { error: 'busy' } });
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, url);
    assert.equal(calls[0].method, method);
    if (body === undefined) {
      assert.equal(calls[0].body, undefined);
    } else {
      assert.deepEqual(JSON.parse(calls[0].body), body);
      assert.equal(calls[0].headers['Content-Type'], 'application/json');
    }
  });
}

test('api.uploadSetupFile: PUT with the path in the query and the file as the raw body', async () => {
  const calls = stubFetch(200, JSON.stringify({ setup: { state: 'review' } }));
  const blob = new Blob(['sdk.dir=/x']);
  const answer = await API.uploadSetupFile('app/local.properties', blob);
  assert.deepEqual(answer, { status: 200, body: { setup: { state: 'review' } } });
  assert.equal(calls[0].url, '/api/projects/setup/upload?path=app%2Flocal.properties');
  assert.equal(calls[0].method, 'PUT');
  assert.equal(calls[0].body, blob);
});

test('api helpers: a body that is not JSON is answered with its status and a null body', async () => {
  stubFetch(500, 'Internal Server Error');
  assert.deepEqual(await API.restartDaemon(), { status: 500, body: null });
  stubFetch(413, '');
  assert.deepEqual(await API.uploadSetupFile('a', new Blob(['x'])), { status: 413, body: null });
});

test('api helpers: a request that does not reach the server is status 0', async () => {
  globalThis.fetch = async () => { throw new TypeError('Failed to fetch'); };
  assert.deepEqual(await API.loadDaemonStarted(), { status: 0, body: null });
});

test('api: createProject is gone', () => {
  assert.equal(API.createProject, undefined);
});

test('fileStatus: a row reads its status from the view by its current path', () => {
  const s = setup();
  assert.deepEqual(W.fileStatus(s, 'app/key.pem'), { present: true, uploaded: { size: 10, at: '2026-12-08T10:00:00Z' } });
  assert.deepEqual(W.fileStatus(s, 'config/local.json'), { present: false, uploaded: null });
  assert.deepEqual(W.fileStatus(s, 'a/path/typed/since'), { present: false, uploaded: null });
  assert.deepEqual(W.fileStatus(s, ''), { present: false, uploaded: null });
});

test('isServed: only a repo the daemon lists as served', () => {
  const started = { served: { 'acme/app': { served: true, bugs: 'b', tasks: 't' },
    'acme/web': { served: false, reason: 'no Telegram chat' } } };
  assert.equal(W.isServed(started, 'acme/app'), true);
  assert.equal(W.isServed(started, 'acme/web'), false);
  assert.equal(W.isServed(started, 'acme/api'), false);
  assert.equal(W.isServed(null, 'acme/app'), false);
});

test('unsetVariablesLine: the unset variables with no value typed', () => {
  const s = setup({ variables: [{ name: 'NPM_TOKEN', set: false }, { name: 'KEY', set: false }, { name: 'CI', set: true }] });
  assert.equal(W.unsetVariablesLine(s, {}), '2 variable(s) are not set in the daemon\'s environment and have no ' +
    'value here: a run stops on a missing variable. Give a value or remove the row.');
  assert.ok(W.unsetVariablesLine(s, { KEY: 'x' }).startsWith('1 variable(s)'));
  assert.equal(W.unsetVariablesLine(s, { KEY: 'x', NPM_TOKEN: 'y' }), '');
});

// The page's DOM helpers over a minimal fake document: a null, undefined or false child renders nothing.
class FakeNode {}
class FakeElement extends FakeNode {
  constructor(tag) { super(); this.tag = tag; this.childNodes = []; this.className = ''; }
  append(...kids) { this.childNodes.push(...kids); }
  addEventListener() {}
  setAttribute(k, v) { this[`@${k}`] = v; }
}
class FakeText extends FakeNode { constructor(text) { super(); this.text = text; } }
globalThis.Node = FakeNode;
globalThis.document = { createElement: tag => new FakeElement(tag), createTextNode: t => new FakeText(t) };
const PAGE = await import('../../dashboard/static/js/project-wizard.js');

test('el and put: null, undefined and false children render nothing', () => {
  const child = PAGE.el('span', {}, 'x');
  const node = PAGE.el('div', { class: 'a' }, null, 'text', undefined, [child, null], false, 0);
  assert.deepEqual(node.childNodes.map(n => n.text ?? n.tag), ['text', 'span', '0']);
  const parent = PAGE.el('div');
  PAGE.put(parent, null, undefined, false, 'more', child);
  assert.deepEqual(parent.childNodes.map(n => n.text ?? n.tag), ['more', 'span']);
});

test('el: a hostile string is a text node, never markup', () => {
  const node = PAGE.el('div', {}, HOSTILE[0]);
  assert.ok(node.childNodes[0] instanceof FakeText);
  assert.equal(node.childNodes[0].text, HOSTILE[0]);
});

test('unsetVariablesLine: a row whose name is still empty is not counted', () => {
  const s = setup({ variables: [{ name: '', set: false }, { name: '  ', set: false }, { name: 'KEY', set: false }] });
  assert.ok(W.unsetVariablesLine(s, {}).startsWith('1 variable(s)'));
  assert.equal(W.unsetVariablesLine(setup({ variables: [{ name: '', set: false }] }), {}), '');
});
