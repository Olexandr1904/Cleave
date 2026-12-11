// switches.js — running/paused switch panel (global pill + one pill per repo of the tree's selected node)

import { loadSwitches, setSwitch } from './api.js';
import { esc } from './helpers.js';
import { scopedIn } from './tree-view.js';

const ICON = { running: '▶', paused: '⏸' };
const OPPOSITE = { running: 'paused', paused: 'running' };
const loads = new WeakMap();  // by container: the number of its newest load; an older one's answer is dropped
const nodes = new WeakMap();  // by container: the node its newest load is for; undefined once cleared, which no press has
const floors = new WeakMap(); // by container: a load numbered at most this started before a press answered: dropped

function nextLoad(container, node) {
  const seq = (loads.get(container) || 0) + 1;
  loads.set(container, seq);
  nodes.set(container, node);
  return seq;
}

const nodeOf = node => JSON.stringify(node);
const paints = (container, seq) => loads.get(container) === seq && seq > (floors.get(container) || 0);

function paint(container, mode, snap, node) {
  const data = snap[mode] || { global: 'paused', repos: [] };
  const label = mode.charAt(0).toUpperCase() + mode.slice(1);
  const repoPills = (node ? scopedIn(data.repos, node) : data.repos).map(r => {
    const inherited = r.state === 'running' && r.effective === 'paused';
    return `<span class="switch-pill ${esc(r.effective)}${inherited ? ' inherited' : ''}"
        data-scope="${esc(r.scope)}" data-state="${esc(r.state)}"
        ${inherited ? `title="Paused globally — start ${esc(label)} first"` : ''}>${esc(r.scope)} ${ICON[r.effective]}</span>`;
  }).join('');
  container.innerHTML = `<div class="switch-panel">
    <span class="switch-pill ${esc(data.global)}" data-scope="*" data-state="${esc(data.global)}">${esc(label)}: ${esc(data.global)} ${ICON[data.global]}</span>
    ${repoPills}
  </div>`;
  // An inherited pill (paused only by the global switch) takes no clicks: a PUT would
  // silently pause the repo's own switch.
  container.querySelectorAll('.switch-pill:not(.inherited)').forEach(pill => {
    pill.addEventListener('click', async () => {
      try {
        const next = await setSwitch(mode, OPPOSITE[pill.dataset.state], pill.dataset.scope);
        // The press's answer wins over a load that started before it (its read may have come before the PUT), but
        // not over a node change: the pills of the node before must not come back.
        const current = nodes.get(container);
        if (nodeOf(current) !== nodeOf(node)) {
          // The newer node's read may have come before this PUT: read it again.
          if (current !== undefined) renderSwitchPanel(container, mode, current);
          return;
        }
        floors.set(container, loads.get(container) || 0);
        paint(container, mode, next, node);
      } catch (err) {
        alert('Switch failed: ' + err.message);
      }
    });
  });
}

// `node`: the tree's selected node, whose repos get a pill; none, every repo. Only the container's newest load paints
// it, and not one that started before a press answered: after a node change, a late answer must not bring back the
// pills of the node before, nor a read served before the PUT the press's state.
export async function renderSwitchPanel(container, mode, node = null) {
  if (!container) return;
  const seq = nextLoad(container, node);
  try {
    const snap = await loadSwitches();
    if (paints(container, seq)) paint(container, mode, snap, node);
  } catch (e) {
    if (paints(container, seq)) container.innerHTML = '';
  }
}

// An empty panel; a load or a press still on its way does not fill it.
export function clearSwitchPanel(container) {
  if (!container) return;
  nextLoad(container, undefined);
  container.innerHTML = '';
}
