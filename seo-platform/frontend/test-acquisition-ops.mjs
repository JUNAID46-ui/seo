// Node tests for the acquisition cost + freshness engines
// (frontend/src/lib/acquisitionOps.js — mirror of
// backend/app/Support/Acquisition/CostController.php + FreshnessEngine.php).
// Run:  node test-acquisition-ops.mjs        (from frontend/)
// Not part of the Vite bundle. Exit code 0 = all pass.
//
// Covers: mode source lists (FREE-FIRST / BALANCED / PREMIUM), quota
// enforcement (daily/monthly caps), rate limiting (too-soon call ->
// rate_limited), budget cap disables paid sources, cost alerts at
// 50/80/100%, cache hit returns cached data, domain dedup (one billable
// call per run), needs_key (never fake data), freshness per type
// (website always stale, DNS within TTL fresh, historical never
// fresh-as-current, SERP 7-day window), stale marking, measured
// cost-per-business, field masks, incremental retrieval.
import assert from 'node:assert/strict';
import {
  MODES, MODE_FREE_FIRST, MODE_BALANCED, MODE_PREMIUM,
  BALANCED_PAID_SOURCES, BATCH_SUPPORT,
  POLICIES, isFresh, staleness, markStale,
  modeSources, minIntervalSeconds, quotaRemaining, monthlySpend,
  costPerBusiness, cacheHitRate, budgetAlerts, budgetStatus,
  createCostController,
} from './src/lib/acquisitionOps.js';

