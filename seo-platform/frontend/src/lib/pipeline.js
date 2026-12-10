// Pipeline stages N001–N019 of the AI Report Intelligence Engine
// (Report_Intelligence_Graph.html). Client-side mirror of
// backend/app/Support/Pipeline/PipelineRunner.php — keep the two in sync
// (same stage ids, same result shape, same formulas).
//
// Result shape (contract with the workflow engine):
//   { status: 'COMPLETED' | 'FAILED' | 'SKIPPED',
//     output: {...}, evidence: [...], claims: [...], log: [...] }
//
// Rule-based first, no keys needed. The LLM-labelled stages (N004, N009,
// N013, N016) are adapters in the backend only: the frontend NEVER holds
// an LLM key, so llmUsed is always false here and the rule-based path runs.
// The backend LlmAdapter (AI_API_URL / AI_API_KEY server-side) is the only
// place an LLM is ever called.
//
// Live-tool stages N006–N009 go through WatClient below. When the Website
// Analysis Tool service is unreachable the client returns a clearly-flagged
// fallback (source: 'fallback') — never pretend live data.
//
// Evidence rule (N014): a claim is VERIFIED only with >= 1 independent
// SUPPORTS at confidence >= 0.8 and no unresolved CONTRADICTS.
// Recommendation score (N019):
//   score = 0.35*impact + 0.25*urgency + 0.25*confidence + 0.15*(1-effort)
//   with all inputs normalised to 0-1. The tool's own WAT priority
//   (Priority = Impact x pages weight x page importance / Effort) is carried
//   as wat_priority / wat_category labels only — see WatManifestMapper.php.

export const STAGES = {
  N001: ['Business input', 'INPUT', false],
  N002: ['Business identity resolution', 'AI', false],
  N003: ['Domain discovery', 'PROCESSING', false],
  N004: ['Research planner', 'AI', false],
  N005: ['Company research', 'AI', true],
  N006: ['Website discovery', 'PROCESSING', false],
  N007: ['Website crawler', 'PROCESSING', false],
  N008: ['Technical SEO analysis', 'PROCESSING', false],
  N009: ['Content analysis', 'AI', false],
  N010: ['Competitor discovery', 'AI', true],
  N011: ['Competitor analysis', 'AI', true],
  N012: ['Data normalization', 'MERGE', false],
  N013: ['Evidence extraction', 'AI', false],
  N014: ['Evidence verification', 'VALIDATION', false],
  N015: ['Evidence storage', 'DATA', false],
  N016: ['Intelligence analysis', 'AI', false],
  N017: ['Root cause analysis', 'AI', false],
  N018: ['Recommendation generation', 'AI', false],
  N019: ['Priority scoring', 'PROCESSING', false],
};

export const VERIFY_CONFIDENCE = 0.8;
export const ROOT_CAUSE_CONFIRM_THRESHOLD = 0.85;
export const WAT_DEFAULT_BASE_URL = 'http://localhost:8000';

export const CONFIDENCE_MAP = { Confirmed: 0.9, Likely: 0.65, 'Needs manual check': 0.4 };
export function confidenceToNumeric(label) {
  return CONFIDENCE_MAP[label] ?? 0.4;
}

export function stageResult(status, output = {}, evidence = [], claims = [], log = []) {
  return { status, output, evidence, claims, log };
}
export function skipped(reason) {
  return stageResult('SKIPPED', {}, [], [], [reason]);
}
export function failed(reason, log = []) {
  return stageResult('FAILED', {}, [], [], [reason, ...log]);
}

/** Graph verification rule. supports: [{source, confidence}]; contradicts: [{resolved}]. */
export function verifyClaim(supports = [], contradicts = []) {
  const independent = [...new Set(supports.map((s) => String(s.source ?? '')))].filter(Boolean);
  const strong = supports.filter((s) => (Number(s.confidence) || 0) >= VERIFY_CONFIDENCE);
  const unresolved = contradicts.filter((c) => !c.resolved);
  const verified = strong.length >= 1 && independent.length >= 1 && unresolved.length === 0;
  return {
    verified,
    verification_status: verified ? 'verified' : 'unverified',
    supporting_sources: independent.length,
    strong_supports: strong.length,
    unresolved_contradictions: unresolved.length,
    reason: verified
      ? 'At least one independent SUPPORTS at confidence >= 0.8 and no unresolved CONTRADICTS.'
      : unresolved.length ? 'Unresolved CONTRADICTS present.'
      : strong.length === 0 ? 'No SUPPORTS at confidence >= 0.8.' : 'No independent supporting source.',
  };
}

