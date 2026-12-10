// Node tests for the acquisition graph engine + N017-N024 pipeline
// (frontend/src/lib/acquisitionEngine.js, backend/app/Support/Acquisition/* mirrors).
// Run:  node test-acquisition-graph.mjs        (from frontend/)
// Not part of the Vite bundle. Exit code 0 = all pass.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import {
  ACQUISITION_GRAPH, STATES, TERMINAL_STATES, canTransition, validateTransition,
  transitionReason, NODES, EDGES, getNode, getEdge, incoming, outgoing,
  controlEdges, failureEdges, fallbackEdges,
  topologicalLevels, topologicalOrder, validateRegistry,
  mandatoryNodes, optionalNodes, branchNodes, isMandatory, isOptional,
  fallbackFor, fallbackChain, classifyError, decideFallback, guardFallbackMeaning,
  QUALITY_STATUSES, MIN_SUPPORT_CONFIDENCE, evaluateSource, evaluateClaim,
  evaluateCompleteness, isStale, assessFact, resolveConflict, verifyClaim,
  validateAdapterResponse, normalizeEntities, entitiesMatch, resolveEntities,
  dedupFacts, validateQuality, generateEvidence, verifySources,
  metricsFromResponse, completeness, toSchemaRecords,
  buildKnowledgeRelationships, persist, SCHEMA_ENTITIES, COMMON_FIELDS,
  AcquisitionRunner, createMemoryStore,
} from './src/lib/acquisitionEngine.js';

