// Cost + Freshness engines for the Multi-Source Data Acquisition Engine
// (spec Sections 18 + 19). Client-side mirror of
//   backend/app/Support/Acquisition/CostController.php
//   backend/app/Support/Acquisition/FreshnessEngine.php
// — keep the two in sync (same modes, same per-type policies, same
// decision statuses, same cost math).
//
// The frontend NEVER holds API keys and NEVER calls providers directly:
// this module is the dashboard/operator view of cost + freshness — it works
// on usage records the backend returns (GET /api/providers/usage) and on
// the registry the backend serves (GET /api/providers). All costs here are
// MEASURED from recorded usage; a paid source with no operator-set
// cost-per-request is unknown-cost, never guessed.
//
// Modes:
//   FREE_FIRST — only no-cost, enabled sources (existing crawler, public
//     official sources, free datasets, authorized no-cost API access).
//   BALANCED   — FREE_FIRST + google_places (selected paid provider).
//   PREMIUM    — FREE_FIRST + all enabled paid providers (google_places,
//     dataforseo) for expanded licensed research.
//
// Freshness: NO universal cache duration. website_content and
// technical_seo are always stale on a new analysis; dns caches for its
// TTL; company_registration defaults to 90 days; serp to a 7-day window;
// search_console is only as fresh as its range end; historical is an
// immutable snapshot (never fresh-as-current); review_aggregates default
// to 30 days.

export const MODE_FREE_FIRST = 'FREE_FIRST';
export const MODE_BALANCED = 'BALANCED';
export const MODE_PREMIUM = 'PREMIUM';
export const MODES = [MODE_FREE_FIRST, MODE_BALANCED, MODE_PREMIUM];

export const ALERT_THRESHOLDS = [0.5, 0.8, 1.0];

export const FREE_COST_MODELS = ['free', 'free_self_hosted'];
export const PAID_COST_MODELS = ['pay_per_use_free_tier', 'pay_as_you_go'];

/** Paid sources added by BALANCED. DataForSEO is PREMIUM-only: it bills
 *  every call with no free tier, so it is reserved for expanded research. */
export const BALANCED_PAID_SOURCES = ['google_places'];

/** Which providers support batching multiple items into one billable
 *  request. Providers not listed bill one request per item. */
export const BATCH_SUPPORT = {
  dataforseo: 'bulk endpoints: many keywords/URLs per billable call',
  google_places: 'Text Search returns up to 20 places per call; Place Details is 1 place per call',
  search_console: 'one query aggregates a whole date range; batch by widening the query',
  company_registry: 'bulk EDGAR submissions/companyfacts files cover many companies per download',
  pagespeed: 'none: one URL per request',
  bing_webmaster: 'none: one site/query per request',
  common_crawl: 'none: one URL pattern per index lookup',
  website_crawler: 'none: one crawl per site (1 concurrent crawl)',
  social_discovery: 'none: one homepage fetch per site',
  review_sources: 'none: no provider wired',
};

export const KEY_GATED_AUTH = ['api_key', 'basic_auth', 'oauth2_service_account'];
export const MAX_CACHE_ENTRIES = 500;

// ---------------------------------------------------------------------
// Freshness policies (Section 19) — same table as FreshnessEngine.php
// ---------------------------------------------------------------------

export const POLICIES = {
  website_content: {
    kind: 'always', window_days: 0,
    policy: 'Refresh on every new analysis — website content is never served from cache.',
  },
  technical_seo: {
    kind: 'always', window_days: 0,
    policy: 'Measure live during the current audit — technical SEO is never served from cache.',
  },
  dns: {
    kind: 'ttl', window_days: null,
    policy: 'Cache for the DNS record TTL (context ttl_seconds, default 3600s).',
  },
  company_registration: {
    kind: 'window', window_days: 90,
    policy: 'Refresh per jurisdiction/use case; default 90 days.',
  },
  serp: {
    kind: 'window', window_days: 7,
    policy: 'Defined observation window; default 7 days.',
  },
  search_console: {
    kind: 'range', window_days: 7,
    policy: 'Selected date range — data is only as fresh as the range end (context range_end); default 7 days from range end.',
  },
  historical: {
    kind: 'immutable', window_days: null,
    policy: 'Immutable snapshot with capture date — never refreshed, never presented as current.',
  },
  review_aggregates: {
    kind: 'window', window_days: 30,
    policy: 'Refresh per source availability/permitted use; default 30 days.',
  },
};