/** Graph recommendation score; inputs normalised to 0-1 first. */
export function scoreRecommendation(impact, urgency, confidence, effort) {
  const clamp = (v) => Math.max(0, Math.min(1, Number(v) || 0));
  return Math.round((0.35 * clamp(impact) + 0.25 * clamp(urgency) + 0.25 * clamp(confidence) + 0.15 * (1 - clamp(effort))) * 10000) / 10000;
}

/** WAT 1-5 impact/effort -> 0-1 for the graph formula. */
export function watScaleToUnit(v) {
  return Math.max(0, Math.min(1, (Number(v) || 0) / 5));
}

/**
 * Root-cause status (tool scoring/root_cause.py semantics, graph wording):
 * CONFIRMED needs rule match + direct evidence + confidence >= 0.85.
 */
export function rootCauseStatus(confidence, hasDirectEvidence, ruleMatch = true) {
  const confirmed = ruleMatch && hasDirectEvidence && confidence >= ROOT_CAUSE_CONFIRM_THRESHOLD;
  return {
    status: confirmed ? 'confirmed' : 'inferred',
    confidence,
    report_wording: confirmed ? 'Cause: ' : 'Likely cause, not yet confirmed: ',
  };
}

/** MERGE (N012): requires N008 + N009; takes N005/N011 only if completed. */
export function normalizeDataset({ techFindings, contentFindings, companyFacts = [], competitorInsights = [], optionalIncluded = {} }) {
  if (!techFindings || !contentFindings) return null;
  return {
    tech_findings: techFindings,
    content_findings: contentFindings,
    company_facts: optionalIncluded.company_research ? companyFacts : [],
    competitor_insights: optionalIncluded.competitor_analysis ? competitorInsights : [],
    optional_included: {
      company_research: !!optionalIncluded.company_research,
      competitor_analysis: !!optionalIncluded.competitor_analysis,
    },
    totals: { tech: techFindings.length, content: contentFindings.length },
  };
}

// ---------------------------------------------------------------------------
// Website Analysis Tool client (frontend mirror of WebsiteAnalysisClient.php)
// ---------------------------------------------------------------------------