let pass = 0, fail = 0;
const results = [];
function check(name, fn) {
  try { fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}

// --- Test registry: mirrors backend/resources/data/sources.json --------
// (same source_ids, cost_models, quotas, enabled_status; quotas shrunk
//  on the *_tiny entries so quota tests run in a few calls).
const REGISTRY = [
  { source_id: 'google_places', cost_model: 'pay_per_use_free_tier', daily_quota: 100, monthly_quota: 3000, enabled_status: false, authentication_type: 'api_key', rate_limit: 'Deployment cap: 10 requests/second.' },
  { source_id: 'company_registry', cost_model: 'free', daily_quota: 10000, monthly_quota: 300000, enabled_status: true, authentication_type: 'none', rate_limit: '10 requests/second (SEC fair-access policy).' },
  { source_id: 'website_crawler', cost_model: 'free_self_hosted', daily_quota: 1000, monthly_quota: 30000, enabled_status: true, authentication_type: 'none_local_service', rate_limit: 'Deployment cap: 1 concurrent crawl.' },
  { source_id: 'pagespeed', cost_model: 'free', daily_quota: 25000, monthly_quota: 750000, enabled_status: false, authentication_type: 'api_key', rate_limit: '25,000 requests/day.' },
  { source_id: 'search_console', cost_model: 'free', daily_quota: 10000, monthly_quota: 300000, enabled_status: false, authentication_type: 'oauth2_service_account', rate_limit: '1,200 queries/minute per project.' },
  { source_id: 'dataforseo', cost_model: 'pay_as_you_go', daily_quota: 100, monthly_quota: 3000, enabled_status: false, authentication_type: 'basic_auth', rate_limit: 'Deployment cap 100 requests/minute.' },
  { source_id: 'common_crawl', cost_model: 'free', daily_quota: 1000, monthly_quota: 30000, enabled_status: true, authentication_type: 'none', rate_limit: 'Deployment cap: 10 requests/second.' },
  { source_id: 'social_discovery', cost_model: 'free', daily_quota: 1000, monthly_quota: 30000, enabled_status: true, authentication_type: 'none', rate_limit: 'Deployment cap: 10 requests/second.' },
  { source_id: 'review_sources', cost_model: 'not_configured', daily_quota: 0, monthly_quota: 0, enabled_status: false, authentication_type: 'api_key', rate_limit: 'No provider wired — no calls are made.' },
];
// Same registry but with the paid sources enabled (key configured) — for
// quota / budget / cache / dedup tests. Quotas stay real-sized except the
// tiny entries below.
const REGISTRY_ENABLED = REGISTRY.map((e) =>
  (e.source_id === 'google_places' || e.source_id === 'dataforseo') ? { ...e, enabled_status: true } : e);
const REGISTRY_TINY_QUOTA = REGISTRY_ENABLED.map((e) =>
  e.source_id === 'google_places' ? { ...e, daily_quota: 2, monthly_quota: 3 } : e);

const NOW = 1800000000; // fixed "now" for freshness tests (unix seconds)
const DAY = 86400;

// Fake clock: tests advance it explicitly so rate-limit windows are deterministic.
function clock(start = NOW) {
  let t = start;
  return { now: () => t, advance: (s) => { t += s; }, set: (v) => { t = v; } };
}

/** Authorize + record one successful billable call. */
function billable(ctrl, clk, sourceId, runId, request, options = {}) {
  clk.advance(1); // stay outside the 0.1s min interval
  const dec = ctrl.authorize(sourceId, runId, request, options);
  assert.equal(dec.status, 'ok', `expected ok, got ${dec.status}: ${dec.reason}`);
  assert.equal(dec.billable, true);
  ctrl.recordCall(sourceId, runId, dec, { success: true, response: { echoed: request }, business_key: options.business_key ?? null, domain: options.domain ?? null, ...options.recordMeta });
  return dec;
}

// =====================================================================
// 1. Modes
// =====================================================================
check('modes: the three modes are FREE_FIRST / BALANCED / PREMIUM', () => {
  assert.deepEqual(MODES, ['FREE_FIRST', 'BALANCED', 'PREMIUM']);
});

check('mode FREE-FIRST: only enabled no-cost sources', () => {
  assert.deepEqual(
    modeSources(MODE_FREE_FIRST, REGISTRY).sort(),
    ['common_crawl', 'company_registry', 'social_discovery', 'website_crawler'],
  );
});

check('mode BALANCED: FREE-FIRST + google_places, not dataforseo', () => {
  assert.deepEqual(
    modeSources(MODE_BALANCED, REGISTRY_ENABLED).sort(),
    ['common_crawl', 'company_registry', 'google_places', 'social_discovery', 'website_crawler'],
  );
  assert.ok(BALANCED_PAID_SOURCES.includes('google_places'));
  assert.ok(!BALANCED_PAID_SOURCES.includes('dataforseo'));
});

check('mode PREMIUM: every enabled source incl. dataforseo', () => {
  assert.deepEqual(
    modeSources(MODE_PREMIUM, REGISTRY_ENABLED).sort(),
    ['common_crawl', 'company_registry', 'dataforseo', 'google_places', 'social_discovery', 'website_crawler'],
  );
});

check('mode: unknown mode falls back to FREE-FIRST, never upgrades to paid', () => {
  assert.deepEqual(modeSources('WHATEVER', REGISTRY_ENABLED).sort(), modeSources(MODE_FREE_FIRST, REGISTRY_ENABLED).sort());
});

check('mode: per-run disabled sources are removed from every mode', () => {
  assert.ok(!modeSources(MODE_PREMIUM, REGISTRY_ENABLED, ['google_places']).includes('google_places'));
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now });
  const dec = ctrl.authorize('google_places', 'run-1', { q: 'x' }, { mode: MODE_PREMIUM, disabled_sources: ['google_places'] });
  assert.equal(dec.status, 'source_disabled');
  assert.equal(dec.billable, false);
});

check('mode: key-gated sources are excluded until enabled (pagespeed/search_console)', () => {
  assert.ok(!modeSources(MODE_PREMIUM, REGISTRY).includes('pagespeed'));
  assert.ok(!modeSources(MODE_PREMIUM, REGISTRY).includes('search_console'));
});

// =====================================================================
// 2. needs_key / not_configured — never fake data
// =====================================================================
check('gate: disabled key-gated source returns needs_key, never data', () => {
  const ctrl = createCostController(REGISTRY, { now: clock().now });
  const dec = ctrl.authorize('google_places', 'run-1', { q: 'Acme' }, { mode: MODE_PREMIUM });
  assert.equal(dec.status, 'needs_key');
  assert.equal(dec.billable, false);
  assert.equal(dec.cached_data, undefined);
});