export const DEFAULT_DNS_TTL_SECONDS = 3600;

/** Merge per-type policy overrides onto the default table. */
export function policiesWithOverrides(overrides = {}) {
  const out = {};
  for (const [type, policy] of Object.entries(POLICIES)) {
    out[type] = { ...policy, ...(overrides[type] || {}) };
  }
  for (const [type, policy] of Object.entries(overrides)) {
    if (!out[type]) out[type] = { ...policy };
  }
  return out;
}

/**
 * Freshness verdict for one fact.
 * @param {string} dataType
 * @param {number|null} retrievedAt unix seconds (null = unknown)
 * @param {object} context ttl_seconds | range_end | captured_at | window_days
 * @param {number} [nowSec] unix seconds, defaults to Date.now()/1000
 * @returns {{status:'fresh'|'stale'|'unknown'|'historical', age_days:number|null, policy:string, data_type:string, effective_at:number|null}}
 */
export function staleness(dataType, retrievedAt, context = {}, nowSec = Math.floor(Date.now() / 1000)) {
  const policy = POLICIES[dataType];
  if (!policy) {
    return { status: 'unknown', age_days: null, policy: `No freshness policy defined for data type '${dataType}'.`, data_type: dataType, effective_at: retrievedAt ?? null };
  }
  if (retrievedAt == null && policy.kind !== 'immutable') {
    return { status: 'unknown', age_days: null, policy: policy.policy, data_type: dataType, effective_at: null };
  }
  const windowDays = context.window_days ?? policy.window_days ?? null;

  if (policy.kind === 'immutable') {
    const capturedAt = context.captured_at ?? retrievedAt;
    return {
      status: 'historical',
      age_days: capturedAt != null ? round4((nowSec - capturedAt) / 86400) : null,
      policy: policy.policy, data_type: dataType,
      effective_at: capturedAt != null ? capturedAt : null,
    };
  }
  if (policy.kind === 'always') {
    return { status: 'stale', age_days: round4((nowSec - retrievedAt) / 86400), policy: policy.policy, data_type: dataType, effective_at: retrievedAt };
  }
  if (policy.kind === 'ttl') {
    const ttl = context.ttl_seconds ?? DEFAULT_DNS_TTL_SECONDS;
    const age = nowSec - retrievedAt;
    return { status: age <= ttl ? 'fresh' : 'stale', age_days: round4(age / 86400), policy: policy.policy, data_type: dataType, effective_at: retrievedAt };
  }
  if (policy.kind === 'range') {
    const effectiveAt = context.range_end ?? retrievedAt;
    const age = nowSec - effectiveAt;
    return { status: age <= (windowDays ?? 7) * 86400 ? 'fresh' : 'stale', age_days: round4(age / 86400), policy: policy.policy, data_type: dataType, effective_at: effectiveAt };
  }
  // window
  const age = nowSec - retrievedAt;
  return { status: age <= (windowDays ?? 0) * 86400 ? 'fresh' : 'stale', age_days: round4(age / 86400), policy: policy.policy, data_type: dataType, effective_at: retrievedAt };
}

/** True only when staleness() says 'fresh'. Unknown types / missing timestamps are never fresh. */
export function isFresh(dataType, retrievedAt, context = {}, nowSec) {
  return staleness(dataType, retrievedAt, context, nowSec).status === 'fresh';
}

/**
 * Mark stale facts clearly. Every fact with a data_type gets a `freshness`
 * block and a `stale` flag (true = stale, false = fresh or historical
 * snapshot, null = unknown). Facts without data_type pass through untouched.
 */
export function markStale(facts, nowSec) {
  return facts.map((fact) => {
    if (!fact || typeof fact !== 'object' || !fact.data_type) return fact;
    const info = staleness(fact.data_type, fact.retrieved_at ?? null, fact.freshness_context ?? {}, nowSec);
    return {
      ...fact,
      freshness: info,
      stale: info.status === 'stale' ? true : (info.status === 'unknown' ? null : false),
    };
  });
}

function round4(n) { return Math.round(n * 10000) / 10000; }

// ---------------------------------------------------------------------
// Registry helpers (pure — operate on the registry array the backend serves)
// ---------------------------------------------------------------------