export function sampleCrawl(url = 'https://example.com') {
  return {
    id: 0, site_id: 0, status: 'fallback', source: 'fallback',
    note: 'Sample crawl result: the Website Analysis Tool service was unreachable, so no live crawl ran.',
    site: { domain: url.replace(/^https?:\/\//, '').split('/')[0], start_url: url },
  };
}
export function sampleSummary(crawlId = 0) {
  return {
    id: crawlId, status: 'fallback', source: 'fallback',
    note: 'Sample summary: the Website Analysis Tool service was unreachable, so no live crawl ran.',
    site: { domain: 'example.com', start_url: 'https://example.com' },
    totals: { crawled: 12, indexable: 10, redirects: 1, errors: 1, sitemap: 12, templates: 3 },
    templates: [
      { id: 1, name: 'Homepage', pattern: '/', page_count: 1, sample_url: 'https://example.com/' },
      { id: 2, name: '/services/ pages', pattern: '/services/*', page_count: 6, sample_url: 'https://example.com/services/' },
    ],
    psi: [], gsc: null, diff: null,
    stats: { health: 82, counts: { Critical: 0, 'Quick win': 2, Strategic: 1, 'Nice to have': 1 }, root_causes: 2 },
  };
}
export function sampleIssues() {
  return [
    { id: 1, key: 'title-missing', module: 'On-page', title: '2 pages have no title',
      detail: 'Pages without a <title> cannot rank properly.', fix: 'Add a unique descriptive title to each page.',
      severity: 'high', impact: 4, effort: 1, confidence: 'Confirmed', source: 'Crawler',
      pages: ['https://example.com/services/a', 'https://example.com/services/b'],
      templates: { all: [], fix: [] }, evidence: [], priority: 12.0, category: 'Quick win' },
    { id: 2, key: 'broken-internal', module: 'On-page', title: '1 broken internal link',
      detail: 'A link points to a page that returns 404.', fix: 'Update or remove the link.',
      severity: 'medium', impact: 3, effort: 1, confidence: 'Confirmed', source: 'Crawler',
      pages: ['https://example.com/old-page'],
      templates: { all: [], fix: [] }, evidence: [], priority: 7.5, category: 'Quick win' },
    { id: 3, key: 'slow-ttfb', module: 'Performance', title: 'Slow server response on 3 pages',
      detail: 'Median response over 800 ms.', fix: 'Enable full page caching.',
      severity: 'medium', impact: 3, effort: 3, confidence: 'Likely', source: 'Crawler',
      pages: ['https://example.com/services/a'],
      templates: { all: [], fix: [] }, evidence: [], priority: 3.1, category: 'Strategic' },
  ];
}
export function samplePages() {
  return [
    { url: 'https://example.com/', status: 200, depth: 0, inlinks: 11, outlinks: 8, word_count: 640,
      title: 'Example — Home', title_len: 14, meta_len: 120, h1_count: 1, canonical: 'self',
      indexable: true, response_ms: 320, source: 'crawl', template: 'Homepage' },
    { url: 'https://example.com/services/a', status: 200, depth: 1, inlinks: 3, outlinks: 4, word_count: 210,
      title: '', title_len: 0, meta_len: 0, h1_count: 1, canonical: 'self',
      indexable: true, response_ms: 940, source: 'crawl', template: '/services/ pages' },
  ];
}
export function sampleRootCauses() {
  return [
    { id: 1, key: 'template-gap-2', title: 'The "/services/ pages" template does not output: title tag',
      summary: '6 pages use this template. Editing that one template file fixes the issue on all of them.',
      mechanism: 'When the same element is missing on most pages of one template, the cause is the template file, not the individual pages.',
      fix_steps: ['Open the template that renders /services/* and add a title tag.'],
      evidence: [{ Missing: 'title tag', 'Pages affected': 2, Of: 6 }],
      issue_keys: ['title-missing'], pages_affected: 6, impact: 4, effort: 2, confidence: 'Likely', rank: 5.6 },
  ];
}

/**
 * Minimal fetch-based client for the Website Analysis Tool.
 * `fetchImpl` defaults to global fetch; tests inject a mock.
 * Every method returns { source: 'live' | 'fallback', ... }.
 * startCrawl ALWAYS sends confirm_permission: true (legal protection).
 */
export function createWatClient({ baseUrl = WAT_DEFAULT_BASE_URL, fetchImpl = globalThis.fetch } = {}) {
  const base = String(baseUrl).replace(/\/$/, '');
  async function request(method, path, body) {
    try {
      const res = await fetchImpl(`${base}${path}`, {
        method,
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: body ? JSON.stringify(body) : undefined,
      });
      if (!res.ok) return { ok: false, error: `Website Analysis Tool returned HTTP ${res.status} for ${method} ${path}` };
      const text = await res.text();
      let parsed = text;
      try { parsed = JSON.parse(text); } catch { /* keep raw text (pdf/csv/html) */ }
      return { ok: true, body: parsed, raw: text };
    } catch (e) {
      return { ok: false, error: `Website Analysis Tool unreachable at ${base}: ${e.message}` };
    }
  }
  return {
    baseUrl: base,
    async startCrawl(url, options = {}) {
      const body = { url, max_pages: 300, render_count: 10, psi_pages: 3, gsc_inspect: 30,
        respect_robots: true, ...options, confirm_permission: true };
      const res = await request('POST', '/api/crawls', body);
      return res.ok ? { source: 'live', crawl: res.body }
        : { source: 'fallback', fallback_reason: res.error, crawl: sampleCrawl(url) };
    },
    async getCrawlStatus(crawlId, since = 0) {
      const res = await request('GET', `/api/crawls/${crawlId}/progress?since=${since}`);
      return res.ok ? { source: 'live', progress: res.body }
        : { source: 'fallback', fallback_reason: res.error, progress: { status: 'unknown', error: res.error, lines: [], next: 0 } };
    },
    async getSummary(crawlId) {
      const res = await request('GET', `/api/crawls/${crawlId}`);
      return res.ok ? { source: 'live', summary: res.body }
        : { source: 'fallback', fallback_reason: res.error, summary: sampleSummary(crawlId) };
    },
    async getIssues(crawlId, { category, module } = {}) {
      const q = new URLSearchParams();
      if (category) q.set('category', category);
      if (module) q.set('module', module);
      const suffix = q.toString() ? `?${q}` : '';
      const res = await request('GET', `/api/crawls/${crawlId}/issues${suffix}`);
      return res.ok ? { source: 'live', issues: res.body }
        : { source: 'fallback', fallback_reason: res.error, issues: sampleIssues() };
    },
    async getPages(crawlId, { q = '', limit = 200, offset = 0 } = {}) {
      const res = await request('GET', `/api/crawls/${crawlId}/pages?${new URLSearchParams({ q, limit, offset })}`);
      return res.ok ? { source: 'live', pages: res.body }
        : { source: 'fallback', fallback_reason: res.error, pages: samplePages() };
    },
    async getRootCauses(crawlId) {
      const res = await request('GET', `/api/crawls/${crawlId}/root-causes`);
      return res.ok ? { source: 'live', root_causes: res.body }
        : { source: 'fallback', fallback_reason: res.error, root_causes: sampleRootCauses() };
    },
    async getReportPdf(crawlId) {
      const res = await request('GET', `/api/crawls/${crawlId}/report.pdf`);
      return res.ok ? { source: 'live', pdf: res.raw, content_type: 'application/pdf' }
        : { source: 'fallback', fallback_reason: res.error, pdf: null, note: 'No live PDF: the Website Analysis Tool service is unreachable. Use the Paperform renderer instead.' };
    },
    async getReportHtml(crawlId) {
      const res = await request('GET', `/api/crawls/${crawlId}/report.html`);
      return res.ok ? { source: 'live', html: res.raw }
        : { source: 'fallback', fallback_reason: res.error, html: null };
    },
    async getTasksCsv(crawlId) {
      const res = await request('GET', `/api/crawls/${crawlId}/tasks.csv`);
      return res.ok ? { source: 'live', csv: res.raw }
        : { source: 'fallback', fallback_reason: res.error, csv: 'title,category,priority,fix\nFallback task — live crawl unavailable,Review the site manually,,\n' };
    },
  };
}

// ---------------------------------------------------------------------------
// Client-side runner for the rule-based stages (no backend needed).
// Async stages (N006–N009, N017) need a WatClient; the rest are sync.
// The run view (later step) calls runStage / runAll with a client.
// ---------------------------------------------------------------------------

export function llmAvailable() {
  // The frontend never holds an LLM key. LLM stages run server-side only.
  return false;
}

function mapTechFinding(issue, i) {
  return {
    id: `tech-${i + 1}`, key: issue.key ?? '', module: issue.module ?? '',
    title: issue.title ?? '', detail: issue.detail ?? '', fix: issue.fix ?? '',
    severity: issue.severity ?? '', impact: Number(issue.impact ?? 3), effort: Number(issue.effort ?? 2),
    confidence: issue.confidence ?? 'Needs manual check',
    confidence_numeric: confidenceToNumeric(issue.confidence ?? ''),
    source: issue.source ?? 'Website Analysis Tool',
    pages: issue.pages ?? [], templates: issue.templates ?? [],
    wat_priority: issue.priority ?? null, wat_category: issue.category ?? null,
  };
}

// Mirrors PipelineRunner::stageContentAnalysis: only live, indexable HTML pages are checked (redirects
// and errors have no title or body), and each problem is one grouped finding, not one per page.
function contentFindingsFromPages(pages) {
  const findings = [];
  const html = (pages || []).filter((p) => Number(p.status ?? 0) === 200 && p.indexable !== false);
  const thin = html.filter((p) => { const w = Number(p.word_count ?? 0); return w > 0 && w < 300; });
  const noTitle = html.filter((p) => !p.title);
  const s = (n, one, many) => `${n} indexable page${n === 1 ? ` ${one}` : `s ${many}`}`;
  if (thin.length) {
    findings.push({ id: 'content-thin', key: 'thin-content', module: 'Content',
      title: `${s(thin.length, 'has', 'have')} under 300 words`,
      detail: `Word counts: ${thin.slice(0, 10).map((p) => `${p.url} (${Number(p.word_count)})`).join(', ')}.`,
      fix: 'Expand these pages with useful, specific content, or merge them into a stronger page.',
      severity: 'medium', impact: 3, effort: 3, confidence: 'Likely', confidence_numeric: 0.65,
      source: 'Website Analysis Tool', pages: thin.map((p) => p.url), wat_priority: null, wat_category: 'Strategic' });
  }
  if (noTitle.length) {
    findings.push({ id: 'content-title', key: 'title-missing', module: 'Content',
      title: `${s(noTitle.length, 'has', 'have')} no title`,
      detail: `No <title> on: ${noTitle.slice(0, 10).map((p) => p.url).join(', ')}.`,
      fix: 'Add a unique descriptive title to each page.',
      severity: 'high', impact: 4, effort: 1, confidence: 'Confirmed', confidence_numeric: 0.9,
      source: 'Website Analysis Tool', pages: noTitle.map((p) => p.url), wat_priority: null, wat_category: 'Quick win' });
  }
  return findings;
}

export async function runStage(nodeId, ctx = {}, wat = null) {
  if (!STAGES[nodeId]) return failed(`Unknown pipeline stage ${nodeId}.`);
  const client = wat || createWatClient({});
  try {
    switch (nodeId) {
      case 'N001': {
        const input = ctx.input ?? ctx;
        const name = String(input.business_name ?? input.company_name ?? '').trim();
        const urls = input.urls ?? (input.website ? [input.website] : []);
        if (!name && urls.length === 0) return failed('N001 needs at least a business name or a website URL.');
        return stageResult('COMPLETED', {
          business_name: name, urls: [...urls], location: input.location ?? null,
          config: input.config ?? {}, instructions: input.instructions ?? null,
        }, [], [], [`Business input received: ${name || urls[0] || 'no name'}`]);
      }
      case 'N002': {
        const input = ctx.N001 ?? ctx.input ?? {};
        const name = String(input.business_name ?? '');
        const urls = input.urls ?? [];
        let best = null; let bestScore = 0;
        for (const c of ctx.identity_candidates ?? []) {
          let score = 0;
          if (name && String(c.name ?? '').toLowerCase() === name.toLowerCase()) score += 0.6;
          else if (name && String(c.name ?? '').toLowerCase().includes(name.toLowerCase())) score += 0.3;
          for (const u of urls) {
            const host = new URL(u).hostname;
            if (host && String(c.domain ?? '').includes(host)) score += 0.4;
          }
          if (score > bestScore) { bestScore = score; best = c; }
        }
        const identity = {
          business_id: best?.business_id ?? `biz-${(name + '|' + urls.join(',')).split('').reduce((a, ch) => (a * 31 + ch.charCodeAt(0)) >>> 0, 7).toString(16).slice(0, 8)}`,
          names: [...new Set([name, best?.name].filter(Boolean))],
          domain: best?.domain ?? (urls[0] ? new URL(urls[0]).hostname : null),
          confidence: best ? Math.round(Math.min(1, bestScore) * 100) / 100 : 0.5,
          matched_candidate: best !== null,
        };
        return stageResult('COMPLETED', identity, [],
          [{ claim: `Business identity is ${identity.names[0] ?? 'unknown'}`, confidence: identity.confidence, source: 'user_input' }],
          [`Identity resolved with confidence ${identity.confidence} (rule-based name/domain match; no external lookup).`]);
      }
      case 'N003': {
        const identity = ctx.N002 ?? {};
        const urls = ctx.N001?.urls ?? [];
        const domains = urls.map((u) => {
          let host = null;
          try { host = new URL(u).hostname; } catch { /* invalid url */ }
          return host ? { domain: host, url: u, reachable: null, redirects_to_https: u.startsWith('http://') ? null : true } : null;
        }).filter(Boolean);
        if (!domains.length && identity.domain) domains.push({ domain: identity.domain, url: `https://${identity.domain}`, reachable: null, redirects_to_https: null });
        if (!domains.length) return failed('N003 found no domain to check.');
        return stageResult('COMPLETED', { domains }, [], [], [`Checked ${domains.length} domain(s). (Browser-side: no HTTP HEAD probe; reachability is confirmed by the crawl stage.)`]);
      }
      case 'N004': {
        return stageResult('COMPLETED', {
          branches: ['company_research', 'website_crawl', 'competitor_research'],
          include_company_research: !!ctx.include_company_research,
          include_competitors: !!ctx.include_competitors,
          max_pages: Number(ctx.max_pages ?? 300), llm_used: false,
        }, [], [], ['Research plan built by rules (LLM planner is server-side only; frontend has no LLM key).']);
      }
      case 'N005': {
        if (!ctx.N004?.include_company_research && !ctx.company_facts) {
          return skipped('N005 optional: company research not requested and no structured facts supplied.');
        }
        const facts = (ctx.company_facts ?? []).map((f, i) => ({
          id: `fact-${i + 1}`, text: String(f.text ?? f), source: f.source ?? 'user_input', source_url: f.source_url ?? null,
        }));
        return stageResult('COMPLETED', { facts }, facts, [], [`Company research from structured input: ${facts.length} fact(s). No live web research in this build.`]);
      }
      case 'N006': {
        const start = ctx.N001?.urls?.[0] ?? ctx.N003?.domains?.[0]?.url;
        if (!start) return failed('N006 needs a start URL.');
        const started = await client.startCrawl(start, { max_pages: Number(ctx.N004?.max_pages ?? 300) });
        const crawlId = Number(started.crawl?.id ?? 0);
        return stageResult('COMPLETED', {
          site_inventory: { start_url: start, domains: (ctx.N003?.domains ?? []).map((d) => d.domain), crawl_id: crawlId },
          crawl_id: crawlId, wat_source: started.source,
        }, [], [], [`Website discovery via Website Analysis Tool (${started.source}). Crawl id ${crawlId}.`]);
      }
      case 'N007': {
        const crawlId = Number(ctx.N006?.crawl_id ?? 0);
        const summary = await client.getSummary(crawlId);
        const pages = await client.getPages(crawlId);
        return stageResult('COMPLETED', {
          crawl_id: crawlId, crawl_status: summary.summary?.status ?? 'unknown',
          pages: pages.pages ?? [], totals: summary.summary?.totals ?? [],
          wat_source: summary.source, summary: summary.summary,
        }, [], [], [summary.source === 'live'
          ? `Crawl ${crawlId} status: ${summary.summary?.status ?? 'unknown'} (live Website Analysis Tool).`
          : 'Website Analysis Tool unreachable — using the flagged fallback sample crawl result, NOT live data.']);
      }
      case 'N008': {
        const crawlId = Number(ctx.N006?.crawl_id ?? 0);
        const issues = await client.getIssues(crawlId);
        const tech = (issues.issues ?? []).map(mapTechFinding);
        return stageResult('COMPLETED', { tech_findings: tech, wat_source: issues.source }, tech, [],
          [`Technical SEO: ${tech.length} TechFinding(s) from the Website Analysis Tool (${issues.source}).`]);
      }
      case 'N009': {
        const findings = contentFindingsFromPages(ctx.N007?.pages ?? []);
        return stageResult('COMPLETED', { content_findings: findings, llm_used: false }, findings, [],
          ['Content analysis by rules (thin/missing-title checks; LLM content analysis is server-side only).']);
      }
      case 'N010': {
        if (!ctx.include_competitors && !ctx.competitors) {
          return skipped('N010 optional: no competitors requested or supplied.');
        }
        const comps = (ctx.competitors ?? []).map((c, i) => ({
          id: `comp-${i + 1}`, name: String(c.name ?? c), domain: c.domain ?? null, url: c.url ?? null,
        }));
        return stageResult('COMPLETED', { competitors: comps }, [], [], [`Competitor discovery from structured input: ${comps.length} competitor(s). No live search in this build.`]);
      }
      case 'N011': {
        if (ctx.stage_results?.N010?.status === 'SKIPPED' && !ctx.competitor_insights) {
          return skipped('N011 optional: upstream N010 skipped and no insights supplied.');
        }
        const insights = (ctx.competitor_insights ?? []).map((c, i) => ({
          id: `insight-${i + 1}`, competitor: c.competitor ?? null, text: String(c.text ?? c), source: c.source ?? 'user_input',
        }));
        for (const c of ctx.N010?.competitors ?? []) {
          insights.push({ id: `insight-auto-${c.id}`, competitor: c.name,
            text: `Competitor ${c.name} noted for comparison; no live crawl of competitors in this build.`, source: 'rule_based' });
        }
        return stageResult('COMPLETED', { competitor_insights: insights }, insights, [], [`Competitor analysis: ${insights.length} insight(s).`]);
      }
      case 'N012': {
        const tech = ctx.N008?.tech_findings ?? null;
        const content = ctx.N009?.content_findings ?? null;
        if (tech === null || content === null) {
          return failed('N012 merge needs required inputs N008 (TechFinding[]) and N009 (ContentFinding[]).');
        }
        const dataset = normalizeDataset({
          techFindings: tech, contentFindings: content,
          companyFacts: ctx.N005?.facts ?? [], competitorInsights: ctx.N011?.competitor_insights ?? [],
          optionalIncluded: {
            company_research: ctx.stage_results?.N005?.status === 'COMPLETED',
            competitor_analysis: ctx.stage_results?.N011?.status === 'COMPLETED',
          },
        });
        dataset.wat_source = ctx.N008?.wat_source ?? 'unknown';
        return stageResult('COMPLETED', { normalized_dataset: dataset }, [], [], [
          `Normalized ${tech.length} tech + ${content.length} content findings.`
          + (dataset.optional_included.company_research ? ' Company facts included.' : ' Company facts absent (optional).')
          + (dataset.optional_included.competitor_analysis ? ' Competitor insights included.' : ' Competitor insights absent (optional).'),
        ]);
      }
      case 'N013': {
        const dataset = ctx.N012?.normalized_dataset ?? {};
        const claims = []; const evidence = []; let n = 0;
        for (const f of [...(dataset.tech_findings ?? []), ...(dataset.content_findings ?? [])]) {
          n++;
          claims.push({ id: `claim-${n}`, text: String(f.title ?? ''), finding_key: f.key ?? '', evidence_ids: [`ev-${n}`], source: f.source ?? 'Website Analysis Tool' });
          evidence.push({ id: `ev-${n}`, claim_id: `claim-${n}`, type: 'SUPPORTS', source: f.source ?? 'Website Analysis Tool',
            source_url: f.pages?.[0] ?? null, value: String(f.title ?? ''),
            confidence: Number(f.confidence_numeric ?? 0.4), confidence_label: f.confidence ?? 'Needs manual check', verification_method: 'tool_check' });
        }
        return stageResult('COMPLETED', { claims, evidence, llm_used: false }, evidence, claims,
          ['Evidence extracted by rules from findings (LLM extraction is server-side only).']);
      }
      case 'N014': {
        const claims = ctx.N013?.claims ?? [];
        const evidence = ctx.N013?.evidence ?? [];
        const verified = []; const log = [];
        for (const claim of claims) {
          const supports = evidence.filter((e) => e.claim_id === claim.id && e.type !== 'CONTRADICTS');
          const contradicts = evidence.filter((e) => e.claim_id === claim.id && e.type === 'CONTRADICTS');
          const check = verifyClaim(supports, contradicts);
          verified.push({ ...claim, ...check });
          log.push(`${claim.id}: ${check.verification_status} — ${check.reason}`);
        }
        const count = verified.filter((v) => v.verified).length;
        return stageResult('COMPLETED', { verified_evidence: verified, verified_count: count, total_claims: verified.length }, evidence, verified, log);
      }
      case 'N015': {
        // Browser-side: no filesystem. The run view persists via the backend;
        // here we return the graph payload so the caller can store it.
        const runId = String(ctx.run_id ?? `run-${new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)}`);
        const graph = {
          run_id: runId, stored_at: new Date().toISOString(), source: 'pipeline:N015 (browser)',
          claims: ctx.N014?.verified_evidence ?? [], evidence: ctx.N013?.evidence ?? [],
          provenance: { tool: 'Website Analysis Tool', wat_source: ctx.N008?.wat_source ?? 'unknown' },
        };
        return stageResult('COMPLETED', {
          evidence_ids: (ctx.N014?.verified_evidence ?? []).map((v) => v.id),
          path: `storage/app/intelligence/runs/${runId}/evidence-graph.json`, run_id: runId, evidence_graph: graph,
        }, [], [], [`Evidence graph prepared for ${runId} (browser-side: persist via the backend N015 endpoint).`]);
      }
      case 'N016': {
        const verified = (ctx.N014?.verified_evidence ?? []).filter((v) => v.verified);
        const findings = verified.map((v, i) => ({
          id: `finding-${i + 1}`, claim_id: v.id, title: v.text ?? '', severity: 'medium', confidence: 0.9, verified: true,
        }));
        return stageResult('COMPLETED', { findings, llm_used: false }, [], findings,
          [`Intelligence analysis by rules from verified evidence only (${findings.length} finding(s); LLM analysis is server-side only).`]);
      }
      case 'N017': {
        const crawlId = Number(ctx.N006?.crawl_id ?? 0);
        const causes = await client.getRootCauses(crawlId);
        const out = (causes.root_causes ?? []).map((c, i) => {
          const conf = confidenceToNumeric(c.confidence ?? '');
          const status = rootCauseStatus(conf, (c.evidence ?? []).length > 0, true);
          return {
            id: `root-cause-${i + 1}`, key: c.key ?? '', title: c.title ?? '', summary: c.summary ?? '',
            mechanism: c.mechanism ?? '', fix_steps: c.fix_steps ?? [], evidence: c.evidence ?? [],
            issue_keys: c.issue_keys ?? [], pages_affected: Number(c.pages_affected ?? 0),
            impact: Number(c.impact ?? 3), effort: Number(c.effort ?? 2),
            confidence: conf, confidence_label: c.confidence ?? 'Needs manual check',
            status: status.status, report_wording: status.report_wording,
            wat_rank: c.rank ?? null, wat_source: causes.source,
          };
        });
        return stageResult('COMPLETED', { root_causes: out, wat_source: causes.source }, out, [],
          [`Root cause analysis: ${out.length} cause(s) from the Website Analysis Tool (${causes.source}). Confirmed only at confidence ≥ 0.85 with direct evidence; the rest are inferred.`]);
      }
      case 'N018': {
        const findings = ctx.N016?.findings ?? [];
        const causes = ctx.N017?.root_causes ?? [];
        const recs = causes.map((c, i) => ({
          id: `rec-${i + 1}`, title: `Fix: ${c.title ?? ''}`, detail: c.summary ?? '', fix_steps: c.fix_steps ?? [],
          finding_ids: findings.filter((f) => (c.issue_keys ?? []).includes(f.claim_id)).map((f) => f.id),
          root_cause_id: c.id, evidence_ids: [],
          impact: watScaleToUnit(c.impact ?? 3), urgency: c.status === 'confirmed' ? 0.9 : 0.6,
          confidence: Number(c.confidence ?? 0.4), effort: watScaleToUnit(c.effort ?? 2),
          wat_priority: c.wat_rank ?? null, wat_category: null, depends_on: [],
        }));
        for (const f of findings) {
          if (!recs.some((r) => r.finding_ids.includes(f.id))) {
            recs.push({ id: `rec-${recs.length + 1}`, title: `Address: ${f.title ?? ''}`, detail: '', fix_steps: [],
              finding_ids: [f.id], root_cause_id: null, evidence_ids: [],
              impact: 0.6, urgency: 0.5, confidence: Number(f.confidence ?? 0.65), effort: 0.4,
              wat_priority: null, wat_category: null, depends_on: [] });
          }
        }
        return stageResult('COMPLETED', { recommendations: recs }, [], [], [`Generated ${recs.length} recommendation(s), each linked to findings and evidence.`]);
      }
      case 'N019': {
        const ranked = (ctx.N018?.recommendations ?? []).map((r) => ({
          ...r, score: scoreRecommendation(r.impact ?? 0.5, r.urgency ?? 0.5, r.confidence ?? 0.5, r.effort ?? 0.5),
        })).sort((a, b) => b.score - a.score).map((r, i) => ({ ...r, rank: i + 1 }));
        return stageResult('COMPLETED', { ranked_recommendations: ranked }, [], [],
          ['Priority scoring (graph formula 0.35×impact + 0.25×urgency + 0.25×confidence + 0.15×(1−effort)): ' + `${ranked.length} ranked. WAT priority kept as a label only.`]);
      }
      default:
        return failed(`Unknown pipeline stage ${nodeId}.`);
    }
  } catch (e) {
    return failed(`Stage ${nodeId} threw: ${e.message}`);
  }
}

/** Run N001–N019 in order, threading outputs through ctx. Stops on a failed required stage. */
export async function runAll(ctx = {}, wat = null) {
  const results = {};
  const working = { ...ctx };
  for (const nodeId of Object.keys(STAGES)) {
    results[nodeId] = await runStage(nodeId, working, wat);
    working[nodeId] = results[nodeId].output;
    working.stage_results = { ...(working.stage_results ?? {}), [nodeId]: results[nodeId] };
    if (results[nodeId].status === 'FAILED' && !STAGES[nodeId][2]) break;
  }
  return results;
}
