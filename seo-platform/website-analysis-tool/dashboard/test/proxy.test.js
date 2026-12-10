// Tests for the server-side WAT API proxy (app/api/wat/[...path]/route.js).
// The proxy is the only place WAT_API_TOKEN is used: it adds the
// Authorization header server-side, so the token never ships to browser
// JavaScript. fetch is stubbed, no network, no live API.
// Run with: npm test   (Node built-in test runner, no new dependency)
import test from 'node:test';
import assert from 'node:assert/strict';

process.env.WAT_API_URL = 'http://localhost:8000';
process.env.WAT_API_TOKEN = 'proxy-test-token';

import { GET, POST } from '../app/api/wat/[...path]/route.js';

function stubFetch(t, impl) {
  const prev = globalThis.fetch;
  globalThis.fetch = impl;
  t.after(() => { globalThis.fetch = prev; });
}

function fakeRequest(url, { method = 'GET', headers = {}, body = null } = {}) {
  return {
    url,
    method,
    headers: new Headers(headers),
    signal: new AbortController().signal,
    arrayBuffer: async () => Buffer.from(body || ''),
  };
}

function okResponse(body, status = 200) {
  return {
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    arrayBuffer: async () => Buffer.from(typeof body === 'string' ? body : JSON.stringify(body)),
  };
}

const params = (...path) => ({ params: Promise.resolve({ path }) });

test('proxy: forwards the path and query to the WAT API with the server-side token', async (t) => {
  const seen = {};
  stubFetch(t, async (url, init) => {
    seen.url = url;
    seen.init = init;
    return okResponse({ rows: [] });
  });
  const res = await GET(
    fakeRequest('http://localhost:3000/api/wat/api/sites?limit=1'),
    params('api', 'sites'),
  );
  assert.equal(res.status, 200);
  assert.equal(seen.url, 'http://localhost:8000/api/sites?limit=1');
  assert.equal(seen.init.headers.get('authorization'), 'Bearer proxy-test-token');
  assert.deepEqual(await res.json(), { rows: [] });
});

test('proxy: a client Authorization header is never forwarded (the server token wins)', async (t) => {
  stubFetch(t, async (_url, init) => {
    assert.equal(init.headers.get('authorization'), 'Bearer proxy-test-token');
    return okResponse({});
  });
  const res = await GET(
    fakeRequest('http://localhost:3000/api/wat/api/sites', { headers: { authorization: 'Bearer attacker-token' } }),
    params('api', 'sites'),
  );
  assert.equal(res.status, 200);
});

test('proxy: POST forwards method and body', async (t) => {
  const seen = {};
  stubFetch(t, async (url, init) => {
    seen.url = url;
    seen.init = init;
    return okResponse({ id: 1 }, 201);
  });
  const res = await POST(
    fakeRequest('http://localhost:3000/api/wat/api/crawls', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ url: 'https://example.com/', confirm_permission: true }),
    }),
    params('api', 'crawls'),
  );
  assert.equal(res.status, 201);
  assert.equal(seen.url, 'http://localhost:8000/api/crawls');
  assert.equal(seen.init.method, 'POST');
  assert.equal(seen.init.headers.get('content-type'), 'application/json');
});

test('proxy: no token configured fails closed with 503 and never calls the API', async (t) => {
  const prev = process.env.WAT_API_TOKEN;
  delete process.env.WAT_API_TOKEN;
  t.after(() => { process.env.WAT_API_TOKEN = prev; });
  stubFetch(t, async () => { throw new Error('must not fetch without a token'); });
  const res = await GET(
    fakeRequest('http://localhost:3000/api/wat/api/sites'),
    params('api', 'sites'),
  );
  assert.equal(res.status, 503);
  assert.match((await res.json()).detail, /WAT_API_TOKEN is not set/);
});

test('proxy: an upstream 401 passes through unchanged (no silent retry, no token leak)', async (t) => {
  stubFetch(t, async () => okResponse({ detail: 'Invalid API token.' }, 401));
  const res = await GET(
    fakeRequest('http://localhost:3000/api/wat/api/sites'),
    params('api', 'sites'),
  );
  assert.equal(res.status, 401);
  assert.deepEqual(await res.json(), { detail: 'Invalid API token.' });
});
