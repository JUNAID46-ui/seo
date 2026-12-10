// Multi-Source Data Acquisition Engine — frontend API client + pure
// shaping helpers (spec Sections 21 + 22). Mirror of
// backend/app/Http/Controllers/AcquisitionController.php — keep the two
// in sync (same 11 endpoints, same tenant rule, same response shapes).
//
// TENANT ISOLATION: every function takes an explicit tenantId and
// sends it as the X-Tenant-Id header. A call with no tenantId throws
// before any fetch happens — the component never requests another
// tenant's data, and the server 404s cross-tenant reads. This is the
// interim data-layer measure (no auth yet); see the controller.
// The frontend NEVER holds API keys and NEVER calls providers
// directly: all provider calls happen server-side.
//
// The pure helpers (filterRunsForTenant, dashboardAggregates,
// provenanceForFact, shapeIdentityConfirmation, ...) are tested in
// frontend/test-acquisition-api.mjs. The fetch functions are thin
// wrappers over the same endpoints and are NOT exercised by Node
// tests (no Laravel server runs here).

// import.meta.env exists under Vite; in plain Node (unit tests) it is
// undefined, so read it defensively (same pattern as lib/api.js).
const ENV_API_BASE = (typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.VITE_API_BASE_URL) || '';
export const API_BASE = (ENV_API_BASE || 'http://127.0.0.1:8000').replace(/\/$/, '');

export const IDENTITY_THRESHOLD = 0.8;

/** The 11 endpoints of spec Section 21 (+ confirm-identity, the resume). */
export const ACQUISITION_ENDPOINTS = [
  { method: 'POST', path: '/api/business-research' },
  { method: 'POST', path: '/api/business-identity/resolve' },
  { method: 'POST', path: '/api/data-acquisition' },
  { method: 'GET', path: '/api/data-acquisition/{id}' },
  { method: 'POST', path: '/api/data-acquisition/{id}/confirm-identity' },
  { method: 'GET', path: '/api/businesses/{id}/sources' },
  { method: 'GET', path: '/api/businesses/{id}/facts' },
  { method: 'GET', path: '/api/businesses/{id}/evidence' },
  { method: 'GET', path: '/api/businesses/{id}/data-completeness' },
  { method: 'GET', path: '/api/providers' },
  { method: 'GET', path: '/api/providers/usage' },
  { method: 'GET', path: '/api/graph/{analysis_id}' },
];

export const COST_MODES = ['FREE-FIRST', 'BALANCED', 'PREMIUM'];

export const RUN_NODE_STATES = ['PENDING', 'READY', 'RUNNING', 'COMPLETED', 'FAILED', 'RETRYING', 'BLOCKED', 'SKIPPED', 'CANCELLED', 'WAITING_FOR_APPROVAL'];

// ---------------------------------------------------------------------
// Tenant + request plumbing
// ---------------------------------------------------------------------

/** Throws before any fetch when no usable tenant id was supplied. */
export function requireTenantId(tenantId) {
  const t = typeof tenantId === 'string' ? tenantId.trim() : '';
  if (!t || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/.test(t)) {
    throw new Error('A tenant_id is required to call the acquisition API (X-Tenant-Id).');
  }
  return t;
}

export function tenantHeaders(tenantId) {
  return { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Tenant-Id': requireTenantId(tenantId) };
}

async function errorFrom(response) {
  const payload = await response.json().catch(() => ({}));
  if (response.status === 429) return new Error('Too many requests. Please wait a moment and try again.');
  if (response.status === 404) return new Error(payload.message || 'Not found (or not visible to this tenant).');
  const first = payload.errors ? Object.values(payload.errors).flat()[0] : null;
  return new Error(first || payload.message || `Request failed (${response.status}).`);
}

async function callApi(path, tenantId, { method = 'GET', body, signal } = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    method,
    headers: tenantHeaders(tenantId),
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal,
  });
  if (!response.ok) throw await errorFrom(response);
  return response.json();
}

// ---------------------------------------------------------------------
// API client — one function per endpoint (all tenant-scoped)
// ---------------------------------------------------------------------

/** POST /api/business-research — identity + plan preview, no adapters run. */
export function startBusinessResearch({ tenantId, company_name, business_name, location, website, industry, mode, signal } = {}) {
  return callApi('/api/business-research', tenantId, {
    method: 'POST',
    body: { company_name, business_name, location, website, industry, mode },
    signal,
  });
}