let pass = 0, fail = 0;
const results = [];
function check(name, fn) {
  try { fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}

// ---------------------------------------------------------------- helpers
const NOW = '2026-11-29T10:00:00Z';
function resp(sourceId, data, extra = {}) {
  return { status: 'ok', source_id: sourceId, fetched_at: NOW, data, evidence: [], errors: [], quota_used: 1, ...extra };
}
function failedResp(sourceId, message) {
  return { status: 'failed', source_id: sourceId, fetched_at: NOW, data: {}, evidence: [], errors: [message], quota_used: 0 };
}

const INPUT = { company_name: 'Acme Studio', location: 'Lahore, Pakistan', website: 'https://acme.example' };

/** Default stub adapters: every source succeeds. overrides keyed by source_id. */
function okAdapters(overrides = {}) {
  const calls = {};
  const wrap = (sourceId, fn) => (...args) => {
    calls[sourceId] = (calls[sourceId] ?? 0) + 1;
    return fn(...args);
  };
  const adapters = {
    identity: wrap('identity', () => resp('identity', {
      business_name: 'Acme Studio', official_domain: 'https://acme.example',
      website: 'https://acme.example', identity_confidence: 0.92, location: 'Lahore, Pakistan',
    })),
    company_registry: wrap('company_registry', () => resp('company_registry', {
      business_name: 'Acme Studio', legal_name: 'Acme Studio (Pvt) Ltd',
      registration_number: 'REG-123', jurisdiction: 'Pakistan',
      website: 'https://acme.example', address: 'Main Boulevard, Lahore, Pakistan',
    }, { evidence: [{ fact: 'legal_name', value: 'Acme Studio (Pvt) Ltd', confidence: 0.95 }] })),
    google_places: wrap('google_places', () => resp('google_places', {
      display_name: 'Acme Studio', formatted_address: 'Main Boulevard, Lahore, Pakistan',
      rating: 4.5, user_rating_count: 120, website: 'https://acme.example', phone: '+92 300 1234567',
    })),
    website_crawler: wrap('website_crawler', () => resp('website_crawler', {
      name: 'Acme Studio', website: 'https://acme.example', phone: '+92-300-1234567',
      email: 'hello@acme.example', description: 'A web design studio in Lahore.',
      services: [{ name: 'Web Design', description: 'Design', url: 'https://acme.example/services/web-design', category: 'Design' }],
      pages: [{ url: 'https://acme.example/' }, { url: 'https://acme.example/about' }],
    })),
    pagespeed: wrap('pagespeed', () => resp('pagespeed', { website: 'https://acme.example', performance_score: 92 })),
    search_console: wrap('search_console', () => resp('search_console', {
      clicks: 1200, impressions: 45000, ctr: 0.027, position: 8.2,
      metrics: [{ query: 'web design', clicks: 100, impressions: 2000 }],
    })),
    bing_webmaster: wrap('bing_webmaster', () => resp('bing_webmaster', { clicks: 300, impressions: 9000 })),
    serp_research: wrap('serp_research', () => resp('serp_research', {
      competitors: [{ name: 'Rival Co', domain: 'rival.example', service_overlap: 0.8, confidence: 0.85, discovery_source: 'serp' }],
      rankings: [{ url: 'https://acme.example/', position: 3, keyword: 'web design lahore' }],
    })),
    keyword_research: wrap('keyword_research', () => resp('keyword_research', {
      keywords: [{ keyword: 'web design lahore', search_volume: 880, difficulty: 0.4, cpc: 1.2 }],
    })),
    social_discovery: wrap('social_discovery', () => resp('social_discovery', {
      social_profiles: [{ platform: 'LinkedIn', url: 'https://linkedin.com/company/acme-studio', name: 'Acme Studio' }],
    })),
    review_source: wrap('review_source', () => resp('review_source', {
      aggregate_rating: 4.5, review_count: 120,
      reviews: [{ rating: 5, text: 'Great service', date: '2026-11-01', url: 'https://reviews.example/r1', author: 'Ayesha' }],
    })),
    historical_web: wrap('historical_web', () => resp('historical_web', { domain: 'acme.example', captures: 12, first_capture: '2020-01-15' })),
  };
  for (const [key, fn] of Object.entries(overrides)) {
    adapters[key] = wrap(key, fn);
  }
  adapters.calls = calls;
  return adapters;
}

/** fs-backed run store (same {read, write} shape as the runner's store option). */
function fsStore(dir) {
  return {
    read: (runId) => {
      try { return JSON.parse(readFileSync(join(dir, `${runId}.json`), 'utf8')); } catch { return null; }
    },
    write: (runId, data) => { writeFileSync(join(dir, `${runId}.json`), JSON.stringify(data)); },
  };
}

// ---------------------------------------------------------------- 1. registry
check('registry: counts 26 nodes / 57 edges; validateRegistry() is empty', () => {
  assert.equal(NODES.length, 26);
  assert.equal(EDGES.length, 57);
  assert.deepEqual(validateRegistry(), []);
});

check('registry: JS snapshot is identical to backend/resources/data/acquisition-graph.json', () => {
  const json = JSON.parse(readFileSync('../backend/resources/data/acquisition-graph.json', 'utf8'));
  assert.deepEqual(ACQUISITION_GRAPH, json);
});

check('registry: node ids N001-N026 exact; edge ids E001-E034 / F001-F013 / G001-G010', () => {
  assert.deepEqual(NODES.map((n) => n.id), Array.from({ length: 26 }, (_, i) => `N${String(i + 1).padStart(3, '0')}`));
  assert.deepEqual(EDGES.filter((e) => e.id.startsWith('E')).map((e) => e.id), Array.from({ length: 34 }, (_, i) => `E${String(i + 1).padStart(3, '0')}`));
  assert.deepEqual(EDGES.filter((e) => e.id.startsWith('F')).map((e) => e.id), Array.from({ length: 13 }, (_, i) => `F${String(i + 1).padStart(3, '0')}`));
  assert.deepEqual(EDGES.filter((e) => e.id.startsWith('G')).map((e) => e.id), Array.from({ length: 10 }, (_, i) => `G${String(i + 1).padStart(3, '0')}`));
});

check('registry: mandatory 11 / optional branches 11 + preferred N007 / node names from the spec', () => {
  assert.deepEqual(mandatoryNodes(), ['N001', 'N002', 'N003', 'N017', 'N018', 'N019', 'N020', 'N021', 'N022', 'N023', 'N024']);
  assert.deepEqual(optionalNodes().sort(), ['N004', 'N005', 'N006', 'N007', 'N008', 'N009', 'N010', 'N011', 'N012', 'N013', 'N014', 'N015', 'N016']);
  assert.equal(getNode('N007').preferred, true);
  assert.equal(getNode('N001').name, 'BUSINESS_INPUT_NODE');
  assert.equal(getNode('N017').name, 'DATA_NORMALIZATION_NODE');
  assert.equal(getNode('N024').name, 'DATA_COMPLETENESS_NODE');
  assert.equal(getNode('N025').name, 'ACQUISITION_FAILURE_NODE');
  assert.equal(getNode('N026').name, 'FALLBACK_SOURCE_NODE');
  assert.equal(isMandatory('N002'), true);
  assert.equal(isOptional('N005'), true);
  assert.equal(isMandatory('N005'), false);
});

check('registry: N017 fan-in is exactly the 12 branch nodes; pipeline chain intact', () => {
  const fanIn = incoming('N017').filter((e) => e.kind === 'control').map((e) => e.source).sort();
  assert.deepEqual(fanIn, [...branchNodes()].sort());
  assert.equal(branchNodes().length, 12);
  for (let i = 0; i < 7; i++) {
    const chain = ['N017', 'N018', 'N019', 'N020', 'N021', 'N022', 'N023', 'N024'];
    assert.ok(outgoing(chain[i]).some((e) => e.target === chain[i + 1] && e.kind === 'control'));
  }
  assert.equal(getEdge('E001').source, 'N001');
  assert.equal(getEdge('E001').target, 'N002');
});

check('registry: failure edges 12 branch->N025, N025->N026, fallback edges 10; N011/N013 have no fallback', () => {
  assert.equal(failureEdges().length, 12);
  assert.deepEqual(failureEdges().map((e) => e.source).sort(), [...branchNodes()].sort());
  assert.ok(failureEdges().every((e) => e.target === 'N025' && e.kind === 'failure'));
  assert.ok(outgoing('N025').some((e) => e.target === 'N026'));
  assert.equal(fallbackEdges().length, 10);
  assert.ok(fallbackEdges().every((e) => e.source === 'N026' && e.kind === 'fallback'));
  assert.equal(fallbackFor('N011'), null);
  assert.equal(fallbackFor('N013'), null);
  assert.equal(fallbackFor('N009').id, 'N010');
  assert.equal(fallbackFor('N010').id, 'N011');
  assert.equal(fallbackFor('N004').id, 'N005');
});

check('levels: N001 level 0, N017 after every branch, N024 last; control edges acyclic', () => {
  const levels = topologicalLevels();
  const levelOf = {};
  levels.forEach((ns, i) => ns.forEach((n) => { levelOf[n] = i; }));
  assert.equal(levelOf.N001, 0);
  for (const b of branchNodes()) assert.ok(levelOf.N017 > levelOf[b], `N017 after ${b}`);
  assert.equal(levelOf.N024, levels.length - 1);
  assert.equal(topologicalOrder().length, 26);
});

// ---------------------------------------------------------------- 2. state machine
check('state machine: all 13 declared transitions are valid; undeclared rejected', () => {
  for (const t of ACQUISITION_GRAPH.states.transitions) {
    assert.equal(canTransition(t.from, t.to), true, `${t.from} -> ${t.to}`);
    assert.equal(validateTransition(t.from, t.to).ok, true);
    assert.ok(transitionReason(t.from, t.to));
  }
  assert.deepEqual(TERMINAL_STATES, ['COMPLETED', 'SKIPPED', 'CANCELLED']);
  for (const [from, to] of [['COMPLETED', 'RUNNING'], ['PENDING', 'COMPLETED'], ['SKIPPED', 'READY'], ['FAILED', 'COMPLETED']]) {
    assert.equal(canTransition(from, to), false, `${from} -> ${to}`);
  }
});

// ---------------------------------------------------------------- 3. fallback decisions
check('decideFallback: mandatory fails, fatal skips, recoverable uses the configured fallback, none configured skips', () => {
  assert.equal(decideFallback('N002', 'fatal').route, 'fail');
  assert.equal(decideFallback('N005', 'fatal').route, 'skip');
  assert.deepEqual(
    (({ route, fallback_node_id }) => ({ route, fallback_node_id }))(decideFallback('N005', 'recoverable')),
    { route: 'fallback', fallback_node_id: 'N004' },
  );
  assert.equal(decideFallback('N011', 'recoverable').route, 'skip');
  assert.equal(decideFallback('N009', 'transient').fallback_node_id, 'N010');
});

check('classifyError: timeout transient, invalid fatal, other recoverable, needs_key recoverable', () => {
  assert.equal(classifyError('source timeout after 30s'), 'transient');
  assert.equal(classifyError('rate limit exceeded'), 'transient');
  assert.equal(classifyError('invalid api key'), 'fatal');
  assert.equal(classifyError('something odd happened'), 'recoverable');
  assert.equal(classifyError('key not configured', 'needs_key'), 'recoverable');
  assert.equal(classifyError('x', 'fatal'), 'fatal');
});

check('fallback chains: identity / website discovery / search intelligence steps in order', () => {
  assert.deepEqual(fallbackChain('identity'), ['official_website', 'company_registry', 'google_places', 'licensed_provider', 'manual_confirmation']);
  assert.deepEqual(fallbackChain('website_discovery'), ['user_domain', 'search_result', 'directory', 'manual']);
  assert.deepEqual(fallbackChain('search_intelligence'), ['search_console', 'bing_webmaster', 'licensed_serp', 'unavailable']);
});

check('meaning guard: first-party -> SERP downgrades clicks/impressions/ctr; GSC -> Bing is Bing-specific, no downgrade', () => {
  const g = guardFallbackMeaning('N009', 'N011');
  assert.equal(g.allowed, true);
  assert.deepEqual(g.downgraded_fields, ['clicks', 'impressions', 'ctr']);
  assert.ok(g.note.includes('never substitutes for real Search Console clicks'));
  const b = guardFallbackMeaning('N009', 'N010');
  assert.deepEqual(b.downgraded_fields, []);
  assert.ok(b.note.includes('Bing-specific'));
  assert.deepEqual(guardFallbackMeaning('N004', 'N005').downgraded_fields, []);
});

// ---------------------------------------------------------------- 4. happy path
check('runner happy path: COMPLETED + complete, all 12 branches COMPLETED, outbox transitions declared', () => {
  const runner = new AcquisitionRunner('run-happy', INPUT, {});
  const result = runner.run(okAdapters());
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.completeness, 'complete');
  assert.equal(result.completeness_report.coverage, 1);
  assert.equal(result.states.N024, 'COMPLETED');
  for (const b of branchNodes()) assert.equal(result.states[b], 'COMPLETED', `${b} should complete`);
  assert.equal(result.states.N025, 'SKIPPED');
  assert.equal(result.states.N026, 'SKIPPED');
  assert.equal(result.domain, 'acme.example');
  assert.equal(result.domain_step, 'user_domain');
  assert.equal(result.identity.identity_confidence, 0.92);
  assert.ok(result.log.length > 26);
  assert.ok(result.outbox.length > 26);
  for (const ev of result.outbox) {
    if (ev.event !== 'node_state_changed') continue;
    assert.equal(canTransition(ev.from, ev.to), true, `${ev.node_id}: ${ev.from} -> ${ev.to}`);
  }
});

