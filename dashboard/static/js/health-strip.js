// health-strip.js — the strip of credentials that need attention, above the Tickets board (moved from the Board,
// which is gone): each one's state, its variable, since when and the fix; minimized or not, as the operator left it.

import { loadHealth } from './api.js';
import { esc } from './helpers.js';

const HEALTH_MINIMIZED_KEY = 'dashboard.healthStrip.minimized';

function isHealthMinimized() {
  try { return localStorage.getItem(HEALTH_MINIMIZED_KEY) === '1'; } catch (e) { return false; }
}

function setHealthMinimized(v) {
  try { localStorage.setItem(HEALTH_MINIMIZED_KEY, v ? '1' : '0'); } catch (e) {}
}

export async function renderHealthStrip(container) {
  if (!container) return;
  let data;
  try {
    data = await loadHealth();
  } catch (e) {
    container.innerHTML = '';
    return;
  }

  const credentials = data.credentials || [];
  const needAttention = credentials.filter(c => c.state !== 'ok' && c.state !== 'unknown');
  if (needAttention.length === 0) {
    container.innerHTML = '';
    return;
  }

  const DOT = { invalid: 'red', no_access: 'red', expiring: 'yellow', unreachable: 'grey' };
  const local = iso => new Date(iso).toLocaleString();
  const stateText = c => ({
    invalid: 'invalid or expired',
    no_access: 'no access',
    expiring: c.expires_at ? `expires ${local(c.expires_at)}` : 'expiring',
    unreachable: 'unreachable',
  })[c.state] || c.state;

  const rowsHtml = needAttention.map(c => `
      <div class="health-row">
        <span class="health-dot ${esc(DOT[c.state] || 'grey')}"></span>
        <span class="health-project">${esc(c.label)}</span>
        <div class="health-checks">
          <div class="health-check">
            <span class="health-check-name">${esc(stateText(c))}</span>
            ${c.env_var ? `<code>${esc(c.env_var)}</code>` : ''}
            ${c.since ? `<span class="health-check-target">since ${esc(local(c.since))}</span>` : ''}
            ${c.checked_at ? `<span class="health-check-target">checked ${esc(local(c.checked_at))}</span>` : ''}
            ${c.reason ? `<span class="health-check-reason">${esc(c.reason)}</span>` : ''}
            ${c.fix ? `<code class="health-check-fix">${esc(c.fix)}</code>` : ''}
          </div>
        </div>
      </div>`).join('');

  const topStatus = needAttention.some(c => DOT[c.state] === 'red') ? 'red'
    : needAttention.some(c => DOT[c.state] === 'yellow') ? 'yellow' : 'grey';
  const minimized = isHealthMinimized();
  const stripClass = `health-strip ${topStatus}${minimized ? ' minimized' : ''}`;
  const toggleTitle = minimized ? 'Expand' : 'Minimize';
  const toggleGlyph = minimized ? '+' : '–';
  container.innerHTML = `
    <div class="${stripClass}">
      <div class="health-strip-header">
        <span class="health-dot ${topStatus}"></span>
        <span>${needAttention.length} credential(s) need attention</span>
        <button class="health-refresh" id="health-toggle" title="${toggleTitle}">${toggleGlyph}</button>
        <button class="health-refresh" id="health-refresh" title="Refresh">&#x21bb;</button>
      </div>
      <div class="health-strip-body">${rowsHtml}</div>
    </div>`;
  bindHealthRefresh(container);
  bindHealthToggle(container);
}

function bindHealthRefresh(container) {
  const btn = container.querySelector('#health-refresh');
  if (btn) {
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        await loadHealth(true);
      } finally {
        btn.disabled = false;
        renderHealthStrip(container);
      }
    });
  }
}

function bindHealthToggle(container) {
  const btn = container.querySelector('#health-toggle');
  if (btn) {
    btn.addEventListener('click', () => {
      setHealthMinimized(!isHealthMinimized());
      renderHealthStrip(container);
    });
  }
}
