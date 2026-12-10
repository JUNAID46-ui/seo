// Acquisition engine — JS mirror of
// backend/app/Support/Acquisition/{SourceRegistry,IdentityResolver,
// CompetitorDiscovery}.php and the adapter contract in
// backend/app/Support/Acquisition/Adapters/AdapterInterface.php.
//
// Same semantics, same weights, same registry snapshot. The registry below
// is a snapshot of backend/resources/data/sources.json (11 sources);
// test-acquisition-sources.mjs asserts it stays identical to that file.
//
// Deterministic: no LLM, no network, no API key. Pure functions so Node
// tests can run them. The PHP adapters do the real HTTP; this file mirrors
// the decision logic (statuses, scoring, quotas, evidence types) only.
//
// Spec: ~/workspace/paperform/acquisition-spec.md (sections 1-23).

export const SOURCES = [
  {
    "attribution_requirements": "Google Maps Platform Terms: show 'Powered by Google' attribution wherever Places content is displayed; do not cache Places data.",
    "authentication_type": "api_key",
    "base_url": "https://places.googleapis.com/v1",
    "cost_model": "pay_per_use_free_tier",
    "daily_quota": 100,
    "enabled_status": false,
    "fallback_sources": [
      "company_registry",
      "social_discovery"
    ],
    "licensing_constraints": "Google Maps Platform Terms of Service. No resale of raw Places data; no Google search-result scraping — official API only. Explicit FieldMask on every request; no wildcard fields in production. Discovery (Text Search) and enrichment (Place Details) are separate calls.",
    "monthly_quota": 3000,
    "priority": 1,
    "provider": "Google",
    "rate_limit": "Deployment cap: 10 requests/second. Google bills Places API (New) per 1,000 requests; no published free daily cap — daily/monthly quotas below are our own caps.",
    "reliability_score": 0.95,
    "retention_policy": "Do not retain Places API data for more than 30 days (Google Maps Platform Terms); do NOT treat Places data as an unrestricted permanent database. Adapter cache is per-run only and is never persisted.",
    "source_id": "google_places",
    "source_name": "Google Places API (New)",
    "source_type": "api",
    "supported_data_types": [
      "business_identity",
      "address",
      "phone",
      "rating",
      "reviews_count",
      "website",
      "opening_hours"
    ],
    "supported_regions": [
      "global"
    ]
  },
  {
    "attribution_requirements": "Data: SEC EDGAR (U.S. government public filings).",
    "authentication_type": "none",
    "base_url": "https://data.sec.gov",
    "cost_model": "free",
    "daily_quota": 10000,
    "enabled_status": true,
    "fallback_sources": [
      "google_places"
    ],
    "licensing_constraints": "SEC EDGAR: public domain (U.S. federal government work). OpenCorporates: per OpenCorporates API terms/licensing — free tier requires an API token, data carries attribution requirements (see https://api.opencorporates.com/documentation); a company missing from a registry is reported as 'not found in this registry', never invented. Registered address is kept separate from operating location.",
    "monthly_quota": 300000,
    "priority": 2,
    "provider": "U.S. Securities and Exchange Commission (SEC) + OpenCorporates",
    "rate_limit": "10 requests/second (SEC fair-access policy); a declared User-Agent header is required.",
    "reliability_score": 0.98,
    "retention_policy": "Public filings may be retained indefinitely; re-fetch for freshness on each run.",
    "source_id": "company_registry",
    "source_name": "SEC EDGAR Company Registry",
    "source_type": "api",
    "supported_data_types": [
      "legal_name",
      "registration_number",
      "jurisdiction",
      "registration_status",
      "incorporation_date",
      "registered_address",
      "filings"
    ],
    "supported_regions": [
      "US"
    ]
  },
  {
    "attribution_requirements": "RDAP data: per the authoritative RDAP server's terms; DNS data is public infrastructure data.",
    "authentication_type": "none",
    "base_url": "https://rdap.org",
    "cost_model": "free",
    "daily_quota": 1000,
    "enabled_status": true,
    "fallback_sources": [
      "website_crawler"
    ],
    "licensing_constraints": "RDAP is preferred over legacy WHOIS — no WHOIS scraping is implemented. DNS/hosting is NOT proof of company ownership.",
    "monthly_quota": 30000,
    "priority": 3,
    "provider": "RDAP (rdap.org) + public DNS + TLS",
    "rate_limit": "Deployment cap: 10 requests/second. RDAP and DNS lookups are free with no key.",
    "reliability_score": 0.85,
    "retention_policy": "DNS records cached per TTL; registration data re-fetched per run.",
    "source_id": "domain_dns",
    "source_name": "Domain + DNS Intelligence (RDAP/DNS/TLS)",
    "source_type": "api",
    "supported_data_types": [
      "domain_registration",
      "dns_records",
      "tls_certificate",
      "http_headers",
      "redirect_chain"
    ],
    "supported_regions": [
      "global"
    ]
  },
  {
    "attribution_requirements": "Crawl data comes from the business's own public website, fetched with permission.",
    "authentication_type": "none_local_service",
    "base_url": "http://localhost:8000",
    "cost_model": "free_self_hosted",
    "daily_quota": 1000,
    "enabled_status": true,
    "fallback_sources": [
      "social_discovery",
      "common_crawl"
    ],
    "licensing_constraints": "Crawl only sites the business owns or has the owner's permission to audit (confirm_permission: true is always sent). Unreachable service returns a clearly-flagged fallback, never live data.",
    "monthly_quota": 30000,
    "priority": 4,
    "provider": "Website Analysis Tool (self-hosted FastAPI service)",
    "rate_limit": "Deployment cap: 1 concurrent crawl (Celery worker default). Every crawl sends confirm_permission: true.",
    "reliability_score": 0.9,
    "retention_policy": "Crawl results retained per run; delete on business request.",
    "source_id": "website_crawler",
    "source_name": "Website Analysis Tool (local crawler service)",
    "source_type": "service",
    "supported_data_types": [
      "website_structure",
      "seo",
      "technical",
      "issues",
      "root_causes",
      "performance"
    ],
    "supported_regions": [
      "global"
    ]
  },
  {
    "attribution_requirements": "Data: PageSpeed Insights / Chrome UX Report (Google).",
    "authentication_type": "api_key",
    "base_url": "https://www.googleapis.com/pagespeedonline/v5",
    "cost_model": "free",
    "daily_quota": 25000,
    "enabled_status": false,
    "fallback_sources": [
      "website_crawler"
    ],
    "licensing_constraints": "Google APIs Terms of Service; CrUX data under CC BY 4.0. Lab-only data counts as Likely confidence, never Confirmed.",
    "monthly_quota": 750000,
    "priority": 5,
    "provider": "Google",
    "rate_limit": "25,000 requests/day (Google published free quota for the PageSpeed Insights API).",
    "reliability_score": 0.95,
    "retention_policy": "CrUX field data covers a rolling 28-day window; lab data may be cached per run.",
    "source_id": "pagespeed",
    "source_name": "PageSpeed Insights API",
    "source_type": "api",
    "supported_data_types": [
      "performance",
      "crux_field_data",
      "lighthouse_lab"
    ],
    "supported_regions": [
      "global"
    ]
  },
  {
    "attribution_requirements": "Data: Google Search Console — first-party data, authorized properties only.",
    "authentication_type": "oauth2_service_account",
    "base_url": "https://www.googleapis.com/webmasters/v3",
    "cost_model": "free",
    "daily_quota": 10000,
    "enabled_status": false,
    "fallback_sources": [
      "bing_webmaster",
      "website_crawler"
    ],
    "licensing_constraints": "Google Search Console API Terms. FIRST-PARTY ONLY: query a property only when the business authorized it (explicit $authorized flag); unauthorized calls return 'failed / not authorized', never data. When authorization is unavailable the adapter marks the data NOT_AVAILABLE and never estimates clicks/impressions.",
    "monthly_quota": 300000,
    "priority": 6,
    "provider": "Google",
    "rate_limit": "1,200 queries/minute per project (Google published quota for the Search Console API).",
    "reliability_score": 0.98,
    "retention_policy": "First-party data: retain only while the business authorization is active; delete on revocation.",
    "source_id": "search_console",
    "source_name": "Google Search Console API",
    "source_type": "api",
    "supported_data_types": [
      "search_queries",
      "clicks",
      "impressions",
      "ctr",
      "position"
    ],
    "supported_regions": [
      "global"
    ]
  },
  {
    "attribution_requirements": "Data: Bing Webmaster Tools.",
    "authentication_type": "api_key",
    "base_url": "https://ssl.bing.com/webmaster/api.svc/json",
    "cost_model": "free",
    "daily_quota": 1000,
    "enabled_status": false,
    "fallback_sources": [
      "search_console"
    ],
    "licensing_constraints": "Bing Webmaster API Terms of Use. First-party data: query only sites the business has verified in Bing Webmaster Tools. Current REST API only — no legacy SOAP/POX. All Bing metrics are labelled Bing-specific and are never merged with Google metrics without identifying the engine.",
    "monthly_quota": 30000,
    "priority": 7,
    "provider": "Microsoft Bing",
    "rate_limit": "Deployment cap: 10 requests/second. Microsoft publishes no hard free daily cap for this API — daily/monthly quotas below are our own caps.",
    "reliability_score": 0.9,
    "retention_policy": "Cache up to 30 days; re-fetch per run.",
    "source_id": "bing_webmaster",
    "source_name": "Bing Webmaster API",
    "source_type": "api",
    "supported_data_types": [
      "site_stats",
      "url_traffic",
      "crawl_stats"
    ],
    "supported_regions": [
      "global"
    ]
  },
  {
    "attribution_requirements": "Data: DataForSEO.",
    "authentication_type": "basic_auth",
    "base_url": "https://api.dataforseo.com/v3",
    "cost_model": "pay_as_you_go",
    "daily_quota": 100,
    "enabled_status": false,
    "fallback_sources": [
      "common_crawl",
      "website_crawler"
    ],
    "licensing_constraints": "DataForSEO Terms of Service. SERP data is licensed for the customer's own reporting only; do not resell raw SERP data. Every metric stores provider + methodology + evidence type (observed_serp vs provider_estimated vs first_party_gsc). Estimated metrics are never presented as actual website performance. No unauthorized SERP scraping.",
    "monthly_quota": 3000,
    "priority": 8,
    "provider": "DataForSEO",
    "rate_limit": "Provider default rate limits apply per endpoint (see DataForSEO docs); deployment cap 100 requests/minute. No free tier — every call is billed.",
    "reliability_score": 0.9,
    "retention_policy": "Cache SERP data up to 30 days; re-fetch per run.",
    "source_id": "dataforseo",
    "source_name": "DataForSEO Labs / SERP / Keywords",
    "source_type": "api",
    "supported_data_types": [
      "serp_results",
      "keyword_data",
      "competitor_domains",
      "search_volume",
      "keyword_difficulty",
      "cpc",
      "competition",
      "serp_features"
    ],
    "supported_regions": [
      "global"
    ]
  },
  {
    "attribution_requirements": "Data: Common Crawl (CC index).",
    "authentication_type": "none",
    "base_url": "https://index.commoncrawl.org",
    "cost_model": "free",
    "daily_quota": 1000,
    "enabled_status": true,
    "fallback_sources": [
      "website_crawler"
    ],
    "licensing_constraints": "Common Crawl Terms of Use. Historical captures may be stale — always carry the capture timestamp as provenance. Historical snapshots are marked historical with collection id + capture timestamp and are never proof of current status. Used only when it materially improves the analysis (adapter takes a $needed flag).",
    "monthly_quota": 30000,
    "priority": 9,
    "provider": "Common Crawl Foundation",
    "rate_limit": "Deployment cap: 10 requests/second. The index API is free with no key; be polite and keep request volume low.",
    "reliability_score": 0.85,
    "retention_policy": "Capture metadata may be cached; archived page content per Common Crawl terms.",
    "source_id": "common_crawl",
    "source_name": "Common Crawl Index API",
    "source_type": "api",
    "supported_data_types": [
      "historical_captures",
      "archived_pages"
    ],
    "supported_regions": [
      "global"
    ]
  },
  {
    "attribution_requirements": "Links only — profile content remains on the social platform; link out to the platform.",
    "authentication_type": "none",
    "base_url": "n/a — target is the business's own homepage (URL varies per business)",
    "cost_model": "free",
    "daily_quota": 1000,
    "enabled_status": true,
    "fallback_sources": [
      "google_places"
    ],
    "licensing_constraints": "No social-platform scraping, no private-profile access, no auth bypass, no browser automation to evade limits. Platforms: Facebook, Instagram, LinkedIn, YouTube, TikTok, X. Only permitted public info (URL, public name/description/category, website link, follower count only if officially accessible).",
    "monthly_quota": 30000,
    "priority": 10,
    "provider": "Official website + Wikipedia (public pages)",
    "rate_limit": "Deployment cap: 10 requests/second (homepage fetches only).",
    "reliability_score": 0.8,
    "retention_policy": "Link lists may be cached per run; re-check on each run.",
    "source_id": "social_discovery",
    "source_name": "Social Profile Discovery (official website + Wikipedia links)",
    "source_type": "api",
    "supported_data_types": [
      "social_profiles"
    ],
    "supported_regions": [
      "global"
    ]
  },
  {
    "attribution_requirements": "Reviews come from the configured provider's terms (none wired).",
    "authentication_type": "api_key",
    "base_url": "n/a — no review provider is wired",
    "cost_model": "not_configured",
    "daily_quota": 0,
    "enabled_status": false,
    "fallback_sources": [
      "google_places"
    ],
    "licensing_constraints": "Integrations: authorized Google Business Profile access, approved review platform APIs, permitted directory APIs, user-provided review exports, licensed providers. Do NOT assume GBP gives unrestricted review access. Do NOT permanently store third-party review text unless the source terms allow it — otherwise aggregates only + the retention rule applied. Every record keeps rating source + retrieval date.",
    "monthly_quota": 0,
    "priority": 11,
    "provider": "None wired yet",
    "rate_limit": "No provider wired — no calls are made.",
    "reliability_score": 0.5,
    "retention_policy": "No review data is stored until a provider is wired.",
    "source_id": "review_sources",
    "source_name": "Review Sources (no provider wired yet)",
    "source_type": "api",
    "supported_data_types": [
      "reviews",
      "ratings",
      "aggregate_rating",
      "review_count"
    ],
    "supported_regions": [
      "global"
    ]
  }
];