check('runner happy path: evidence + verification present; high-confidence legal_name fact verified', () => {
  const runner = new AcquisitionRunner('run-happy-2', INPUT, {});
  const result = runner.run(okAdapters());
  assert.ok(result.verification.results.length > 10);
  assert.ok(result.verification.verified.length >= 1);
  assert.ok(result.verification.verified.some((r) => r.field === 'legal_name' && r.claim_confidence >= 0.9));
  assert.ok(result.persistence.relationships.length > 0);
});

// ---------------------------------------------------------------- 5. optional failure / fallback / skipped
check('optional failure does not stop branches: N004+N005 fail, rest complete, run COMPLETED', () => {
  const adapters = okAdapters({
    company_registry: () => failedResp('company_registry', 'registry timeout'),
    google_places: () => failedResp('google_places', 'places timeout'),
  });
  const runner = new AcquisitionRunner('run-opt-fail', INPUT, {});
  const result = runner.run(adapters);
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.states.N004, 'SKIPPED');
  assert.equal(result.states.N005, 'SKIPPED');
  assert.equal(result.states.N007, 'COMPLETED');
  assert.equal(result.states.N009, 'COMPLETED');
  assert.ok(result.failures.N004);
  assert.ok(result.failures.N005);
});

check('fallback: pagespeed needs_key recovers via the website crawler', () => {
  const adapters = okAdapters({
    pagespeed: () => ({ ...resp('pagespeed', {}), status: 'needs_key', errors: ['PageSpeed key not configured'] }),
  });
  const runner = new AcquisitionRunner('run-fallback', INPUT, {});
  const result = runner.run(adapters);
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.states.N008, 'COMPLETED');
  assert.equal(result.outputs.N008.fallback_from, 'N007');
  assert.equal(result.branch_results.N008.source_id, 'website_crawler');
  assert.equal(result.states.N025, 'COMPLETED');
  assert.equal(result.states.N026, 'COMPLETED');
});

