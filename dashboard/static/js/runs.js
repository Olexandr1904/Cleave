// runs.js — Tickets tab: the skill runs in two columns (In progress · Done); a card opens its run in a side panel (the
// newest message in full, the buttons, the reply box, the facts). Approve, Drop, Close, a reply and Take again are the
// run's Telegram actions; every press is answered on its card. The field under the board takes tickets by key. The
// board's model (columns, lines, buttons, the card and panel HTML) is runs-board.js.

import { loadRun, loadRuns, runAct, takeTickets } from './api.js';
import { showConfirmDialog } from './actions.js';
import { esc } from './helpers.js';
import {
  COLUMNS, boardColumns, cardHtml, caretAfter, draftAfterAnswer, dropConfirm, nextDraft, panelHtml, replyVersion,
  resultLineHtml, takeAnswerHtml, takeKeys,
} from './runs-board.js';

const VIEW_HTML = `<div class="reviews-view runs-view">
  <div class="reviews-main">
    <div class="runs-top"><label class="runs-older"><input type="checkbox" data-run-older> show older</label></div>
    <div class="reviews-list"><div class="state-msg">Loading…</div></div>
    <div class="runs-take" hidden>
      <form class="runs-take-form" data-run-take>
        <label for="runs-take-keys">Take a ticket:</label>
        <input class="reviews-search" id="runs-take-keys" name="keys" type="text" placeholder="ACME-1, ACME-2"
          autocomplete="off">
        <button class="reviews-btn primary" type="submit">Take</button>
      </form>
      <div class="runs-take-result" role="status"></div>
    </div>
  </div>
  <div class="review-panel" hidden></div>
</div>`;
const PHONE = window.matchMedia('(max-width: 760px)');
const EMPTY = { progress: 'Nothing in progress', done: 'Nothing done in the last seven days', older: 'Nothing done' };
const BUSY = 'A press on this card still waits for its answer: this one was not sent.';

let cards = [];          // the last /api/runs answer's cards
let available = true;    // false when the daemon has no skill flow (a 404)
let takeOn = false;      // the overview's `take`: the field under the board is drawn
let older = false;       // "show older": the newest 200 Done cards instead of the last seven days
let openId = null;       // the run in the side panel; null while it is closed
const NO_DRAFT = { text: '', version: '' };
let draft = NO_DRAFT;    // the reply box's {text, version typed against}, kept across the panel's redraws
let listLoads = 0;       // a newer load makes an older one's answer stale
let panelLoads = 0;
let taking = false;
const results = new Map();   // by run id: {state, text}, what the last press on that card answered
const running = new Set();   // the ids of the cards whose press waits for its answer
const refusedBusy = new Set();  // the ids of those cards on which a second press came meanwhile

// What a card and its panel show while its press waits for its answer, or what the last one answered.
function shownResult(id) {
  if (running.has(id)) return { state: 'running', text: refusedBusy.has(id) ? `Working… ${BUSY}` : 'Working…' };
  return results.get(id) || null;
}

// Replace `el`'s content, keeping its scroll and the keyboard focus on an element that is redrawn. A reply being typed
// keeps its caret, its selection and its scroll (the text is the draft's): a refresh never moves where the operator
// types.
function redraw(el, html) {
  const active = el.contains(document.activeElement) ? document.activeElement : null;
  const fk = active?.dataset.fk;
  const caret = active?.tagName === 'TEXTAREA' ? {
    start: active.selectionStart, end: active.selectionEnd, scrollTop: active.scrollTop,
    direction: active.selectionDirection,
  } : null;
  const top = el.scrollTop;
  el.innerHTML = html;
  el.scrollTop = top;
  if (!fk) return;
  const again = el.querySelector(`[data-fk="${CSS.escape(fk)}"]`);
  again?.focus({ preventScroll: true });
  if (caret && again?.tagName === 'TEXTAREA') {
    const at = caretAfter({ ...caret, length: again.value.length });
    again.setSelectionRange(at.start, at.end, caret.direction);
    again.scrollTop = at.scrollTop;
  }
}

// ── Board ──

