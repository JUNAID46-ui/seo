// Intelligence-run wiring N020–N024 (frontend mirror of
// backend/app/Support/IntelligenceRunner.php — keep the two in sync).
//
// The WorkflowEngine (workflowEngine.js) drives one stageRunner
// fn(nodeId, ctx) for every node. createIntelligenceStageRunner() is that
// runner: N001–N019 come from precomputed pipeline results (runAll() in
// pipeline.js is async, the engine is sync, so the pipeline runs first
// and the runner looks its stages up by node id), then:
//   N020 builds the report manifest (WatManifestMapper shape),
//   N021 runs the DesignEngine adapter (designDocument),
//   N022 records the Paperform render artifact (Dompdf runs server-side;
//        the browser build records the artifact, it never claims a PDF),
//   N023 runs the QA gate (min_confidence >= 0.8, flagged claims pause),
//   N024 publishes (only verified claims labelled verified).
//
// Manifest shape, QA checks and publish labelling mirror the PHP side
// exactly. Chart datasets always carry chart_palette 'standard' — the
// fixed standard basic colours (Johna's rule, 2026-11-29), never the
// design palette.

import { designDocument, validateDesignSpec } from './designEngine.js';
import { confidenceToNumeric } from './pipeline.js';

export const QA_MIN_CONFIDENCE = 0.8;

export const EXPECTED_SECTIONS = [
  'Executive summary',
  'Site health',
  'Technical findings',
  'Root causes',
  'Performance',
  'Search visibility',
  'Action plan',
];

// ---------------------------------------------------------------------------
// N020 — report manifest (WatManifestMapper shape)
// ---------------------------------------------------------------------------

function summaryBody(domain, totals, stats) {
  const health = stats?.health ?? 'unknown';
  return `Website audit of ${domain}. Health score ${health} / 100. `
    + `${totals?.crawled ?? 0} pages crawled, ${totals?.indexable ?? 0} indexable, `
    + `${totals?.errors ?? 0} error pages, ${totals?.redirects ?? 0} redirects.`;
}

function performanceBody(psi = []) {
  if (!psi.length) return 'No PageSpeed Insights data: PSI_API_KEY is not set in the Website Analysis Tool .env, or PSI was not run. Performance findings are crawler TTFB only (Likely confidence, not Confirmed).';
  return psi.map((r) => `${r.url ?? ''} — CrUX field: ${r.field?.overall ?? 'no field data'}${r.lab?.score != null ? `, Lighthouse lab score ${r.lab.score}` : ''}`).join(' ')
    + ' CrUX field data counts as Confirmed; lab-only data counts as Likely.';
}

function gscBody(gsc) {
  if (!gsc || typeof gsc !== 'object' || !Object.keys(gsc).length) return 'No Search Console data: GSC_SERVICE_ACCOUNT is not set in the Website Analysis Tool .env, or no property is shared with the service account.';
  return `Search Console property ${gsc.property ?? 'unknown'} — ${gsc.rows ?? 0} page/query rows.`;
}

/**
 * Build the N020 manifest.
 * @param {object} args { business: {company_name, website}, wat: {summary, issues, root_causes, pages, source},
 *   pipelineOutputs: {N007, N008, N014, N017, N019 outputs}, runId }
 */