export function registryById(registry) {
  const byId = {};
  for (const entry of registry || []) if (entry.source_id) byId[entry.source_id] = entry;
  return byId;
}

export function isPaidSource(entry) {
  return !!entry && PAID_COST_MODELS.includes(entry.cost_model);
}

export function isFreeSource(entry) {
  return !!entry && FREE_COST_MODELS.includes(entry.cost_model);
}

/** Minimum seconds between two calls, parsed from the registry rate_limit string. 0 when it states a concurrency limit or none. */
export function minIntervalSeconds(entry) {
  if (!entry) return 0;
  const m = String(entry.rate_limit || '').match(/([\d,]+)\s*(?:requests|queries)\s*\/\s*(second|minute|hour|day)/i);
  if (!m) return 0;
  const per = parseFloat(m[1].replace(/,/g, ''));
  if (!per || per <= 0) return 0;
  const unit = { second: 1, minute: 60, hour: 3600, day: 86400 }[m[2].toLowerCase()];
  return unit / per;
}

/**
 * Source ids available under a mode, minus per-run disabled sources.
 * Unknown mode falls back to FREE_FIRST (never silently upgrades to paid).
 * Key-gated / unwired sources (enabled_status false) are never in any mode.
 */
export function modeSources(mode, registry, disabledSources = []) {
  const out = [];
  for (const entry of registry || []) {
    const id = entry.source_id;
    if (!id || disabledSources.includes(id)) continue;
    if (!entry.enabled_status) continue;
    const free = FREE_COST_MODELS.includes(entry.cost_model);
    if (mode === MODE_FREE_FIRST) {
      if (free) out.push(id);
    } else if (mode === MODE_BALANCED) {
      if (free || BALANCED_PAID_SOURCES.includes(id)) out.push(id);
    } else if (mode === MODE_PREMIUM) {
      out.push(id);
    } else if (free) {
      out.push(id);
    }
  }
  return out;
}

// ---------------------------------------------------------------------
// Cost math over recorded usage (pure — same formulas as CostController)
// ---------------------------------------------------------------------

/**
 * Usage record shape (one month): { [source_id]: {
 *   requests, billable_requests, cache_hits, cost, unknown_cost_requests, errors } }
 * @returns {{daily:number|null, monthly:number|null, daily_quota:number|null, monthly_quota:number|null}}
 */
export function quotaRemaining(entry, monthUsage, dayUsage) {
  if (!entry) return { daily: null, monthly: null, daily_quota: null, monthly_quota: null };
  const dailyQuota = entry.daily_quota > 0 ? entry.daily_quota : null;
  const monthlyQuota = entry.monthly_quota > 0 ? entry.monthly_quota : null;
  return {
    daily: dailyQuota != null ? Math.max(0, dailyQuota - (dayUsage?.billable_requests || 0)) : null,
    monthly: monthlyQuota != null ? Math.max(0, monthlyQuota - (monthUsage?.billable_requests || 0)) : null,
    daily_quota: dailyQuota,
    monthly_quota: monthlyQuota,
  };
}

/** Measured spend for a month's usage (known-cost calls only). */
export function monthlySpend(monthUsage) {
  let total = 0;
  for (const c of Object.values(monthUsage || {})) total += c.cost || 0;
  return Math.round(total * 1e6) / 1e6;
}

/** Measured cost per business = measured total / distinct businesses. Null until a business AND a known-cost call are recorded. */
export function costPerBusiness(monthUsage, businessCount) {
  const spend = monthlySpend(monthUsage);
  if (!businessCount || businessCount <= 0 || spend <= 0) return null;
  return Math.round((spend / businessCount) * 1e6) / 1e6;
}

/** Cache hit rate across a month's usage (null when nothing recorded). */
export function cacheHitRate(monthUsage) {
  let requests = 0, hits = 0;
  for (const c of Object.values(monthUsage || {})) { requests += c.requests || 0; hits += c.cache_hits || 0; }
  return requests > 0 ? Math.round((hits / requests) * 10000) / 10000 : null;
}

/**
 * Budget alerts: thresholds crossed by measured spend vs the monthly cap.
 * @param {number} spend measured spend this month
 * @param {number} cap monthly cap (0 = no cap configured → no alerts)
 * @param {number[]} alreadyFired thresholds already recorded this month
 * @returns {number[]} newly crossed thresholds (subset of ALERT_THRESHOLDS)
 */
