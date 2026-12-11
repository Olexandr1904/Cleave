// The sidebar tree's model (dashboard/static/js/tree.js): the node a hash names, what is in a node, the counts and
// the tree's HTML.
// Run: node --test 'tests/js/*.test.mjs'
import { test } from 'node:test';
import assert from 'node:assert/strict';

const T = await import('../../dashboard/static/js/tree.js');
const { routeOf } = await import('../../dashboard/static/js/routes.js');
const { boardTiles } = await import('../../dashboard/static/js/reviews-board.js');
const { scopedIn } = await import('../../dashboard/static/js/tree-view.js');

const TREE = {
  orgs: [
    { id: 'nayax', name: 'Nayax', label_free: true, repos: [
      { id: 'pos', name: 'android-pos-app', tickets: true, reviews: true },
      { id: 'kds', name: 'kds-app', tickets: true, reviews: false },
    ] },
    { id: 'personal', name: 'Personal', label_free: false, repos: [
      { id: 'cleave', name: 'cleave', tickets: true, reviews: true },
    ] },
    { id: 'empty', name: 'empty', label_free: false, repos: [] },
  ],
};
const ALL = { org: null, repo: null };
const NAYAX = { org: 'nayax', repo: null };
const POS = { org: 'nayax', repo: 'pos' };

const HOSTILE = ['<script>alert(1)</script>', '"><img src=x onerror=alert(1)>'];

const run = (scope, waits_for) => ({ id: `${scope}:${waits_for}`, scope, waits_for });
// A /api/reviews PR: one the operator reviews, with no fix, unless `fields` say otherwise.
const pr = (number, my_turns, fields = {}) => ({
  number, my_turns, roles: ['reviewer'], other_turns: [], review: null, fix: null, ...fields,
});
const readyFix = { state: 'done', fix: true, pushed: false };

// The link to `href` in the tree's HTML, opening tag and content; '' when there is none.
function row(html, href) {
  const at = html.indexOf(`href="${href}"`);
  if (at < 0) return '';
  return html.slice(html.lastIndexOf('<a ', at), html.indexOf('</a>', at) + 4);
}

function view(fields = {}) {
  return { node: ALL, tab: 'tickets', counts: new Map(), collapsed: new Set(), ...fields };
}

test('nodeOf: no argument is All; an organization or a repo of the tree is that node', () => {
  assert.deepEqual(T.nodeOf(null, TREE), ALL);
  assert.deepEqual(T.nodeOf('nayax', TREE), NAYAX);
  assert.deepEqual(T.nodeOf('nayax/pos', TREE), POS);
  assert.deepEqual(T.nodeOf('personal/cleave', TREE), { org: 'personal', repo: 'cleave' });
  assert.deepEqual(T.nodeOf('empty', TREE), { org: 'empty', repo: null });
});

test('nodeOf: an unknown organization or repo is All, not an empty node', () => {
  for (const arg of ['gone', 'nayax/gone', 'gone/pos', 'personal/pos', 'nayax/pos/more', 'nayax/', '']) {
    assert.deepEqual(T.nodeOf(arg, TREE), ALL, arg);
  }
  assert.deepEqual(T.nodeOf('nayax/pos', null), ALL, 'no tree read');
});

test('nodeOf: a bookmarked hash naming a repo that no longer exists shows All; an old Reviews hash still opens its repo', () => {
  assert.deepEqual(T.nodeOf(routeOf('#/tickets/nayax/gone').arg, TREE), ALL);
  assert.deepEqual(T.nodeOf(routeOf('#/reviews/gone').arg, TREE), ALL);
  assert.deepEqual(T.nodeOf(routeOf('#/reviews/nayax/pos').arg, TREE), POS);
  assert.deepEqual(T.nodeOf(routeOf('#/reviews').arg, TREE), ALL);
});

test('nodeHash: the view, then the organization, then the repo', () => {
  assert.equal(T.nodeHash('tickets', ALL), '#/tickets');
  assert.equal(T.nodeHash('tickets', NAYAX), '#/tickets/nayax');
  assert.equal(T.nodeHash('reviews', POS), '#/reviews/nayax/pos');
  assert.equal(T.nodeHash('reviews', ALL), '#/reviews');
});