function boardHtml(now) {
  const cols = boardColumns(cards);
  const card = c => cardHtml(c, { now, result: shownResult(c.id) });
  return `<div class="reviews-board runs-board">${COLUMNS.map(c => `<section class="reviews-col is-${c.key}" aria-label="${c.title}">
    <header class="reviews-col-head"><span class="reviews-col-dot"></span><h3>${c.title}</h3>
      <span class="reviews-col-count">${cols[c.key].length}</span></header>
    ${cols[c.key].length ? cols[c.key].map(card).join('') : `<div class="reviews-col-empty">${
      EMPTY[c.key === 'done' && older ? 'older' : c.key]}</div>`}
  </section>`).join('')}</div>`;
}

// The buttons of a card whose press waits stay disabled, the panel's too.
function lockRunning(el) {
  el.querySelectorAll('[data-run-act]').forEach(btn => { if (running.has(btn.dataset.runId)) btn.disabled = true; });
  if (running.has(openId)) el.querySelectorAll('[data-run-reply] textarea, [data-run-reply] button').forEach(x => { x.disabled = true; });
}

function paintList(view) {
  const list = view.querySelector('.reviews-list');
  view.querySelector('.runs-take').hidden = !available || !takeOn;
  if (!available) {
    redraw(list, `<div class="state-msg">This daemon runs no skill flow: there are no skill runs to show.</div>${
      boardHtml(Date.now())}`);
    return;
  }
  redraw(list, boardHtml(Date.now()));
  list.querySelectorAll('[data-run-card]').forEach(row => row.classList.toggle('open', row.dataset.runCard === openId));
  lockRunning(list);
}

// ── Side panel ──

function setPanelRole(panel) {
  if (PHONE.matches) {
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-modal', 'true');
    panel.setAttribute('aria-labelledby', 'run-panel-title');
    panel.removeAttribute('aria-label');
  } else {
    panel.setAttribute('role', 'complementary');
    panel.setAttribute('aria-label', 'Skill run');
    panel.removeAttribute('aria-modal');
    panel.removeAttribute('aria-labelledby');
  }
}

const BACK = '<div class="review-panel-head"><div class="review-panel-row"><button class="reviews-btn ghost" data-run-close data-fk="close">← Back</button></div></div>';

// The open run's panel, its detail loaded afresh: on opening, after every press and on every refresh.
async function paintPanel(view) {
  const panel = view.querySelector('.review-panel');
  const id = openId;
  const seq = ++panelLoads;
  view.classList.toggle('has-panel', Boolean(id));
  if (!id) {
    panel.hidden = true;
    panel.innerHTML = '';
    delete panel.dataset.run;
    return;
  }
  if (panel.dataset.run !== id) {  // another run: Back at once, the rest once loaded
    panel.dataset.run = id;
    panel.hidden = false;
    panel.innerHTML = `${BACK}<div class="review-sec"><div class="reviews-empty">Loading…</div></div>`;
    panel.scrollTop = 0;
  }
  setPanelRole(panel);
  let detail, error;
  try {
    detail = await loadRun(id);
  } catch (e) {
    error = e;
  }
  if (seq !== panelLoads || !view.isConnected) return;  // closed, another run opened or a newer load meanwhile
  const result = shownResult(id);
  redraw(panel, error
    ? `${BACK}${result ? `<div class="review-sec">${resultLineHtml(result)}</div>` : ''}<div class="review-sec"><div
      class="reviews-error">Error: ${esc(error.message || String(error))}</div></div>`
    : panelHtml(detail, { now: Date.now(), result, draft }));
  lockRunning(panel);
}

function openRun(view, row) {
  if (openId !== row.dataset.runCard) draft = NO_DRAFT;
  openId = row.dataset.runCard;
  paintList(view);
  paintPanel(view);  // Back is drawn before it awaits the detail
  view.querySelector('.review-panel [data-run-close]')?.focus();
}

function closePanel(view) {
  const id = openId;
  openId = null;
  draft = NO_DRAFT;
  paintList(view);
  paintPanel(view);
  view.querySelector(`[data-run-card="${CSS.escape(id || '')}"]`)?.focus();
}