export function budgetAlerts(spend, cap, alreadyFired = []) {
  if (!cap || cap <= 0) return [];
  // Round the ratio: 0.04/0.05 is 0.7999999999999999 in binary floating
  // point and must still count as crossing the 80% threshold.
  const ratio = Math.round((spend / cap) * 10000) / 10000;
  return ALERT_THRESHOLDS.filter((t) => ratio >= t && !alreadyFired.includes(t));
}

/** Budget status: paid sources are disabled once measured spend reaches the cap. */
export function budgetStatus(spend, cap) {
  return {
    cap, spend,
    ratio: cap > 0 ? Math.round((spend / cap) * 10000) / 10000 : null,
    paid_enabled: !(cap > 0 && spend >= cap),
  };
}

// ---------------------------------------------------------------------
// In-memory CostController (operator/dashboard use + Node tests).
// Same decision statuses and rules as the PHP CostController; usage is
// kept in memory here — the backend persists it to cost-usage.json.
// ---------------------------------------------------------------------

export function createCostController(registry, opts = {}) {
  const byId = registryById(registry);
  const monthlyCap = opts.monthlyCap ?? 0;
  const costPerRequest = opts.costPerRequest ?? {}; // operator-set from real billing; paid + unset = unknown-cost
  let nowFn = opts.now ?? (() => Math.floor(Date.now() / 1000));
  const now = () => nowFn();
  const setNow = (fn) => { nowFn = fn; };

  // usage: { daily: {date: {source: counters}}, monthly: {month: {...}}, businesses: {month: [keys]}, lastCallAt: {}, lastRetrievedAt: {}, fieldMasks: {}, cache: Map, runs: {}, alerts: [] }
  const usage = {
    daily: {}, monthly: {}, businesses: {},
    lastCallAt: {}, lastRetrievedAt: {}, fieldMasks: {},
    cache: new Map(), runs: {}, alerts: [],
  };
  const monthKey = (t) => new Date(t * 1000).toISOString().slice(0, 7);
  const dayKey = (t) => new Date(t * 1000).toISOString().slice(0, 10);

  function countersFor(bucket, key, sourceId) {
    bucket[key] = bucket[key] || {};
    bucket[key][sourceId] = bucket[key][sourceId] || { requests: 0, billable_requests: 0, cache_hits: 0, cost: 0, unknown_cost_requests: 0, errors: 0 };
    return bucket[key][sourceId];
  }

  function sortKeys(value) {
    if (Array.isArray(value)) return value.map(sortKeys);
    if (value && typeof value === 'object') {
      return Object.fromEntries(Object.keys(value).sort().map((k) => [k, sortKeys(value[k])]));
    }
    return value;
  }

  const requestHash = (request) => {
    const json = JSON.stringify(sortKeys(request ?? {}));
    let h1 = 0xdeadbeef, h2 = 0x41c6ce57; // FNV-1a style 32-bit x2 (no crypto dep in the browser bundle)
    for (let i = 0; i < json.length; i++) {
      const ch = json.charCodeAt(i);
      h1 = Math.imul(h1 ^ ch, 2654435761);
      h2 = Math.imul(h2 ^ ch, 1597334677);
    }
    return ((h1 >>> 0).toString(16).padStart(8, '0') + (h2 >>> 0).toString(16).padStart(8, '0'));
  };

  const normalizeDomain = (d) => String(d || '').toLowerCase().trim().replace(/^https?:\/\//, '').replace(/^www\./, '').split('/')[0];

  function decision(sourceId, runId, status, billable, reason, extra = {}) {
    return { source_id: sourceId, run_id: runId, status, billable, reason, cache_status: 'miss', at: now(), ...extra };
  }

  function authorize(sourceId, runId, request = {}, options = {}) {
    const cfg = byId[sourceId];
    if (!cfg) return decision(sourceId, runId, 'unknown_source', false, 'No such source_id in the registry.');
    if (!cfg.enabled_status) {
      if (KEY_GATED_AUTH.includes(cfg.authentication_type)) {
        return decision(sourceId, runId, 'needs_key', false, 'Source needs a key/credential in backend/.env; none is configured.');
      }
      return decision(sourceId, runId, 'not_configured', false, 'No provider is wired for this source.');
    }
    const disabled = options.disabled_sources ?? [];
    if (disabled.includes(sourceId)) return decision(sourceId, runId, 'source_disabled', false, 'Source toggled off for this run.');
    const mode = options.mode ?? MODE_FREE_FIRST;
    if (!modeSources(mode, registry, disabled).includes(sourceId)) {
      return decision(sourceId, runId, 'mode_excluded', false, `Source is not in mode ${mode}.`);
    }
    if (isPaidSource(cfg) && monthlyCap > 0 && spendThisMonth() >= monthlyCap) {
      return decision(sourceId, runId, 'budget_exceeded', false, 'Monthly spending cap reached; paid sources are disabled.');
    }
    const remaining = quotaRemainingFor(sourceId);
    if ((remaining.daily !== null && remaining.daily <= 0) || (remaining.monthly !== null && remaining.monthly <= 0)) {
      return decision(sourceId, runId, 'quota_exceeded', false, 'Registry quota exhausted for this source.', { quota_remaining: remaining });
    }
    const interval = minIntervalSeconds(cfg);
    const lastAt = usage.lastCallAt[sourceId];
    if (interval > 0 && lastAt != null) {
      const elapsed = now() - lastAt;
      if (elapsed < interval) {
        return decision(sourceId, runId, 'rate_limited', false, `Called too soon; retry after ${Math.ceil(interval - elapsed)}s.`, { retry_after: Math.ceil(interval - elapsed) });
      }
    }
    if (options.data_type != null && options.retrieved_at != null) {
      if (isFresh(options.data_type, options.retrieved_at, options.freshness_context ?? {}, now())) {
        return decision(sourceId, runId, 'fresh_skip', false, 'Cached data is within the freshness policy; fetch skipped.');
      }
    }
    const hash = requestHash(request);
    const cacheKey = `${sourceId}:${hash}`;
    const cached = usage.cache.get(cacheKey);
    if (cached) {
      return decision(sourceId, runId, 'hit', false, 'Cached response returned; no billable call.', {
        cache_status: 'hit', cache_key: cacheKey, cached_data: cached.data, cached_at: cached.retrieved_at,
      });
    }
    const domain = options.domain ? normalizeDomain(options.domain) : null;
    if (domain) {
      const seen = usage.runs[runId]?.domains?.[domain]?.[sourceId];
      if (seen) {
        return decision(sourceId, runId, 'dedup', false, 'Domain already fetched for this source in this run; no second billable call.', {
          cache_status: 'dedup', original_request_hash: seen.request_hash,
        });
      }
    }
    if (options.field_mask != null) recordFieldMask(sourceId, options.field_mask);
    return decision(sourceId, runId, 'ok', true, 'Authorized.', {
      cache_status: 'miss', cache_key: cacheKey, request_hash: hash, quota_remaining: remaining,
    });
  }

  function recordCall(sourceId, runId, dec, meta = {}) {
    const t = now();
    const day = dayKey(t), month = monthKey(t);
    for (const [bucket, key] of [[usage.daily, day], [usage.monthly, month]]) {
      const c = countersFor(bucket, key, sourceId);
      c.requests += 1;
      if (dec.status === 'hit') c.cache_hits += 1;
      if (dec.billable) {
        c.billable_requests += 1;
        let cost = meta.cost ?? costPerRequest[sourceId] ?? null;
        if (cost == null) {
          if (isFreeSource(byId[sourceId])) cost = 0;
          else c.unknown_cost_requests += 1;
        }
        if (cost != null) c.cost = Math.round((c.cost + cost) * 1e6) / 1e6;
      }
      if (meta.success === false) c.errors += 1;
    }
    usage.lastCallAt[sourceId] = t;
    if (meta.business_key) {
      usage.businesses[month] = usage.businesses[month] || [];
      if (!usage.businesses[month].includes(meta.business_key)) usage.businesses[month].push(meta.business_key);
      usage.lastRetrievedAt[`${sourceId}|${meta.business_key}`] = t;
    }
    if (meta.domain) {
      const domain = normalizeDomain(meta.domain);
      usage.runs[runId] = usage.runs[runId] || { domains: {} };
      usage.runs[runId].domains[domain] = usage.runs[runId].domains[domain] || {};
      usage.runs[runId].domains[domain][sourceId] = { request_hash: dec.request_hash ?? requestHash(meta.request ?? {}), at: t };
    }
    if (meta.response != null && dec.cache_key) {
      if (usage.cache.size >= MAX_CACHE_ENTRIES) usage.cache.delete(usage.cache.keys().next().value);
      usage.cache.set(dec.cache_key, { source_id: sourceId, request_hash: dec.request_hash ?? '', retrieved_at: t, data: meta.response });
    }
  }

  function recordFieldMask(sourceId, mask) {
    usage.fieldMasks[sourceId] = Array.isArray(mask) ? [...mask] : [mask];
  }

  function lastRetrievedAt(sourceId, businessKey = null) {
    if (businessKey != null) return usage.lastRetrievedAt[`${sourceId}|${businessKey}`] ?? null;
    return usage.lastCallAt[sourceId] ?? null;
  }

  function quotaRemainingFor(sourceId) {
    const t = now();
    return quotaRemaining(byId[sourceId], usage.monthly[monthKey(t)]?.[sourceId], usage.daily[dayKey(t)]?.[sourceId]);
  }

  function spendThisMonth() {
    return monthlySpend(usage.monthly[monthKey(now())] ?? {});
  }

  function checkAlerts() {
    if (!monthlyCap || monthlyCap <= 0) return [];
    const month = monthKey(now());
    const spend = spendThisMonth();
    const already = (usage.alerts || []).filter((a) => a.month === month).map((a) => a.threshold);
    const fired = budgetAlerts(spend, monthlyCap, already).map((threshold) => ({ month, threshold, spend, cap: monthlyCap, at: now() }));
    usage.alerts.push(...fired);
    return fired;
  }

  /** Measured cost report — from recorded usage only (same shape as PHP costReport()). */
  function costReport() {
    const month = monthKey(now());
    const monthUsage = usage.monthly[month] ?? {};
    const dayUsage = usage.daily[dayKey(now())] ?? {};
    const providers = {};
    let totalRequests = 0, totalBillable = 0, totalHits = 0, unknownCost = 0;
    for (const [sourceId, c] of Object.entries(monthUsage)) {
      totalRequests += c.requests; totalBillable += c.billable_requests; totalHits += c.cache_hits; unknownCost += c.unknown_cost_requests;
      providers[sourceId] = {
        requests_per_analysis: c.billable_requests,
        monthly_usage: c.billable_requests,
        daily_usage: dayUsage[sourceId]?.billable_requests ?? 0,
        cost_per_request: costPerRequest[sourceId] ?? (isFreeSource(byId[sourceId]) ? 0 : null),
        measured_cost: Math.round(c.cost * 1e6) / 1e6,
        unknown_cost_requests: c.unknown_cost_requests,
        cache_hits: c.cache_hits,
        cache_hit_rate: c.requests > 0 ? Math.round((c.cache_hits / c.requests) * 10000) / 10000 : null,
        quota_remaining: quotaRemaining(byId[sourceId], c, dayUsage[sourceId]),
        provider_errors: c.errors,
        cost_model: byId[sourceId]?.cost_model ?? 'unknown',
      };
    }
    const businesses = (usage.businesses[month] ?? []).length;
    const measured = spendThisMonth();
    return {
      month,
      measured_cost_total: measured,
      unknown_cost_requests: unknownCost,
      total_requests: totalRequests,
      billable_requests: totalBillable,
      cache_hits: totalHits,
      cache_hit_rate: totalRequests > 0 ? Math.round((totalHits / totalRequests) * 10000) / 10000 : null,
      businesses_analysed: businesses,
      cost_per_business: businesses > 0 && measured > 0 ? Math.round((measured / businesses) * 1e6) / 1e6 : null,
      providers,
      alerts: (usage.alerts || []).filter((a) => a.month === month),
    };
  }

  return {
    authorize, recordCall, recordFieldMask, lastRetrievedAt,
    quotaRemaining: quotaRemainingFor, monthlySpend: spendThisMonth,
    checkAlerts, costReport, modeSources: (mode, disabled) => modeSources(mode, registry, disabled),
    budgetStatus: () => budgetStatus(spendThisMonth(), monthlyCap),
    cacheHitRate: () => cacheHitRate(usage.monthly[monthKey(now())] ?? {}),
    shouldRefresh: (dataType, retrievedAt, context) => !isFresh(dataType, retrievedAt, context ?? {}, now()),
    setNow, usage,
  };
}