export function buildIntelligenceManifest({ business = {}, wat = {}, pipelineOutputs = {}, runId = '' } = {}) {
  const summary = wat.summary ?? {};
  const issues = wat.issues ?? [];
  const causes = wat.root_causes ?? [];
  const pages = wat.pages ?? [];
  const site = summary.site ?? {};
  const domain = site.domain ?? business.website ?? 'example.com';
  const totals = summary.totals ?? {};
  const stats = summary.stats ?? {};
  const counts = stats.counts ?? {};

  const findings = issues.map((issue, i) => ({
    id: `finding-${i + 1}`,
    key: issue.key ?? '',
    module: issue.module ?? '',
    title: issue.title ?? '',
    detail: issue.detail ?? '',
    fix: issue.fix ?? '',
    severity: issue.severity ?? '',
    impact: Number(issue.impact ?? 3),
    effort: Number(issue.effort ?? 2),
    evidence_confidence: confidenceToNumeric(issue.confidence ?? ''),
    evidence_confidence_label: issue.confidence ?? 'Needs manual check',
    wat_priority: issue.priority ?? null,
    wat_category: issue.category ?? null,
    affected_pages: issue.pages ?? [],
    affected_page_count: (issue.pages ?? []).length,
    template_fix: Boolean(issue.templates?.fix?.length),
    templates: issue.templates ?? {},
  }));
  const evidence = issues.map((issue, i) => ({
    id: `ev-${i + 1}`,
    field: 'finding',
    value: `finding-${i + 1}`,
    source: 'website_analysis_tool',
    detail: issue.evidence ?? [],
    confidence: confidenceToNumeric(issue.confidence ?? ''),
  }));

  const rootCauses = causes.map((cause, i) => ({
    id: `root-cause-${i + 1}`,
    key: cause.key ?? '',
    title: cause.title ?? '',
    summary: cause.summary ?? '',
    mechanism: cause.mechanism ?? '',
    fix_steps: cause.fix_steps ?? [],
    evidence: cause.evidence ?? [],
    resolves: cause.issue_keys ?? [],
    pages_affected: Number(cause.pages_affected ?? 0),
    impact: Number(cause.impact ?? 3),
    effort: Number(cause.effort ?? 2),
    confidence: confidenceToNumeric(cause.confidence ?? ''),
    confidence_label: cause.confidence ?? 'Needs manual check',
    wat_rank: cause.rank ?? null,
  }));

  const statusBuckets = {};
  for (const p of pages) {
    const s = Number(p.status ?? 0);
    const bucket = s >= 200 && s < 300 ? '2xx' : s >= 300 && s < 400 ? '3xx' : s >= 400 ? '4xx/5xx' : 'other';
    statusBuckets[bucket] = (statusBuckets[bucket] ?? 0) + 1;
  }

  return {
    manifest_version: 1,
    generated_at: new Date().toISOString(),
    source: 'intelligence-run',
    business: {
      company_name: business.company_name ?? '',
      client_name: '',
      company_details: business.location ?? '',
      client_details: '',
      author: 'AI Report Intelligence Engine',
    },
    document: {
      category: 'seo',
      title: `Website Technical Audit: ${domain}`,
      subtitle: '',
      template_id: 'northstar',
      accent: null,
      secondary: '',
      cover_style: 'template',
      typography: 'Modern Sans',
      orientation: 'portrait',
      paper: 'A4',
    },
    sections: [
      { heading: 'Executive summary', body: summaryBody(domain, totals, stats), evidence_refs: [] },
      { heading: 'Site health', body: `Health score ${stats.health ?? 'unknown'} / 100 across ${totals.crawled ?? 0} crawled pages.`, evidence_refs: [] },
      { heading: 'Technical findings', body: `${findings.length} findings from the Website Analysis Tool.`, evidence_refs: evidence.map((e) => e.id) },
      { heading: 'Root causes', body: `${rootCauses.length} root causes, each with evidence and fix steps.`, evidence_refs: [] },
      { heading: 'Performance', body: performanceBody(summary.psi ?? []), evidence_refs: [] },
      { heading: 'Search visibility', body: gscBody(summary.gsc ?? null), evidence_refs: [] },
      { heading: 'Action plan', body: 'Recommendations ranked by the graph priority score (N019). WAT priority is shown as a label only.', evidence_refs: [] },
    ],
    chart_datasets: [
      { id: 'issues-by-priority', type: 'bar', title: 'Issues by priority category',
        labels: ['Critical', 'Quick win', 'Strategic', 'Nice to have'],
        values: [Number(counts.Critical ?? 0), Number(counts['Quick win'] ?? 0), Number(counts.Strategic ?? 0), Number(counts['Nice to have'] ?? 0)],
        chart_palette: 'standard' },
      { id: 'site-inventory', type: 'bar', title: 'Site inventory',
        labels: ['Crawled', 'Indexable', 'Redirects', 'Errors', 'In sitemap'],
        values: [Number(totals.crawled ?? 0), Number(totals.indexable ?? 0), Number(totals.redirects ?? 0), Number(totals.errors ?? 0), Number(totals.sitemap ?? 0)],
        chart_palette: 'standard' },
      { id: 'pages-by-status', type: 'pie', title: 'Pages by status code',
        labels: Object.keys(statusBuckets), values: Object.values(statusBuckets),
        chart_palette: 'standard' },
    ],
    findings,
    root_causes: rootCauses,
    evidence,
    claims: pipelineOutputs.N014?.verified_evidence ?? [],
    ranked_recommendations: pipelineOutputs.N019?.ranked_recommendations ?? [],
    wat_source: wat.source === 'fallback' ? 'fallback' : 'live',
    run_id: runId,
    design: null,
    published_claims: [],
  };
}

