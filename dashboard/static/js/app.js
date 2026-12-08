// app.js — state management, routing, sidebar, auto-refresh. Tickets is the home view.

import { loadEvents, loadDaemonStatus, loadSwitches } from './api.js';
import { esc } from './helpers.js';
import { routeOf } from './routes.js';
import { renderEventsHtml } from './events.js';
import { renderReviews, setReviewsRepo } from './reviews.js';
import { renderRuns } from './runs.js';
import { setMode, showConfirmDialog } from './actions.js';

const state = {
  view: 'tickets',
  filterType: '',
  timer: null,
};

// ── Navigation ──
// "+ New Project" is hidden on the Reviews tab, where the PRs of the projects already there are.
function showProjectButton(show) {
  document.getElementById('new-project-btn').style.display = show ? '' : 'none';
}

function setHash(h) {
  state._suppressHashChange = true;
  if (location.hash !== h) location.hash = h;
  setTimeout(() => { state._suppressHashChange = false; }, 0);
}

// `repo`: the scope the hash names (#/reviews/<scope>) to show that repo's PRs only; none, every repo.
function showReviews(fromHash, repo = null) {
  state.view = 'reviews';
  document.getElementById('view-title').textContent = 'Reviews';
  document.getElementById('toolbar-eventlog-controls').style.display = 'none';
  showProjectButton(false);
  updateActiveNav('nav-reviews');
  scheduleAutoRefresh();
  setReviewsRepo(repo);
  loadView();
  if (!fromHash) setHash(repo ? `#/reviews/${repo}` : '#/reviews');
}

function showTickets(fromHash) {
  state.view = 'tickets';
  document.getElementById('view-title').textContent = 'Tickets';
  document.getElementById('toolbar-eventlog-controls').style.display = 'none';
  showProjectButton(true);
  updateActiveNav('nav-tickets');
  scheduleAutoRefresh();
  loadView();
  if (!fromHash) setHash('#/tickets');
}

function showEventLog(fromHash) {
  state.view = 'eventlog';
  document.getElementById('view-title').textContent = 'Event Log';
  document.getElementById('toolbar-eventlog-controls').style.display = 'flex';
  showProjectButton(true);
  updateActiveNav('nav-eventlog');
  scheduleAutoRefresh();
  loadView();
  if (!fromHash) setHash('#/eventlog');
}

function showSettings(fromHash) {
  state.view = 'settings';
  document.getElementById('view-title').textContent = 'Settings';
  document.getElementById('toolbar-eventlog-controls').style.display = 'none';
  showProjectButton(true);
  updateActiveNav('nav-settings');
  stopAutoRefresh();
  loadView();
  import('./settings.js').then(({ renderSettings }) => renderSettings());
  if (!fromHash) setHash('#/settings');
}

// Load the current view; "Updated hh:mm:ss" beside Auto (30s) says when it last loaded. Settings has
// no data to reload: no time.
async function loadView() {
  const updated = document.getElementById('last-updated');
  if (state.view === 'reviews') await renderReviews();
  else if (state.view === 'tickets') await renderRuns();
  else if (state.view === 'eventlog') await doRenderEventLog();
  else { updated.textContent = ''; return; }
  updated.textContent = `Updated ${new Date().toLocaleTimeString('en-GB', { hour12: false })}`;
}

function routeFromHash() {
  const { view, arg } = routeOf(location.hash);
  if (view === 'reviews') showReviews(true, arg);
  else if (view === 'eventlog') showEventLog(true);
  else if (view === 'settings') showSettings(true);
  else showTickets(location.hash === '#/tickets');
}

function updateActiveNav(id) {
  document.querySelectorAll('.nav-link').forEach(el => el.classList.remove('active'));
  const el = document.getElementById(id);
  if (el) el.classList.add('active');
}

// ── Event Log ──
async function doRenderEventLog() {
  const content = document.getElementById('content');
  try {
    let events = await loadEvents();
    if (state.filterType) {
      events = events.filter(e => e.event_type === state.filterType);
    }
    content.innerHTML = `<div class="event-list">${renderEventsHtml(events, false)}</div>`;
  } catch (e) {
    content.innerHTML = `<div class="state-msg" style="color:#f85149;">Error: ${esc(String(e))}</div>`;
  }
}

// ── Sidebar project list: the loaded config's projects, read from the tickets switches' scopes ──
async function updateProjectSidebar() {
  const pl = document.getElementById('project-list');
  let projects = [];
  try {
    const data = await loadSwitches();
    projects = [...new Set(((data.tickets && data.tickets.repos) || []).map(r => r.scope.split('/')[0]))];
  } catch (e) {
    projects = [];
  }
  if (projects.length === 0) {
    pl.innerHTML = '<div style="padding:6px 16px;color:#6e7681;font-size:12px;">No projects yet.</div>';
    return;
  }
  pl.innerHTML = projects.map(p => `<a class="nav-link" data-project="${esc(p)}">${esc(p)}</a>`).join('');
  pl.querySelectorAll('[data-project]').forEach(el => el.addEventListener('click', () => showTickets()));
}

