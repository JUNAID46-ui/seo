// Node tests for the intelligence-run wiring N020–N024
// (frontend/src/lib/intelligence.js + workflowEngine.js).
// Run:  node test-intelligence.mjs       (from frontend/)
// Not part of the Vite bundle. Exit code 0 = all pass.
//
// Covers: run start -> all nodes complete (stub pipeline results),
// manifest evidence refs + chart datasets, QA gate blocks publish below
// 0.8, approval pause + approve(true) resumes to publish + approve(false)
// cancels, publishing labels only verified claims verified, QA failure
// routes to recovery and re-renders, design adapter spec validity.
// The PHP mirror is backend/tests/Unit/IntelligenceRunTest.php
// (written only — no PHP in this VM).
import assert from 'node:assert/strict';
import {
  WorkflowEngine, verifiedClaimsOnly,
} from './src/lib/workflowEngine.js';
import { scoreRecommendation } from './src/lib/pipeline.js';
import {
  QA_MIN_CONFIDENCE, EXPECTED_SECTIONS,
  buildIntelligenceManifest, qaCheckIntelligence,
  publishIntelligenceReport, manifestToDocument,
  createIntelligenceStageRunner,
} from './src/lib/intelligence.js';
import { validateDesignSpec } from './src/lib/designEngine.js';