export const REGISTRY_FIELDS = [
  'source_id', 'source_name', 'source_type', 'provider', 'base_url',
  'authentication_type', 'supported_data_types', 'supported_regions',
  'cost_model', 'rate_limit', 'daily_quota', 'monthly_quota',
  'attribution_requirements', 'retention_policy', 'licensing_constraints',
  'reliability_score', 'enabled_status', 'priority', 'fallback_sources',
];

export const ADAPTER_IDS = [
  'google_places', 'pagespeed', 'search_console', 'bing_webmaster',
  'dataforseo', 'company_registry', 'website_crawler', 'common_crawl',
  'social_discovery', 'review_sources', 'domain_dns',
];

export const ADAPTER_ENV_VARS = {
  google_places: ['GOOGLE_API_KEY'],
  pagespeed: ['PSI_API_KEY'],
  search_console: ['GSC_SERVICE_ACCOUNT', 'GSC_ACCESS_TOKEN'],
  bing_webmaster: ['BING_API_KEY'],
  dataforseo: ['DATAFORSEO_LOGIN', 'DATAFORSEO_PASSWORD'],
  company_registry: ['OPENCORPORATES_API_TOKEN'],
  website_crawler: ['WAT_API_URL'],
  common_crawl: [],
  social_discovery: [],
  review_sources: ['GOOGLE_API_KEY'],
  domain_dns: [],
};