check('gate: unknown source_id returns unknown_source', () => {
  const ctrl = createCostController(REGISTRY, { now: clock().now });
  assert.equal(ctrl.authorize('nope', 'run-1', {}).status, 'unknown_source');
});

check('gate: source in the wrong mode returns mode_excluded', () => {
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clock().now });
  const dec = ctrl.authorize('google_places', 'run-1', { q: 'x' }, { mode: MODE_FREE_FIRST });
  assert.equal(dec.status, 'mode_excluded');
  assert.equal(dec.billable, false);
});

// =====================================================================
// 3. Quota enforcement (daily + monthly, from the registry)
// =====================================================================
check('quota: daily cap enforced — 3rd call in a day is quota_exceeded', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_TINY_QUOTA, { now: clk.now });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'a' }, { mode: MODE_BALANCED });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'b' }, { mode: MODE_BALANCED });
  clk.advance(1);
  const dec = ctrl.authorize('google_places', 'run-1', { q: 'c' }, { mode: MODE_BALANCED });
  assert.equal(dec.status, 'quota_exceeded');
  assert.equal(dec.billable, false);
  assert.deepEqual(dec.quota_remaining.daily, 0);
});

check('quota: monthly cap enforced independently of the daily cap', () => {
  const clk = clock();
  // Daily quota is generous here; monthly quota is 3.
  const reg = REGISTRY_ENABLED.map((e) => (e.source_id === 'google_places' ? { ...e, daily_quota: 100, monthly_quota: 3 } : e));
  const ctrl = createCostController(reg, { now: clk.now });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'a' }, { mode: MODE_BALANCED });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'b' }, { mode: MODE_BALANCED });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'c' }, { mode: MODE_BALANCED });
  clk.advance(1);
  const dec = ctrl.authorize('google_places', 'run-1', { q: 'd' }, { mode: MODE_BALANCED });
  assert.equal(dec.status, 'quota_exceeded');
  assert.equal(dec.quota_remaining.monthly, 0);
});

check('quota: quotaRemaining math (registry quota minus billable use)', () => {
  const entry = REGISTRY_ENABLED.find((e) => e.source_id === 'google_places');
  const rem = quotaRemaining(entry, { billable_requests: 40 }, { billable_requests: 3 });
  assert.equal(rem.daily, 97);
  assert.equal(rem.monthly, 2960);
  assert.equal(rem.daily_quota, 100);
  assert.equal(rem.monthly_quota, 3000);
});

check('quota: zero quota (review_sources) means no calls at all', () => {
  const entry = REGISTRY.find((e) => e.source_id === 'review_sources');
  const rem = quotaRemaining(entry, { billable_requests: 0 }, { billable_requests: 0 });
  assert.equal(rem.daily, null);
  assert.equal(rem.monthly, null);
});

// =====================================================================
// 4. Rate limiting
// =====================================================================
check('rate limit: min interval parsed from registry rate_limit strings', () => {
  const byId = Object.fromEntries(REGISTRY.map((e) => [e.source_id, e]));
  assert.equal(minIntervalSeconds(byId.google_places), 0.1);
  assert.equal(minIntervalSeconds(byId.search_console), 0.05);
  assert.equal(minIntervalSeconds(byId.pagespeed), 3.456);
  assert.equal(minIntervalSeconds(byId.dataforseo), 0.6);
  assert.equal(minIntervalSeconds(byId.website_crawler), 0); // concurrency limit, not an interval
  assert.equal(minIntervalSeconds(byId.review_sources), 0);
});

