// End-to-end sample run for Acme Studio (Lahore) through the real
// intelligence wiring: pipeline runAll() (N001–N019, rule-based +
// Website Analysis Tool client) then the WorkflowEngine with the
// intelligence stageRunner (N020–N024).
//
// Run:  node run-intelligence-sample.mjs     (from frontend/)
// Writes:
//   ~/workspace/paperform/output-intelligence-run-acme.json
//   ~/workspace/paperform/output-intelligence-report-acme-manifest.json
// The PDF is rendered from those two files by
// ~/workspace/paperform/build-full-platform-sample.py (reportlab — the
// Dompdf backend cannot run in this VM).
//
// Honest inputs: no live Website Analysis Tool service runs here
// (http://localhost:8000 is unreachable, so the client returns its
// flagged fallback sample) and no LLM key is configured, so every
// LLM-labelled stage falls back to rules. The run log says so, and every
// figure in the outputs is marked source: example. The fallback sample's
// figures are generic example figures (a 12-page example.com crawl);
// they are re-labelled to the requested site acme-studio.example and the
// re-labelling is recorded in the run log — nothing is presented as a
// live crawl of Acme Studio.
import { writeFileSync } from 'node:fs';
import { runAll, createWatClient } from './src/lib/pipeline.js';
import { WorkflowEngine } from './src/lib/workflowEngine.js';
import { createIntelligenceStageRunner } from './src/lib/intelligence.js';

const OUT = '/home/hatch/workspace/paperform';
const RUN_ID = 'run-acme-studio-20261129';
const BUSINESS = { company_name: 'Acme Studio', website: 'acme-studio.example', location: 'Lahore' };
const INPUT = {
  business_name: 'Acme Studio',
  urls: ['https://acme-studio.example'],
  location: 'Lahore',
  plan: { includes_company_research: false, includes_competitors: false },
};

const wat = createWatClient({}); // default base http://localhost:8000 — unreachable here
const pipelineCtx = {
  input: INPUT,
  include_company_research: false,
  include_competitors: false,
  max_pages: 300,
  run_id: RUN_ID,
};
const pipelineResults = await runAll(pipelineCtx, wat);

// The fallback sample is labelled example.com in the client. Re-label its
// figures to the requested site (recorded in the run log below); the
// figures stay example data — this is a sample, not a live crawl.
const relabelled = JSON.parse(JSON.stringify(pipelineResults).replaceAll('example.com', 'acme-studio.example'));

const artifacts = {};
const runner = createIntelligenceStageRunner({
  pipelineResults: relabelled,
  business: BUSINESS,
  runId: RUN_ID,
  artifacts,
});
const engine = new WorkflowEngine();
let result = engine.run(INPUT, runner);
const approvals = [];
if (result.status === 'WAITING_FOR_APPROVAL') {
  approvals.push({
    node: 'N027',
    reason: 'QA passed but flagged (unverified) claims remain — see flagged_claims.',
    decision: 'approved',
    by: 'operator (sample run)',
    at: new Date().toISOString(),
  });
  result = engine.approve(true, 'operator (sample run)');
}

const published = artifacts.published ?? artifacts.manifest ?? null;
const qa = artifacts.qa ?? null;
const design = artifacts.design ?? null;
const n014 = relabelled.N014?.output ?? {};
const ranked = relabelled.N019?.output?.ranked_recommendations ?? [];