// ---------------------------------------------------------------- registry
export function validateRegistry(sources) {
  const errors = [];
  const ids = new Set();
  for (const [i, e] of (sources ?? []).entries()) {
    const label = e.source_id ?? `entry #${i}`;
    for (const f of REGISTRY_FIELDS) {
      if (!(f in e)) errors.push(`${label}: missing field '${f}'`);
    }
    if (e.source_id) {
      if (ids.has(e.source_id)) errors.push(`${label}: duplicate source_id`);
      ids.add(e.source_id);
    }
    for (const q of ['daily_quota', 'monthly_quota']) {
      if (q in e && (!Number.isInteger(e[q]) || e[q] < 0)) errors.push(`${label}: '${q}' must be a non-negative integer`);
    }
    if ('reliability_score' in e && (typeof e.reliability_score !== 'number' || e.reliability_score < 0 || e.reliability_score > 1)) {
      errors.push(`${label}: 'reliability_score' must be 0..1`);
    }
    if ('priority' in e && !Number.isInteger(e.priority)) errors.push(`${label}: 'priority' must be an integer`);
  }
  for (const e of sources ?? []) {
    for (const fb of e.fallback_sources ?? []) {
      if (!ids.has(fb)) errors.push(`${e.source_id ?? '?'}: fallback_sources entry '${fb}' is not a registered source_id`);
    }
  }
  return errors;
}