test('nodeHash: the router and nodeOf read back the node it names', () => {
  const nodes = [ALL, ...TREE.orgs.flatMap(o => [{ org: o.id, repo: null }, ...o.repos.map(r => ({ org: o.id, repo: r.id }))])];
  for (const tab of ['tickets', 'reviews']) {
    for (const node of nodes) {
      const route = routeOf(T.nodeHash(tab, node));
      assert.equal(route.view, tab);
      assert.deepEqual(T.nodeOf(route.arg, TREE), node);
    }
  }
});

// Ids a hash cannot carry as they are: a space, non-ASCII, a %.
const UNI = String.fromCodePoint(0xfc, 0xf1, 0xef);  // ü ñ ï, precomposed
const ODD = { orgs: [
  { id: 'my org', name: 'My Org', label_free: false, repos: [{ id: 'app', name: 'app', tickets: true, reviews: true }] },
  { id: UNI, name: 'Uni', label_free: false, repos: [{ id: 'a%zz', name: 'odd', tickets: true, reviews: false }] },
] };

test('nodeHash: each part is encoded, so a space, non-ASCII or a % survives the hash', () => {
  assert.equal(T.nodeHash('tickets', { org: 'my org', repo: 'app' }), '#/tickets/my%20org/app');
  assert.equal(T.nodeHash('reviews', { org: UNI, repo: 'a%zz' }), '#/reviews/%C3%BC%C3%B1%C3%AF/a%25zz');
  for (const node of [{ org: 'my org', repo: null }, { org: 'my org', repo: 'app' }, { org: UNI, repo: null },
    { org: UNI, repo: 'a%zz' }]) {
    assert.deepEqual(T.nodeOf(routeOf(T.nodeHash('tickets', node)).arg, ODD), node);
  }
});

test('nodeOf: the hash as the browser reads it back names the node; a malformed escape is All, never an error', () => {
  assert.deepEqual(T.nodeOf('my%20org/app', ODD), { org: 'my org', repo: 'app' });
  assert.deepEqual(T.nodeOf('%C3%BC%C3%B1%C3%AF', ODD), { org: UNI, repo: null });
  assert.deepEqual(T.nodeOf(UNI, ODD), { org: UNI, repo: null }, 'typed unencoded');
  for (const arg of ['a%zz', `${UNI}/a%zz`, '%E0%A4%A', 'my%20org/%']) assert.deepEqual(T.nodeOf(arg, ODD), ALL, arg);
});

test('nodeKey: the key of the node in the counts', () => {
  assert.equal(T.nodeKey(ALL), '');
  assert.equal(T.nodeKey(NAYAX), 'nayax');
  assert.equal(T.nodeKey(POS), 'nayax/pos');
});

test('inNode: All holds every scope, an organization its repos, a repo itself', () => {
  assert.equal(T.inNode('nayax/pos', ALL), true);
  assert.equal(T.inNode('gone/x', ALL), true);
  assert.equal(T.inNode('nayax/pos', NAYAX), true);
  assert.equal(T.inNode('nayax/kds', NAYAX), true);
  assert.equal(T.inNode('nayax/pos', { org: 'nay', repo: null }), false);
  assert.equal(T.inNode('personal/cleave', NAYAX), false);
  assert.equal(T.inNode('nayax/pos', POS), true);
  assert.equal(T.inNode('nayax/kds', POS), false);
  assert.equal(T.inNode('nayax/position', POS), false);
});

test('nodeTitle: All, the organization, the organization and the repo', () => {
  assert.equal(T.nodeTitle(TREE, ALL), 'All');
  assert.equal(T.nodeTitle(TREE, NAYAX), 'Nayax');
  assert.equal(T.nodeTitle(TREE, POS), 'Nayax › android-pos-app');
  assert.equal(T.nodeTitle(null, POS), 'nayax › pos', 'no tree read: the ids');
});