// ── Daemon status in sidebar ──
async function updateDaemonStatus() {
  try {
    const data = await loadDaemonStatus();
    const el = document.getElementById('daemon-status');
    if (el) {
      el.innerHTML = `
        <div class="daemon-status"><span class="status-dot online"></span>Mode: <span style="color:#e3b341;">${esc(data.mode)}</span></div>
        <div class="daemon-status" style="color:#6e7681;">Active: ${data.active} &middot; Blocked: ${data.blocked}</div>`;
    }
    renderModeIndicator(data.mode);
  } catch (e) {
    const el = document.getElementById('daemon-status');
    if (el) el.innerHTML = '<div class="daemon-status"><span class="status-dot offline"></span>Offline</div>';
    renderModeIndicator(null);
  }
}

// ── Mode indicator in toolbar ──
function renderModeIndicator(mode) {
  const container = document.getElementById('mode-indicator');
  if (!container) return;

  if (!mode) {
    container.innerHTML = '<span class="mode-pill mode-offline">Offline</span>';
    return;
  }

  const isAuto = mode === 'auto';
  const pillClass = isAuto ? 'mode-auto' : 'mode-manual';
  const label = isAuto ? 'Auto' : 'Manual';
  const targetMode = isAuto ? 'manual' : 'auto';
  const targetLabel = isAuto ? 'Manual' : 'Auto';

  container.innerHTML = `
    <span class="mode-pill ${pillClass}" id="mode-toggle" title="Click to switch mode">
      <span class="mode-dot"></span>
      ${esc(label)}
    </span>
    <span class="mode-hint" id="mode-hint">
      <span class="mode-hint-icon">?</span>
      <span class="mode-hint-tooltip">
        <strong>Auto mode</strong><br>
        Each skill run is unattended: the skill decides on its own instead of stopping to ask you.<br><br>
        <strong>Manual mode</strong><br>
        A skill may stop and ask you; you answer on its card or in Telegram. The tickets switch on the Tickets tab
        pauses new runs in either mode.
      </span>
    </span>`;

  container.querySelector('#mode-toggle').addEventListener('click', () => {
    const warn = isAuto
      ? 'Switching to <strong>Manual</strong>: the skill runs that start from now may stop and ask you.'
      : 'Switching to <strong>Auto</strong>: the skill runs that start from now are unattended.';

    showConfirmDialog(
      `Switch to ${targetLabel} mode?`,
      `<div style="font-size:12px;color:#c9d1d9;line-height:1.5;">${warn}</div>`,
      `Switch to ${targetLabel}`,
      async () => {
        try {
          await setMode(targetMode);
          await updateDaemonStatus();
        } catch (err) {
          alert('Failed to change mode: ' + err.message);
        }
      }
    );
  });
}

// ── Auto-refresh ──
function stopAutoRefresh() {
  if (state.timer) { clearInterval(state.timer); state.timer = null; }
}

function scheduleAutoRefresh() {
  stopAutoRefresh();
  const cb = document.getElementById('auto-refresh-cb');
  if (cb && cb.checked) {
    state.timer = setInterval(() => {
      loadView();
      updateDaemonStatus();
    }, 30000);
  }
}

// ── Init ──
async function init() {
  // Bind nav
  document.getElementById('nav-tickets').addEventListener('click', () => showTickets());
  document.getElementById('nav-reviews').addEventListener('click', () => showReviews());
  document.getElementById('nav-eventlog').addEventListener('click', () => showEventLog());
  document.getElementById('nav-settings').addEventListener('click', () => showSettings());

  // Bind new project button
  document.getElementById('new-project-btn')?.addEventListener('click', () => {
    import('./project-wizard.js').then(({ openWizard }) => openWizard());
  });

  // Bind filter
  document.getElementById('filter-type').addEventListener('change', () => {
    state.filterType = document.getElementById('filter-type').value;
    doRenderEventLog();
  });

  // Bind refresh. The button says "Refreshing…" until the view has reloaded, and for at least half a
  // second: the APIs answer in milliseconds, so a redraw alone shows nothing happened.
  const refreshBtn = document.getElementById('toolbar-refresh-btn');
  refreshBtn.addEventListener('click', async () => {
    refreshBtn.disabled = true;
    refreshBtn.textContent = 'Refreshing…';
    const shown = new Promise(resolve => setTimeout(resolve, 500));
    try {
      await loadView();
    } finally {
      await shown;
      refreshBtn.disabled = false;
      refreshBtn.textContent = 'Refresh';
    }
  });

  // Bind auto-refresh toggle
  document.getElementById('auto-refresh-cb').addEventListener('change', () => {
    if (state.view !== 'settings') scheduleAutoRefresh();
  });

  // Hash routing — survives page refresh
  window.addEventListener('hashchange', () => {
    if (state._suppressHashChange) return;
    routeFromHash();
  });

  // Initial load: the view the hash names, else Tickets.
  routeFromHash();
  await Promise.all([updateDaemonStatus(), updateProjectSidebar()]);
  scheduleAutoRefresh();
}

init();