export function getSource(sources, sourceId) {
  return (sources ?? []).find((e) => e.source_id === sourceId) ?? null;
}

export function enabledSources(sources) {
  return [...(sources ?? [])].filter((e) => e.enabled_status === true)
    .sort((a, b) => a.priority - b.priority);
}

// ---------------------------------------------------------------- quotas (Section 18)
export function quotaRemaining(entry, usedToday, usedThisMonth) {
  return {
    daily: Math.max(0, entry.daily_quota - usedToday),
    monthly: Math.max(0, entry.monthly_quota - usedThisMonth),
    daily_used: usedToday,
    monthly_used: usedThisMonth,
  };
}

export function isOverQuota(entry, usedToday, usedThisMonth) {
  const r = quotaRemaining(entry, usedToday, usedThisMonth);
  return r.daily <= 0 || r.monthly <= 0;
}

// ---------------------------------------------------------------- common response (Section 2)
export const RESPONSE_STATUSES = ['ok', 'partial', 'failed', 'needs_key', 'skipped'];
// NOTE: 'skipped' is an extension of the original four-status contract,
// required by spec Section 14 (Common Crawl when historical data is not
// needed). See backend/app/Support/Acquisition/README.md.
export function commonResponse(sourceId, status, data = {}, evidence = [], errors = [], quotaUsed = 0) {
  return {
    status, source_id: sourceId, fetched_at: new Date().toISOString(),
    data, evidence, errors, quota_used: quotaUsed,
  };
}