// ---------------------------------------------------------------------------
// N023 — QA gate
// ---------------------------------------------------------------------------

/**
 * QA checks (mirror of IntelligenceRunner::qaCheck):
 * all expected sections present, chart data present and non-zero, every
 * claim verified or flagged. min_confidence is the lowest supporting
 * evidence confidence among verified claims (1.0 when there are none).
 */
export function qaCheckIntelligence(manifest, claims = [], evidence = []) {
  const issues = [];
  const have = (manifest.sections ?? []).map((s) => s.heading);
  for (const expected of EXPECTED_SECTIONS) {
    if (!have.includes(expected)) issues.push(`Missing section: ${expected}.`);
  }
  const datasets = manifest.chart_datasets ?? [];
  if (!datasets.length) issues.push('No chart datasets in the manifest.');
  for (const ds of datasets) {
    if (!ds.labels?.length || !ds.values?.length) issues.push(`Chart dataset '${ds.id ?? '?'}' has no data.`);
    else if (ds.values.reduce((a, v) => a + Number(v), 0) <= 0) issues.push(`Chart dataset '${ds.id ?? '?'}' is all zeros.`);
  }
  const flagged = [];
  const verifiedConfidences = [];
  for (const claim of claims) {
    if (claim.verification_status !== 'verified') { flagged.push(claim.id ?? '?'); continue; }
    let best = 0;
    for (const e of evidence) {
      if (e.claim_id === claim.id && (e.type ?? 'SUPPORTS') === 'SUPPORTS') best = Math.max(best, Number(e.confidence ?? 0));
    }
    verifiedConfidences.push(best);
  }
  for (const claim of claims) {
    if (!('verification_status' in claim)) issues.push(`Claim '${claim.id ?? '?'}' has no verification status.`);
  }
  return {
    pass: issues.length === 0,
    min_confidence: verifiedConfidences.length ? Math.min(...verifiedConfidences) : 1.0,
    issues,
    flagged_claims: flagged,
  };
}

// ---------------------------------------------------------------------------
// N024 — publishing (only verified claims labelled verified)
// ---------------------------------------------------------------------------

export function publishIntelligenceReport(manifest, verifiedClaims = []) {
  const verifiedIds = new Set(verifiedClaims.map((c) => c.id));
  const published = { ...manifest };
  published.claims = (manifest.claims ?? []).map((c) => ({
    ...c,
    published_label: verifiedIds.has(c.id) ? 'verified' : 'unverified',
  }));
  published.published_claims = published.claims.filter((c) => c.published_label === 'verified');
  published.published_at = new Date().toISOString();
  return published;
}

// ---------------------------------------------------------------------------
// Manifest -> document input (same shape POST /api/generate-pdf takes)
// ---------------------------------------------------------------------------