let pass = 0, fail = 0;
const results = [];
function check(name, fn) {
  try { fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}

// ---------------------------------------------------------------- fixtures
// Pipeline results as runAll() would return them for Acme Studio when the
// Website Analysis Tool service is unreachable (flagged fallback sample).
// `verifiedConf` sets the supporting-evidence confidence of the verified
// claims; `flagged` adds unverified claims (Likely 0.65 support).
function fakePipelineResults({ verifiedConf = 0.9, flagged = true } = {}) {
  const claims = [
    { id: 'claim-1', text: '2 pages have no title', finding_key: 'title-missing', evidence_ids: ['ev-1'], source: 'Website Analysis Tool' },
    { id: 'claim-2', text: '1 broken internal link', finding_key: 'broken-internal', evidence_ids: ['ev-2'], source: 'Website Analysis Tool' },
    { id: 'claim-3', text: 'Slow server response on 3 pages', finding_key: 'slow-ttfb', evidence_ids: ['ev-3'], source: 'Website Analysis Tool' },
    { id: 'claim-4', text: 'Thin content: https://acme-studio.example/services/a (210 words)', finding_key: 'thin-content', evidence_ids: ['ev-4'], source: 'Website Analysis Tool' },
    { id: 'claim-5', text: 'Missing title: https://acme-studio.example/services/a', finding_key: 'title-missing', evidence_ids: ['ev-5'], source: 'Website Analysis Tool' },
  ];
  const conf = (id) => (id === 'claim-3' || id === 'claim-4' ? 0.65 : verifiedConf);
  // Claims 1, 2, 5 carry a verified status; 3 and 4 do not. With
  // verifiedConf < 0.8 the verified claims rest on weak (0.7) evidence —
  // exactly what the QA gate (min_confidence >= 0.8) must catch.
  const verified = (id) => ['claim-1', 'claim-2', 'claim-5'].includes(id);
  const evidence = claims.map((c, i) => ({
    id: `ev-${i + 1}`, claim_id: c.id, type: 'SUPPORTS', source: 'Website Analysis Tool',
    source_url: 'https://acme-studio.example/services/a', value: c.text,
    confidence: conf(c.id), confidence_label: conf(c.id) >= 0.8 ? 'Confirmed' : 'Likely',
    verification_method: 'tool_check',
  }));
  const verifiedEvidence = claims.map((c) => ({
    ...c, verified: verified(c.id), verification_status: verified(c.id) ? 'verified' : 'unverified',
    supporting_sources: 1, strong_supports: verified(c.id) ? 1 : 0, unresolved_contradictions: 0,
    reason: verified(c.id) ? 'At least one independent SUPPORTS at confidence >= 0.8 and no unresolved CONTRADICTS.' : 'No SUPPORTS at confidence >= 0.8.',
  }));
  const keptClaims = flagged ? claims : claims.filter((c) => verified(c.id));
  const keptEvidence = flagged ? evidence : evidence.filter((e) => verified(e.claim_id));
  const keptVerified = verifiedEvidence.filter((v) => flagged || v.verified);
  const R = (nodeId, output, extra = {}) => ({ status: 'COMPLETED', output, evidence: [], claims: [], log: [`${nodeId} done.`], ...extra });
  return {
    N001: R('N001', { business_name: 'Acme Studio', urls: ['https://acme-studio.example'], location: 'Lahore', config: {}, instructions: null }),
    N002: R('N002', { business_id: 'biz-acme', names: ['Acme Studio'], domain: 'acme-studio.example', confidence: 0.5, matched_candidate: false }),
    N003: R('N003', { domains: [{ domain: 'acme-studio.example', url: 'https://acme-studio.example', reachable: false, redirects_to_https: true }] }),
    N004: R('N004', { branches: ['company_research', 'website_crawl', 'competitor_research'], include_company_research: false, include_competitors: false, max_pages: 300, llm_used: false }),
    N005: { status: 'SKIPPED', output: {}, evidence: [], claims: [], log: ['N005 optional: company research not requested.'] },
    N006: R('N006', { site_inventory: { start_url: 'https://acme-studio.example', domains: ['acme-studio.example'], crawl_id: 0 }, crawl_id: 0, wat_source: 'fallback' }),
    N007: R('N007', {
      crawl_id: 0, crawl_status: 'fallback',
      pages: [
        { url: 'https://acme-studio.example/', status: 200, word_count: 640, title: 'Acme Studio — Home' },
        { url: 'https://acme-studio.example/services/a', status: 200, word_count: 210, title: '' },
        { url: 'https://acme-studio.example/old-page', status: 404, word_count: 0, title: '' },
      ],
      totals: { crawled: 12, indexable: 10, redirects: 1, errors: 1, sitemap: 12, templates: 3 },
      wat_source: 'fallback',
      summary: {
        site: { domain: 'acme-studio.example', start_url: 'https://acme-studio.example' },
        totals: { crawled: 12, indexable: 10, redirects: 1, errors: 1, sitemap: 12 },
        stats: { health: 82, counts: { Critical: 0, 'Quick win': 2, Strategic: 1, 'Nice to have': 1 } },
        psi: [], gsc: null, diff: null,
      },
    }, { log: ['Website Analysis Tool unreachable — using the flagged fallback sample crawl result, NOT live data.'] }),
    N008: R('N008', {
      tech_findings: [
        { id: 'tech-1', key: 'title-missing', module: 'On-page', title: '2 pages have no title', detail: 'Pages without a <title> cannot rank properly.', fix: 'Add a unique descriptive title to each page.', severity: 'high', impact: 4, effort: 1, confidence: 'Confirmed', confidence_numeric: 0.9, source: 'Website Analysis Tool', pages: ['https://acme-studio.example/services/a'], templates: {}, wat_priority: 12.0, wat_category: 'Quick win' },
        { id: 'tech-2', key: 'broken-internal', module: 'On-page', title: '1 broken internal link', detail: 'A link points to a page that returns 404.', fix: 'Update or remove the link.', severity: 'medium', impact: 3, effort: 1, confidence: 'Confirmed', confidence_numeric: 0.9, source: 'Website Analysis Tool', pages: ['https://acme-studio.example/old-page'], templates: {}, wat_priority: 7.5, wat_category: 'Quick win' },
        { id: 'tech-3', key: 'slow-ttfb', module: 'Performance', title: 'Slow server response on 3 pages', detail: 'Median response over 800 ms.', fix: 'Enable full page caching.', severity: 'medium', impact: 3, effort: 3, confidence: 'Likely', confidence_numeric: 0.65, source: 'Website Analysis Tool', pages: ['https://acme-studio.example/services/a'], templates: {}, wat_priority: 3.1, wat_category: 'Strategic' },
      ],
      wat_source: 'fallback',
    }),
    N009: R('N009', {
      content_findings: [
        { id: 'content-1', key: 'thin-content', module: 'Content', title: 'Thin content: https://acme-studio.example/services/a (210 words)', detail: 'Page has under 300 words.', fix: 'Expand the page with useful, specific content.', severity: 'medium', impact: 3, effort: 3, confidence: 'Likely', confidence_numeric: 0.65, source: 'Website Analysis Tool', pages: ['https://acme-studio.example/services/a'], wat_priority: null, wat_category: 'Strategic' },
        { id: 'content-1-title', key: 'title-missing', module: 'Content', title: 'Missing title: https://acme-studio.example/services/a', detail: 'Page has no <title>.', fix: 'Add a unique descriptive title.', severity: 'high', impact: 4, effort: 1, confidence: 'Confirmed', confidence_numeric: 0.9, source: 'Website Analysis Tool', pages: ['https://acme-studio.example/services/a'], wat_priority: null, wat_category: 'Quick win' },
      ],
      llm_used: false,
    }),
    N010: { status: 'SKIPPED', output: {}, evidence: [], claims: [], log: ['N010 optional: no competitors requested.'] },
    N011: { status: 'SKIPPED', output: {}, evidence: [], claims: [], log: ['N011 optional: upstream N010 skipped.'] },
    N012: R('N012', { normalized_dataset: { tech_findings: [], content_findings: [], company_facts: [], competitor_insights: [], optional_included: { company_research: false, competitor_analysis: false }, totals: { tech: 3, content: 2 }, wat_source: 'fallback' } }),
    N013: R('N013', { claims: keptClaims, evidence: keptEvidence, llm_used: false }, { evidence: keptEvidence, claims: keptClaims }),
    N014: R('N014', { verified_evidence: keptVerified, verified_count: keptVerified.filter((v) => v.verified).length, total_claims: keptVerified.length }, { evidence: keptEvidence, claims: keptVerified }),
    N015: R('N015', { evidence_ids: keptVerified.map((v) => v.id), path: 'storage/app/intelligence/runs/run-test/evidence-graph.json', run_id: 'run-test' }),
    N016: R('N016', { findings: keptVerified.filter((v) => v.verified).map((v, i) => ({ id: `finding-${i + 1}`, claim_id: v.id, title: v.text, severity: 'medium', confidence: 0.9, verified: true })), llm_used: false }),
    N017: R('N017', {
      root_causes: [{
        id: 'root-cause-1', key: 'template-gap-2', title: 'The "/services/ pages" template does not output: title tag',
        summary: '6 pages use this template. Editing that one template file fixes the issue on all of them.',
        mechanism: 'When the same element is missing on most pages of one template, the cause is the template file, not the individual pages.',
        fix_steps: ['Open the template that renders /services/* and add a title tag.'],
        evidence: [{ Missing: 'title tag', 'Pages affected': 2, Of: 6 }],
        issue_keys: ['title-missing'], pages_affected: 6, impact: 4, effort: 2,
        confidence: 0.65, confidence_label: 'Likely', status: 'inferred',
        report_wording: 'Likely cause, not yet confirmed: ', wat_rank: 5.6, wat_source: 'fallback',
      }],
      wat_source: 'fallback',
    }),
    N018: R('N018', {
      recommendations: [
        { id: 'rec-1', title: 'Fix: The "/services/ pages" template does not output: title tag', detail: '6 pages use this template.', fix_steps: ['Open the template that renders /services/* and add a title tag.'], finding_ids: [], root_cause_id: 'root-cause-1', evidence_ids: [], impact: 0.8, urgency: 0.6, confidence: 0.65, effort: 0.4, wat_priority: 5.6, wat_category: null, depends_on: [] },
        { id: 'rec-2', title: 'Address: 2 pages have no title', detail: '', fix_steps: [], finding_ids: ['finding-1'], root_cause_id: null, evidence_ids: [], impact: 0.6, urgency: 0.5, confidence: 0.9, effort: 0.4, wat_priority: null, wat_category: null, depends_on: [] },
        { id: 'rec-3', title: 'Address: 1 broken internal link', detail: '', fix_steps: [], finding_ids: ['finding-2'], root_cause_id: null, evidence_ids: [], impact: 0.6, urgency: 0.5, confidence: 0.9, effort: 0.4, wat_priority: null, wat_category: null, depends_on: [] },
        { id: 'rec-4', title: 'Address: Missing title: https://acme-studio.example/services/a', detail: '', fix_steps: [], finding_ids: ['finding-3'], root_cause_id: null, evidence_ids: [], impact: 0.6, urgency: 0.5, confidence: 0.9, effort: 0.4, wat_priority: null, wat_category: null, depends_on: [] },
      ],
    }),
    N019: R('N019', {
      ranked_recommendations: [
        { id: 'rec-1', title: 'Fix: The "/services/ pages" template does not output: title tag', rank: 1, score: scoreRecommendation(0.8, 0.6, 0.65, 0.4) },
        { id: 'rec-2', title: 'Address: 2 pages have no title', rank: 2, score: scoreRecommendation(0.6, 0.5, 0.9, 0.4) },
        { id: 'rec-3', title: 'Address: 1 broken internal link', rank: 3, score: scoreRecommendation(0.6, 0.5, 0.9, 0.4) },
        { id: 'rec-4', title: 'Address: Missing title: https://acme-studio.example/services/a', rank: 4, score: scoreRecommendation(0.6, 0.5, 0.9, 0.4) },
      ],
    }),
  };
}

const INPUT = {
  business_name: 'Acme Studio',
  urls: ['https://acme-studio.example'],
  location: 'Lahore',
  plan: { includes_company_research: false, includes_competitors: false },
};

function runWith(pipelineResults, runId = 'run-test') {
  const artifacts = {};
  const runner = createIntelligenceStageRunner({
    pipelineResults,
    business: { company_name: 'Acme Studio', website: 'acme-studio.example', location: 'Lahore' },
    runId,
    artifacts,
  });
  const engine = new WorkflowEngine();
  const result = engine.run(INPUT, runner);
  return { engine, result, artifacts, runner };
}

// ---------------------------------------------------------------- 1. manifest
check('manifest: 7 sections, evidence refs on Technical findings, 3 chart datasets, standard palette', () => {
  const p = fakePipelineResults({ flagged: false });
  const manifest = buildIntelligenceManifest({
    business: { company_name: 'Acme Studio', website: 'acme-studio.example', location: 'Lahore' },
    wat: {
      summary: p.N007.output.summary,
      issues: p.N008.output.tech_findings,
      root_causes: p.N017.output.root_causes,
      pages: p.N007.output.pages,
      source: 'fallback',
    },
    pipelineOutputs: { N014: p.N014.output, N019: p.N019.output },
    runId: 'run-test',
  });
  assert.equal(manifest.manifest_version, 1);
  assert.equal(manifest.source, 'intelligence-run');
  assert.deepEqual(manifest.sections.map((s) => s.heading), EXPECTED_SECTIONS);
  const technical = manifest.sections.find((s) => s.heading === 'Technical findings');
  assert.ok(technical.evidence_refs.length >= 3, 'Technical findings must reference evidence');
  assert.deepEqual(manifest.chart_datasets.map((d) => d.id), ['issues-by-priority', 'site-inventory', 'pages-by-status']);
  for (const ds of manifest.chart_datasets) {
    assert.equal(ds.chart_palette, 'standard', 'charts always use the standard palette');
    assert.equal(ds.labels.length, ds.values.length);
  }
  assert.deepEqual(manifest.chart_datasets[0].values, [0, 2, 1, 1], 'issues by priority from the fallback counts');
  assert.deepEqual(manifest.chart_datasets[1].values, [12, 10, 1, 1, 12], 'site inventory totals');
  assert.equal(manifest.wat_source, 'fallback');
  assert.equal(manifest.claims.length, 3, 'only verified claims survive when flagged=false fixture drops the rest');
  assert.equal(manifest.ranked_recommendations[0].score, 0.6825);
  assert.equal(manifest.ranked_recommendations.length, 4);
});

check('manifest: recommendation scores use the graph formula (rec-1 0.6825, finding recs 0.65)', () => {
  assert.equal(scoreRecommendation(0.8, 0.6, 0.65, 0.4), 0.6825);
  assert.equal(scoreRecommendation(0.6, 0.5, 0.9, 0.4), 0.65);
  assert.equal(QA_MIN_CONFIDENCE, 0.8);
});

// ---------------------------------------------------------------- 2. full run
check('run start -> all nodes complete with stub pipeline results (clean QA, no pause)', () => {
  const { result, artifacts } = runWith(fakePipelineResults({ flagged: false }));
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.states.N024, 'COMPLETED');
  for (const n of ['N001', 'N002', 'N003', 'N004', 'N006', 'N007', 'N008', 'N009', 'N012', 'N013', 'N014', 'N015', 'N016', 'N017', 'N018', 'N019', 'N020', 'N021', 'N022', 'N023']) {
    assert.equal(result.states[n], 'COMPLETED', `${n} should be COMPLETED`);
  }
  assert.equal(result.states.N005, 'SKIPPED');
  assert.equal(result.states.N010, 'SKIPPED');
  assert.equal(result.states.N011, 'SKIPPED');
  assert.equal(result.states.N027, 'SKIPPED');
  assert.equal(result.states.N025, 'SKIPPED');
  assert.equal(result.states.N026, 'SKIPPED');
  assert.equal(result.states.N028, 'SKIPPED');
  assert.ok(result.log.join('\n').includes('flagged fallback sample crawl result, NOT live data'),
    'run log must say the WAT fallback was used, never live data');
  assert.deepEqual(result.published_claims.map((c) => c.id), ['claim-1', 'claim-2', 'claim-5']);
  assert.equal(artifacts.artifact_id, 'art-run-test');
  assert.equal(artifacts.published.published_claims.length, 3);
  assert.ok(artifacts.manifest.design, 'N021 design spec attached to the manifest');
  assert.deepEqual(validateDesignSpec(artifacts.design), []);
  assert.equal(artifacts.design.tone, 'formal');
  assert.equal(artifacts.design.components.chart_palette, 'standard');
  assert.equal(artifacts.qa.pass, true);
  assert.equal(artifacts.qa.min_confidence, 0.9);
});