export function needsKeyResponse(sourceId, envVar, note = '') {
  return commonResponse(sourceId, 'needs_key', [], [], [
    `No API key configured: set ${envVar} in backend/.env. No data was fetched and nothing was fabricated.${note ? ` ${note}` : ''}`,
  ], 0);
}

export function validateCommonResponse(resp, { allowSkipped = true } = {}) {
  const errors = [];
  if (!resp || typeof resp !== 'object') return ['response is not an object'];
  const allowed = allowSkipped ? RESPONSE_STATUSES : RESPONSE_STATUSES.filter((s) => s !== 'skipped');
  if (!allowed.includes(resp.status)) errors.push(`status '${resp.status}' is not one of ${allowed.join('|')}`);
  for (const f of ['source_id', 'fetched_at', 'data', 'evidence', 'errors', 'quota_used']) {
    if (!(f in resp)) errors.push(`missing field '${f}'`);
  }
  if (!Array.isArray(resp.evidence)) errors.push("'evidence' must be a list");
  if (!Array.isArray(resp.errors)) errors.push("'errors' must be a list");
  if (!Number.isInteger(resp.quota_used) || resp.quota_used < 0) errors.push("'quota_used' must be a non-negative integer");
  for (const ev of resp.evidence ?? []) {
    for (const f of ['fact', 'value', 'confidence']) {
      if (!(f in ev)) errors.push(`evidence entry missing '${f}'`);
    }
    if (typeof ev.confidence === 'number' && (ev.confidence < 0 || ev.confidence > 1)) errors.push('evidence confidence must be 0..1');
  }
  return errors;
}

