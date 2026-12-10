// Node tests for the acquisition API layer + operator dashboard math
// (frontend/src/lib/acquisition.js — mirror of
// backend/app/Http/Controllers/AcquisitionController.php).
// Run:  node test-acquisition-api.mjs     (from frontend/)
// Not part of the Vite bundle. Exit code 0 = all pass.
//
// Covers: the 11 spec Section 21 endpoints (+ confirm-identity),
// tenant isolation (fail closed: tenant A cannot see tenant B's
// runs/facts; runs without a tenant_id are visible to nobody),
// endpoint response shaping (run shape, identity-confirmation flow
// shaping, provenance), dashboard aggregates math (counts,
// completeness %, cost totals), and the fetch guards (no tenant =
// no request, bad cost mode rejected). The fetch functions themselves
// are NOT exercised here (no Laravel server runs in this VM); they
// are thin wrappers over the same endpoints and are verified against
// a running backend before deployment.
import assert from 'node:assert/strict';
import {
  ACQUISITION_ENDPOINTS, COST_MODES, IDENTITY_THRESHOLD,
  requireTenantId, tenantHeaders,
  filterRunsForTenant, filterRecordsForTenant,
  shapeRunResponse, identityNeedsConfirmation,
  shapeIdentityConfirmation, provenanceForFact,
  dashboardAggregates, sourceRows,
} from './src/lib/acquisition.js';

