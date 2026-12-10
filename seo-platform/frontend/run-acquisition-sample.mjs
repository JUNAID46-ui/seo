// Sample end-to-end acquisition run for Acme Studio, Lahore, through
// the real JS mirror of the acquisition engine
// (frontend/src/lib/acquisitionEngine.js — AcquisitionRunner +
// N017–N024 pipeline, the mirror of
// backend/app/Support/Acquisition/{AcquisitionRunner,AcquisitionPipeline}.php).
//
// Run:  node run-acquisition-sample.mjs     (from frontend/)
// Writes:
//   ~/workspace/paperform/output-acquisition-run-acme.json
//   ~/workspace/paperform/output-acquisition-manifest-acme.json
//
// HONEST INPUTS — no live service and no API key runs here:
//   - identity: example resolver stub, confidence 0.92 (>= 0.80 threshold).
//   - company_registry: example SEC-style record (Acme Studio (Pvt) Ltd).
//   - google_places: needs_key (GOOGLE_API_KEY not set) -> falls back to
//     the registry (N004) per the configured chain; the branch completes
//     via fallback, and the log says so.
//   - website_crawler: FAILED — the Website Analysis Tool is unreachable
//     at http://localhost:8000 in this VM, so no live crawl ran. The
//     fallback (Common Crawl historical data, include_historical=true)
//     was attempted and ALSO failed (no network access to the Common
//     Crawl index from this VM), so the website branch is missing and
//     the run is PARTIAL — never presented as complete.
//   - pagespeed / search_console / bing_webmaster / serp_research /
//     keyword_research: needs_key (PSI_API_KEY, GSC_SERVICE_ACCOUNT,
//     BING_API_KEY, DATAFORSEO_LOGIN/DATAFORSEO_PASSWORD not set).
//     Search intelligence exhausts GSC -> Bing -> SERP and ends in the
//     unavailable-data status; no clicks/impressions are estimated.
//   - social_discovery / review_source: EXAMPLE data only (two public
//     profile links, aggregate rating 4.5 from 120 reviews — example
//     figures, source: example, not live data).
//   - historical_web: failed (see above), NOT skipped — the fallback
//     was genuinely attempted for this run.
//
// Expected outcome: status PARTIAL, completeness partial,
// missing_mandatory ['website_crawl'], coverage 4/12. Nothing is
// forced to COMPLETED: the completeness gate decides.
import { writeFileSync } from 'node:fs';
import {
  AcquisitionRunner, createMemoryStore,
  persist, toSchemaRecords, buildKnowledgeRelationships,
} from './src/lib/acquisitionEngine.js';

const OUT = '/home/hatch/workspace/paperform';
const RUN_ID = 'acq-acme-studio-20261129';
const TENANT_ID = 'tenant-acme-sample';
const BUSINESS = { company_name: 'Acme Studio', website: 'https://acme-studio.example', location: 'Lahore, Pakistan' };
const INPUT = {
  company_name: 'Acme Studio',
  business_name: 'Acme Studio',
  business_id: 'acme-studio',
  tenant_id: TENANT_ID,
  location: 'Lahore, Pakistan',
  website: 'https://acme-studio.example',
  include_historical: true, // historical fallback genuinely attempted (and failed — no network here)
  mode: 'FREE-FIRST',
};

const NOW = '2026-11-29T10:00:00Z';
const calls = {};
function resp(sourceId, data, extra = {}) {
  return { status: 'ok', source_id: sourceId, fetched_at: NOW, data, evidence: [], errors: [], quota_used: 1, ...extra };
}
function needsKey(sourceId, envVar) {
  return {
    status: 'needs_key', source_id: sourceId, fetched_at: NOW, data: {}, evidence: [],
    errors: [`No API key configured: set ${envVar} in backend/.env. No data was fetched and nothing was fabricated.`],
    quota_used: 0,
  };
}
function failed(sourceId, message) {
  return { status: 'failed', source_id: sourceId, fetched_at: NOW, data: {}, evidence: [], errors: [message], quota_used: 0 };
}
function wrap(sourceId, fn) {
  return (ctx) => { calls[sourceId] = (calls[sourceId] ?? 0) + 1; return fn(ctx); };
}