check('fallback chain (search intelligence): GSC -> Bing -> SERP in order, meaning guard downgrades first-party fields', () => {
  const adapters = okAdapters({
    search_console: () => failedResp('search_console', 'GSC timeout'),
    bing_webmaster: () => failedResp('bing_webmaster', 'Bing timeout'),
  });
  const runner = new AcquisitionRunner('run-search-chain', INPUT, {});
  const result = runner.run(adapters);
  assert.equal(result.states.N009, 'COMPLETED');
  assert.deepEqual(result.outputs.N009.fallback_chain, ['N010', 'N011']);
  assert.deepEqual(result.outputs.N009.meaning_guard.downgraded_fields, ['clicks', 'impressions', 'ctr']);
  assert.equal(result.branch_results.N009.source_id, 'serp_research');
});

check('fallback chain exhausted: all search sources fail -> unavailable-data status, no estimated metrics', () => {
  const adapters = okAdapters({
    search_console: () => failedResp('search_console', 'GSC timeout'),
    bing_webmaster: () => failedResp('bing_webmaster', 'Bing timeout'),
    serp_research: () => failedResp('serp_research', 'SERP provider down'),
  });
  const runner = new AcquisitionRunner('run-search-unavail', INPUT, {});
  const result = runner.run(adapters);
  assert.equal(result.states.N009, 'SKIPPED');
  assert.equal(result.outputs.N009.search_intelligence_status, 'unavailable');
  assert.equal(result.branch_results.N009, undefined);
});

