import test from 'node:test';
import assert from 'node:assert/strict';

const { routeOf } = await import('../../dashboard/static/js/routes.js');

test('no hash, an unknown one and the old Board, Comparison and ticket hashes land on Tickets', () => {
  for (const hash of ['', '#', '#/', '#/board', '#/board/acme', '#/comparison', '#/ticket/ACME-1', '#/nope']) {
    assert.deepEqual(routeOf(hash), { view: 'tickets', arg: null }, hash);
  }
});

test('the views that stay keep their hash', () => {
  assert.deepEqual(routeOf('#/tickets'), { view: 'tickets', arg: null });
  assert.deepEqual(routeOf('#/reviews'), { view: 'reviews', arg: null });
  assert.deepEqual(routeOf('#/reviews/acme/app'), { view: 'reviews', arg: 'acme/app' });
  assert.deepEqual(routeOf('#/eventlog'), { view: 'eventlog', arg: null });
  assert.deepEqual(routeOf('#/settings'), { view: 'settings', arg: null });
});