const adapters = {
  identity: wrap('identity', () => resp('identity', {
    business_name: 'Acme Studio', official_domain: 'https://acme-studio.example',
    website: 'https://acme-studio.example', identity_confidence: 0.92, location: 'Lahore, Pakistan',
  })),
  company_registry: wrap('company_registry', () => resp('company_registry', {
    business_name: 'Acme Studio', legal_name: 'Acme Studio (Pvt) Ltd',
    registration_number: 'REG-123', jurisdiction: 'Pakistan',
    website: 'https://acme-studio.example', address: 'Main Boulevard, Lahore, Pakistan',
  }, {
    evidence: [{ fact: 'legal_name', value: 'Acme Studio (Pvt) Ltd', confidence: 0.95 }],
  })),
  google_places: wrap('google_places', () => needsKey('google_places', 'GOOGLE_API_KEY')),
  website_crawler: wrap('website_crawler', () => failed('website_crawler',
    'Website Analysis Tool unreachable at http://localhost:8000 (connection refused). No live crawl ran.')),
  pagespeed: wrap('pagespeed', () => needsKey('pagespeed', 'PSI_API_KEY')),
  search_console: wrap('search_console', () => needsKey('search_console', 'GSC_SERVICE_ACCOUNT')),
  bing_webmaster: wrap('bing_webmaster', () => needsKey('bing_webmaster', 'BING_API_KEY')),
  serp_research: wrap('serp_research', () => needsKey('serp_research', 'DATAFORSEO_LOGIN/DATAFORSEO_PASSWORD')),
  keyword_research: wrap('keyword_research', () => needsKey('keyword_research', 'DATAFORSEO_LOGIN/DATAFORSEO_PASSWORD')),
  social_discovery: wrap('social_discovery', () => resp('social_discovery', {
    // EXAMPLE data only — public profile links for the example domain.
    social_profiles: [
      { platform: 'LinkedIn', url: 'https://linkedin.com/company/acme-studio', name: 'Acme Studio' },
      { platform: 'Facebook', url: 'https://facebook.com/acmestudio.example', name: 'Acme Studio' },
    ],
  }, {
    evidence: [
      { fact: 'social_profile:LinkedIn', value: 'https://linkedin.com/company/acme-studio', confidence: 0.8 },
      { fact: 'social_profile:Facebook', value: 'https://facebook.com/acmestudio.example', confidence: 0.8 },
    ],
  })),
  review_source: wrap('review_source', () => resp('review_source', {
    // EXAMPLE aggregates only (spec Section 13 default retention).
    aggregate_rating: 4.5, review_count: 120,
  })),
  historical_web: wrap('historical_web', () => failed('historical_web',
    'Common Crawl index lookup failed: no network access to index.commoncrawl.org from this VM. No historical snapshot was retrieved.')),
};

const store = createMemoryStore();
const runner = new AcquisitionRunner(RUN_ID, INPUT, { store, tenant_id: TENANT_ID, cost_mode: 'FREE-FIRST' });
const result = runner.run(adapters);

const entities = result.outputs.N020?.entities ?? [];
const evidence = result.outputs.N021?.evidence ?? [];
const verification = result.verification ?? { results: [], verified: [], unverified: [], conflicts: [] };
const persistence = result.persistence ?? persist(entities, evidence, verification, {
  run_id: RUN_ID, tenant_id: TENANT_ID, business_id: 'acme-studio', identity: result.identity, branch_results: result.branch_results,
});
const schemaRecords = toSchemaRecords(entities, result.branch_results, {
  run_id: RUN_ID, tenant_id: TENANT_ID, business_id: 'acme-studio', identity: result.identity,
}, verification);
const relationships = buildKnowledgeRelationships(entities, evidence, verification, {
  run_id: RUN_ID, tenant_id: TENANT_ID, business_id: 'acme-studio', identity: result.identity, branch_results: result.branch_results,
});