// ── Presses ──

// Paint what changed on the card (and the open panel) without waiting for the board's reload. The open panel's
// buttons and reply box are locked at once, before its detail loads: nothing typed while a Send waits can be lost.
function paintNow(view, id) {
  paintList(view);
  if (openId === id) {
    paintPanel(view);
    lockRunning(view.querySelector('.review-panel'));
  }
}

// A press starts: false, said on the card, while another press on that card waits for its answer.
function start(view, id) {
  if (running.has(id)) {
    refusedBusy.add(id);
    paintNow(view, id);
    return false;
  }
  running.add(id);
  refusedBusy.delete(id);
  paintNow(view, id);
  return true;
}

// The press on `id` answered: its result on the card (the first line) and in the panel (all of it); then the board
// reloads. A Tickets view showing now is repainted, a new one too if the operator left and came back meanwhile.
async function finish(id, shown) {
  running.delete(id);
  refusedBusy.delete(id);
  results.set(id, shown);
  const view = document.getElementById('content')?.querySelector('.runs-view');
  if (!view) return;
  paintNow(view, id);
  await renderRuns();
}

// Approve, Drop, Close or a reply, with the version of the card that was pressed.
async function press(view, id, what, version, text) {
  if (!start(view, id)) return;
  let shown, cardVersion;
  try {
    const answer = await runAct(text == null ? { id, what, version } : { id, what, version, text });
    shown = { state: answer.state, text: answer.text };
    cardVersion = answer.card?.version;
    // The run as it is now: a refused press redraws its card at once (the reload follows).
    if (answer.card) cards = cards.map(c => (c.id === id ? answer.card : c));
  } catch (err) {
    shown = { state: 'failed', text: String(err.message || err) };
  }
  if (what === 'reply' && openId === id) draft = draftAfterAnswer(draft, shown.state, cardVersion);
  await finish(id, shown);
}

// Take again: the take route with the card's ticket.
async function takeAgain(view, id, ticket) {
  if (!start(view, id)) return;
  let shown;
  try {
    const answer = await takeTickets([ticket]);
    shown = answer.taken.length ? { state: 'done', text: `Taken: ${answer.taken.join(', ')}` }
      : { state: 'refused', text: answer.refused.join('\n') || 'Not taken.' };
  } catch (err) {
    shown = { state: 'failed', text: String(err.message || err) };
  }
  await finish(id, shown);
}

function onAct(view, btn) {
  const id = btn.dataset.runId;
  const what = btn.dataset.runAct;
  if (what === 'take') {
    const card = cards.find(c => c.id === id);
    if (card) takeAgain(view, id, card.ticket_id);
    else {
      results.set(id, { state: 'refused', text: 'This card left the board: nothing was sent.' });
      paintNow(view, id);
    }
    return;
  }
  const version = btn.dataset.version;
  if (what === 'drop') {
    // Every Drop asks first, from the pressed button alone: the list's copy of the card may be older than the panel's.
    showConfirmDialog(dropConfirm(btn.dataset.ticket), '', 'Drop', () => press(view, id, what, version));
    // The dialog takes the focus: Enter on the button behind it would open a second one.
    document.querySelector('.dialog-overlay #dlg-cancel')?.focus();
  } else {
    press(view, id, what, version);  // a card that left the board meanwhile: the server answers why
  }
}

// The panel's Send: the reply, with the version it was typed against (replyVersion): a newer question shown since makes
// the server refuse it as stale, the text staying in the box.
function onReply(view, form) {
  const id = form.dataset.runReply;
  const text = form.elements.reply.value;
  if (!text.trim()) {
    results.set(id, { state: 'refused', text: 'A reply needs a text: nothing was sent.' });
    paintNow(view, id);
    return;
  }
  press(view, id, 'reply', replyVersion(draft, form.dataset.version), text);
}