check('rate limit: too-soon call returns rate_limited with retry_after', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'a' }, { mode: MODE_BALANCED });
  // No clock advance: 0s elapsed < 0.1s interval.
  const dec = ctrl.authorize('google_places', 'run-1', { q: 'b' }, { mode: MODE_BALANCED });
  assert.equal(dec.status, 'rate_limited');
  assert.ok(dec.retry_after > 0);
  assert.equal(dec.billable, false);
  clk.advance(1);
  assert.equal(ctrl.authorize('google_places', 'run-1', { q: 'b' }, { mode: MODE_BALANCED }).status, 'ok');
});

// =====================================================================
// 5. Budget cap + alerts
// =====================================================================
check('budget: cap reached disables paid sources, free sources still work', () => {
  const clk = clock();
  // google_places costs 0.02/call (operator-set from real billing); cap 0.05.
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now, monthlyCap: 0.05, costPerRequest: { google_places: 0.02 } });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'a' }, { mode: MODE_BALANCED, business_key: 'biz-1' });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'b' }, { mode: MODE_BALANCED, business_key: 'biz-1' });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'c' }, { mode: MODE_BALANCED, business_key: 'biz-1' });
  assert.equal(ctrl.monthlySpend(), 0.06);
  clk.advance(1);
  const paid = ctrl.authorize('google_places', 'run-1', { q: 'd' }, { mode: MODE_BALANCED });
  assert.equal(paid.status, 'budget_exceeded');
  assert.equal(paid.billable, false);
  const free = ctrl.authorize('website_crawler', 'run-1', { url: 'https://example.com' }, { mode: MODE_BALANCED });
  assert.equal(free.status, 'ok');
});

check('budget: alerts fire at 50/80/100% of the monthly cap, once each', () => {
  assert.deepEqual(budgetAlerts(0.02, 0.05), []);
  assert.deepEqual(budgetAlerts(0.025, 0.05), [0.5]);
  assert.deepEqual(budgetAlerts(0.04, 0.05), [0.5, 0.8]);
  assert.deepEqual(budgetAlerts(0.05, 0.05), [0.5, 0.8, 1.0]);
  assert.deepEqual(budgetAlerts(0.04, 0.05, [0.5]), [0.8]); // already-fired thresholds are not re-fired
  assert.deepEqual(budgetAlerts(10, 0), []); // no cap configured -> no alerts
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now, monthlyCap: 0.05, costPerRequest: { google_places: 0.02 } });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'a' }, { mode: MODE_BALANCED });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'b' }, { mode: MODE_BALANCED });
  assert.deepEqual(ctrl.checkAlerts().map((a) => a.threshold), [0.5, 0.8]);
  assert.deepEqual(ctrl.checkAlerts(), []); // recorded already — not fired twice
  assert.deepEqual(budgetStatus(0.04, 0.05), { cap: 0.05, spend: 0.04, ratio: 0.8, paid_enabled: true });
  assert.equal(budgetStatus(0.05, 0.05).paid_enabled, false);
});

// =====================================================================
// 6. Caching + domain dedup
// =====================================================================
check('cache: identical request twice returns cached data, second call not billable', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now });
  const req = { q: 'Acme Studio', fields: ['displayName'] };
  billable(ctrl, clk, 'google_places', 'run-1', req, { mode: MODE_BALANCED });
  clk.advance(1);
  const dec = ctrl.authorize('google_places', 'run-1', req, { mode: MODE_BALANCED });
  assert.equal(dec.status, 'hit');
  assert.equal(dec.cache_status, 'hit');
  assert.equal(dec.billable, false);
  assert.deepEqual(dec.cached_data, { echoed: req });
  // A hit is recorded, not billed: 1 billable call, 1 cache hit.
  ctrl.recordCall('google_places', 'run-1', dec, { success: true });
  const report = ctrl.costReport();
  assert.equal(report.billable_requests, 1);
  assert.equal(report.cache_hits, 1);
  assert.equal(report.cache_hit_rate, 0.5);
});

check('cache: different request is a miss (new billable call)', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'a' }, { mode: MODE_BALANCED });
  clk.advance(1);
  assert.equal(ctrl.authorize('google_places', 'run-1', { q: 'b' }, { mode: MODE_BALANCED }).status, 'ok');
});