test('ticketCounts: the runs that wait for you, and the To do cards on the organization and All, not on a repo', () => {
  const runs = [
    run('nayax/pos', 'you'), run('nayax/pos', 'you'), run('nayax/pos', 'cleave'),
    run('nayax/kds', 'you'), run('nayax/kds', ''),
    run('personal/cleave', 'you'), run('personal/cleave', 'cleave'),
    run('gone/x', 'you'),  // a repo the tree no longer has: All only
  ];
  const todo = [
    { project: 'nayax', cards: [{ key: 'RTL-1' }, { key: 'RTL-2' }] },
    { project: 'personal', cards: [] },
    { project: 'gone', cards: [{ key: 'G-1' }] },
  ];
  assert.deepEqual(T.ticketCounts(TREE, runs, todo), new Map([
    ['', 8], ['nayax', 5], ['nayax/pos', 2], ['nayax/kds', 1],
    ['personal', 1], ['personal/cleave', 1], ['empty', 0],
  ]));
});

test('ticketCounts: a failed read counts 0 on every node', () => {
  const zeros = new Map([['', 0], ['nayax', 0], ['nayax/pos', 0], ['nayax/kds', 0], ['personal', 0],
    ['personal/cleave', 0], ['empty', 0]]);
  assert.deepEqual(T.ticketCounts(TREE, null, null), zeros);
  assert.deepEqual(T.ticketCounts(TREE, undefined, undefined), zeros);
  assert.deepEqual(T.ticketCounts(null, [run('nayax/pos', 'you')], null), new Map([['', 1]]));
});

test('reviewCounts: the PRs with a turn of yours, on the repo, its organization and All', () => {
  const repos = [
    { scope: 'nayax/pos', my_turn: [pr(3, ['review']), pr(2, ['merge', 'fix_checks'])], waiting: [pr(1, [])] },
    { scope: 'nayax/kds', my_turn: [], waiting: [pr(5, []), pr(4, [])] },
    { scope: 'personal/cleave', my_turn: [pr(9, ['address_review'])], waiting: [pr(8, ['recheck'])] },
    { scope: 'gone/x', my_turn: [pr(7, ['review'])], waiting: [] },
  ];
  assert.deepEqual(T.reviewCounts(TREE, repos), new Map([
    ['', 5], ['nayax', 2], ['nayax/pos', 2], ['nayax/kds', 0],
    ['personal', 2], ['personal/cleave', 2], ['empty', 0],
  ]));
});

test('reviewCounts: a PR of yours with a fix ready to push needs you, with no turn too; one you are not on does not', () => {
  const repos = [
    { scope: 'nayax/pos', my_turn: [], waiting: [pr(6, [], { roles: ['author'], fix: readyFix })] },
    { scope: 'nayax/kds', my_turn: [], waiting: [
      pr(5, [], { roles: ['author'], fix: { ...readyFix, pushed: true } }),  // pushed: nothing left to push
      pr(4, [], { roles: ['author'], fix: { ...readyFix, state: 'running' } }),
    ] },
    { scope: 'personal/cleave', my_turn: [pr(9, ['review'], { roles: [] })], waiting: [] },  // not involved
  ];
  assert.deepEqual(T.reviewCounts(TREE, repos), new Map([
    ['', 1], ['nayax', 1], ['nayax/pos', 1], ['nayax/kds', 0],
    ['personal', 0], ['personal/cleave', 0], ['empty', 0],
  ]));
});

