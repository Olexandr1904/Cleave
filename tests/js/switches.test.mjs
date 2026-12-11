// The switch panel's loads (dashboard/static/js/switches.js): the newest load of a container paints it, an older
// answer that comes late is dropped. A fake container and a held fetch stand in for the page.
// Run: node --test 'tests/js/*.test.mjs'
import { test } from 'node:test';
import assert from 'node:assert/strict';

const S = await import('../../dashboard/static/js/switches.js');

const INITECH = { org: 'initech', repo: null };
const PERSONAL = { org: 'personal', repo: null };
const SNAP = { tickets: { global: 'running', repos: ['initech/pos', 'personal/cleave'].map(scope => ({
  scope, state: 'running', effective: 'running' })) } };

const container = () => ({ innerHTML: '', querySelectorAll: () => [] });

// Every /api/switches read waits until the test answers it: answers[i](body) answers the i-th read, fail[i]() fails it.
function holdFetch() {
  const answers = [];
  const fail = [];
  globalThis.fetch = () => new Promise((resolve, reject) => {
    answers.push(body => resolve(new Response(JSON.stringify(body), { status: 200 })));
    fail.push(() => reject(new Error('down')));
  });
  return { answers, fail };
}

test('renderSwitchPanel: an older load that answers last does not paint over the newer node', async () => {
  const { answers } = holdFetch();
  const el = container();
  const first = S.renderSwitchPanel(el, 'tickets', INITECH);
  const second = S.renderSwitchPanel(el, 'tickets', PERSONAL);
  answers[1](SNAP);
  await second;
  answers[0](SNAP);
  await first;
  assert.match(el.innerHTML, /data-scope="personal\/cleave"/);
  assert.doesNotMatch(el.innerHTML, /data-scope="initech\/pos"/);
});

test('renderSwitchPanel: the newest answer paints; each container keeps its own count', async () => {
  const { answers } = holdFetch();
  const a = container();
  const b = container();
  const onA = S.renderSwitchPanel(a, 'tickets', INITECH);
  const onB = S.renderSwitchPanel(b, 'tickets', PERSONAL);
  answers[0](SNAP);
  answers[1](SNAP);
  await Promise.all([onA, onB]);
  assert.match(a.innerHTML, /data-scope="initech\/pos"/);
  assert.match(b.innerHTML, /data-scope="personal\/cleave"/);
});

test('clearSwitchPanel: the panel is emptied and a load still on its way is dropped', async () => {
  const { answers } = holdFetch();
  const el = container();
  el.innerHTML = 'old pills';
  const load = S.renderSwitchPanel(el, 'tickets', INITECH);
  S.clearSwitchPanel(el);
  assert.equal(el.innerHTML, '');
  answers[0](SNAP);
  await load;
  assert.equal(el.innerHTML, '');
});

test('renderSwitchPanel: a failed read empties the panel, unless a newer load is on its way', async () => {
  const { answers, fail } = holdFetch();
  const el = container();
  el.innerHTML = 'old pills';
  const failed = S.renderSwitchPanel(el, 'tickets', INITECH);
  fail[0]();
  await failed;
  assert.equal(el.innerHTML, '');
  const older = S.renderSwitchPanel(el, 'tickets', INITECH);    // the test's read 1
  const newer = S.renderSwitchPanel(el, 'tickets', PERSONAL);  // read 2
  answers[2](SNAP);
  await newer;
  fail[1]();  // the older load fails after the newer one painted
  await older;
  assert.match(el.innerHTML, /data-scope="personal\/cleave"/);
});

// --- a pill press against the loads (Auto refresh) on the same container ---

const PAUSED = { tickets: { ...SNAP.tickets, global: 'paused' } };

// A container whose global pill can be pressed: press() runs the click listener of the last paint, as a click on the
// pill shown would; its PUT is the next held fetch.
function pressable() {
  const pill = { dataset: { scope: '*', state: 'running' }, click: null,
    addEventListener(type, fn) { this.click = fn; } };
  return { innerHTML: '', querySelectorAll: () => [pill], press: () => pill.click() };
}

async function shown(el, answers) {
  const first = S.renderSwitchPanel(el, 'tickets', INITECH);   // read 0
  answers[0](SNAP);
  await first;
  assert.match(el.innerHTML, /Tickets: running/);
}

test('a press\'s answer wins over a load that started before it answered and answered first', async () => {
  const { answers } = holdFetch();
  const el = pressable();
  await shown(el, answers);
  const pressed = el.press();                                     // the PUT: read 1
  const refresh = S.renderSwitchPanel(el, 'tickets', INITECH);      // Auto: read 2, served before the PUT landed
  answers[2](SNAP);
  await refresh;
  answers[1](PAUSED);
  await pressed;
  assert.match(el.innerHTML, /Tickets: paused/);
});

test('a load that started before a press answered, and answers after it, does not paint over it', async () => {
  const { answers } = holdFetch();
  const el = pressable();
  await shown(el, answers);
  const pressed = el.press();                                     // read 1
  const refresh = S.renderSwitchPanel(el, 'tickets', INITECH);      // read 2
  answers[1](PAUSED);
  await pressed;
  answers[2](SNAP);                                               // its GET was served before the PUT landed
  await refresh;
  assert.match(el.innerHTML, /Tickets: paused/);
  const later = S.renderSwitchPanel(el, 'tickets', INITECH);        // read 3, after the press answered: it paints
  answers[3](SNAP);
  await later;
  assert.match(el.innerHTML, /Tickets: running/);
});

test('a press\'s answer is dropped when the node changed meanwhile', async () => {
  const { answers } = holdFetch();
  const el = pressable();
  await shown(el, answers);
  const pressed = el.press();                                     // read 1
  const moved = S.renderSwitchPanel(el, 'tickets', PERSONAL);     // read 2: another node
  answers[2](SNAP);
  await moved;
  answers[1](PAUSED);
  await pressed;
  assert.match(el.innerHTML, /data-scope="personal\/cleave"/);
  assert.doesNotMatch(el.innerHTML, /data-scope="initech\/pos"/);
});