check("contract 'skipped': CommonCrawl skipped is a clean non-failure, not missing data", () => {
  assert.deepEqual(validateAdapterResponse({ ...resp('historical_web', {}), status: 'skipped' }), []);
  assert.equal(validateAdapterResponse({ ...resp('historical_web', {}), status: 'bogus' }).length, 1);
  const adapters = okAdapters({
    historical_web: () => ({ ...resp('historical_web', {}), status: 'skipped' }),
  });
  const runner = new AcquisitionRunner('run-skipped', INPUT, {});
  const result = runner.run(adapters);
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.completeness, 'complete');
  assert.equal(result.states.N016, 'SKIPPED');
  assert.equal(result.failures.N016, undefined);
  assert.deepEqual(result.clean_skipped, ['N016']);
  assert.equal(result.completeness_report.coverage, 1);
  assert.equal(result.completeness_report.branches_skipped, 1);
  assert.equal(result.branch_results.N016, undefined);
});

// ---------------------------------------------------------------- 6. identity / merge / partial
check('mandatory identity failure fails the run', () => {
  const adapters = okAdapters({ identity: () => failedResp('identity', 'identity resolver failed') });
  const runner = new AcquisitionRunner('run-ident-fail', INPUT, {});
  const result = runner.run(adapters);
  assert.equal(result.status, 'FAILED');
  assert.equal(result.states.N002, 'FAILED');
  assert.notEqual(result.states.N024, 'COMPLETED');
});

check('identity below threshold pauses pending_identity; human confirmation resumes to completion', () => {
  const adapters = okAdapters({
    identity: () => resp('identity', {
      business_name: 'Acme Studio', official_domain: 'https://acme.example',
      website: 'https://acme.example', identity_confidence: 0.5,
    }),
  });
  const runner = new AcquisitionRunner('run-pending-ident', INPUT, {});
  const paused = runner.run(adapters);
  assert.equal(paused.status, 'PENDING_IDENTITY');
  assert.equal(paused.paused_node, 'N002');
  assert.equal(paused.states.N002, 'WAITING_FOR_APPROVAL');
  assert.notEqual(paused.states.N024, 'COMPLETED');
  const resumed = runner.resumeWithConfirmedIdentity({ business_name: 'Acme Studio', website: 'https://acme.example' }, adapters);
  assert.equal(resumed.ok, true);
  assert.equal(resumed.status, 'COMPLETED');
  assert.equal(resumed.states.N002, 'COMPLETED');
  assert.equal(resumed.identity.verification_status, 'human_confirmed');
});

check('partial run: website crawl fails (fallback fails too) -> PARTIAL, never complete', () => {
  const adapters = okAdapters({
    website_crawler: () => failedResp('website_crawler', 'crawl failed'),
    historical_web: () => failedResp('historical_web', 'no captures'),
  });
  const runner = new AcquisitionRunner('run-partial', INPUT, {});
  const result = runner.run(adapters);
  assert.equal(result.status, 'PARTIAL');
  assert.equal(result.completeness, 'partial');
  assert.notEqual(result.completeness, 'complete');
  assert.equal(result.states.N007, 'SKIPPED');
  assert.equal(result.states.N008, 'SKIPPED');
  assert.ok(result.completeness_report.missing_mandatory.includes('website_crawl'));
  assert.equal(result.states.N024, 'COMPLETED');
});

check('merge gate: all branches fail -> run FAILED, N017 never completes', () => {
  const failAll = {};
  for (const sid of ['company_registry', 'google_places', 'website_crawler', 'pagespeed', 'search_console', 'bing_webmaster', 'serp_research', 'keyword_research', 'social_discovery', 'review_source', 'historical_web']) {
    failAll[sid] = () => failedResp(sid, `${sid} down`);
  }
  const runner = new AcquisitionRunner('run-merge-fail', INPUT, {});
  const result = runner.run(okAdapters(failAll));
  assert.equal(result.status, 'FAILED');
  assert.equal(result.states.N017, 'FAILED');
  assert.notEqual(result.states.N024, 'COMPLETED');
});

// ---------------------------------------------------------------- 7. resume after interruption
check('resume after interruption: interrupt mid-run, resume, completes with no duplicated branch work', () => {
  const dir = mkdtempSync(join(tmpdir(), 'acq-resume-'));
  const store = fsStore(dir);
  const adapters = okAdapters();
  const runner = new AcquisitionRunner('run-resume', INPUT, { store, interrupt_after_node: 'N005' });
  const interrupted = runner.run(adapters);
  assert.equal(interrupted.status, 'INTERRUPTED');
  assert.equal(adapters.calls.company_registry, 1);
  assert.equal(adapters.calls.google_places, 1);
  assert.equal(adapters.calls.website_crawler ?? 0, 0);
  assert.equal(readFileSync(join(dir, 'run-resume.json'), 'utf8').includes('"INTERRUPTED"'), true);
  const resumed = AcquisitionRunner.resume('run-resume', adapters, { store });
  assert.equal(resumed.status, 'COMPLETED');
  assert.equal(resumed.completeness, 'complete');
  assert.equal(adapters.calls.company_registry, 1, 'completed branch must not be re-fetched');
  assert.equal(adapters.calls.google_places, 1, 'completed branch must not be re-fetched');
  assert.equal(adapters.calls.website_crawler, 1);
  assert.equal(resumed.states.N024, 'COMPLETED');
});