export function manifestToDocument(manifest, design = null) {
  const d = design ?? manifest.design ?? null;
  const sections = (manifest.sections ?? []).map((s) => {
    let body = String(s.body ?? '');
    for (const ds of manifest.chart_datasets ?? []) {
      const target = ds.id === 'issues-by-priority' ? 'Technical findings'
        : ['site-inventory', 'pages-by-status'].includes(ds.id) ? 'Site health' : null;
      if (target === s.heading) {
        const rows = (ds.labels ?? []).map((label, i) => `${label} | ${ds.values?.[i] ?? 0}`);
        body += `\n\n::: column ${ds.title ?? 'Chart'}\n${rows.join('\n')}\n:::`;
      }
    }
    if (s.heading === 'Action plan') {
      const rows = ['Rank | Recommendation | Score'];
      for (const r of manifest.ranked_recommendations ?? []) {
        rows.push(`${r.rank ?? ''} | ${String(r.title ?? '').replaceAll('|', '/')} | ${Number(r.score ?? 0).toFixed(4)}`);
      }
      body += `\n\n${rows.map((row) => `| ${row} |`).join('\n')}`;
    }
    return { heading: s.heading ?? '', body };
  });
  return {
    category: 'seo',
    title: manifest.document?.title ?? 'Website Technical Audit',
    subtitle: manifest.document?.subtitle ?? '',
    company_name: manifest.business?.company_name ?? '',
    company_details: manifest.business?.company_details ?? '',
    client_name: '',
    client_details: '',
    author: manifest.business?.author ?? 'AI Report Intelligence Engine',
    document_date: new Date().toISOString().slice(0, 10),
    reference: manifest.run_id ?? '',
    footer_note: 'AI Report Intelligence Engine — figures labelled by verification status; see the published manifest.',
    template_id: 'northstar',
    accent: d?.palette?.primary ?? '#1D65B8',
    secondary: d?.palette?.secondary ?? '',
    cover_style: d?.cover?.fallback_cover_style ?? 'template',
    chart_palette: 'standard',
    typography: d?.typography?.typography ?? 'Modern Sans',
    orientation: 'portrait',
    paper: 'A4',
    status: 'none',
    include_cover: true,
    include_toc: true,
    page_numbers: true,
    include_signoff: false,
    sections,
  };
}

// ---------------------------------------------------------------------------
// Stage runner factory + full-run helper
// ---------------------------------------------------------------------------

/**
 * Build the sync stageRunner the WorkflowEngine drives, from precomputed
 * pipeline results (see runAll() in pipeline.js). N001–N019 are looked up
 * by node id; N020–N024 are wired here. `artifacts` is mutated with the
 * manifest / design / qa / published report as the run proceeds, so a
 * caller that resumes after approval still sees them.
 */