// Adapter status decision table (mirrors the PHP adapters' first branch).
export function decideAdapterStatus({ hasKey, httpOk, isFallback, needed = true }) {
  if (!hasKey) return 'needs_key';
  if (!needed) return 'skipped';
  if (isFallback) return 'partial';
  return httpOk ? 'ok' : 'failed';
}

// ---------------------------------------------------------------- normalization (Section 15)
export const ENTITY_TYPES = ['business', 'website', 'service', 'product', 'review', 'keyword', 'competitor', 'social_profile'];

export function normalizeFact(field, value, sourceId, confidence) {
  return {
    field, value: Array.isArray(value) ? value.join(', ') : String(value),
    source_id: sourceId, fetched_at: new Date().toISOString(),
    confidence: Math.max(0, Math.min(1, confidence)),
  };
}

export function normalizedEntity(type, fields, facts) {
  if (!ENTITY_TYPES.includes(type)) throw new Error(`unknown entity type '${type}'`);
  return { type, fields, facts };
}

// Quality statuses (Section 16) — reliability, claim confidence and
// completeness stay separate measurements.
export const QUALITY_STATUSES = ['VERIFIED', 'PARTIALLY_VERIFIED', 'UNVERIFIED', 'CONFLICTING', 'STALE', 'REJECTED', 'NOT_AVAILABLE'];

// ---------------------------------------------------------------- identity (Section 3)
export const IDENTITY_THRESHOLD = 0.80;
export const IDENTITY_WEIGHTS = {
  exact_name: 0.30,
  domain_contains_name: 0.20,
  location: 0.15,
  phone: 0.10,
  address: 0.10,
  website_title: 0.10,
  multi_source: 0.05,
};

export function scoreIdentity(signals) {
  let score = 0;
  for (const [key, weight] of Object.entries(IDENTITY_WEIGHTS)) {
    if (signals[key]) score += weight;
  }
  return Math.round(Math.min(1, score) * 10000) / 10000;
}

export function identityNeedsConfirmation(score, threshold = IDENTITY_THRESHOLD) {
  return score < threshold;
}

// ---------------------------------------------------------------- Places (Section 5)
export const PLACES_DISCOVERY_FIELD_MASK = 'places.id,places.displayName,places.formattedAddress,places.primaryType,places.businessStatus,places.location';
export const PLACES_ENRICHMENT_FIELD_MASK = 'id,displayName,formattedAddress,internationalPhoneNumber,websiteUri,rating,userRatingCount,regularOpeningHours,primaryType,businessStatus,location,googleMapsUri';
export const PLACES_SKU_PRICES_PER_1000 = { text_search: 32.0, place_details: 17.0 };

export function validatePlacesFieldMask(mask) {
  const errors = [];
  if (typeof mask !== 'string' || mask.trim() === '') errors.push('FieldMask must be a non-empty string');
  if (mask.includes('*')) errors.push('FieldMask must not contain a wildcard (*)');
  if (mask.split(',').some((f) => f.trim() === '')) errors.push('FieldMask has an empty field entry');
  return errors;
}

/** Per-call Places usage block (Section 5). cost = calls x published list price / 1000. */
export function placesUsage(calls) {
  // calls: [{sku: 'text_search'|'place_details', status: number, cache: 'hit'|'miss'}]
  let cost = 0;
  const skuCategory = [];
  const responseStatus = [];
  const cacheStatus = [];
  for (const c of calls) {
    cost += (PLACES_SKU_PRICES_PER_1000[c.sku] ?? 0) / 1000;
    skuCategory.push(c.sku);
    responseStatus.push(c.status);
    cacheStatus.push(c.cache);
  }
  return {
    requests: calls.length,
    sku_category: skuCategory,
    cost_estimate_usd: Math.round(cost * 10000) / 10000,
    quota_consumed: calls.length,
    response_status: responseStatus,
    cache_status: cacheStatus,
  };
}

// ---------------------------------------------------------------- Domain + DNS (Section 7)
export const DNS_RECORD_TYPES = ['A', 'AAAA', 'CNAME', 'MX', 'TXT', 'NS'];
export const RDAP_PREFERRED = true; // RDAP over legacy WHOIS; no WHOIS scraping.
export const DNS_OWNERSHIP_NOTE = 'DNS/hosting is NOT proof of company ownership.';

