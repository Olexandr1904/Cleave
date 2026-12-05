// app.js — state management, routing, sidebar, auto-refresh

import { loadWorkspaces, loadEvents, loadDaemonStatus } from './api.js';
import { esc, stateBadgeHtml } from './helpers.js';
import { renderBoard } from './board.js';
import { renderDetail } from './detail.js';
import { renderEventsHtml } from './events.js';
import { renderReviews, setReviewsRepo } from './reviews.js';
import { renderComparison } from './comparison.js';
import { renderRuns } from './runs.js';
import { setMode, showConfirmDialog } from './actions.js';

const state = {
  view: 'board',
  projectId: null,
  ticketId: null,
  filterType: '',
  timer: null,
  showDone: true,
};

// ── Navigation ──
// The Board's "Hide done" and "+ New Project" are hidden on the Reviews tab, where they do nothing.
function showBoardControls(show) {
  document.querySelector('label.toggle-done').style.display = show ? '' : 'none';
  document.getElementById('new-project-btn').style.display = show ? '' : 'none';
}

function setHash(h) {
  state._suppressHashChange = true;
  if (location.hash !== h) location.hash = h;
  setTimeout(() => { state._suppressHashChange = false; }, 0);
}

function showBoard(projectId, fromHash) {
  state.view = 'board';
  state.projectId = projectId;
  state.ticketId = null;
  document.getElementById('view-title').textContent = projectId ? `Board: ${projectId}` : 'Board';
  document.getElementById('toolbar-eventlog-controls').style.display = 'none';
  showBoardControls(true);
  updateActiveNav(projectId ? `nav-proj-${projectId}` : 'nav-board');
  scheduleAutoRefresh();
  loadView();
  if (!fromHash) setHash(projectId ? `#/board/${projectId}` : '#/board');
}

// `repo`: the scope the hash names (#/reviews/<scope>) to show that repo's PRs only; none, every repo.
function showReviews(fromHash, repo = null) {
  state.view = 'reviews';
  state.ticketId = null;
  document.getElementById('view-title').textContent = 'Reviews';
  document.getElementById('toolbar-eventlog-controls').style.display = 'none';
  showBoardControls(false);
  updateActiveNav('nav-reviews');
  scheduleAutoRefresh();
  setReviewsRepo(repo);
  loadView();
  if (!fromHash) setHash(repo ? `#/reviews/${repo}` : '#/reviews');
}

function showTickets(fromHash) {
  state.view = 'tickets';
  state.ticketId = null;
  document.getElementById('view-title').textContent = 'Tickets';
  document.getElementById('toolbar-eventlog-controls').style.display = 'none';
  showBoardControls(false);
  updateActiveNav('nav-tickets');
  scheduleAutoRefresh();
  loadView();
  if (!fromHash) setHash('#/tickets');
}

function showComparison(fromHash) {
  state.view = 'comparison';
  state.ticketId = null;
  document.getElementById('view-title').textContent = 'Comparison';
  document.getElementById('toolbar-eventlog-controls').style.display = 'none';
  showBoardControls(false);
  updateActiveNav('nav-comparison');
  scheduleAutoRefresh();
  loadView();
  if (!fromHash) setHash('#/comparison');
}

function showEventLog(fromHash) {
  state.view = 'eventlog';
  state.ticketId = null;
  document.getElementById('view-title').textContent = 'Event Log';
  document.getElementById('toolbar-eventlog-controls').style.display = 'flex';
  showBoardControls(true);
  updateActiveNav('nav-eventlog');
  scheduleAutoRefresh();
  loadView();
  if (!fromHash) setHash('#/eventlog');
}

function showSettings(fromHash) {
  state.view = 'settings';
  state.ticketId = null;
  document.getElementById('view-title').textContent = 'Settings';
  document.getElementById('toolbar-eventlog-controls').style.display = 'none';
  showBoardControls(true);
  updateActiveNav('nav-settings');
  stopAutoRefresh();
  loadView();
  import('./settings.js').then(({ renderSettings }) => renderSettings());
  if (!fromHash) setHash('#/settings');
}

function showDetail(ticketId, fromHash) {
  state.view = 'detail';
  state.ticketId = ticketId;
  document.getElementById('toolbar-eventlog-controls').style.display = 'none';
  showBoardControls(true);
  document.getElementById('view-title').textContent = `Ticket: ${ticketId}`;
  stopAutoRefresh();
  loadView();
  if (!fromHash) setHash(`#/ticket/${ticketId}`);
}

// Load the current view; "Updated hh:mm:ss" beside Auto (30s) says when it last loaded. Settings has
// no data to reload: no time.
async function loadView() {
  const updated = document.getElementById('last-updated');
  if (state.view === 'board') await doRenderBoard();
  else if (state.view === 'reviews') await renderReviews();
  else if (state.view === 'tickets') await renderRuns();
  else if (state.view === 'comparison') await renderComparison();
  else if (state.view === 'eventlog') await doRenderEventLog();
  else if (state.view === 'detail') await renderDetail(state.ticketId, (pid) => showBoard(pid));
  else { updated.textContent = ''; return; }
  updated.textContent = `Updated ${new Date().toLocaleTimeString('en-GB', { hour12: false })}`;
}