const runRecord = {
  run_id: RUN_ID,
  business: BUSINESS,
  generated_at: new Date().toISOString(),
  source_notes: [
    'Rule-based pipeline + Website Analysis Tool client; no live service or keys in this VM.',
    'Website Analysis Tool unreachable at http://localhost:8000 — the client returned its flagged fallback sample (source: fallback), NOT live crawl data.',
    'No LLM key configured (AI_API_URL / AI_API_KEY unset) — LLM-labelled stages N004, N009, N013, N016 fell back to rules.',
    'Fallback sample figures are generic example figures; they were re-labelled from example.com to acme-studio.example for this sample report. All figures are marked source: example.',
    'No PageSpeed Insights data (PSI_API_KEY not set in the tool .env) and no Search Console data (GSC_SERVICE_ACCOUNT not set) — performance is crawler TTFB only, Likely confidence, never Confirmed.',
    'Sample PDF rendered with Python/reportlab (build-full-platform-sample.py), not Dompdf — the Laravel backend cannot run in this VM.',
  ],
  wat_source: relabelled.N007?.output?.wat_source ?? 'fallback',
  llm_used: false,
  status: result.status,
  states: result.states,
  attempts: result.attempts,
  approvals,
  log: [
    ...result.log,
    'Sample run: WAT fallback sample figures re-labelled from example.com to acme-studio.example; all figures remain source: example.',
  ],
  outbox: result.outbox,
  claims: (published?.claims ?? n014.verified_evidence ?? []).map((c) => ({
    id: c.id,
    text: c.text ?? '',
    verification_status: c.verification_status ?? 'unverified',
    published_label: c.published_label ?? null,
    verified: Boolean(c.verified),
    supporting_sources: c.supporting_sources ?? null,
    strong_supports: c.strong_supports ?? null,
    unresolved_contradictions: c.unresolved_contradictions ?? null,
    reason: c.reason ?? '',
  })),
  evidence_verification: {
    rule: 'A claim is VERIFIED only with >= 1 independent SUPPORTS at confidence >= 0.8 and no unresolved CONTRADICTS.',
    verified_count: n014.verified_count ?? 0,
    total_claims: n014.total_claims ?? 0,
  },
  root_causes: (relabelled.N017?.output?.root_causes ?? []).map((c) => ({
    id: c.id, title: c.title, status: c.status, confidence: c.confidence,
    confidence_label: c.confidence_label, report_wording: c.report_wording,
    pages_affected: c.pages_affected, fix_steps: c.fix_steps ?? [],
  })),
  recommendations_ranked: ranked.map((r) => ({
    id: r.id, rank: r.rank, title: r.title, score: r.score,
    impact: r.impact, urgency: r.urgency, confidence: r.confidence, effort: r.effort,
    root_cause_id: r.root_cause_id ?? null, finding_ids: r.finding_ids ?? [],
  })),
  recommendation_formula: 'score = 0.35*impact + 0.25*urgency + 0.25*confidence + 0.15*(1-effort)',
  qa,
  design: design ? {
    tone: design.tone, cover_composition: design.cover.composition,
    cover_tone: design.cover.tone, palette_name: design.palette.name,
    primary: design.palette.primary, secondary: design.palette.secondary,
    typography_pairing: design.typography.pairing_label,
    chart_palette: design.components.chart_palette,
    rationale: design.rationale,
  } : null,
  published_claims: (published?.published_claims ?? []).map((c) => c.id),
  artifact_id: artifacts.artifact_id ?? `art-${RUN_ID}`,
  manifest_file: 'output-intelligence-report-acme-manifest.json',
  pdf_file: 'output-intelligence-report-acme.pdf',
};

writeFileSync(`${OUT}/output-intelligence-run-acme.json`, `${JSON.stringify(runRecord, null, 2)}\n`);
writeFileSync(`${OUT}/output-intelligence-report-acme-manifest.json`, `${JSON.stringify(published, null, 2)}\n`);

console.log(`run: ${result.status}`);
console.log(`nodes completed: ${Object.values(result.states).filter((s) => s === 'COMPLETED').length} / 28`);
console.log(`claims verified: ${runRecord.evidence_verification.verified_count} / ${runRecord.evidence_verification.total_claims}`);
console.log(`top recommendation: #${ranked[0]?.rank} ${ranked[0]?.title} — score ${ranked[0]?.score}`);
console.log(`wrote ${OUT}/output-intelligence-run-acme.json`);
console.log(`wrote ${OUT}/output-intelligence-report-acme-manifest.json`);