/** POST /api/business-identity/resolve — candidates + confidence. */
export function resolveBusinessIdentity({ tenantId, company_name, business_name, location, website, industry, phone, address, signal } = {}) {
  return callApi('/api/business-identity/resolve', tenantId, {
    method: 'POST',
    body: { company_name, business_name, location, website, industry, phone, address },
    signal,
  });
}

/** POST /api/data-acquisition — start a full run (synchronous server-side). */
export function startAcquisition({ tenantId, company_name, business_name, business_id, location, website, industry, country, mode, keywords, disabled_branches, authorized_search_console, authorized_bing, include_historical, place_id, social_urls, signal } = {}) {
  if (mode !== undefined && !COST_MODES.includes(mode)) throw new Error(`Unknown cost mode '${mode}'. Use FREE-FIRST, BALANCED or PREMIUM.`);
  return callApi('/api/data-acquisition', tenantId, {
    method: 'POST',
    body: { company_name, business_name, business_id, location, website, industry, country, mode, keywords, disabled_branches, authorized_search_console, authorized_bing, include_historical, place_id, social_urls },
    signal,
  });
}

/** GET /api/data-acquisition/{id} — run status with per-node states, log, completeness. */
export function fetchAcquisitionRun(runId, tenantId, signal) {
  return callApi(`/api/data-acquisition/${encodeURIComponent(runId)}`, tenantId, { signal });
}

/** POST /api/data-acquisition/{id}/confirm-identity — resume a pending_identity run. */
export function confirmAcquisitionIdentity(runId, tenantId, candidate) {
  if (!candidate || typeof candidate !== 'object') throw new Error('confirmAcquisitionIdentity needs a candidate identity object.');
  return callApi(`/api/data-acquisition/${encodeURIComponent(runId)}/confirm-identity`, tenantId, {
    method: 'POST',
    body: { candidate: shapeIdentityConfirmation(candidate).candidate },
  });
}

/** GET /api/businesses/{id}/sources */
export function fetchBusinessSources(businessId, tenantId, signal) {
  return callApi(`/api/businesses/${encodeURIComponent(businessId)}/sources`, tenantId, { signal });
}

/** GET /api/businesses/{id}/facts */
export function fetchBusinessFacts(businessId, tenantId, signal) {
  return callApi(`/api/businesses/${encodeURIComponent(businessId)}/facts`, tenantId, { signal });
}

/** GET /api/businesses/{id}/evidence */
export function fetchBusinessEvidence(businessId, tenantId, signal) {
  return callApi(`/api/businesses/${encodeURIComponent(businessId)}/evidence`, tenantId, { signal });
}

/** GET /api/businesses/{id}/data-completeness */
export function fetchBusinessCompleteness(businessId, tenantId, signal) {
  return callApi(`/api/businesses/${encodeURIComponent(businessId)}/data-completeness`, tenantId, { signal });
}

/** GET /api/providers — Source Registry list. */
export function fetchProviders(tenantId, signal) {
  return callApi('/api/providers', tenantId, { signal });
}

/** GET /api/providers/usage — cost/quota usage (global until partitioned per tenant). */
export function fetchProvidersUsage(tenantId, signal) {
  return callApi('/api/providers/usage', tenantId, { signal });
}

/** GET /api/graph/{analysis_id} — knowledge-graph relationships for a run. */
export function fetchAcquisitionGraph(analysisId, tenantId, signal) {
  return callApi(`/api/graph/${encodeURIComponent(analysisId)}`, tenantId, { signal });
}

// ---------------------------------------------------------------------
// Pure shaping helpers (tested in test-acquisition-api.mjs)
// ---------------------------------------------------------------------

/**
 * Tenant filter (fail closed): only records whose tenant_id EXACTLY
 * equals the caller's tenant are visible. Records with no tenant_id
 * are visible to nobody. The server enforces the same rule; this is
 * the client-side second check so a mixed list can never leak across
 * tenants in the dashboard.
 */
export function filterRunsForTenant(runs, tenantId) {
  if (!tenantId) return [];
  return (runs ?? []).filter((r) => r && r.tenant_id === tenantId);
}

export function filterRecordsForTenant(records, tenantId) {
  if (!tenantId) return [];
  return (records ?? []).filter((r) => r && r.tenant_id === tenantId);
}