test('reviewCounts: each node\'s count is the Need you tile of the PRs the Reviews view shows on it', () => {
  const repos = [
    { scope: 'nayax/pos', my_turn: [pr(3, ['review']), pr(2, ['merge'])],
      waiting: [pr(1, [], { roles: ['author'], fix: readyFix }), pr(10, [])] },
    { scope: 'nayax/kds', my_turn: [pr(5, ['review'], { roles: [] })], waiting: [pr(4, [])] },
    { scope: 'personal/cleave', my_turn: [pr(9, ['address_review'], { roles: ['author'] })], waiting: [] },
    { scope: 'nayax/gone', my_turn: [pr(7, ['recheck'])], waiting: [] },
  ];
  const counts = T.reviewCounts(TREE, repos);
  const nodes = [ALL, ...TREE.orgs.flatMap(o => [{ org: o.id, repo: null }, ...o.repos.map(r => ({ org: o.id, repo: r.id }))])];
  for (const node of nodes) {
    const shown = scopedIn(repos, node).flatMap(repo => [...repo.my_turn, ...repo.waiting]);
    assert.equal(counts.get(T.nodeKey(node)), boardTiles(shown, Date.now()).needYou.value, T.nodeKey(node) || 'All');
  }
  assert.equal(counts.get(''), 5);
});

test('counts: an item of a repo the tree no longer has counts on All and on its organization, not on a repo', () => {
  const tickets = T.ticketCounts(TREE, [run('nayax/gone', 'you')], null);
  const reviews = T.reviewCounts(TREE, [{ scope: 'nayax/gone', my_turn: [pr(7, ['review'])], waiting: [] }]);
  for (const counts of [tickets, reviews]) {
    assert.deepEqual(counts, new Map([
      ['', 1], ['nayax', 1], ['nayax/pos', 0], ['nayax/kds', 0], ['personal', 0], ['personal/cleave', 0], ['empty', 0],
    ]));
  }
});

test('nodeTitle: an organization the tree does not have is named by its id (the To do headings on All)', () => {
  assert.equal(T.nodeTitle(TREE, { org: 'personal', repo: null }), 'Personal');
  assert.equal(T.nodeTitle(TREE, { org: 'gone', repo: null }), 'gone');
  assert.equal(T.nodeTitle(null, { org: 'nayax', repo: null }), 'nayax');
});

test('reviewCounts: a failed read counts 0 on every node', () => {
  const zeros = new Map([['', 0], ['nayax', 0], ['nayax/pos', 0], ['nayax/kds', 0], ['personal', 0],
    ['personal/cleave', 0], ['empty', 0]]);
  assert.deepEqual(T.reviewCounts(TREE, null), zeros);
  assert.deepEqual(T.reviewCounts(TREE, undefined), zeros);
  assert.deepEqual(T.reviewCounts(null, null), new Map([['', 0]]));
});

