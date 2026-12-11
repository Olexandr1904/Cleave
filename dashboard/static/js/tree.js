// tree.js — the sidebar's tree: All, each organization, its repos. The node a hash names, what is in a node, the count
// on each row and the tree as HTML. Pure functions of the /api/tree, /api/runs and /api/reviews answers: no DOM and no
// fetch, so Node can test them (tests/js/tree.test.mjs). A node is {org, repo}: All is {org: null, repo: null}.
// Every name and id is escaped, and every attribute is double-quoted (esc does not escape ').

import { esc } from './helpers.js';
import { needsYou } from './reviews-board.js';

const ALL = Object.freeze({ org: null, repo: null });

// The organizations of a /api/tree answer; none when it could not be read.
const orgsOf = tree => tree?.orgs || [];

// The node a hash's argument names (#/tickets/<org>/<repo>, #/reviews/<org>/<repo>, each part percent-encoded as
// nodeHash writes it, or as the browser reads a typed one back): an organization or a repo the tree has. Anything else,
// an organization or a repo that is gone or a part that does not decode included, is All.
export function nodeOf(arg, tree) {
  if (!arg) return ALL;
  let parts;
  try {
    parts = arg.split('/').map(decodeURIComponent);
  } catch (e) {  // a malformed escape (URIError)
    return ALL;
  }
  const [org, repo, ...more] = parts;
  const found = orgsOf(tree).find(o => o.id === org);
  if (!found || more.length) return ALL;
  if (repo === undefined) return { org, repo: null };
  return found.repos.some(r => r.id === repo) ? { org, repo } : ALL;
}

// The node's key in the counts: '' for All, '<org>', '<org>/<repo>'.
export const nodeKey = node => (node.repo ? `${node.org}/${node.repo}` : node.org || '');

// The hash of the node in a view: #/tickets, #/tickets/initech, #/reviews/initech/pos. Each id is percent-encoded: the
// browser reads `my org` back from location.hash as `my%20org`.
export function nodeHash(view, node) {
  const parts = [node.org, node.repo].filter(Boolean).map(encodeURIComponent);
  return `#/${view}${parts.map(part => `/${part}`).join('')}`;
}

// Whether a run's or a review repo's scope (<org>/<repo>) is in the node.
export function inNode(scope, node) {
  if (!node.org) return true;
  return node.repo ? scope === nodeKey(node) : scope.startsWith(`${node.org}/`);
}

// The header's name of the node: All, Initech, Initech › android-app. Plain text: escape it for HTML.
export function nodeTitle(tree, node) {
  if (!node.org) return 'All';
  const org = orgsOf(tree).find(o => o.id === node.org);
  const orgName = org?.name || node.org;
  if (!node.repo) return orgName;
  return `${orgName} › ${org?.repos.find(r => r.id === node.repo)?.name || node.repo}`;
}

// A count of 0 for every node of the tree.
function zeros(tree) {
  const counts = new Map([['', 0]]);
  for (const org of orgsOf(tree)) {
    counts.set(org.id, 0);
    for (const repo of org.repos) counts.set(`${org.id}/${repo.id}`, 0);
  }
  return counts;
}

// One more on All and on each node of the tree the scope is in. A scope the tree does not have counts on All, and on
// its organization while the tree has that (a repo removed from a live organization).
function countIn(counts, scope) {
  const org = scope.split('/')[0];
  for (const key of new Set(['', org, scope])) if (counts.has(key)) counts.set(key, counts.get(key) + 1);
}

// Tickets: the runs whose move is the operator's, plus an organization's To do cards on it and on All (a repo's count
// has none: they belong to the organization until a repo is picked). `runs` and `todo`: /api/runs `runs` and `todo`,
// null when the read failed.
export function ticketCounts(tree, runs, todo) {
  const counts = zeros(tree);
  for (const card of runs || []) if (card.waits_for === 'you') countIn(counts, card.scope);
  for (const list of todo || []) {
    for (const key of ['', list.project]) if (counts.has(key)) counts.set(key, counts.get(key) + list.cards.length);
  }
  return counts;
}

// Reviews: the PRs that need the operator, as the Reviews view's Need you tile counts them (reviews-board.js
// needsYou). `repos`: /api/reviews `repos`, null when the read failed; a repo's PRs are its my_turn and waiting lists,
// as the Reviews view shows them.
export function reviewCounts(tree, repos) {
  const counts = zeros(tree);
  for (const repo of repos || []) {
    for (const pr of [...repo.my_turn, ...repo.waiting]) if (needsYou(pr)) countIn(counts, repo.scope);
  }
  return counts;
}

// One row: a link to the node in the active tab, its name, and its count unless 0.
function rowHtml(cls, name, node, view, title = '') {
  const key = nodeKey(node);
  const count = view.counts.get(key);
  const current = view.node && nodeKey(view.node) === key;
  return `<a class="nav-link tree-row ${cls}"${title ? ` title="${esc(title)}"` : ''} href="${esc(nodeHash(view.tab, node))}"
    aria-current="${current ? 'page' : 'false'}" data-fk="node:${esc(key)}"><span class="tree-name">${esc(name)}</span>${
    count ? `<span class="tree-count">${count}</span>` : ''}</a>`;
}

// A repo's row; muted, with a tooltip, when this daemon neither serves its tickets nor reviews it (its config turns on
// neither, or a hot reload added it and the daemon has not restarted since).
function repoHtml(org, repo, view) {
  const node = { org: org.id, repo: repo.id };
  if (repo.tickets || repo.reviews) return rowHtml('tree-repo', repo.name, node, view);
  return rowHtml('tree-repo tree-unserved', repo.name, node, view, 'Not served by this daemon');
}

function orgHtml(org, view) {
  const open = !view.collapsed.has(org.id);
  const repos = open ? org.repos.map(repo => repoHtml(org, repo, view)).join('') : '';
  return `<div class="tree-org">
    <div class="tree-org-row"><button type="button" class="tree-toggle" data-toggle-org="${esc(org.id)}" aria-expanded="${
      open}" aria-label="Repos of ${esc(org.name)}" data-fk="toggle:${esc(org.id)}">${open ? '▾' : '▸'}</button>${
      rowHtml('tree-org-link', org.name, { org: org.id, repo: null }, view)}<button type="button" class="tree-add-repo"
      data-add-repo="${esc(org.id)}" aria-label="Add a repo to ${esc(org.name)}" data-fk="add-repo:${esc(org.id)}">+ repo</button></div>
    ${repos}
  </div>`;
}

// The tree: All, each organization (its toggle, its + repo) and, unless collapsed, its repos, then + New organization.
// `view`: {node (the selected one; null on Event Log and Settings: no row is current), tab ('tickets' or 'reviews':
// where a row leads), counts (the tab's, from ticketCounts or reviewCounts), collapsed (the ids of the collapsed
// organizations)}.
export function treeHtml(tree, view) {
  return `${rowHtml('tree-all', 'All', ALL, view)}${orgsOf(tree).map(org => orgHtml(org, view)).join('')}
    <button type="button" class="nav-link tree-new-org" data-new-org data-fk="new-org">+ New organization</button>`;
}