// ---------------------------------------------------------------- 3. QA gate
check('QA gate: pass at min_confidence 0.7 blocks publish — run pauses at N027, N024 not completed', () => {
  const { result } = runWith(fakePipelineResults({ verifiedConf: 0.7, flagged: false }));
  assert.equal(result.status, 'WAITING_FOR_APPROVAL');
  assert.equal(result.paused_node, 'N027');
  assert.equal(result.states.N027, 'WAITING_FOR_APPROVAL');
  assert.notEqual(result.states.N024, 'COMPLETED');
});

check('QA gate: flagged (unverified) claims pause the run even at min_confidence 0.9', () => {
  const { result } = runWith(fakePipelineResults({ verifiedConf: 0.9, flagged: true }));
  assert.equal(result.status, 'WAITING_FOR_APPROVAL');
  assert.equal(result.paused_node, 'N027');
  assert.deepEqual(result.outputs.N023.flagged_claims, ['claim-3', 'claim-4']);
  assert.equal(result.outputs.N023.pass, true);
  assert.equal(result.outputs.N023.min_confidence, 0.9);
});

check('QA gate: qaCheck fails on a missing section and on empty chart data', () => {
  const qa = qaCheckIntelligence({ sections: [{ heading: 'Executive summary', body: 'x', evidence_refs: [] }], chart_datasets: [] }, [], []);
  assert.equal(qa.pass, false);
  assert.ok(qa.issues.some((i) => i.includes('Missing section')));
  assert.ok(qa.issues.some((i) => i.includes('No chart datasets')));
});