check('dedup: same domain twice in one run = one billable call', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now });
  billable(ctrl, clk, 'website_crawler', 'run-1', { url: 'https://example.com/' }, { mode: MODE_FREE_FIRST, domain: 'https://www.example.com/' });
  clk.advance(1);
  const dec = ctrl.authorize('website_crawler', 'run-1', { url: 'https://example.com/about' }, { mode: MODE_FREE_FIRST, domain: 'example.com' });
  assert.equal(dec.status, 'dedup');
  assert.equal(dec.cache_status, 'dedup');
  assert.equal(dec.billable, false);
  assert.equal(ctrl.costReport().billable_requests, 1);
});

check('dedup: same domain in a different run IS billable again', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now });
  billable(ctrl, clk, 'website_crawler', 'run-1', { url: 'https://example.com/' }, { mode: MODE_FREE_FIRST, domain: 'example.com' });
  clk.advance(1);
  // Different request (cache miss) but the same domain in a NEW run: billable again.
  assert.equal(ctrl.authorize('website_crawler', 'run-2', { url: 'https://example.com/about' }, { mode: MODE_FREE_FIRST, domain: 'example.com' }).status, 'ok');
});

check('dedup: same domain via a DIFFERENT source is not deduped (different provider)', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now });
  billable(ctrl, clk, 'website_crawler', 'run-1', { url: 'https://example.com/' }, { mode: MODE_FREE_FIRST, domain: 'example.com' });
  clk.advance(1);
  assert.equal(ctrl.authorize('common_crawl', 'run-1', { url: 'example.com/*' }, { mode: MODE_FREE_FIRST, domain: 'example.com' }).status, 'ok');
});

check('batching: documented per provider (DataForSEO bulk, Places text-search, others none)', () => {
  assert.ok(BATCH_SUPPORT.dataforseo.startsWith('bulk endpoints'));
  assert.ok(BATCH_SUPPORT.google_places.includes('20 places'));
  assert.ok(BATCH_SUPPORT.pagespeed.startsWith('none'));
  assert.ok(BATCH_SUPPORT.website_crawler.startsWith('none'));
});

// =====================================================================
// 7. Freshness per type (Section 19 — no universal cache duration)
// =====================================================================
check('freshness: website content is always stale on a new analysis, even just retrieved', () => {
  assert.equal(isFresh('website_content', NOW, {}, NOW), false);
  assert.equal(staleness('website_content', NOW, {}, NOW).status, 'stale');
  assert.equal(POLICIES.website_content.window_days, 0);
});

check('freshness: technical SEO is always measured live, never cached', () => {
  assert.equal(isFresh('technical_seo', NOW, {}, NOW), false);
  assert.equal(staleness('technical_seo', NOW - 10, {}, NOW).status, 'stale');
});

check('freshness: DNS is fresh within its TTL, stale after it', () => {
  assert.equal(isFresh('dns', NOW - 1800, { ttl_seconds: 3600 }, NOW), true);
  assert.equal(isFresh('dns', NOW - 3601, { ttl_seconds: 3600 }, NOW), false);
  assert.equal(isFresh('dns', NOW - 1800, {}, NOW), true); // default TTL 3600s
  assert.equal(staleness('dns', NOW - 7200, { ttl_seconds: 3600 }, NOW).status, 'stale');
});

check('freshness: company registration defaults to a 90-day window', () => {
  assert.equal(isFresh('company_registration', NOW - 89 * DAY, {}, NOW), true);
  assert.equal(isFresh('company_registration', NOW - 91 * DAY, {}, NOW), false);
  assert.equal(POLICIES.company_registration.window_days, 90);
});

check('freshness: SERP uses a 7-day observation window', () => {
  assert.equal(isFresh('serp', NOW - 7 * DAY, {}, NOW), true);
  assert.equal(isFresh('serp', NOW - 7 * DAY - 1, {}, NOW), false);
  assert.equal(staleness('serp', NOW - 3 * DAY, {}, NOW).age_days, 3);
});

