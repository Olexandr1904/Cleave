// The page's shared helpers (dashboard/static/js/helpers.js) that hold logic: whether a redraw would change anything.
// Run: node --test 'tests/js/*.test.mjs'
import { test } from 'node:test';
import assert from 'node:assert/strict';

const H = await import('../../dashboard/static/js/helpers.js');

test('htmlChanged: the same HTML written into the same element again is no change; another HTML or element is', () => {
  const tree = {};
  const tabs = {};
  assert.equal(H.htmlChanged(tree, '<a>All 3</a>'), true, 'the first write');
  assert.equal(H.htmlChanged(tree, '<a>All 3</a>'), false, 'nothing changed: skip the write');
  assert.equal(H.htmlChanged(tabs, '<a>All 3</a>'), true, 'each element has its own last write');
  assert.equal(H.htmlChanged(tree, '<a>All 2</a>'), true, 'a count changed');
  assert.equal(H.htmlChanged(tree, '<a>All 3</a>'), true, 'back to an older HTML is a change too');
  assert.equal(H.htmlChanged(tree, '<a>All 3</a>'), false);
});