export function validateDomainDns(data) {
  const errors = [];
  for (const f of ['domain', 'registrar', 'registration_date', 'expiry_date', 'nameservers', 'dns', 'tls', 'http', 'canonical_host', 'redirect_destination', 'ownership_note']) {
    if (!(f in data)) errors.push(`domain_dns data missing '${f}'`);
  }
  for (const t of DNS_RECORD_TYPES) {
    if (!data.dns || !(t in data.dns)) errors.push(`domain_dns data.dns missing '${t}'`);
  }
  if (data.ownership_note !== DNS_OWNERSHIP_NOTE) errors.push('domain_dns data must carry the ownership note');
  return errors;
}

// ---------------------------------------------------------------- SERP + keywords (Section 10)
export const SERP_EVIDENCE_TYPES = ['observed_serp', 'provider_estimated', 'first_party_gsc'];

export function tagSerpMetric(name, value, provider, methodology, evidenceType) {
  if (!SERP_EVIDENCE_TYPES.includes(evidenceType)) throw new Error(`unknown evidence type '${evidenceType}'`);
  return {
    name, value, provider, methodology,
    evidence_type: evidenceType, retrieved_at: new Date().toISOString(),
  };
}

/**
 * Validate a SERP payload: the three evidence types must stay separate, and
 * first-party GSC metrics may only come from SearchConsoleAdapter — a
 * DataForSEO payload must never carry first_party_gsc values.
 */
export function validateSerpPayload(payload, sourceId) {
  const errors = [];
  const estimated = payload.provider_estimated_metrics ?? {};
  for (const m of Object.values(estimated)) {
    if (m && typeof m === 'object' && m.evidence_type && m.evidence_type !== 'provider_estimated') {
      errors.push(`estimated metric '${m.name}' has wrong evidence_type '${m.evidence_type}'`);
    }
    if (m && typeof m === 'object' && (m.provider !== 'dataforseo' || !m.methodology)) {
      errors.push(`estimated metric '${m.name}' must carry provider + methodology`);
    }
  }
  if (sourceId === 'dataforseo' && payload.first_party_gsc_metrics !== null && payload.first_party_gsc_metrics !== undefined) {
    errors.push('DataForSEO payload must not carry first_party_gsc metrics');
  }
  for (const r of payload.observed_serp_results ?? []) {
    if (r.evidence_type !== 'observed_serp') errors.push('observed SERP result has wrong evidence_type');
  }
  return errors;
}

// ---------------------------------------------------------------- Competitors (Section 11)
export const COMPETITOR_WEIGHTS = {
  industry: 0.25, service_overlap: 0.30, location_overlap: 0.20,
  shared_keywords: 0.15, category: 0.10,
};
export const COMPETITOR_DIRECT_THRESHOLD = 0.60;
export const COMPETITOR_INDIRECT_THRESHOLD = 0.35;

function overlapRatio(a, b) {
  const norm = (list) => [...new Set((list ?? []).map((v) => String(v).trim().toLowerCase()).filter(Boolean))];
  const A = norm(a);
  const B = norm(b);
  if (A.length === 0 || B.length === 0) return 0;
  const inter = A.filter((v) => B.includes(v)).length;
  return inter / new Set([...A, ...B]).size;
}

function locationOverlap(a, b) {
  const A = String(a ?? '').trim().toLowerCase();
  const B = String(b ?? '').trim().toLowerCase();
  if (!A || !B) return 0;
  const cityA = A.split(',')[0].trim();
  const cityB = B.split(',')[0].trim();
  if (cityA && cityA === cityB) return 1;
  const tokensA = A.replace(/[^a-z0-9 ]/g, ' ').split(' ').filter(Boolean);
  const tokensB = B.replace(/[^a-z0-9 ]/g, ' ').split(' ').filter(Boolean);
  return tokensA.some((t) => tokensB.includes(t)) ? 0.5 : 0;
}