/** Normalize a run record as the dashboard consumes it. */
export function shapeRunResponse(run) {
  if (!run || typeof run !== 'object') return null;
  const states = run.states ?? {};
  const counts = {};
  for (const s of Object.values(states)) counts[s] = (counts[s] ?? 0) + 1;
  return {
    run_id: run.run_id ?? null,
    tenant_id: run.tenant_id ?? null,
    business_id: run.business_id ?? null,
    status: run.status ?? null,
    completeness: run.completeness ?? null,
    completeness_report: run.completeness_report ?? null,
    states,
    state_counts: counts,
    identity: run.identity ?? null,
    domain: run.domain ?? null,
    paused_node: run.paused_node ?? null,
    error: run.error ?? null,
    log: run.log ?? [],
    outbox: run.outbox ?? [],
    branch_results: run.branch_results ?? {},
    outputs: run.outputs ?? {},
    failures: run.failures ?? {},
    clean_skipped: run.clean_skipped ?? [],
    verification: run.verification ?? null,
    persistence: run.persistence ?? null,
  };
}

/** True when an identity result needs a human to confirm it (below 0.80). */
export function identityNeedsConfirmation(result, threshold = IDENTITY_THRESHOLD) {
  if (!result || typeof result !== 'object') return true;
  if (result.needs_confirmation === true) return true;
  const confidence = Number(result.identity_confidence ?? result.identity?.identity_confidence ?? NaN);
  if (Number.isNaN(confidence)) return true;
  return confidence < threshold;
}

/**
 * Shape a confirm-identity request from a chosen candidate. The
 * server resumes the run from N002 with identity_confidence 1.0 and
 * verification_status 'human_confirmed' (see AcquisitionRunner::
 * resumeWithConfirmedIdentity). Returns {candidate, expected} where
 * expected describes the resume the operator should see.
 */
export function shapeIdentityConfirmation(candidate, threshold = IDENTITY_THRESHOLD) {
  if (!candidate || typeof candidate !== 'object') throw new Error('shapeIdentityConfirmation needs a candidate object.');
  const name = candidate.business_name ?? candidate.company_name ?? candidate.name ?? null;
  if (!name) throw new Error('The confirmed identity needs a business_name.');
  const confidence = Number(candidate.identity_confidence ?? candidate.score ?? NaN);
  return {
    candidate: {
      business_name: name,
      website: candidate.website ?? candidate.official_domain ?? null,
      official_domain: candidate.official_domain ?? candidate.domain ?? null,
      location: candidate.location ?? null,
      phone: candidate.phone ?? null,
      address: candidate.address ?? null,
    },
    expected: {
      resumes_node: 'N002',
      identity_confidence: 1.0,
      verification_status: 'human_confirmed',
      was_below_threshold: Number.isNaN(confidence) ? null : confidence < threshold,
      previous_confidence: Number.isNaN(confidence) ? null : confidence,
      threshold,
    },
  };
}

/**
 * Provenance for one fact (dashboard click-a-fact view). Returns null
 * when the fact carries no source — a fact without a source is
 * rejected at N020 and must never be shown as verified.
 */
export function provenanceForFact(fact) {
  if (!fact || typeof fact !== 'object') return null;
  const p = fact.provenance ?? fact;
  if (!p.source_id) return null;
  return {
    field: fact.field ?? null,
    value: fact.value ?? null,
    source_id: p.source_id,
    retrieved_at: p.retrieved_at ?? p.fetched_at ?? null,
    confidence: p.confidence ?? null,
    verification_status: p.verification_status ?? fact.verification_status ?? 'UNVERIFIED',
  };
}

/** Evidence-type label for a metric (spec Section 10: three types, never mixed). */
export function evidenceTypeLabel(evidenceType) {
  return {
    observed: 'observed SERP',
    observed_serp: 'observed SERP',
    estimated: 'provider-estimated',
    provider_estimated: 'provider-estimated',
    'first-party': 'first-party (Search Console / Bing)',
    first_party_gsc: 'first-party (Search Console)',
  }[evidenceType] ?? String(evidenceType ?? 'unknown');
}

/**
 * Dashboard aggregates (Section 22) from one run record + one
 * cost-report response. All counts are measured from the run/usage
 * records; response times are NOT recorded by the runner or the
 * adapters, so response_times is null with a note — never invented.
 * Completeness % is the N024 coverage (completed / planned branches,
 * cleanly skipped branches excluded); the run is complete only when
 * the N024 report says complete.
 */
