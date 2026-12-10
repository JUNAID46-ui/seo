// Smoke tests for the pure helpers in lib/api.js (tone, CATS).
// No network calls: api() itself is not exercised here (it needs a live API).
// Run with: npm test   (Node built-in test runner, no new dependency)
import test from 'node:test';
import assert from 'node:assert/strict';
import { tone, CATS, API, api, CHAT_TIMEOUT_MS, REVIEW_TIMEOUT_MS, REVIEW_LOAD_TIMEOUT_MS } from '../lib/api.js';

test('tone: score bands used for the health colour', () => {
  assert.equal(tone(100), 'good');
  assert.equal(tone(90), 'good');
  assert.equal(tone(89), 'avg');
  assert.equal(tone(50), 'avg');
  assert.equal(tone(49), 'bad');
  assert.equal(tone(0), 'bad');
});

test('CATS lists the four issue categories in display order', () => {
  assert.deepEqual(CATS, ['Critical', 'Quick win', 'Strategic', 'Nice to have']);
});

test('API base URL is a non-empty string (env override or localhost default)', () => {
  assert.equal(typeof API, 'string');
  assert.ok(API.length > 0);
});

// P3-06: api() timeout / AbortController. fetch is stubbed, no network.
// A hanging fetch mimics the real one: it rejects with AbortError when
// its signal aborts.
function stubFetch(t, impl) {
  const prev = globalThis.fetch;
  globalThis.fetch = impl;
  t.after(() => { globalThis.fetch = prev; });
}

const hangingFetch = (url, init) => new Promise((_, reject) => {
  init.signal.addEventListener('abort', () => {
    const e = new Error('The operation was aborted');
    e.name = 'AbortError';
    reject(e);
  }, { once: true });
});

test('api: timeout aborts a hanging call and reports it as a retryable timeout', async (t) => {
  stubFetch(t, hangingFetch);
  await assert.rejects(
    api('/api/crawls/1/chat', { method: 'POST', body: '{}', timeout: 10 }),
    (e) => {
      assert.equal(e.name, 'AbortError');
      assert.equal(e.timedOut, true);
      assert.match(e.message, /taking too long, try again/);
      return true;
    });
});

test('api: a caller abort is a quiet cancel, not a timeout', async (t) => {
  stubFetch(t, hangingFetch);
  const outer = new AbortController();
  const p = api('/api/crawls/1/chat', { method: 'POST', body: '{}', signal: outer.signal, timeout: 10000 });
  setTimeout(() => outer.abort(), 5);
  await assert.rejects(p, (e) => {
    assert.equal(e.name, 'AbortError');
    assert.equal(e.timedOut, false);
    assert.equal(e.message, 'Request cancelled');
    return true;
  });
});

test('api: a fast call still resolves and receives an abort signal', async (t) => {
  const seen = {};
  stubFetch(t, async (url, init) => {
    seen.init = init;
    return { ok: true, json: async () => ({ answer: 'hi' }) };
  });
  assert.deepEqual(await api('/api/crawls/1/chat', { method: 'POST', body: '{}', timeout: 10000 }), { answer: 'hi' });
  assert.ok(seen.init.signal instanceof AbortSignal);
});

test('api: a non-OK response still throws its detail, unchanged', async (t) => {
  stubFetch(t, async () => ({ ok: false, status: 500, json: async () => ({ detail: 'boom' }) }));
  await assert.rejects(api('/api/crawls/1/chat'), /boom/);
});

// P3-11 follow-up (dashboard delete button): the delete flow relies on
// api() surfacing the server's detail verbatim — the 409 tells the user
// to cancel first, the 404 means the crawl is already gone.
test('api: delete of a queued/running crawl surfaces the 409 cancel-first detail', async (t) => {
  stubFetch(t, async (url, init) => {
    assert.equal(init.method, 'DELETE');
    return { ok: false, status: 409, json: async () => ({ detail: 'Crawl is running; cancel it first, then delete it' }) };
  });
  await assert.rejects(
    api('/api/crawls/7', { method: 'DELETE' }),
    (e) => { assert.match(e.message, /cancel it first/); return true; });
});

test('api: delete of a missing crawl surfaces the 404 detail so the caller can just refresh', async (t) => {
  stubFetch(t, async () => ({ ok: false, status: 404, json: async () => ({ detail: 'Crawl not found' }) }));
  await assert.rejects(api('/api/crawls/7', { method: 'DELETE' }), /Crawl not found/);
});

// Round 35 (crawl-history panel): the panel reads the site's crawls
// through the same api() helper — a GET that returns the paginated
// {"rows", "total", "limit", "offset"} envelope, newest first.
// Round 36: the panel pages it (PAGE_SIZE = 100, same as the Urls view),
// so page 0 fetches limit=100&offset=0 and later pages shift the offset.
test('api: site crawl history fetch returns the paginated envelope', async (t) => {
  stubFetch(t, async (url, init) => {
    assert.equal(url, `${API}/api/sites/3/crawls?limit=100&offset=0`);
    assert.equal(init.method, undefined);
    return { ok: true, json: async () => ({ rows: [{ id: 9, status: 'done', health: 82 }], total: 1, limit: 100, offset: 0 }) };
  });
  assert.deepEqual(await api('/api/sites/3/crawls?limit=100&offset=0'), { rows: [{ id: 9, status: 'done', health: 82 }], total: 1, limit: 100, offset: 0 });
});

test('api: site crawl history page 2 fetches with offset 100', async (t) => {
  stubFetch(t, async (url) => {
    assert.equal(url, `${API}/api/sites/3/crawls?limit=100&offset=100`);
    return { ok: true, json: async () => ({ rows: [{ id: 5, status: 'done', health: 61 }], total: 150, limit: 100, offset: 100 }) };
  });
  assert.deepEqual(await api('/api/sites/3/crawls?limit=100&offset=100'), { rows: [{ id: 5, status: 'done', health: 61 }], total: 150, limit: 100, offset: 100 });
});

test('client timeouts sit just above the server model budgets (chat 60s, review 90s)', () => {
  assert.ok(CHAT_TIMEOUT_MS > 60000);
  assert.ok(REVIEW_TIMEOUT_MS > 90000);
  assert.equal(REVIEW_LOAD_TIMEOUT_MS, 30000);
});