export function createIntelligenceStageRunner({ pipelineResults = {}, business = {}, runId = '', artifacts = {} } = {}) {
  const outputs = {};
  for (const [nodeId, r] of Object.entries(pipelineResults)) outputs[nodeId] = r?.output ?? {};

  function pipelineStage(nodeId) {
    const r = pipelineResults[nodeId];
    if (!r) return { status: 'failed', error: `No precomputed pipeline result for ${nodeId}.` };
    const status = String(r.status ?? 'completed').toLowerCase();
    const output = { ...(r.output ?? {}) };
    if (nodeId === 'N014') {
      const verified = Number(output.verified_count ?? 0);
      const total = Number(output.total_claims ?? 0);
      output.verification_status = verified === 0 ? 'unverified' : verified === total ? 'verified' : 'partial';
    }
    return {
      status,
      output,
      evidence: r.evidence ?? [],
      claims: r.claims ?? [],
      log: Array.isArray(r.log) ? r.log.join('\n') : String(r.log ?? ''),
      error: status === 'failed' ? (Array.isArray(r.log) ? r.log.join('\n') : 'stage failed') : undefined,
    };
  }

  function watFromOutputs() {
    const tech = outputs.N008?.tech_findings ?? [];
    return {
      summary: outputs.N007?.summary ?? {},
      issues: tech.map((f) => ({
        key: f.key ?? '', module: f.module ?? '', title: f.title ?? '', detail: f.detail ?? '',
        fix: f.fix ?? '', severity: f.severity ?? '', impact: f.impact ?? 3, effort: f.effort ?? 2,
        confidence: f.confidence ?? 'Needs manual check', pages: f.pages ?? [], templates: f.templates ?? {},
        priority: f.wat_priority ?? null, category: f.wat_category ?? null, evidence: [],
      })),
      root_causes: (outputs.N017?.root_causes ?? []).map((c) => ({
        key: c.key ?? '', title: c.title ?? '', summary: c.summary ?? '', mechanism: c.mechanism ?? '',
        fix_steps: c.fix_steps ?? [], evidence: c.evidence ?? [], issue_keys: c.issue_keys ?? [],
        pages_affected: c.pages_affected ?? 0, impact: c.impact ?? 3, effort: c.effort ?? 2,
        confidence: c.confidence_label ?? 'Needs manual check', rank: c.wat_rank ?? null,
      })),
      pages: outputs.N007?.pages ?? [],
      source: outputs.N008?.wat_source ?? 'fallback',
    };
  }

  return (nodeId, ctx) => {
    if (pipelineResults[nodeId]) return pipelineStage(nodeId);
    switch (nodeId) {
      case 'N020': {
        const manifest = buildIntelligenceManifest({ business, wat: watFromOutputs(), pipelineOutputs: outputs, runId });
        artifacts.manifest = manifest;
        return { status: 'completed', output: { manifest }, log: `N020 manifest built: ${manifest.sections.length} sections, ${manifest.chart_datasets.length} chart datasets, ${manifest.claims.length} claims (wat_source: ${manifest.wat_source}).` };
      }
      case 'N021': {
        const manifest = artifacts.manifest ?? buildIntelligenceManifest({ business, wat: watFromOutputs(), pipelineOutputs: outputs, runId });
        const design = designDocument({ category: 'seo', tone: 'formal', company: business.company_name ?? '', title: manifest.document.title ?? '', seed: runId });
        const errors = validateDesignSpec(design);
        if (errors.length) return { status: 'failed', error: `Design spec invalid: ${errors.join('; ')}`, error_class: 'recoverable' };
        artifacts.design = design;
        artifacts.manifest = { ...manifest, design };
        return { status: 'completed', output: { design }, log: `N021 design composed: ${design.tone} tone, ${design.cover.composition} cover, ${design.typography.pairing_label} — charts stay on the standard palette.` };
      }
      case 'N022': {
        artifacts.artifact_id = `art-${runId}`;
        return { status: 'completed',
          output: { artifact_id: artifacts.artifact_id, pdf_path: null, renderer: 'paperform-dompdf',
            note: 'Browser build: no PDF bytes are rendered here; the server renders the PDF via POST /api/generate-pdf from the same manifest document.' },
          log: `N022 render recorded: artifact ${artifacts.artifact_id} (PDF rendered server-side by Paperform Dompdf).` };
      }
      case 'N023': {
        const manifest = artifacts.manifest ?? buildIntelligenceManifest({ business, wat: watFromOutputs(), pipelineOutputs: outputs, runId });
        const claims = manifest.claims ?? [];
        const evidence = outputs.N013?.evidence ?? manifest.evidence ?? [];
        const qa = qaCheckIntelligence(manifest, claims, evidence);
        artifacts.qa = qa;
        return { status: 'completed', output: qa,
          log: `N023 QA ${qa.pass ? 'passed' : 'FAILED'}: min_confidence ${qa.min_confidence}, ${qa.flagged_claims.length} flagged claim(s), ${qa.issues.length} issue(s).` };
      }
      case 'N024': {
        const manifest = artifacts.manifest ?? buildIntelligenceManifest({ business, wat: watFromOutputs(), pipelineOutputs: outputs, runId });
        const verified = ctx.verified_claims ?? (manifest.claims ?? []).filter((c) => c.verification_status === 'verified');
        const published = publishIntelligenceReport(manifest, verified);
        artifacts.published = published;
        artifacts.manifest = published;
        return { status: 'completed',
          output: { published: true, artifact_id: artifacts.artifact_id ?? `art-${runId}`, pdf_path: null,
            manifest_path: `storage/app/intelligence/runs/${runId}/published-manifest.json`,
            published_claims: published.published_claims.map((c) => c.id) },
          log: `N024 published: ${published.published_claims.length} verified claim(s) labelled verified, ${published.claims.length - published.published_claims.length} labelled unverified.` };
      }
      case 'N025': return { status: 'completed', output: { error_class: ctx.error_class ?? 'recoverable' } };
      case 'N026': return { status: 'completed', output: { repair_target: 'rendering' } };
      case 'N028': return { status: 'completed', output: {} };
      default: return { status: 'failed', error: `Unknown intelligence node ${nodeId}.` };
    }
  };
}