// ---------------------------------------------------------------- 4. approval
check('approval: approve(true) resumes a paused run to publish; approve(false) cancels', () => {
  const { engine, result } = runWith(fakePipelineResults({ flagged: true }));
  assert.equal(result.status, 'WAITING_FOR_APPROVAL');
  const resumed = engine.approve(true, 'operator@example.test');
  assert.equal(resumed.ok, true);
  assert.equal(resumed.status, 'COMPLETED');
  assert.equal(resumed.states.N027, 'COMPLETED');
  assert.equal(resumed.states.N024, 'COMPLETED');
  assert.deepEqual(resumed.published_claims.map((c) => c.id), ['claim-1', 'claim-2', 'claim-5']);

  const second = runWith(fakePipelineResults({ flagged: true }), 'run-test-2');
  assert.equal(second.result.status, 'WAITING_FOR_APPROVAL');
  const rejected = second.engine.approve(false);
  assert.equal(rejected.status, 'CANCELLED');
  assert.equal(rejected.states.N027, 'CANCELLED');
  assert.notEqual(rejected.states.N024, 'COMPLETED');
});

// ---------------------------------------------------------------- 5. publishing
check('publishing: only verified claims are labelled verified', () => {
  const p = fakePipelineResults({ flagged: true });
  const manifest = buildIntelligenceManifest({
    business: { company_name: 'Acme Studio', website: 'acme-studio.example' },
    wat: { summary: p.N007.output.summary, issues: p.N008.output.tech_findings, root_causes: p.N017.output.root_causes, pages: p.N007.output.pages, source: 'fallback' },
    pipelineOutputs: { N014: p.N014.output, N019: p.N019.output },
    runId: 'run-test',
  });
  const verified = verifiedClaimsOnly(manifest.claims);
  assert.deepEqual(verified.map((c) => c.id), ['claim-1', 'claim-2', 'claim-5']);
  const published = publishIntelligenceReport(manifest, verified);
  assert.deepEqual(published.published_claims.map((c) => c.id), ['claim-1', 'claim-2', 'claim-5']);
  const labels = Object.fromEntries(published.claims.map((c) => [c.id, c.published_label]));
  assert.equal(labels['claim-1'], 'verified');
  assert.equal(labels['claim-3'], 'unverified');
  assert.equal(labels['claim-4'], 'unverified');
  assert.ok(published.published_at);
});