check('freshness: Search Console is only as fresh as its range end', () => {
  // Queried just now, but the range ended 10 days ago -> stale.
  assert.equal(isFresh('search_console', NOW, { range_end: NOW - 10 * DAY }, NOW), false);
  // Range ended yesterday -> fresh, even though the query ran today.
  assert.equal(isFresh('search_console', NOW, { range_end: NOW - DAY }, NOW), true);
  assert.equal(staleness('search_console', NOW, { range_end: NOW - 10 * DAY }, NOW).effective_at, NOW - 10 * DAY);
});

check('freshness: historical data is never fresh-as-current (immutable snapshot)', () => {
  const s = staleness('historical', NOW, { captured_at: NOW - 365 * DAY }, NOW);
  assert.equal(s.status, 'historical');
  assert.equal(isFresh('historical', NOW, {}, NOW), false);
  assert.equal(s.effective_at, NOW - 365 * DAY);
});

check('freshness: review aggregates default to a 30-day window', () => {
  assert.equal(isFresh('review_aggregates', NOW - 29 * DAY, {}, NOW), true);
  assert.equal(isFresh('review_aggregates', NOW - 31 * DAY, {}, NOW), false);
});

check('freshness: unknown type / missing timestamp is unknown, never fresh', () => {
  assert.equal(staleness('mystery_type', NOW, {}, NOW).status, 'unknown');
  assert.equal(isFresh('mystery_type', NOW, {}, NOW), false);
  assert.equal(staleness('serp', null, {}, NOW).status, 'unknown');
  assert.equal(isFresh('serp', null, {}, NOW), false);
});

check('freshness: conditional refresh — controller skips the fetch when data is fresh', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now });
  const dec = ctrl.authorize('common_crawl', 'run-1', { url: 'example.com/*' }, {
    mode: MODE_FREE_FIRST, data_type: 'serp', retrieved_at: NOW - 2 * DAY,
  });
  assert.equal(dec.status, 'fresh_skip');
  assert.equal(dec.billable, false);
  const stale = ctrl.authorize('common_crawl', 'run-1', { url: 'example.com/*' }, {
    mode: MODE_FREE_FIRST, data_type: 'serp', retrieved_at: NOW - 30 * DAY,
  });
  assert.equal(stale.status, 'ok');
});

// =====================================================================
// 8. Stale marking
// =====================================================================
check('markStale: stale facts get stale:true + policy; fresh facts stale:false', () => {
  const marked = markStale([
    { id: 'f1', data_type: 'serp', retrieved_at: NOW - 30 * DAY, value: 'old' },
    { id: 'f2', data_type: 'serp', retrieved_at: NOW - DAY, value: 'new' },
    { id: 'f3', data_type: 'historical', retrieved_at: NOW - 365 * DAY, captured_at: NOW - 365 * DAY, value: 'snap' },
    { id: 'f4', data_type: 'mystery', retrieved_at: NOW, value: '?' },
    { id: 'f5', value: 'no type at all' },
  ], NOW);
  assert.equal(marked[0].stale, true);
  assert.equal(marked[0].freshness.status, 'stale');
  assert.ok(marked[0].freshness.policy.includes('7 days'));
  assert.equal(marked[0].value, 'old'); // original fields preserved
  assert.equal(marked[1].stale, false);
  assert.equal(marked[1].freshness.status, 'fresh');
  assert.equal(marked[2].stale, false); // historical is not "stale" — it is explicitly not-current
  assert.equal(marked[2].freshness.status, 'historical');
  assert.equal(marked[3].stale, null); // unknown is never assumed fresh
  assert.equal(marked[3].freshness.status, 'unknown');
  assert.equal(marked[4].stale, undefined); // no data_type: untouched
  assert.equal(marked[4].freshness, undefined);
});