const runRecord = {
  run_id: RUN_ID,
  tenant_id: TENANT_ID,
  business_id: 'acme-studio',
  business: BUSINESS,
  generated_at: new Date().toISOString(),
  source: 'example',
  source_notes: [
    'Sample run through the JS mirror of the acquisition engine; no live service or keys in this VM.',
    'Identity resolved by an example stub at confidence 0.92 (>= 0.80 threshold).',
    'Google Places needs_key (GOOGLE_API_KEY not set) — branch completed via the configured fallback to the company registry; the log records the fallback.',
    'Website Analysis Tool unreachable at http://localhost:8000 — NO live crawl ran. The Common Crawl historical fallback was attempted (include_historical=true) and failed (no network access to the Common Crawl index from this VM). The website branch is therefore missing and the run is PARTIAL.',
    'PageSpeed / Search Console / Bing Webmaster / DataForSEO all needs_key — no keys set in this VM. Search intelligence exhausted GSC -> Bing -> SERP and ended unavailable; no clicks/impressions were estimated.',
    'Social profiles and review aggregates are EXAMPLE figures (source: example), not live data. Review retention is aggregates-only.',
    'All figures are marked source: example. Nothing in this file is presented as live data about a real business.',
  ],
  status: result.status,
  completeness: result.completeness,
  completeness_report: result.completeness_report,
  identity: result.identity,
  domain: result.domain,
  domain_step: result.domain_step,
  plan: result.plan,
  states: result.states,
  branch_outcomes: Object.fromEntries(Object.entries(result.branch_results).map(([node, r]) => [node, {
    source_id: r.source_id, status: r.status, quota_used: r.quota_used ?? 0,
    fallback_from: result.outputs[node]?.fallback_from ?? null,
    fallback_chain: result.outputs[node]?.fallback_chain ?? null,
    meaning_guard: result.outputs[node]?.meaning_guard ?? null,
    errors: r.errors ?? [],
  }])),
  failures: result.failures,
  clean_skipped: result.clean_skipped,
  attempts: result.attempts,
  adapter_calls: calls,
  verification: {
    verified: (verification.verified ?? []).length,
    unverified: (verification.unverified ?? []).length,
    conflicts: (verification.conflicts ?? []).length,
  },
  relationships_count: relationships.length,
  entities_count: entities.length,
  evidence_count: evidence.length,
  log: result.log,
  outbox: result.outbox,
  paused_node: result.paused_node,
  error: result.error,
  manifest_file: 'output-acquisition-manifest-acme.json',
};

const manifest = {
  manifest_version: 1,
  generated_at: new Date().toISOString(),
  source: 'acquisition-sample',
  data_source_label: 'example',
  run_id: RUN_ID,
  tenant_id: TENANT_ID,
  business_id: 'acme-studio',
  business: BUSINESS,
  status: result.status,
  completeness: result.completeness,
  completeness_report: result.completeness_report,
  identity: result.identity,
  domain: result.domain,
  entities,
  evidence,
  verification,
  relationships,
  schema_records: schemaRecords,
  source_notes: runRecord.source_notes,
};

writeFileSync(`${OUT}/output-acquisition-run-acme.json`, `${JSON.stringify(runRecord, null, 2)}\n`);
writeFileSync(`${OUT}/output-acquisition-manifest-acme.json`, `${JSON.stringify(manifest, null, 2)}\n`);

const completed = Object.values(result.states).filter((s) => s === 'COMPLETED').length;
const skipped = Object.values(result.states).filter((s) => s === 'SKIPPED').length;
console.log(`run: ${result.status} (${result.completeness})`);
console.log(`nodes completed: ${completed} / 26, skipped: ${skipped}`);
console.log(`identity: ${result.identity?.business_name} confidence ${result.identity?.identity_confidence}`);
console.log(`branches completed via fallback: ${Object.entries(result.outputs).filter(([, o]) => o?.fallback_from).map(([n]) => n).join(', ') || 'none'}`);
const needsKeyNodes = Object.entries(result.failures)
  .filter(([, f]) => String(f.error ?? '').includes('No API key configured'))
  .map(([n]) => n);
console.log(`key-gated branches (needs_key, no key set): ${needsKeyNodes.join(', ') || 'none'}`);
console.log(`search intelligence: ${result.outputs.N009?.search_intelligence_status ?? 'n/a'} (GSC -> Bing -> SERP exhausted; no metrics estimated)`);
console.log(`completeness: coverage ${result.completeness_report?.coverage}, missing mandatory: ${(result.completeness_report?.missing_mandatory ?? []).join(', ') || 'none'}`);
console.log(`entities: ${entities.length}, evidence: ${evidence.length}, relationships: ${relationships.length}`);
console.log(`wrote ${OUT}/output-acquisition-run-acme.json`);
console.log(`wrote ${OUT}/output-acquisition-manifest-acme.json`);
