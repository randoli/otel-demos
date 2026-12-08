'use strict';
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const { app } = require('./server');
let server, base;
before(async () => {
  await new Promise((resolve) => { server = app.listen(0, '127.0.0.1', resolve); });
  base = `http://127.0.0.1:${server.address().port}`;
});
after(async () => { await new Promise((resolve) => server.close(resolve)); });
test('health returns ok', async () => {
  const response = await fetch(`${base}/health`);
  assert.equal(response.status, 200);
  assert.equal((await response.json()).status, 'ok');
});
test('espresso counter increments', async () => {
  const response = await fetch(`${base}/counters/espresso`, { method: 'POST' });
  assert.equal(response.status, 200);
  assert.ok((await response.json()).espresso >= 1);
});
test('invalid item is rejected', async () => {
  const response = await fetch(`${base}/counters/invalid`, { method: 'POST' });
  assert.equal(response.status, 400);
});
test('slow request takes at least 50ms', async () => {
  const start = performance.now();
  const response = await fetch(`${base}/slow?ms=75`);
  assert.equal(response.status, 200);
  assert.ok(performance.now() - start >= 50);
});
test('simulated failure returns 500', async () => {
  const response = await fetch(`${base}/fail`);
  assert.equal(response.status, 500);
});