// ---------------------------------------------------------------- 6. QA failure
check('QA gate: QA failure routes to recovery (N026) and re-renders, then publishes', () => {
  const artifacts = {};
  const base = createIntelligenceStageRunner({
    pipelineResults: fakePipelineResults({ flagged: false }),
    business: { company_name: 'Acme Studio', website: 'acme-studio.example', location: 'Lahore' },
    runId: 'run-test',
    artifacts,
  });
  let n023calls = 0;
  const runner = (nodeId, ctx) => {
    if (nodeId === 'N023') {
      n023calls++;
      if (n023calls === 1) return { status: 'completed', output: { pass: false, min_confidence: 0.4, issues: ['Missing section: Action plan.'], flagged_claims: [] } };
    }
    return base(nodeId, ctx);
  };
  const engine = new WorkflowEngine();
  const result = engine.run(INPUT, runner);
  assert.equal(result.status, 'COMPLETED');
  assert.equal(result.attempts.E031, 1);
  assert.equal(n023calls, 2);
  assert.equal(result.states.N023, 'COMPLETED');
});

// ---------------------------------------------------------------- 7. document
check('manifestToDocument: seo document, standard chart palette, chart blocks + ranked scores in the body', () => {
  const p = fakePipelineResults({ flagged: false });
  const manifest = buildIntelligenceManifest({
    business: { company_name: 'Acme Studio', website: 'acme-studio.example', location: 'Lahore' },
    wat: { summary: p.N007.output.summary, issues: p.N008.output.tech_findings, root_causes: p.N017.output.root_causes, pages: p.N007.output.pages, source: 'fallback' },
    pipelineOutputs: { N014: p.N014.output, N019: p.N019.output },
    runId: 'run-test',
  });
  const doc = manifestToDocument(manifest, artifactsDesign(manifest));
  assert.equal(doc.category, 'seo');
  assert.equal(doc.chart_palette, 'standard');
  assert.equal(doc.sections.length, 7);
  assert.ok(doc.sections[2].body.includes('::: column Issues by priority'), 'Technical findings carries the chart block');
  assert.ok(doc.sections[6].body.includes('0.6825'), 'Action plan carries the ranked recommendation scores');
  function artifactsDesign(m) { return { palette: { primary: '#1D65B8', secondary: '#4EA8DE' }, cover: { fallback_cover_style: 'template' }, typography: { typography: 'Modern Sans' } }; }
});

console.log(results.join('\n'));
console.log(`\nintelligence: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