// ---------------------------------------------------------------- 8. pipeline: normalize / resolve / dedup / quality
check('normalize: adapter data + evidence become facts with source and confidence; failed/needs_key contribute nothing', () => {
  const { entities, errors } = normalizeEntities({
    N004: resp('company_registry', { business_name: 'Acme', website: 'https://acme.example' }),
    N005: { ...resp('google_places', {}), status: 'needs_key' },
    N016: { ...resp('historical_web', {}), status: 'skipped' },
  });
  assert.deepEqual(errors, []);
  assert.ok(entities.some((e) => e.type === 'business'));
  assert.ok(entities.some((e) => e.type === 'website'));
  const business = entities.find((e) => e.type === 'business');
  assert.ok(business.facts.every((f) => f.source_id === 'company_registry'));
  assert.ok(!entities.some((e) => e.source_id === 'google_places' || e.source_id === 'historical_web'));
});

check('entity resolution: Company A / Company A LLC / Company A Services do NOT merge on name similarity alone', () => {
  const mk = (name, website) => ({ type: 'business', fields: { name, website }, facts: [], source_id: 'company_registry' });
  const { entities, merges } = resolveEntities([
    mk('Company A', 'https://companya.example'),
    mk('Company A LLC', 'https://company-a-llc.example'),
    mk('Company A Services', 'https://companya.example'),
  ]);
  assert.equal(entities.length, 2);
  assert.equal(merges, 1);
  const merged = entities.find((e) => (e.originals ?? []).length === 2);
  assert.ok(merged, 'merged record keeps the source originals');
  assert.equal(merged.originals.length, 2);
  assert.equal(entitiesMatch(mk('Company A', 'https://a.example'), mk('Company A LLC', 'https://b.example')), false);
  assert.equal(entitiesMatch(mk('Company A', 'https://a.example'), mk('Company A', 'https://a.example')), true);
});

check('dedup: same fact from 2 sources becomes one fact, sources merged, counted once', () => {
  const entity = {
    type: 'business', fields: { name: 'Acme', phone: '+92-300-1234567' },
    facts: [
      { field: 'phone', value: '+92-300-1234567', source_id: 'google_places', fetched_at: NOW, confidence: 0.8 },
      { field: 'phone', value: '+92-300-1234567', source_id: 'website_crawler', fetched_at: NOW, confidence: 0.9 },
      { field: 'name', value: 'Acme', source_id: 'google_places', fetched_at: NOW, confidence: 0.8 },
    ],
    source_id: 'google_places',
  };
  const { entities, duplicates_removed } = dedupFacts([entity]);
  assert.equal(duplicates_removed, 1);
  assert.equal(entities[0].facts.length, 2);
  const phone = entities[0].facts.find((f) => f.field === 'phone');
  assert.deepEqual([...phone.source_ids].sort(), ['google_places', 'website_crawler']);
  assert.equal(phone.confidence, 0.9);
});

check('quality: a fact without a source is rejected and listed, never silently dropped', () => {
  const { entities, valid, rejected } = validateQuality([{
    type: 'business', fields: {},
    facts: [
      { field: 'phone', value: '123', source_id: '', fetched_at: NOW, confidence: 0.9 },
      { field: 'name', value: 'Acme', source_id: 'google_places', fetched_at: NOW, confidence: 0.9 },
    ],
    source_id: 'google_places',
  }]);
  assert.equal(valid, false);
  assert.equal(rejected.length, 1);
  assert.ok(rejected[0].reason.includes('no source_id'));
  assert.equal(entities[0].facts.length, 1);
});

check('evidence: one record per fact with evidence_id, fact, source_id, fetched_at, confidence', () => {
  const evidence = generateEvidence([{
    type: 'business', fields: { name: 'Acme' },
    facts: [{ field: 'name', value: 'Acme', source_id: 'google_places', fetched_at: NOW, confidence: 0.9 }],
    source_id: 'google_places',
  }]);
  assert.equal(evidence.length, 1);
  assert.equal(evidence[0].evidence_id, 'EV-0001');
  assert.equal(evidence[0].fact.field, 'name');
  assert.equal(evidence[0].source_id, 'google_places');
});