let pass = 0, fail = 0;
const results = [];
function check(name, fn) {
  try { fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}

// ---------------------------------------------------------------- fixtures
const RUN_A = {
  run_id: 'acq-1', tenant_id: 'tenant-a', business_id: 'acme-studio',
  status: 'PARTIAL', completeness: 'partial',
  completeness_report: {
    complete: false, missing_mandatory: ['website_crawl'],
    missing_optional: ['business.phone', 'business.email'],
    coverage: 0.3333, branches_completed: 4, branches_planned: 12, branches_skipped: 0,
  },
  states: {
    N001: 'COMPLETED', N002: 'COMPLETED', N003: 'COMPLETED', N004: 'COMPLETED',
    N005: 'COMPLETED', N006: 'COMPLETED', N007: 'SKIPPED', N008: 'SKIPPED',
    N009: 'SKIPPED', N010: 'SKIPPED', N011: 'SKIPPED', N012: 'SKIPPED',
    N013: 'SKIPPED', N014: 'COMPLETED', N015: 'COMPLETED', N016: 'SKIPPED',
    N017: 'COMPLETED', N018: 'COMPLETED', N019: 'COMPLETED', N020: 'COMPLETED',
    N021: 'COMPLETED', N022: 'COMPLETED', N023: 'COMPLETED', N024: 'COMPLETED',
    N025: 'COMPLETED', N026: 'COMPLETED',
  },
  outputs: {
    N005: { source_id: 'google_places', fallback_from: 'N004', fallback_chain: ['N004'] },
    N017: { entities: [{ type: 'business', fields: { name: 'Acme Studio' }, facts: [] }] },
    N020: { entities: [{ type: 'business', fields: { name: 'Acme Studio' }, facts: [] }] },
    N021: { evidence: [{ evidence_id: 'ev-1' }, { evidence_id: 'ev-2' }] },
  },
  branch_results: {
    N004: { status: 'ok', source_id: 'company_registry', fetched_at: '2026-11-29T10:00:00Z', quota_used: 1, errors: [] },
    N005: { status: 'ok', source_id: 'google_places', fetched_at: '2026-11-29T10:00:00Z', quota_used: 1, errors: [] },
    N014: { status: 'ok', source_id: 'social_discovery', fetched_at: '2026-11-29T10:00:00Z', quota_used: 2, errors: [] },
    N015: { status: 'ok', source_id: 'review_source', fetched_at: '2026-11-29T10:00:00Z', quota_used: 1, errors: [] },
  },
  failures: {
    N007: { error: 'WAT unreachable', error_class: 'transient', route: 'skip' },
    N009: { error: 'needs_key', error_class: 'recoverable', route: 'skip' },
  },
  clean_skipped: [],
  identity: { business_name: 'Acme Studio', identity_confidence: 0.92 },
  domain: 'acme-studio.example',
  verification: { verified: [{ claim_id: 'CLM-0001' }], unverified: [{ claim_id: 'CLM-0002' }], conflicts: [] },
  log: ['Acquisition run started.'],
  outbox: [{ event: 'node_state_changed', node_id: 'N001' }],
};
const RUN_B = { ...RUN_A, run_id: 'acq-2', tenant_id: 'tenant-b', business_id: 'rival-co' };
const RUN_NO_TENANT = { ...RUN_A, run_id: 'acq-3', tenant_id: undefined };

const USAGE = {
  month: '2026-11', measured_cost_total: 0.08, unknown_cost_requests: 2,
  total_requests: 10, billable_requests: 6, cache_hits: 2, cache_hit_rate: 0.2,
  businesses_analysed: 2, cost_per_business: 0.04,
  tenant_scope: 'global',
  providers: { google_places: { measured_cost: 0.08, requests_per_analysis: 4 } },
};

// =====================================================================
// 1. Endpoints
// =====================================================================
check('endpoints: the 11 spec Section 21 endpoints (+ confirm-identity resume)', () => {
  const paths = ACQUISITION_ENDPOINTS.map((e) => `${e.method} ${e.path}`);
  for (const expected of [
    'POST /api/business-research',
    'POST /api/business-identity/resolve',
    'POST /api/data-acquisition',
    'GET /api/data-acquisition/{id}',
    'GET /api/businesses/{id}/sources',
    'GET /api/businesses/{id}/facts',
    'GET /api/businesses/{id}/evidence',
    'GET /api/businesses/{id}/data-completeness',
    'GET /api/providers',
    'GET /api/providers/usage',
    'GET /api/graph/{analysis_id}',
  ]) assert.ok(paths.includes(expected), `missing ${expected}`);
  assert.ok(paths.includes('POST /api/data-acquisition/{id}/confirm-identity'), 'missing confirm-identity resume');
  assert.equal(ACQUISITION_ENDPOINTS.length, 12);
  assert.deepEqual(COST_MODES, ['FREE-FIRST', 'BALANCED', 'PREMIUM']);
  assert.equal(IDENTITY_THRESHOLD, 0.8);
});

// =====================================================================
// 2. Tenant isolation (fail closed)
// =====================================================================
check('tenant: requireTenantId trims, rejects empty / path-like ids', () => {
  assert.equal(requireTenantId('  tenant-a '), 'tenant-a');
  assert.throws(() => requireTenantId(''), /tenant_id is required/);
  assert.throws(() => requireTenantId(null), /tenant_id is required/);
  assert.throws(() => requireTenantId(undefined), /tenant_id is required/);
  assert.throws(() => requireTenantId('../tenant-b'), /tenant_id is required/);
  assert.throws(() => requireTenantId('tenant b'), /tenant_id is required/);
});

check('tenant: tenantHeaders always carries X-Tenant-Id, never a key', () => {
  const h = tenantHeaders('tenant-a');
  assert.equal(h['X-Tenant-Id'], 'tenant-a');
  assert.equal(h.Accept, 'application/json');
  assert.ok(!JSON.stringify(h).toLowerCase().includes('api_key'));
  assert.ok(!JSON.stringify(h).toLowerCase().includes('password'));
  assert.throws(() => tenantHeaders(''), /tenant_id is required/);
});

check('tenant: tenant A cannot see tenant B runs, and vice versa', () => {
  assert.deepEqual(filterRunsForTenant([RUN_A, RUN_B, RUN_NO_TENANT], 'tenant-a').map((r) => r.run_id), ['acq-1']);
  assert.deepEqual(filterRunsForTenant([RUN_A, RUN_B, RUN_NO_TENANT], 'tenant-b').map((r) => r.run_id), ['acq-2']);
  assert.deepEqual(filterRunsForTenant([RUN_A, RUN_B], 'tenant-c'), []);
});

check('tenant: a run with no tenant_id is visible to nobody (fail closed)', () => {
  assert.deepEqual(filterRunsForTenant([RUN_NO_TENANT], 'tenant-a'), []);
  assert.deepEqual(filterRunsForTenant([RUN_NO_TENANT], undefined), []);
  assert.deepEqual(filterRecordsForTenant([{ tenant_id: 'tenant-a', id: 1 }, { id: 2 }], 'tenant-a').map((r) => r.id), [1]);
});

check('tenant: empty tenant id sees nothing, even with records present', () => {
  assert.deepEqual(filterRunsForTenant([RUN_A, RUN_B], ''), []);
  assert.deepEqual(filterRunsForTenant([RUN_A, RUN_B], null), []);
  assert.deepEqual(filterRunsForTenant(null, 'tenant-a'), []);
});

// =====================================================================
// 3. Endpoint response shaping
// =====================================================================
check('shaping: shapeRunResponse normalizes states into counts, keeps provenance fields', () => {
  const shaped = shapeRunResponse(RUN_A);
  assert.equal(shaped.run_id, 'acq-1');
  assert.equal(shaped.tenant_id, 'tenant-a');
  assert.equal(shaped.status, 'PARTIAL');
  assert.equal(shaped.completeness, 'partial');
  assert.equal(shaped.state_counts.COMPLETED, 18);
  assert.equal(shaped.state_counts.SKIPPED, 8);
  assert.equal(shaped.identity.identity_confidence, 0.92);
  assert.equal(shaped.domain, 'acme-studio.example');
  assert.deepEqual(shaped.branch_results.N004, RUN_A.branch_results.N004);
  assert.equal(shaped.outputs.N005.fallback_from, 'N004');
  assert.equal(shapeRunResponse(null), null);
  assert.equal(shapeRunResponse('nope'), null);
});

check('shaping: shapeRunResponse keeps failures + clean_skipped for the dashboard', () => {
  const shaped = shapeRunResponse(RUN_A);
  assert.equal(shaped.failures.N007.error, 'WAT unreachable');
  assert.deepEqual(shaped.clean_skipped, []);
  assert.equal(shaped.verification.verified.length, 1);
});

check('shaping: sourceRows maps branch results to monitor rows with fallback info', () => {
  const registry = [
    { source_id: 'company_registry', source_name: 'SEC EDGAR Company Registry', provider: 'SEC + OpenCorporates' },
    { source_id: 'google_places', source_name: 'Google Places API (New)', provider: 'Google' },
  ];
  const rows = sourceRows(RUN_A, registry);
  assert.equal(rows.length, 4);
  const places = rows.find((r) => r.node_id === 'N005');
  assert.equal(places.source_name, 'Google Places API (New)');
  assert.equal(places.provider, 'Google');
  assert.equal(places.fallback_from, 'N004');
  assert.equal(places.quota_used, 1);
  assert.equal(places.node_state, 'COMPLETED');
  assert.deepEqual(sourceRows(null), []);
  assert.deepEqual(sourceRows(RUN_A, []).find((r) => r.node_id === 'N004').source_name, 'company_registry');
});

// =====================================================================
// 4. Identity-confirmation flow shaping
// =====================================================================
check('identity: below-threshold confidence needs confirmation; at/above does not', () => {
  assert.equal(identityNeedsConfirmation({ identity_confidence: 0.62 }), true);
  assert.equal(identityNeedsConfirmation({ identity_confidence: 0.8 }), false);
  assert.equal(identityNeedsConfirmation({ identity_confidence: 0.92 }), false);
  assert.equal(identityNeedsConfirmation({ identity: { identity_confidence: 0.5 } }), true);
  assert.equal(identityNeedsConfirmation({ identity: { identity_confidence: 0.95 } }), false);
  assert.equal(identityNeedsConfirmation({ needs_confirmation: true, identity_confidence: 0.99 }), true);
  assert.equal(identityNeedsConfirmation(null), true);
  assert.equal(identityNeedsConfirmation({}), true); // no confidence at all -> confirm, never auto-select
  assert.equal(identityNeedsConfirmation({ identity_confidence: 0.79 }, 0.8), true);
  assert.equal(identityNeedsConfirmation({ identity_confidence: 0.79 }, 0.5), false);
});

check('identity: shapeIdentityConfirmation builds the resume body + expected outcome', () => {
  const shaped = shapeIdentityConfirmation({
    business_name: 'Acme Studio', website: 'https://acme.example',
    location: 'Lahore', identity_confidence: 0.62,
  });
  assert.equal(shaped.candidate.business_name, 'Acme Studio');
  assert.equal(shaped.candidate.website, 'https://acme.example');
  assert.equal(shaped.expected.resumes_node, 'N002');
  assert.equal(shaped.expected.identity_confidence, 1.0);
  assert.equal(shaped.expected.verification_status, 'human_confirmed');
  assert.equal(shaped.expected.was_below_threshold, true);
  assert.equal(shaped.expected.previous_confidence, 0.62);
  assert.equal(shaped.expected.threshold, 0.8);
  // company_name is accepted as the name; a candidate without any name is refused.
  assert.equal(shapeIdentityConfirmation({ company_name: 'Acme' }).candidate.business_name, 'Acme');
  assert.throws(() => shapeIdentityConfirmation({}), /business_name/);
  assert.throws(() => shapeIdentityConfirmation(null), /candidate object/);
});

// =====================================================================
// 5. Provenance inspection
// =====================================================================
check('provenance: provenanceForFact returns source, time, confidence, status', () => {
  const prov = provenanceForFact({
    field: 'legal_name', value: 'Acme Studio (Pvt) Ltd',
    source_id: 'company_registry', fetched_at: '2026-11-29T10:00:00Z',
    confidence: 0.95, verification_status: 'VERIFIED',
  });
  assert.deepEqual(prov, {
    field: 'legal_name', value: 'Acme Studio (Pvt) Ltd',
    source_id: 'company_registry', retrieved_at: '2026-11-29T10:00:00Z',
    confidence: 0.95, verification_status: 'VERIFIED',
  });
  // Nested provenance block is honoured too.
  assert.equal(provenanceForFact({
    field: 'phone', value: '+92 300 1234567',
    provenance: { source_id: 'google_places', retrieved_at: '2026-11-29T10:05:00Z', confidence: 0.85, verification_status: 'UNVERIFIED' },
  }).source_id, 'google_places');
  // A fact without a source has no provenance — it must never be shown as verified.
  assert.equal(provenanceForFact({ field: 'name', value: 'Acme' }), null);
  assert.equal(provenanceForFact(null), null);
  assert.equal(provenanceForFact({ field: 'x', value: 'y', verification_status: 'VERIFIED' }), null);
});

// =====================================================================
// 6. Dashboard aggregates math
// =====================================================================
check('dashboard: counts — nodes, requests, records, verified/conflicting', () => {
  const agg = dashboardAggregates(RUN_A, USAGE);
  assert.equal(agg.run_id, 'acq-1');
  assert.equal(agg.status, 'PARTIAL');
  assert.equal(agg.nodes_total, 26);
  assert.equal(agg.nodes_completed, 18);
  assert.equal(agg.nodes_skipped, 8);
  assert.equal(agg.active_connectors, 4);
  assert.equal(agg.completed_requests, 4);
  assert.equal(agg.failed_requests, 2); // N007 + N009 failures with no branch result
  assert.equal(agg.quota_used, 5);
  assert.equal(agg.records_collected, 1);
  assert.equal(agg.evidence_records, 2);
  assert.equal(agg.verified_records, 1);
  assert.equal(agg.unverified_records, 1);
  assert.equal(agg.conflicting_records, 0);
  assert.equal(agg.fallback_used, 1); // N005 via N004
});

check('dashboard: completeness % is the N024 coverage; partial is labelled partial', () => {
  const agg = dashboardAggregates(RUN_A, USAGE);
  assert.equal(agg.completeness_label, 'partial');
  assert.equal(agg.coverage, 0.3333);
  assert.equal(agg.completeness_percent, 33.33);
  assert.deepEqual(agg.missing_mandatory, ['website_crawl']);
  assert.deepEqual(agg.missing_optional, ['business.phone', 'business.email']);
  const complete = dashboardAggregates({ ...RUN_A, completeness: 'complete', completeness_report: { complete: true, missing_mandatory: [], missing_optional: [], coverage: 1 } }, USAGE);
  assert.equal(complete.completeness_percent, 100);
  assert.deepEqual(complete.missing_mandatory, []);
});

check('dashboard: cost totals come from measured usage only; unknown cost stays unknown', () => {
  const agg = dashboardAggregates(RUN_A, USAGE);
  assert.equal(agg.estimated_cost.measured_cost_total, 0.08);
  assert.equal(agg.estimated_cost.cost_per_business, 0.04);
  assert.equal(agg.estimated_cost.businesses_analysed, 2);
  assert.equal(agg.estimated_cost.month, '2026-11');
  assert.equal(agg.estimated_cost.tenant_scope, 'global');
  assert.equal(agg.api_consumption.total_requests, 10);
  assert.equal(agg.api_consumption.billable_requests, 6);
  assert.equal(agg.api_consumption.cache_hits, 2);
  assert.equal(agg.api_consumption.cache_hit_rate, 0.2);
  assert.equal(agg.api_consumption.unknown_cost_requests, 2);
  // No usage at all: cost is null, never guessed as 0.
  const empty = dashboardAggregates(RUN_A, null);
  assert.equal(empty.estimated_cost.measured_cost_total, null);
  assert.equal(empty.estimated_cost.cost_per_business, null);
  assert.equal(empty.api_consumption.cache_hit_rate, null);
  assert.equal(empty.api_consumption.total_requests, 6); // falls back to counted requests
});

check('dashboard: response times are never invented', () => {
  const agg = dashboardAggregates(RUN_A, USAGE);
  assert.equal(agg.response_times, null);
  assert.ok(agg.response_times_note.includes('not recorded'));
});

check('dashboard: null run gives an empty aggregate, not a crash', () => {
  const agg = dashboardAggregates(null, null);
  assert.equal(agg.run_id, null);
  assert.equal(agg.nodes_total, 0);
  assert.equal(agg.completed_requests, 0);
  assert.equal(agg.records_collected, 0);
  assert.equal(agg.completeness_percent, null);
});

// =====================================================================
console.log(results.join('\n'));
console.log(`\n${pass} passed, ${fail} failed, ${pass + fail} total`);
process.exitCode = fail ? 1 : 0;