// The field under the board: the keys typed, taken; the taken keys and each refusal under it.
async function onTake(view, form) {
  const out = view.querySelector('.runs-take-result');
  if (taking) {
    out.innerHTML = resultLineHtml({ state: 'running', text: `Working… The last take still waits for its answer: this one was not sent.` });
    return;
  }
  const keys = takeKeys(form.elements.keys.value);
  if (!keys.length) {
    out.innerHTML = resultLineHtml({ state: 'refused', text: 'No ticket key in the field (as ACME-1): nothing was sent.' });
    return;
  }
  taking = true;
  out.innerHTML = resultLineHtml({ state: 'running', text: 'Working…' });
  let html;
  try {
    const answer = await takeTickets(keys);
    html = takeAnswerHtml(answer);
    if (answer.taken.length) form.elements.keys.value = '';
  } catch (err) {
    html = resultLineHtml({ state: 'failed', text: String(err.message || err) });
  }
  taking = false;
  const now = document.querySelector('.runs-view .runs-take-result');
  if (now) now.innerHTML = html;
  if (document.querySelector('.runs-view')) await renderRuns();
}

// ── Events ──

function onClick(view, e) {
  const act = e.target.closest('[data-run-act]');
  if (act) {
    onAct(view, act);
    return;
  }
  if (e.target.closest('[data-run-close]')) {
    closePanel(view);
    return;
  }
  if (e.target.closest('a, button, input, textarea, label, form')) return;
  const row = e.target.closest('[data-run-card]');
  if (row) openRun(view, row);
}

function onSubmit(view, e) {
  const reply = e.target.closest('[data-run-reply]');
  const take = e.target.closest('[data-run-take]');
  if (!reply && !take) return;
  e.preventDefault();
  if (reply) onReply(view, reply);
  else onTake(view, take);
}

function onChange(view, e) {
  if (!e.target.matches('[data-run-older]')) return;
  older = e.target.checked;
  renderRuns();
}

function onKey(e) {
  const view = document.querySelector('.runs-view');
  if (!view || document.querySelector('.dialog-overlay, .modal:not(.hidden)')) return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.closest?.('input, textarea, select, [contenteditable]')) return;  // Escape keeps a reply's draft
  if (e.key === 'Escape' && openId) {
    closePanel(view);
  } else if (e.key === 'Enter' && e.target.matches?.('[data-run-card]')) {
    e.preventDefault();  // else the key reaches Back, focused by openRun, and clicks it
    openRun(view, e.target);
  }
}

let keysBound = false;

function mount(content) {
  content.innerHTML = VIEW_HTML;
  const view = content.querySelector('.runs-view');
  cards = [];
  openId = null;
  draft = NO_DRAFT;
  view.querySelector('[data-run-older]').checked = older;
  view.addEventListener('click', e => onClick(view, e));
  view.addEventListener('submit', e => onSubmit(view, e));
  view.addEventListener('change', e => onChange(view, e));
  view.addEventListener('input', e => {
    if (e.target.name === 'reply') draft = nextDraft(draft, e.target.value, e.target.form.dataset.version);
  });
  if (!keysBound) {
    document.addEventListener('keydown', onKey);
    PHONE.addEventListener('change', () => {
      const panel = document.querySelector('.runs-view .review-panel');
      if (panel && openId) setPanelRole(panel);
    });
    keysBound = true;
  }
  return view;
}

export async function renderRuns() {
  const content = document.getElementById('content');
  // Auto-refresh and Refresh redraw the view in place: the open panel, the reply's draft and the take field stay.
  // Once another view has replaced it, it starts afresh.
  const view = content.querySelector('.runs-view') || mount(content);
  const seq = ++listLoads;
  let data, error;
  try {
    data = await loadRuns(older);
  } catch (e) {
    error = e;
  }
  if (seq !== listLoads || !view.isConnected) return;
  if (error) {
    view.querySelector('.reviews-list').innerHTML =
      `<div class="state-msg reviews-error">Error: ${esc(error.message || String(error))}</div>`;
    await paintPanel(view);  // the panel loads its own detail: after a press it shows the press's answer
    return;
  }
  available = data !== null;
  cards = data ? data.runs : [];
  takeOn = Boolean(data && data.take);
  paintList(view);
  await paintPanel(view);
}