// =====================================================================
// 9. Measured cost reporting (never guessed)
// =====================================================================
check('cost: costPerBusiness is measured from recorded usage only', () => {
  const usage = { google_places: { requests: 4, billable_requests: 4, cache_hits: 0, cost: 0.08, unknown_cost_requests: 0, errors: 0 } };
  assert.equal(monthlySpend(usage), 0.08);
  assert.equal(costPerBusiness(usage, 2), 0.04);
  assert.equal(costPerBusiness(usage, 0), null); // no businesses -> null, not 0
  assert.equal(costPerBusiness({}, 2), null); // no measured cost -> null
});

check('cost: unknown-cost paid calls are counted, never priced', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now }); // no costPerRequest set
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'a' }, { mode: MODE_BALANCED, business_key: 'biz-1' });
  const report = ctrl.costReport();
  assert.equal(report.measured_cost_total, 0);
  assert.equal(report.unknown_cost_requests, 1);
  assert.equal(report.providers.google_places.cost_per_request, null);
  assert.equal(report.providers.google_places.measured_cost, 0);
  assert.equal(report.cost_per_business, null); // nothing measured yet
  assert.equal(report.businesses_analysed, 1);
});

check('cost: free sources measure at zero; costReport carries quotas + errors + hit rate', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now, monthlyCap: 0.05, costPerRequest: { google_places: 0.02 } });
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'a' }, { mode: MODE_BALANCED, business_key: 'biz-1' });
  billable(ctrl, clk, 'website_crawler', 'run-1', { url: 'https://example.com' }, { mode: MODE_BALANCED, business_key: 'biz-1' });
  const report = ctrl.costReport();
  assert.equal(report.measured_cost_total, 0.02);
  assert.equal(report.cost_per_business, 0.02); // 1 business analysed
  assert.equal(report.providers.website_crawler.measured_cost, 0);
  assert.equal(report.providers.website_crawler.cost_per_request, 0);
  assert.equal(report.providers.google_places.quota_remaining.monthly, 2999);
  assert.equal(report.providers.google_places.provider_errors, 0);
  assert.equal(report.cache_hit_rate, 0);
  assert.equal(cacheHitRate({ a: { requests: 4, cache_hits: 1 } }), 0.25);
  assert.equal(cacheHitRate({}), null);
});

check('cost: provider errors are recorded per provider', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now });
  clk.advance(1);
  const dec = ctrl.authorize('website_crawler', 'run-1', { url: 'https://example.com' }, { mode: MODE_FREE_FIRST });
  assert.equal(dec.status, 'ok');
  ctrl.recordCall('website_crawler', 'run-1', dec, { success: false, error: 'connect ECONNREFUSED' });
  assert.equal(ctrl.costReport().providers.website_crawler.provider_errors, 1);
});

check('cost: field masks are recorded per source (pass-through)', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now });
  clk.advance(1);
  const dec = ctrl.authorize('google_places', 'run-1', { q: 'x' }, { mode: MODE_BALANCED, field_mask: ['displayName', 'formattedAddress'] });
  assert.equal(dec.status, 'ok');
  assert.deepEqual(ctrl.usage.fieldMasks.google_places, ['displayName', 'formattedAddress']);
});

check('cost: incremental retrieval — lastRetrievedAt is recorded per source + business', () => {
  const clk = clock();
  const ctrl = createCostController(REGISTRY_ENABLED, { now: clk.now });
  assert.equal(ctrl.lastRetrievedAt('google_places', 'biz-9'), null);
  billable(ctrl, clk, 'google_places', 'run-1', { q: 'a' }, { mode: MODE_BALANCED, business_key: 'biz-9' });
  assert.equal(ctrl.lastRetrievedAt('google_places', 'biz-9'), NOW + 1);
  assert.equal(ctrl.shouldRefresh('serp', NOW - 2 * DAY), false);
  assert.equal(ctrl.shouldRefresh('serp', NOW - 30 * DAY), true);
  assert.equal(ctrl.shouldRefresh('website_content', NOW), true); // always re-fetch
});

// =====================================================================
console.log(results.join('\n'));
console.log(`\n${pass} passed, ${fail} failed, ${pass + fail} total`);
process.exitCode = fail ? 1 : 0;