export function dashboardAggregates(run, usage = null) {
  const shaped = shapeRunResponse(run);
  const states = shaped?.states ?? {};
  const branchResults = shaped?.branch_results ?? {};
  const failures = shaped?.failures ?? {};
  const report = shaped?.completeness_report ?? null;
  const verification = shaped?.verification ?? null;

  let completedRequests = 0;
  let failedRequests = 0;
  let fallbackUsed = 0;
  let quotaUsed = 0;
  for (const [nodeId, response] of Object.entries(branchResults)) {
    if (!response || typeof response !== 'object') continue;
    if (response.status === 'ok' || response.status === 'partial') completedRequests += 1;
    if (response.status === 'failed' || response.status === 'needs_key') failedRequests += 1;
    quotaUsed += Number(response.quota_used ?? 0);
    if (shaped.outputs?.[nodeId]?.fallback_from) fallbackUsed += 1;
  }
  // Failures that never produced a branch result still count.
  for (const nodeId of Object.keys(failures)) {
    if (!branchResults[nodeId]) failedRequests += 1;
  }

  const entities = run?.outputs?.N020?.entities ?? run?.outputs?.N017?.entities ?? [];
  const evidenceCount = run?.outputs?.N021?.evidence?.length ?? 0;
  const verified = verification?.verified?.length ?? 0;
  const unverified = verification?.unverified?.length ?? 0;
  const conflicts = verification?.conflicts?.length ?? 0;

  const cost = usage ?? {};
  const measuredCost = typeof cost.measured_cost_total === 'number' ? cost.measured_cost_total : null;
  const unknownCostRequests = cost.unknown_cost_requests ?? 0;
  const cacheHits = cost.cache_hits ?? 0;
  const cacheHitRate = typeof cost.cache_hit_rate === 'number' ? cost.cache_hit_rate : null;
  const totalRequests = cost.total_requests ?? (completedRequests + failedRequests);
  const costPerBusiness = typeof cost.cost_per_business === 'number' ? cost.cost_per_business : null;

  return {
    run_id: shaped?.run_id ?? null,
    status: shaped?.status ?? null,
    completeness_label: shaped?.completeness ?? null,
    completeness_percent: report ? Math.round(report.coverage * 10000) / 100 : null,
    coverage: report?.coverage ?? null,
    nodes_total: Object.keys(states).length,
    nodes_completed: shaped?.state_counts?.COMPLETED ?? 0,
    nodes_failed: shaped?.state_counts?.FAILED ?? 0,
    nodes_skipped: shaped?.state_counts?.SKIPPED ?? 0,
    nodes_waiting: shaped?.state_counts?.WAITING_FOR_APPROVAL ?? 0,
    active_connectors: Object.keys(branchResults).length,
    completed_requests: completedRequests,
    failed_requests: failedRequests,
    quota_used: quotaUsed,
    records_collected: entities.length,
    evidence_records: evidenceCount,
    verified_records: verified,
    unverified_records: unverified,
    conflicting_records: conflicts,
    missing_mandatory: report?.missing_mandatory ?? [],
    missing_optional: report?.missing_optional ?? [],
    fallback_used: fallbackUsed,
    clean_skipped: shaped?.clean_skipped ?? [],
    response_times: null,
    response_times_note: 'Source response times are not recorded by the runner or the adapters yet — no timing is invented here.',
    api_consumption: {
      total_requests: totalRequests,
      billable_requests: cost.billable_requests ?? null,
      cache_hits: cacheHits,
      cache_hit_rate: cacheHitRate,
      unknown_cost_requests: unknownCostRequests,
    },
    estimated_cost: {
      measured_cost_total: measuredCost,
      cost_per_business: costPerBusiness,
      businesses_analysed: cost.businesses_analysed ?? null,
      month: cost.month ?? null,
      tenant_scope: cost.tenant_scope ?? null,
      note: measuredCost === null
        ? 'No measured cost yet — paid sources with no operator-set cost-per-request are unknown-cost, never guessed.'
        : 'Measured spend from recorded usage only.',
    },
    budget_status: cost.budget_status ?? null,
  };
}

/** Per-source rows for the monitor's source-node table. */
export function sourceRows(run, registry = []) {
  const shaped = shapeRunResponse(run);
  if (!shaped) return [];
  const byId = {};
  for (const e of registry ?? []) if (e.source_id) byId[e.source_id] = e;
  return Object.entries(shaped.branch_results).map(([nodeId, response]) => ({
    node_id: nodeId,
    source_id: response.source_id ?? null,
    source_name: byId[response.source_id]?.source_name ?? response.source_id ?? nodeId,
    provider: byId[response.source_id]?.provider ?? null,
    status: response.status ?? null,
    node_state: shaped.states[nodeId] ?? null,
    fetched_at: response.fetched_at ?? null,
    quota_used: Number(response.quota_used ?? 0),
    fallback_from: shaped.outputs?.[nodeId]?.fallback_from ?? null,
    errors: response.errors ?? [],
  }));
}