export function scoreCompetitorCandidate(business, candidate) {
  const signals = {
    industry: String(business.industry ?? '').trim().toLowerCase() && String(business.industry ?? '').trim().toLowerCase() === String(candidate.industry ?? '').trim().toLowerCase() ? 1 : 0,
    service_overlap: overlapRatio(business.services, candidate.services),
    location_overlap: locationOverlap(business.location, candidate.location),
    shared_keywords: overlapRatio(business.keywords, candidate.keywords),
    category: overlapRatio(business.categories, candidate.categories),
  };
  let confidence = 0;
  for (const [key, weight] of Object.entries(COMPETITOR_WEIGHTS)) confidence += weight * signals[key];
  confidence = Math.round(Math.min(1, confidence) * 10000) / 10000;
  const classification = classifyCompetitor(signals, confidence);
  return {
    name: candidate.name ?? null,
    domain: candidate.domain ?? null,
    industry: candidate.industry ?? null,
    service_overlap: Math.round(signals.service_overlap * 10000) / 10000,
    location_overlap: Math.round(signals.location_overlap * 10000) / 10000,
    shared_keywords: [...new Set((business.keywords ?? []).map((k) => String(k).toLowerCase()))]
      .filter((k) => (candidate.keywords ?? []).map((x) => String(x).toLowerCase()).includes(k)),
    discovery_source: candidate.discovery_source ?? 'unknown',
    evidence: candidate.evidence ?? [],
    signals: Object.fromEntries(Object.entries(signals).map(([k, v]) => [k, Math.round(v * 10000) / 10000])),
    competitor_confidence: confidence,
    classification,
    // Never inferred without valid data.
    traffic: null, revenue: null, conversions: null,
    crawl_allowed: null,
  };
}

export function classifyCompetitor(signals, confidence) {
  const service = signals.service_overlap ?? 0;
  const geo = signals.location_overlap ?? 0;
  const keywords = signals.shared_keywords ?? 0;
  const industry = signals.industry ?? 0;
  const category = signals.category ?? 0;
  if (service <= 0 && geo <= 0 && keywords <= 0 && industry <= 0 && category <= 0) return 'informational';
  if (confidence >= COMPETITOR_DIRECT_THRESHOLD && service > 0 && (geo > 0 || confidence >= 0.75)) return 'direct';
  if (confidence >= COMPETITOR_INDIRECT_THRESHOLD) return 'indirect';
  return 'informational';
}

export function discoverCompetitors(business, candidates) {
  const scored = (candidates ?? []).filter((c) => c && c.name).map((c) => scoreCompetitorCandidate(business, c))
    .sort((a, b) => b.competitor_confidence - a.competitor_confidence);
  const split = { direct: [], indirect: [], informational: [] };
  for (const c of scored) split[c.classification].push(c);
  return {
    status: 'ok', candidates: scored, ...split,
    counts: { direct: split.direct.length, indirect: split.indirect.length, informational: split.informational.length },
  };
}

// ---------------------------------------------------------------- Reviews (Section 13)
export const REVIEW_RETENTION_RULES = ['aggregates_only', 'full_text_retained_terms_allow'];

/**
 * Apply the review retention rule (Section 13). Default: aggregates only.
 * Full text is kept only when BOTH flags are true; the rule applied is
 * recorded on every record.
 */
export function applyReviewRetention(reviews, { retainFullText = false, termsAllowFullText = false } = {}) {
  const keepText = retainFullText === true && termsAllowFullText === true;
  const retentionRule = keepText ? 'full_text_retained_terms_allow' : 'aggregates_only';
  return (reviews ?? []).map((r) => ({
    source: r.source,
    url: r.url ?? r.review_url ?? null,
    identifier: r.id ?? r.identifier ?? null,
    rating: r.rating ?? null,
    date: r.date ?? r.review_date ?? null,
    text: keepText ? (r.text ?? null) : null,
    business_response: keepText ? (r.business_response ?? null) : null,
    retrieved_at: new Date().toISOString(),
    retention_rule: retentionRule,
  }));
}

// ---------------------------------------------------------------- Historical data (Section 14)
export function markHistorical(record, collectionId) {
  return {
    ...record,
    collection_id: collectionId,
    historical: true,
    is_current: false,
    note: 'Historical snapshot — not proof of current status.',
  };
}
