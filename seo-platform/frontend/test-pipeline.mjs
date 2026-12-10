// Node tests for the intelligence pipeline (frontend/src/lib/pipeline.js).
// Run:  node test-pipeline.mjs        (from frontend/)
// Not part of the Vite bundle. Exit code 0 = all pass.
//
// Covers: stage result shape, N012 merge (required vs optional inputs),
// N014 verification rule, N017 inferred vs confirmed, N019 scoring
// (graph formula) + WAT priority carried as a label, client fallback flag
// when the service is unreachable (mocked fetch), LLM adapter falls back
// to rule-based without a key.
import assert from 'node:assert/strict';
import {
  STAGES, stageResult, skipped, failed, verifyClaim, scoreRecommendation,
  watScaleToUnit, rootCauseStatus, normalizeDataset, confidenceToNumeric,
  createWatClient, sampleIssues, sampleRootCauses, runStage, runAll, llmAvailable,
} from './src/lib/pipeline.js';

let pass = 0, fail = 0;
const results = [];
const pending = [];
function check(name, fn) {
  try { fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}
function checkAsync(name, fn) {
  pending.push((async () => {
    try { await fn(); pass++; results.push(`ok   ${name}`); }
    catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
  })());
}

// 1. Stage result shape
check('shape: stageResult has the exact contract keys', () => {
  const r = stageResult('COMPLETED', { a: 1 }, [{ id: 'ev-1' }], [{ id: 'claim-1' }], ['log line']);
  assert.deepEqual(Object.keys(r).sort(), ['claims', 'evidence', 'log', 'output', 'status']);
  assert.equal(r.status, 'COMPLETED');
  assert.deepEqual(r.output, { a: 1 });
});
check('shape: skipped/failed use the contract statuses', () => {
  assert.equal(skipped('nope').status, 'SKIPPED');
  assert.equal(failed('boom').status, 'FAILED');
  assert.ok(skipped('nope').log[0].includes('nope'));
});
check('shape: every stage id N001-N019 is registered', () => {
  const ids = Object.keys(STAGES);
  assert.equal(ids.length, 19);
  assert.equal(ids[0], 'N001');
  assert.equal(ids[18], 'N019');
  assert.equal(STAGES.N005[2], true); // optional
  assert.equal(STAGES.N010[2], true);
  assert.equal(STAGES.N011[2], true);
  assert.equal(STAGES.N012[2], false); // merge is required
});

// 2. N012 merge
check('N012: merge requires N008 + N009', () => {
  assert.equal(normalizeDataset({ techFindings: null, contentFindings: [] }), null);
  assert.equal(normalizeDataset({ techFindings: [], contentFindings: null }), null);
});
check('N012: required inputs merge; optional inputs excluded when not completed', () => {
  const tech = [{ id: 'tech-1' }];
  const content = [{ id: 'content-1' }];
  const d = normalizeDataset({ techFindings: tech, contentFindings: content,
    companyFacts: [{ id: 'fact-1' }], competitorInsights: [{ id: 'insight-1' }],
    optionalIncluded: { company_research: false, competitor_analysis: false } });
  assert.deepEqual(d.tech_findings, tech);
  assert.deepEqual(d.content_findings, content);
  assert.deepEqual(d.company_facts, []);
  assert.deepEqual(d.competitor_insights, []);
  assert.deepEqual(d.totals, { tech: 1, content: 1 });
});
check('N012: optional inputs included only when their stage completed', () => {
  const d = normalizeDataset({ techFindings: [{ id: 't' }], contentFindings: [{ id: 'c' }],
    companyFacts: [{ id: 'fact-1' }], competitorInsights: [{ id: 'insight-1' }],
    optionalIncluded: { company_research: true, competitor_analysis: false } });
  assert.equal(d.company_facts.length, 1);
  assert.deepEqual(d.competitor_insights, []);
  assert.equal(d.optional_included.company_research, true);
});
checkAsync('N012: runStage fails without required N008/N009 outputs', async () => {
  const r = await runStage('N012', {});
  assert.equal(r.status, 'FAILED');
  assert.match(r.log[0], /N008/);
});

// 3. N014 verification rule
check('N014: verified with >=1 independent SUPPORTS at >=0.8, no CONTRADICTS', () => {
  const v = verifyClaim([{ source: 'Website Analysis Tool', confidence: 0.9 }], []);
  assert.equal(v.verified, true);
  assert.equal(v.verification_status, 'verified');
});
check('N014: NOT verified when best SUPPORTS is below 0.8', () => {
  const v = verifyClaim([{ source: 'Website Analysis Tool', confidence: 0.65 }], []);
  assert.equal(v.verified, false);
  assert.match(v.reason, /0\.8/);
});
check('N014: NOT verified when a CONTRADICTS is unresolved', () => {
  const v = verifyClaim(
    [{ source: 'Website Analysis Tool', confidence: 0.97 }, { source: 'Company registry', confidence: 0.9 }],
    [{ type: 'CONTRADICTS', resolved: false }]);
  assert.equal(v.verified, false);
  assert.equal(v.unresolved_contradictions, 1);
});
check('N014: verified again once the CONTRADICTS is resolved (superseded)', () => {
  const v = verifyClaim(
    [{ source: 'Website Analysis Tool', confidence: 0.97 }],
    [{ type: 'CONTRADICTS', resolved: true }]);
  assert.equal(v.verified, true);
});
check('N014: two SUPPORTS from the SAME source do not count as independent', () => {
  // Same source twice: only one independent source, but the rule needs >=1
  // independent source — one is enough; this checks the count is 1, not 2.
  const v = verifyClaim([
    { source: 'Website Analysis Tool', confidence: 0.9 },
    { source: 'Website Analysis Tool', confidence: 0.9 },
  ], []);
  assert.equal(v.supporting_sources, 1);
  assert.equal(v.verified, true);
});
check('N014: confidence labels map Confirmed/Likely/Needs manual check', () => {
  assert.equal(confidenceToNumeric('Confirmed'), 0.9);
  assert.equal(confidenceToNumeric('Likely'), 0.65);
  assert.equal(confidenceToNumeric('Needs manual check'), 0.4);
  // Only Confirmed reaches the 0.8 threshold on its own.
  assert.ok(confidenceToNumeric('Confirmed') >= 0.8);
  assert.ok(confidenceToNumeric('Likely') < 0.8);
});

// 4. N017 inferred vs confirmed
check('N017: confirmed needs confidence >= 0.85 AND direct evidence', () => {
  const s = rootCauseStatus(0.91, true);
  assert.equal(s.status, 'confirmed');
  assert.equal(s.report_wording, 'Cause: ');
});
check('N017: inferred when confidence is below 0.85 even with evidence', () => {
  assert.equal(rootCauseStatus(0.62, true).status, 'inferred');
});
check('N017: inferred when confidence is high but there is no direct evidence', () => {
  assert.equal(rootCauseStatus(0.91, false).status, 'inferred');
});
check('N017: inferred wording says "likely cause, not yet confirmed"', () => {
  assert.match(rootCauseStatus(0.62, false).report_wording, /Likely cause, not yet confirmed/);
});
check('N017: boundary 0.85 with direct evidence confirms', () => {
  assert.equal(rootCauseStatus(0.85, true).status, 'confirmed');
  assert.equal(rootCauseStatus(0.849, true).status, 'inferred');
});

// 5. N019 scoring (graph formula) + WAT priority as a label
check('N019: graph formula 0.35*impact + 0.25*urgency + 0.25*confidence + 0.15*(1-effort)', () => {
  // impact .9, urgency .9, confidence .92, effort .3 -> .35*.9 + .25*.9 + .25*.92 + .15*.7 = .875
  assert.equal(scoreRecommendation(0.9, 0.9, 0.92, 0.3), 0.875);
  assert.equal(scoreRecommendation(0, 0, 0, 1), 0);
  assert.equal(scoreRecommendation(1, 1, 1, 0), 1);
});
check('N019: effort lowers the score (1-effort term)', () => {
  assert.ok(scoreRecommendation(0.8, 0.8, 0.8, 0.2) > scoreRecommendation(0.8, 0.8, 0.8, 0.9));
});
check('N019: WAT 1-5 impact/effort normalise to 0-1', () => {
  assert.equal(watScaleToUnit(5), 1);
  assert.equal(watScaleToUnit(1), 0.2);
  assert.equal(watScaleToUnit(3), 0.6);
});
checkAsync('N019: runStage ranks by graph score and keeps WAT priority as a label only', async () => {
  const r = await runStage('N019', {
    N018: { recommendations: [
      { id: 'rec-1', title: 'A', impact: 0.5, urgency: 0.5, confidence: 0.5, effort: 0.5, wat_priority: 99.9, wat_category: 'Critical' },
      { id: 'rec-2', title: 'B', impact: 0.9, urgency: 0.9, confidence: 0.9, effort: 0.2, wat_priority: 1.0, wat_category: 'Nice to have' },
    ] },
  });
  assert.equal(r.status, 'COMPLETED');
  const ranked = r.output.ranked_recommendations;
  assert.equal(ranked[0].id, 'rec-2'); // graph score wins, not the WAT label
  assert.equal(ranked[1].id, 'rec-1');
  assert.equal(ranked[0].rank, 1);
  assert.equal(ranked[1].wat_priority, 99.9); // label carried through, not used for ordering
  assert.ok(ranked[0].score > ranked[1].score);
});

// 6. Client fallback flag (mocked fetch)
const failingFetch = async () => { throw new Error('connect ECONNREFUSED 127.0.0.1:8000'); };
checkAsync('client: fallback flag when the service is unreachable (startCrawl)', async () => {
  const client = createWatClient({ fetchImpl: failingFetch });
  const r = await client.startCrawl('https://example.com');
  assert.equal(r.source, 'fallback');
  assert.ok(r.fallback_reason.includes('unreachable'));
  assert.equal(r.crawl.source, 'fallback');
});
checkAsync('client: fallback flag on getSummary/getIssues/getRootCauses', async () => {
  const client = createWatClient({ fetchImpl: failingFetch });
  const s = await client.getSummary(42);
  assert.equal(s.source, 'fallback');
  assert.equal(s.summary.totals.crawled, 12); // sample, flagged
  const i = await client.getIssues(42);
  assert.equal(i.source, 'fallback');
  assert.deepEqual(i.issues, sampleIssues());
  const rc = await client.getRootCauses(42);
  assert.equal(rc.source, 'fallback');
  assert.deepEqual(rc.root_causes, sampleRootCauses());
});
checkAsync('client: startCrawl ALWAYS sends confirm_permission: true', async () => {
  let sentBody = null;
  const capturingFetch = async (url, opts) => {
    sentBody = JSON.parse(opts.body);
    return { ok: true, status: 201, text: async () => JSON.stringify({ id: 7, status: 'queued' }) };
  };
  const client = createWatClient({ fetchImpl: capturingFetch });
  const r = await client.startCrawl('https://example.com', { confirm_permission: false, max_pages: 50 });
  assert.equal(r.source, 'live');
  assert.equal(sentBody.confirm_permission, true); // caller cannot override it
  assert.equal(sentBody.max_pages, 50);
});
checkAsync('client: live path returns source live when fetch succeeds', async () => {
  const okFetch = async () => ({ ok: true, status: 200, text: async () => JSON.stringify({ id: 42, status: 'done', totals: { crawled: 5 } }) });
  const client = createWatClient({ fetchImpl: okFetch });
  const s = await client.getSummary(42);
  assert.equal(s.source, 'live');
  assert.equal(s.summary.status, 'done');
});

// 7. LLM adapter falls back to rule-based without a key
check('LLM: frontend never holds a key — llmAvailable() is false', () => {
  assert.equal(llmAvailable(), false);
});
checkAsync('LLM: N004/N009/N013/N016 run rule-based and report llm_used false', async () => {
  const n004 = await runStage('N004', { N002: { business_id: 'biz-1' } });
  assert.equal(n004.status, 'COMPLETED');
  assert.equal(n004.output.llm_used, false);
  const n009 = await runStage('N009', { N007: { pages: [{ url: 'https://example.com/a', status: 200, indexable: true, word_count: 120, title: '' }] } });
  assert.equal(n009.status, 'COMPLETED');
  assert.equal(n009.output.llm_used, false);
  assert.ok(n009.output.content_findings.length >= 1);
  const n013 = await runStage('N013', { N012: { normalized_dataset: { tech_findings: [{ title: 'X', key: 'k', confidence_numeric: 0.9, pages: [] }], content_findings: [] } } });
  assert.equal(n013.status, 'COMPLETED');
  assert.equal(n013.output.llm_used, false);
  const n016 = await runStage('N016', { N014: { verified_evidence: [{ id: 'claim-1', text: 'X', verified: true }] } });
  assert.equal(n016.status, 'COMPLETED');
  assert.equal(n016.output.llm_used, false);
  assert.equal(n016.output.findings.length, 1);
});

// 8. End-to-end rule-based run with the unreachable service (fallback)
checkAsync('runAll: full N001-N019 run completes on fallback data', async () => {
  const wat = createWatClient({ fetchImpl: failingFetch });
  const results = await runAll({
    input: { business_name: 'Example Ltd', website: 'https://example.com' },
    run_id: 'run-test-1',
  }, wat);
  assert.equal(results.N001.status, 'COMPLETED');
  assert.equal(results.N005.status, 'SKIPPED'); // optional, not requested
  assert.equal(results.N010.status, 'SKIPPED');
  assert.equal(results.N011.status, 'SKIPPED');
  assert.equal(results.N007.output.wat_source, 'fallback');
  assert.equal(results.N008.output.wat_source, 'fallback');
  assert.equal(results.N012.status, 'COMPLETED'); // merge works without optionals
  assert.equal(results.N012.output.normalized_dataset.optional_included.company_research, false);
  assert.equal(results.N014.status, 'COMPLETED');
  assert.ok(results.N014.output.total_claims >= 1);
  assert.equal(results.N019.status, 'COMPLETED');
  assert.ok(results.N019.output.ranked_recommendations.length >= 1);
  // N015 browser-side returns the graph payload for the backend to persist.
  assert.equal(results.N015.status, 'COMPLETED');
  assert.ok(results.N015.output.path.includes('evidence-graph.json'));
});

await Promise.all(pending);
console.log(results.join('\n'));
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