test('treeHtml: All, each organization and its repos, each a link to its node in the active tab', () => {
  const html = T.treeHtml(TREE, view({ tab: 'reviews' }));
  for (const [href, name] of [['#/reviews', 'All'], ['#/reviews/nayax', 'Nayax'],
    ['#/reviews/nayax/pos', 'android-pos-app'], ['#/reviews/nayax/kds', 'kds-app'],
    ['#/reviews/personal', 'Personal'], ['#/reviews/personal/cleave', 'cleave'], ['#/reviews/empty', 'empty']]) {
    const link = row(html, href);
    assert.ok(link, href);
    assert.match(link, /class="nav-link /);
    assert.ok(link.includes(`>${name}<`), `${href} reads ${name}`);
  }
  assert.ok(!html.includes('#/tickets'));
  assert.ok(html.indexOf('#/reviews"') < html.indexOf('#/reviews/nayax"'));
  assert.ok(html.indexOf('#/reviews/nayax/kds"') < html.indexOf('#/reviews/personal"'));
});

test('treeHtml: the count of the active tab on each row, no number for 0', () => {
  const counts = new Map([['', 6], ['nayax', 5], ['nayax/pos', 3], ['nayax/kds', 0], ['personal', 1],
    ['personal/cleave', 0], ['empty', 0]]);
  const html = T.treeHtml(TREE, view({ counts }));
  assert.match(row(html, '#/tickets'), /<span class="tree-count">6<\/span>/);
  assert.match(row(html, '#/tickets/nayax'), /<span class="tree-count">5<\/span>/);
  assert.match(row(html, '#/tickets/nayax/pos'), /<span class="tree-count">3<\/span>/);
  assert.match(row(html, '#/tickets/personal'), /<span class="tree-count">1<\/span>/);
  for (const href of ['#/tickets/nayax/kds', '#/tickets/personal/cleave', '#/tickets/empty']) {
    assert.ok(row(html, href), href);
    assert.ok(!row(html, href).includes('tree-count'), `${href} shows no 0`);
  }
});

test('treeHtml: the selected node, and only it, is the current page', () => {
  for (const node of [ALL, NAYAX, POS]) {
    const html = T.treeHtml(TREE, view({ node }));
    assert.equal(html.split('aria-current="page"').length - 1, 1);
    assert.match(row(html, T.nodeHash('tickets', node)), /aria-current="page"/);
  }
  // Event Log and Settings are no node: no row is current.
  assert.ok(!T.treeHtml(TREE, view({ node: null })).includes('aria-current="page"'));
});

test('treeHtml: each organization has its ▾/▸ toggle and its + repo, and a collapsed one hides its repos', () => {
  const html = T.treeHtml(TREE, view({ collapsed: new Set(['nayax']) }));
  for (const org of TREE.orgs) {
    assert.ok(html.includes(`data-add-repo="${org.id}"`), org.id);
    assert.ok(html.includes(`data-toggle-org="${org.id}"`), org.id);
  }
  assert.equal(html.split('>+ repo</button>').length - 1, 3);
  assert.ok(!row(html, '#/tickets/nayax/pos'));
  assert.ok(!row(html, '#/tickets/nayax/kds'));
  assert.ok(row(html, '#/tickets/nayax'), 'the collapsed organization stays');
  assert.ok(row(html, '#/tickets/personal/cleave'), 'the others stay open');
  assert.match(html, /data-toggle-org="nayax" aria-expanded="false"[^>]*>▸</);
  assert.match(html, /data-toggle-org="personal" aria-expanded="true"[^>]*>▾</);
});

test('treeHtml: a repo the daemon neither serves nor reviews is muted and says so; the others look as before', () => {
  const tree = { orgs: [{ id: 'nayax', name: 'Nayax', label_free: true, repos: [
    { id: 'pos', name: 'pos', tickets: true, reviews: false },
    { id: 'kds', name: 'kds', tickets: false, reviews: true },
    { id: 'idle', name: 'idle', tickets: false, reviews: false },
  ] }] };
  const html = T.treeHtml(tree, view());
  assert.match(row(html, '#/tickets/nayax/idle'),
    /^<a class="nav-link tree-row tree-repo tree-unserved" title="Not served by this daemon" href=/);
  for (const href of ['#/tickets/nayax/pos', '#/tickets/nayax/kds', '#/tickets/nayax', '#/tickets']) {
    assert.ok(row(html, href), href);
    assert.doesNotMatch(row(html, href), /tree-unserved|title=/, href);
  }
});

test('treeHtml: + New organization after the organizations', () => {
  const html = T.treeHtml(TREE, view());
  assert.match(html, /<button [^>]*data-new-org[^>]*>\+ New organization<\/button>/);
  assert.ok(html.indexOf('+ New organization') > html.indexOf('#/tickets/empty"'));
});

test('treeHtml: names and ids are escaped', () => {
  const [name, id] = HOSTILE;
  const tree = { orgs: [{ id, name, label_free: false, repos: [{ id, name: HOSTILE[1], tickets: true, reviews: true }] }] };
  const html = T.treeHtml(tree, view({ node: { org: id, repo: null } }));
  for (const bad of HOSTILE) assert.ok(!html.includes(bad), bad);
  assert.ok(html.includes('&lt;script&gt;alert(1)&lt;/script&gt;'));
  assert.ok(html.includes(`data-add-repo="&quot;&gt;&lt;img src=x onerror=alert(1)&gt;"`));
});

test('treeHtml: without a tree read, All and + New organization', () => {
  const html = T.treeHtml(null, view());
  assert.ok(row(html, '#/tickets'));
  assert.ok(html.includes('+ New organization'));
  assert.ok(!html.includes('data-add-repo'));
});