check('verification: >=1 independent SUPPORTS at 0.8 verifies; a conflicting value blocks it and records the conflict', () => {
  const good = verifySources([{
    type: 'business', fields: { name: 'Acme', website: 'https://acme.example' },
    facts: [{ field: 'name', value: 'Acme', source_id: 'google_places', fetched_at: NOW, confidence: 0.9 }],
    source_id: 'google_places',
  }], []);
  assert.equal(good.verified.length, 1);
  assert.equal(good.unverified.length, 0);
  const conflicted = verifySources([
    { type: 'business', fields: { name: 'Acme', website: 'https://x.example' }, facts: [{ field: 'phone', value: '111', source_id: 'google_places', fetched_at: NOW, confidence: 0.9 }], source_id: 'google_places' },
    { type: 'business', fields: { name: 'Acme', website: 'https://x.example' }, facts: [{ field: 'phone', value: '222', source_id: 'google_places', fetched_at: NOW, confidence: 0.9 }], source_id: 'google_places' },
  ], []);
  assert.equal(conflicted.verified.length, 0);
  assert.ok(conflicted.conflicts.length >= 1);
  assert.equal(conflicted.conflicts[0].resolution.escalated, true);
  assert.equal(conflicted.conflicts[0].resolution.preserved.length, 2);
});

check('verification: support below 0.8 does not verify (PARTIALLY_VERIFIED)', () => {
  const r = verifyClaim('C01', [{ evidence_id: 'EV01', relation: 'SUPPORTS', confidence: 0.5, source_id: 'S01' }]);
  assert.equal(r.verified, false);
  assert.equal(r.independent_supports, 0);
});

// ---------------------------------------------------------------- 9. quality engine (section 16)
check('quality: source reliability, claim confidence and data completeness stay three separate measurements', () => {
  assert.deepEqual(QUALITY_STATUSES, ['VERIFIED', 'PARTIALLY_VERIFIED', 'UNVERIFIED', 'CONFLICTING', 'STALE', 'REJECTED', 'NOT_AVAILABLE']);
  const a = assessFact(
    { field: 'name', value: 'Acme', source_id: 'company_registry', fetched_at: NOW, confidence: 0.95 },
    [{ evidence_id: 'EV01', relation: 'SUPPORTS', confidence: 0.95, source_id: 'company_registry' }],
    { source_id: 'company_registry' },
    ['name', 'website'], ['name', 'website'],
  );
  assert.ok('source_reliability' in a && 'claim_confidence' in a && 'data_completeness' in a);
  assert.ok(!('score' in a) && !('quality_score' in a), 'measurements are never collapsed into one number');
  assert.equal(a.status, 'VERIFIED');
  assert.equal(a.data_completeness, 1);
  const src = evaluateSource({ source_id: 'company_registry' });
  assert.ok(src.source_reliability >= 0.9);
});

check('quality: LLM self-reported confidence is NOT verification', () => {
  const r = evaluateClaim({ field: 'name', value: 'Acme', llm_confidence: 0.99 }, []);
  assert.equal(r.status, 'UNVERIFIED');
  assert.ok(r.reasons.some((x) => x.includes('llm_confidence')));
  const c = evaluateCompleteness(['name'], ['name', 'website']);
  assert.equal(c.data_completeness, 0.5);
  assert.deepEqual(c.missing, ['website']);
});

check('quality conflict: equal authority escalates, both records preserved; higher-authority direct source wins', () => {
  const now = new Date().toISOString();
  const tied = resolveConflict([
    { record_id: 'R1', value: '2012', source_id: 'company_registry', retrieved_at: now, direct: true },
    { record_id: 'R2', value: '2015', source_id: 'company_registry', retrieved_at: now, direct: true },
  ]);
  assert.equal(tied.resolution, 'escalated');
  assert.equal(tied.escalated, true);
  assert.equal(tied.human_review, true);
  assert.equal(tied.status, 'CONFLICTING');
  assert.equal(tied.preserved.length, 2);
  assert.equal(tied.winning_record, null);
  assert.equal(tied.steps.length, 6);
  const won = resolveConflict([
    { record_id: 'R1', value: '2012', source_id: 'company_registry', retrieved_at: now, direct: true },
    { record_id: 'R2', value: '2015', source_id: 'google_places', retrieved_at: now, direct: false },
  ]);
  assert.equal(won.resolution, 'resolved');
  assert.equal(won.winning_record.source_id, 'company_registry');
  assert.equal(won.preserved.length, 2, 'losing record is preserved, not deleted');
});

check('quality freshness: domain data goes stale after its TTL; business data never goes stale by age', () => {
  const twoDaysAgo = new Date(Date.now() - 2 * 86400 * 1000).toISOString();
  assert.equal(isStale({ entity_type: 'BusinessDomain', source_timestamp: twoDaysAgo }), true);
  assert.equal(isStale({ entity_type: 'Business', source_timestamp: twoDaysAgo }), false);
  assert.equal(isStale({ entity_type: 'RawSourceRecord', source_timestamp: twoDaysAgo }), false);
});