function routeFromHash() {
  const h = location.hash || '#/board';
  const m = h.match(/^#\/(board|reviews|tickets|comparison|eventlog|settings|ticket)(?:\/(.+))?$/);
  if (!m) { showBoard(null, true); return; }
  const [, view, arg] = m;
  if (view === 'board') showBoard(arg || null, true);
  else if (view === 'reviews') showReviews(true, arg || null);
  else if (view === 'tickets') showTickets(true);
  else if (view === 'comparison') showComparison(true);
  else if (view === 'eventlog') showEventLog(true);
  else if (view === 'settings') showSettings(true);
  else if (view === 'ticket' && arg) showDetail(arg, true);
  else showBoard(null, true);
}

function updateActiveNav(id) {
  document.querySelectorAll('.nav-link').forEach(el => el.classList.remove('active'));
  const el = document.getElementById(id);
  if (el) el.classList.add('active');
}

// ── Board ──
async function doRenderBoard() {
  const { workspaces } = await renderBoard(state.projectId, state.showDone);
  // Sidebar must reflect every project, not just the active board filter —
  // otherwise a newly-added project is invisible whenever another project
  // is selected. Reuse the filtered list when no filter is active.
  const sidebarWorkspaces = state.projectId ? await loadWorkspaces(null) : workspaces;
  updateProjectSidebar(sidebarWorkspaces || []);
  // Toolbar stats stay scoped to the current board view.
  updateToolbarStats(workspaces || []);
}

// ── Event Log ──
async function doRenderEventLog() {
  const content = document.getElementById('content');
  try {
    let events = await loadEvents({ projectId: state.projectId });
    if (state.filterType) {
      events = events.filter(e => e.event_type === state.filterType);
    }
    content.innerHTML = `<div class="event-list">${renderEventsHtml(events, false)}</div>`;
  } catch (e) {
    content.innerHTML = `<div class="state-msg" style="color:#f85149;">Error: ${esc(String(e))}</div>`;
  }
}

// ── Sidebar project list (from workspace data, not events) ──
function updateProjectSidebar(workspaces) {
  const pl = document.getElementById('project-list');
  const projects = [...new Set(workspaces.map(ws => ws.company_id).filter(Boolean))];
  if (projects.length === 0) {
    pl.innerHTML = '<div style="padding:6px 16px;color:#6e7681;font-size:12px;">No projects yet.</div>';
    return;
  }
  pl.innerHTML = projects.map(p =>
    `<a class="nav-link" id="nav-proj-${esc(p)}">${esc(p)}</a>`
  ).join('');
  // Bind clicks
  projects.forEach(p => {
    const el = document.getElementById(`nav-proj-${p}`);
    if (el) el.addEventListener('click', () => showBoard(p));
  });
}

// ── Toolbar stats ──
function updateToolbarStats(workspaces) {
  const stats = document.getElementById('toolbar-stats');
  if (!stats) return;
  const active = workspaces.filter(ws => !['DONE', 'FAILED', 'ARCHIVED', 'SETUP_DONE'].includes(ws.current_state)).length;
  const blocked = workspaces.filter(ws => ws.current_state === 'BLOCKED').length;
  const awaiting = workspaces.filter(ws => ws.current_state === 'AWAITING_APPROVAL').length;
  const manual = workspaces.filter(ws => ws.current_state === 'MANUAL_CONTROL').length;

  let parts = [`${active} active`];
  if (blocked) parts.push(`<span class="stat-blocked">${blocked} blocked</span>`);
  if (awaiting) parts.push(`<span class="stat-awaiting">${awaiting} awaiting</span>`);
  if (manual) parts.push(`<span style="color:#d2a8ff;">${manual} manual</span>`);
  stats.innerHTML = parts.join(' &middot; ');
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
        Jira is polled for new tickets. Approval gates are skipped — tickets flow through stages automatically.<br><br>
        <strong>Manual mode</strong><br>
        Tickets stop at approval gates (Analysis, QA, PR Review) and wait for your approval in the dashboard. Polling continues — use the Tickets switch on the Board to pause the pipeline.
      </span>
    </span>`;

  container.querySelector('#mode-toggle').addEventListener('click', () => {
    const warn = isAuto
      ? 'Switching to <strong>Manual</strong> enables approval gates; polling continues. Tickets will wait for your approval at each stage.'
      : 'Switching to <strong>Auto</strong> skips approval gates. Pending approvals will be auto-approved.';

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
  document.getElementById('nav-board').addEventListener('click', () => showBoard(null));
  document.getElementById('nav-tickets').addEventListener('click', () => showTickets());
  document.getElementById('nav-reviews').addEventListener('click', () => showReviews());
  document.getElementById('nav-comparison').addEventListener('click', () => showComparison());
  document.getElementById('nav-eventlog').addEventListener('click', () => showEventLog());
  document.getElementById('nav-settings').addEventListener('click', () => showSettings());

  // Bind new project button
  document.getElementById('new-project-btn')?.addEventListener('click', () => {
    import('./project-wizard.js').then(({ openWizard }) => openWizard());
  });

  // Delegated card click — survives innerHTML replacement on auto-refresh
  document.getElementById('content').addEventListener('click', (e) => {
    if (state.view !== 'board') return;
    const card = e.target.closest('.card[data-ticket]');
    if (!card) return;
    if (e.target.closest('[data-action]')) return;
    showDetail(card.dataset.ticket);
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
    if (state.view !== 'detail') scheduleAutoRefresh();
  });

  // Bind hide-done toggle
  const hideDone = document.getElementById('toggle-done');
  if (hideDone) {
    hideDone.addEventListener('change', () => {
      state.showDone = !hideDone.checked;
      doRenderBoard();
    });
  }

  // Hash routing — survives page refresh
  window.addEventListener('hashchange', () => {
    if (state._suppressHashChange) return;
    routeFromHash();
  });

  // Initial load — honor URL hash if present, else default board
  if (location.hash && location.hash.startsWith('#/')) {
    routeFromHash();
  } else {
    updateActiveNav('nav-board');
    await loadView();
  }
  await updateDaemonStatus();
  scheduleAutoRefresh();
}

init();