// ---------------------------------------------------------------- 10. schema (section 15) + relationships (section 20)
check('schema: all 17 section-15 entity types present, every record carries the 9 common fields', () => {
  const runner = new AcquisitionRunner('run-schema', INPUT, {});
  const result = runner.run(okAdapters());
  const records = result.persistence.schema_records;
  assert.deepEqual(Object.keys(records).sort(), [...SCHEMA_ENTITIES].sort());
  for (const [type, list] of Object.entries(records)) {
    for (const rec of list) {
      for (const field of COMMON_FIELDS) assert.ok(field in rec, `${type} record missing ${field}`);
      assert.equal(rec.entity_type, type);
    }
  }
  assert.equal(records.Business.length, 1);
  assert.equal(records.Business[0].data.name, 'Acme Studio');
  assert.equal(records.ResearchSource.length, 11);
  assert.equal(records.RawSourceRecord.length, 11);
  assert.equal(records.AcquisitionJob.length, 1);
  assert.ok(records.BusinessFact.length > 10);
  assert.ok(records.Evidence.length > 10);
  assert.ok(records.SearchMetric.some((m) => m.data.evidence_type === 'first-party'));
  assert.ok(records.SearchMetric.some((m) => m.data.evidence_type === 'estimated'));
  assert.ok(records.SearchMetric.some((m) => m.data.evidence_type === 'observed'));
});

check('relationships: all 13 section-20 relationship types present, every one carries provenance from N023', () => {
  const runner = new AcquisitionRunner('run-rels', INPUT, {});
  const result = runner.run(okAdapters());
  const rels = result.persistence.relationships;
  const names = new Set(rels.map((r) => r.relationship));
  for (const name of ['IDENTIFIED_BY', 'DISCOVERED_THROUGH', 'OWNS_DOMAIN', 'RESOLVES_TO', 'CONTAINS', 'DESCRIBES', 'TARGETS', 'HAS_PROFILE', 'HAS_COMPETITOR', 'SUPPORTS', 'PRODUCED', 'NORMALIZED_TO', 'VERIFIED_BY']) {
    assert.ok(names.has(name), `missing relationship ${name}`);
  }
  for (const r of rels) {
    assert.equal(r.provenance.created_by_node, 'N023');
    assert.ok(r.provenance.analysis_id);
  }
  assert.ok(rels.some((r) => r.relationship === 'IDENTIFIED_BY' && r.provenance.record_kind === 'company_registry_record'));
});

// ---------------------------------------------------------------- 11. completeness gate
check('completeness: complete case, missing mandatory field, and skipped-branch exclusion', () => {
  const entities = [{
    type: 'business', fields: { name: 'Acme', website: 'https://acme.example' },
    facts: [
      { field: 'name', value: 'Acme', source_id: 'google_places', fetched_at: NOW, confidence: 0.9 },
      { field: 'website', value: 'https://acme.example', source_id: 'google_places', fetched_at: NOW, confidence: 0.9 },
    ],
    source_id: 'google_places',
  }];
  const states = { N004: 'COMPLETED', N005: 'COMPLETED' };
  const ok = completeness(entities, states, { business_name: 'Acme' }, false, ['N004', 'N005']);
  assert.equal(ok.complete, true);
  assert.equal(ok.coverage, 1);
  const missing = completeness(
    [{ type: 'business', fields: { name: 'Acme' }, facts: [{ field: 'name', value: 'Acme', source_id: 'google_places', fetched_at: NOW, confidence: 0.9 }], source_id: 'google_places' }],
    states, { business_name: 'Acme' }, false, ['N004', 'N005'],
  );
  assert.equal(missing.complete, false);
  assert.ok(missing.missing_mandatory.includes('business.website'));
  const skipped = completeness(entities, { N004: 'COMPLETED', N005: 'SKIPPED' }, { business_name: 'Acme' }, false, ['N004', 'N005'], ['N005']);
  assert.equal(skipped.complete, true);
  assert.equal(skipped.coverage, 1);
  assert.equal(skipped.branches_skipped, 1);
  const noWebsite = completeness(entities, states, { business_name: 'Acme' }, true, ['N004', 'N005']);
  assert.equal(noWebsite.complete, false);
  assert.ok(noWebsite.missing_mandatory.includes('website_crawl'));
});

check('metrics: GSC/Bing are first-party, SERP rankings observed, keyword volumes estimated', () => {
  const gsc = metricsFromResponse('N009', resp('search_console', { clicks: 10, impressions: 100 }));
  assert.ok(gsc.every((m) => m.evidence_type === 'first-party' && m.search_engine === 'google'));
  const bing = metricsFromResponse('N010', resp('bing_webmaster', { clicks: 5 }));
  assert.ok(bing.every((m) => m.search_engine === 'bing'));
  const serp = metricsFromResponse('N011', resp('serp_research', { rankings: [{ url: 'https://x.example/', position: 2 }] }));
  assert.equal(serp[0].evidence_type, 'observed');
  const kw = metricsFromResponse('N012', resp('keyword_research', { keywords: [{ keyword: 'x', search_volume: 100 }] }));
  assert.equal(kw[0].evidence_type, 'estimated');
});

console.log(results.join('\n'));
console.log(`\nacquisition: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
