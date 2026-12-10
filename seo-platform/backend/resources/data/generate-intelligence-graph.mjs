// Generator for backend/resources/data/intelligence-graph.json.
// Source of truth: ~/workspace/user/files/Report_Intelligence_Graph.html
// (node registry NR, edge registry ER, execution types EX, retry policies RP,
// timeouts TO/TT, state transitions TR, knowledge graph KN/KE, evidence sample
// EVD, root-cause panel, recommendation table RV). Re-run with:
//   node generate-intelligence-graph.mjs   (from backend/resources/data/)
// The JSON it writes is the canonical registry; the PHP classes load it at
// runtime and the JS mirror embeds a snapshot validated against it.
import { writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const dir = dirname(fileURLToPath(import.meta.url));
const EX = { INPUT: 'api.request', PROCESSING: 'deterministic.worker', AI: 'llm.structured_output', DATA: 'db.transaction', VALIDATION: 'deterministic.rules', DECISION: 'rules.router', MERGE: 'barrier.join', HUMAN_APPROVAL: 'approval.wait', OUTPUT: 'publisher', ERROR: 'classifier.rules', RETRY: 'scheduler.delay' };
const RP = { AI: '3 attempts, exponential 2s to 30s', PROCESSING: '2 attempts, linear 5s', DATA: '5 attempts, exponential 1s to 16s', OUTPUT: '3 attempts, exponential' };
const TO = { AI: '120s', PROCESSING: '60s', DATA: '10s', VALIDATION: '30s', MERGE: '600s soft deadline for optional inputs', HUMAN_APPROVAL: '72h, then CANCELLED', OUTPUT: '60s', ERROR: '5s', DECISION: '5s', RETRY: 'backoff window', INPUT: '5s' };
const TT = { N007: '900s per crawl', N022: '180s' };
// [id, name, node_type, optional, added_in_1_1_0, description, input_schema, output_schema]
const NR = [
  ['N001', 'Business input', 'INPUT', false, false, 'Receives business name, URLs, location, configuration and user instructions.', 'AnalysisRequest', 'BusinessInput'],
  ['N002', 'Business identity resolution', 'AI', false, false, 'Resolves the exact business entity and separates it from similar names.', 'BusinessInput', 'BusinessIdentity {business_id, names[], confidence}'],
  ['N003', 'Domain discovery', 'PROCESSING', false, false, 'DNS, WHOIS and redirect checks to confirm owned domains.', 'BusinessIdentity', 'Domain[]'],
  ['N004', 'Research planner', 'AI', false, false, 'Builds the research plan and fans out the independent branches.', 'BusinessIdentity', 'ResearchPlan {branches[]}'],
  ['N005', 'Company research', 'AI', true, false, 'Collects external facts about the business from public sources. Optional branch.', 'ResearchPlan', 'BusinessFact[] + ResearchSource[]'],
  ['N006', 'Website discovery', 'PROCESSING', false, false, 'Finds sitemaps, canonical host and the page inventory.', 'Domain[] + ResearchPlan', 'SiteInventory'],
  ['N007', 'Website crawler', 'PROCESSING', false, false, 'Crawls pages through the existing Website Analysis Tool.', 'SiteInventory', 'CrawlResult {pages[], status_codes, html_refs}'],
  ['N008', 'Technical SEO analysis', 'PROCESSING', false, false, 'Rule based checks: indexability, titles, canonicals, speed, schema presence.', 'CrawlResult', 'TechFinding[]'],
  ['N009', 'Content analysis', 'AI', false, false, 'Topic coverage, search intent match and service page quality.', 'CrawlResult', 'ContentFinding[]'],
  ['N010', 'Competitor discovery', 'AI', true, false, 'Finds likely competitors from search results and location. Optional branch.', 'ResearchPlan', 'Competitor[]'],
  ['N011', 'Competitor analysis', 'AI', true, false, 'Compares competitors on content, keywords and authority. Optional branch.', 'Competitor[]', 'CompetitorInsight[]'],
  ['N012', 'Data normalization', 'MERGE', false, false, 'Join node. Waits for required N008 and N009. Takes N005 and N011 if they finish before the soft deadline.', 'TechFinding[] + ContentFinding[] + optional inputs', 'NormalizedDataset'],
  ['N013', 'Evidence extraction', 'AI', false, false, 'Extracts claim and evidence pairs, each with a source URL.', 'NormalizedDataset', 'Claim[] + Evidence[]'],
  ['N014', 'Evidence verification', 'VALIDATION', false, false, 'Cross checks evidence, detects conflicts, sets verification_status and confidence.', 'Claim[] + Evidence[]', 'VerifiedEvidence[]'],
  ['N015', 'Evidence storage', 'DATA', false, false, 'Persists the evidence graph with provenance.', 'VerifiedEvidence[]', 'evidence_ids[]'],
  ['N016', 'Intelligence analysis', 'AI', false, false, 'Turns verified evidence into findings.', 'evidence_ids[]', 'Finding[]'],
  ['N017', 'Root cause analysis', 'AI', false, false, 'Traverses the root cause graph; marks causes confirmed or inferred.', 'Finding[]', 'RootCause[]'],
  ['N018', 'Recommendation generation', 'AI', false, false, 'Creates recommendations, each linked to findings and evidence.', 'Finding[] + RootCause[]', 'Recommendation[]'],
  ['N019', 'Priority scoring', 'PROCESSING', false, false, 'Deterministic score from impact, urgency, confidence, effort and dependencies.', 'Recommendation[]', 'RankedRecommendation[]'],
  ['N020', 'Report data composition', 'PROCESSING', false, false, 'Builds the report manifest: sections, chart datasets, evidence references.', 'RankedRecommendation[] + evidence_ids[]', 'ReportManifest'],
  ['N021', 'Design engine adapter', 'PROCESSING', false, false, 'Validates the manifest, maps sections to existing PDF Design Engine components, picks approved template, applies brand.', 'ReportManifest', 'DesignJob'],
  ['N022', 'PDF rendering', 'PROCESSING', false, false, 'Calls the existing Paperform Document Studio engine. Not rebuilt.', 'DesignJob', 'artifact_id'],
  ['N023', 'Report quality assurance', 'VALIDATION', false, false, 'Checks layout, missing sections, chart data and unsupported claims.', 'artifact_id + ReportManifest', 'QAResult {pass, issues[], min_confidence}'],
  ['N027', 'Human approval', 'HUMAN_APPROVAL', false, true, 'Pauses when QA passes but flagged claims or low confidence remain.', 'QAResult', 'ApprovalDecision'],
  ['N024', 'Report publishing', 'OUTPUT', false, false, 'Publishes PDF and JSON. Only verified claims are labelled verified.', 'artifact_id', 'PublishedReport'],
  ['N028', 'Retry scheduler', 'RETRY', false, true, 'Schedules a backoff retry of only the failed node (shown for N014).', 'ErrorClass', 'RetryTicket'],
  ['N025', 'Error classification', 'ERROR', false, false, 'Classifies a failure as transient, recoverable or fatal. Fatal ends the run as FAILED with partial artifacts kept.', 'NodeFailure', 'ErrorClass'],
  ['N026', 'Targeted recovery', 'DECISION', false, false, 'Picks the smallest repair: re-map a section, drop an optional chart, re-render.', 'ErrorClass or QAResult', 'RepairPlan'],
];
const nodes = NR.map(([id, name, node_type, optional, added, description, input_schema, output_schema]) => ({
  id, name, node_type, execution_type: EX[node_type],
  retry_policy: RP[node_type] || '0',
  timeout: TT[id] || TO[node_type], optional, added_in_version_1_1_0: added,
  description, input_schema, output_schema, version: added ? '1.1.0' : '1.0.0',
}));
// [id, source, target, edge_type, condition]
const ER = [
  ['E001', 'N001', 'N002', 'DATA', 'source COMPLETED'],
  ['E002', 'N002', 'N003', 'DATA', 'source COMPLETED'],
  ['E003', 'N002', 'N004', 'DATA', 'source COMPLETED'],
  ['E004', 'N004', 'N005', 'PARALLEL', 'plan includes company research'],
  ['E005', 'N004', 'N006', 'PARALLEL', 'source COMPLETED'],
  ['E006', 'N003', 'N006', 'DEPENDENCY', 'domains confirmed'],
  ['E007', 'N006', 'N007', 'DATA', 'source COMPLETED'],
  ['E008', 'N005', 'N012', 'MERGE', 'optional input'],
  ['E009', 'N007', 'N008', 'PARALLEL', 'source COMPLETED'],
  ['E010', 'N007', 'N009', 'PARALLEL', 'source COMPLETED'],
  ['E011', 'N004', 'N010', 'PARALLEL', 'plan includes competitors'],
  ['E012', 'N010', 'N011', 'DATA', 'source COMPLETED'],
  ['E013', 'N008', 'N012', 'MERGE', 'required input'],
  ['E014', 'N009', 'N012', 'MERGE', 'required input'],
  ['E015', 'N011', 'N012', 'MERGE', 'optional input'],
  ['E016', 'N012', 'N013', 'DATA', 'source COMPLETED'],
  ['E017', 'N013', 'N014', 'DATA', 'source COMPLETED'],
  ['E018', 'N014', 'N015', 'DATA', 'verification_status = verified or partial'],
  ['E019', 'N015', 'N016', 'DATA', 'source COMPLETED'],
  ['E020', 'N016', 'N017', 'DATA', 'source COMPLETED'],
  ['E021', 'N017', 'N018', 'DATA', 'source COMPLETED'],
  ['E022', 'N018', 'N019', 'DATA', 'source COMPLETED'],
  ['E023', 'N019', 'N020', 'DATA', 'source COMPLETED'],
  ['E024', 'N020', 'N021', 'DATA', 'source COMPLETED'],
  ['E025', 'N021', 'N022', 'DATA', 'source COMPLETED'],
  ['E026', 'N022', 'N023', 'DATA', 'source COMPLETED'],
  ['E027', 'N023', 'N024', 'CONDITIONAL', 'QA pass and min_confidence ≥ 0.8'],
  ['E028', 'N014', 'N025', 'ERROR', 'verification failed'],
  ['E029', 'N022', 'N025', 'ERROR', 'rendering failed'],
  ['E030', 'N023', 'N026', 'CONDITIONAL', 'QA failed'],
  ['E031', 'N026', 'N021', 'FEEDBACK', 'repair plan targets rendering; max 2 attempts'],
  ['E032', 'N025', 'N026', 'CONDITIONAL', 'error class = recoverable'],
  ['E033', 'N015', 'N020', 'REFERENCE', 'evidence ids for report citations'],
  ['E034', 'N023', 'N027', 'CONDITIONAL', 'QA pass but flagged claims or min_confidence < 0.8'],
  ['E035', 'N027', 'N024', 'APPROVAL', 'approved by authorised operator'],
  ['E036', 'N025', 'N028', 'CONDITIONAL', 'error class = transient'],
  ['E037', 'N028', 'N014', 'FEEDBACK', 'retry failed node; max 3 attempts'],
];
const RULE = { DATA: 'on_source_completed', DEPENDENCY: 'on_source_completed', CONDITIONAL: 'on_condition_true', PARALLEL: 'fan_out', MERGE: 'join', FEEDBACK: 'loop_with_limit', ERROR: 'on_source_failed', APPROVAL: 'on_approval', REFERENCE: 'none (no control)' };
const edges = ER.map(([id, source, target, edge_type, condition]) => ({ id, source, target, edge_type, condition, execution_rule: RULE[edge_type] }));
const transitions = [
  ['PENDING', 'READY', 'all required dependencies completed'],
  ['PENDING', 'BLOCKED', 'a required upstream node is failing or waiting'],
  ['BLOCKED', 'READY', 'upstream recovered'],
  ['PENDING', 'SKIPPED', 'incoming condition false, or optional deadline passed'],
  ['READY', 'RUNNING', 'worker takes the lease (idempotency key checked)'],
  ['RUNNING', 'COMPLETED', 'output passes output_schema'],
  ['RUNNING', 'FAILED', 'error or timeout'],
  ['RUNNING', 'WAITING_FOR_APPROVAL', 'human approval node reached'],
  ['WAITING_FOR_APPROVAL', 'COMPLETED', 'approved'],
  ['WAITING_FOR_APPROVAL', 'CANCELLED', 'rejected or expired after 72h'],
  ['FAILED', 'RETRYING', 'attempts below max'],
  ['RETRYING', 'READY', 'backoff elapsed'],
  ['RUNNING', 'CANCELLED', 'run cancelled by operator'],
].map(([from, to, when]) => ({ from, to, when }));
// [entity, group] — 20 entity types.
const KN = [['Business', 'Identity'], ['Brand', 'Identity'], ['Industry', 'Market'], ['Location', 'Market'], ['SocialProfile', 'Identity'], ['Competitor', 'Market'], ['Domain', 'Identity'], ['Website', 'Identity'], ['WebsitePage', 'Identity'], ['Keyword', 'Market'], ['SearchIntent', 'Market'], ['Service', 'Market'], ['Product', 'Market'], ['BusinessFact', 'Research'], ['ResearchSource', 'Research'], ['Evidence', 'Research'], ['Finding', 'Intelligence'], ['RootCause', 'Intelligence'], ['Recommendation', 'Intelligence'], ['Report', 'Intelligence']];
// [source, target, relationship, label, added_in_refinement]
const KE = [
  ['Business', 'Domain', 'BUSINESS_OWNS_DOMAIN', 'owns', false],
  ['Domain', 'Website', 'DOMAIN_POINTS_TO_WEBSITE', 'points to', false],
  ['Website', 'WebsitePage', 'WEBSITE_CONTAINS_PAGE', 'contains', false],
  ['Business', 'Service', 'BUSINESS_OFFERS_SERVICE', 'offers', false],
  ['Business', 'Location', 'BUSINESS_SERVES_LOCATION', 'serves', false],
  ['Business', 'Industry', 'BUSINESS_OPERATES_IN_INDUSTRY', 'operates in', false],
  ['Business', 'SocialProfile', 'BUSINESS_HAS_SOCIAL_PROFILE', 'has profile', false],
  ['Business', 'Competitor', 'BUSINESS_COMPETES_WITH', 'competes with', false],
  ['WebsitePage', 'Keyword', 'PAGE_TARGETS_KEYWORD', 'targets', false],
  ['WebsitePage', 'SearchIntent', 'PAGE_MATCHES_SEARCH_INTENT', 'matches', false],
  ['WebsitePage', 'Service', 'PAGE_DESCRIBES_SERVICE', 'describes', false],
  ['ResearchSource', 'BusinessFact', 'SOURCE_SUPPORTS_FACT', 'supports', false],
  ['Evidence', 'Finding', 'EVIDENCE_SUPPORTS_FINDING', 'supports', false],
  ['Finding', 'WebsitePage', 'FINDING_AFFECTS_PAGE', 'affects', false],
  ['Finding', 'RootCause', 'FINDING_HAS_ROOT_CAUSE', 'has cause', false],
  ['RootCause', 'Finding', 'ROOT_CAUSE_EXPLAINS_FINDING', 'explains', false],
  ['Recommendation', 'Finding', 'RECOMMENDATION_RESOLVES_FINDING', 'resolves', false],
  ['Recommendation', 'Recommendation', 'RECOMMENDATION_DEPENDS_ON', 'depends on', false],
  ['Report', 'Finding', 'REPORT_CONTAINS_FINDING', 'contains', false],
  ['Report', 'Recommendation', 'REPORT_CONTAINS_RECOMMENDATION', 'contains', false],
  ['Business', 'Brand', 'BUSINESS_HAS_BRAND', 'has brand', true],
  ['Business', 'Product', 'BUSINESS_SELLS_PRODUCT', 'sells', true],
  ['BusinessFact', 'Business', 'FACT_DESCRIBES_BUSINESS', 'describes', true],
  ['Evidence', 'ResearchSource', 'EVIDENCE_EXTRACTED_FROM', 'extracted from', true],
  ['Keyword', 'SearchIntent', 'KEYWORD_HAS_INTENT', 'has intent', true],
];
const registry = {
  meta: {
    name: 'AI Report Intelligence Engine — intelligence graph',
    version: '1.1.0',
    source: 'Report_Intelligence_Graph.html (Johna, 2026-11-29)',
    notes: [
      'N004 fans out through PARALLEL edges E004, E005, E011, so research, crawl and competitor branches run at the same time.',
      'N005, N010 and N011 are optional. N012 is a MERGE node: it requires N008 and N009 and takes optional inputs only until a 600s soft deadline, so a slow branch never blocks the run.',
      'E006 is a DEPENDENCY edge: website discovery needs confirmed domains, but no data is mapped through it.',
      'E033 (REFERENCE) carries evidence ids to the report manifest; it passes no control.',
      'E027 is conditional. N027 Human approval with E034/E035 covers reports that pass QA but still hold flagged or low confidence claims.',
      'N028 Retry scheduler with E036/E037 covers transient errors; N026 keeps the recoverable ones. Fatal errors end the run as FAILED with partial artifacts kept.',
      'Both loops (E031 max 2, E037 max 3) are declared FEEDBACK edges with limits. Any other cycle is rejected at registration.',
      'Cancellation: valid from every non-terminal state. The HTML checker script additionally excludes FAILED from its generic-cancel check, but the spec text ("Cancellation is valid from every non terminal state") and the task contract treat FAILED as non-terminal, so FAILED -> CANCELLED is valid here.',
      'Feedback re-run of a previously COMPLETED node (E031 targets N021, which completed before N022 failed) is an engine-internal loop step recorded as COMPLETED -> RETRYING -> READY; the HTML simulation does the same (N021 RETRYING, attempt 2 of 2). The declared state machine has no COMPLETED -> RETRYING transition, so the engine logs this as a feedback_rerun event, not a plain state-machine transition.',
      'Outbox: every node state change is recorded in the run log and in an outbox event list {event, node_id, from, to, at} kept as data on the run result. A real queue table is out of scope for this step.',
    ],
  },
  nodes,
  edges,
  states: {
    states: ['PENDING', 'READY', 'RUNNING', 'COMPLETED', 'FAILED', 'RETRYING', 'BLOCKED', 'SKIPPED', 'CANCELLED', 'WAITING_FOR_APPROVAL'],
    terminal: ['COMPLETED', 'SKIPPED', 'CANCELLED'],
    cancellation: 'valid from every non-terminal state',
    transitions,
  },
  knowledge_graph: {
    entities: KN.map(([type, group]) => ({ type, group, key_fields: ['id', 'tenant_id', 'business_id', 'created_at', 'updated_at'] })),
    relationships: KE.map(([source, target, relationship, label, added_in_refinement]) => ({
      source, target, relationship, label, added_in_refinement,
      provenance_fields: ['source_id', 'evidence_id', 'created_by_node', 'analysis_id'],
      timestamp_fields: ['observed_at', 'valid_from', 'valid_to', 'created_at'],
      cycles_allowed: true,
    })),
  },
  evidence_graph: {
    rule: 'A claim is published as verified only with at least one independent SUPPORTS at confidence 0.8 or higher and no unresolved CONTRADICTS.',
    relations: ['SUPPORTS', 'CONTRADICTS', 'SUPERSEDES', 'DUPLICATES', 'EXTRACTED_FROM', 'REFERENCES', 'DERIVED_FROM'],
    min_support_confidence: 0.8,
    supersedes_resolves_contradiction: true,
    duplicates_counted_once: true,
    node_fields: {
      claim: ['claim_id', 'verification_status'],
      evidence: ['evidence_id', 'source_id', 'business_id', 'claim_id', 'source_url', 'extracted_value', 'extraction_timestamp', 'verification_status', 'confidence', 'freshness', 'verification_method'],
    },
    sample: {
      claims: [
        { id: 'C01', text: 'Founded in 2012', verification_status: 'VERIFIED' },
        { id: 'C02', text: '14 years in business', verification_status: 'VERIFIED', derived_from: 'C01' },
      ],
      evidence: [
        { id: 'EV01', source_id: 'S01', claim_id: 'C01', source_url: 'https://example.com/about', extracted_value: '2012', verification_status: 'verified', confidence: 0.86, freshness: 'fresh (12 days)', verification_method: 'text match + entity check' },
        { id: 'EV02', source_id: 'S02', claim_id: 'C01', source_url: 'https://directory.example/biz', extracted_value: '2015', verification_status: 'superseded', confidence: 0.41, freshness: 'stale (3 years)', verification_method: 'listing scrape' },
        { id: 'EV03', source_id: 'S03', claim_id: 'C01', source_url: 'https://registry.example/123', extracted_value: '2012', verification_status: 'verified', confidence: 0.97, freshness: 'fresh (30 days)', verification_method: 'authoritative registry lookup' },
        { id: 'EV04', source_id: 'S01', claim_id: 'C01', source_url: 'https://example.com/', extracted_value: '2012', verification_status: 'duplicate', confidence: 0.86, freshness: 'fresh (12 days)', verification_method: 'text match' },
      ],
      links: [
        { source: 'C01', target: 'EV01', relation: 'SUPPORTS' },
        { source: 'C01', target: 'EV03', relation: 'SUPPORTS' },
        { source: 'EV02', target: 'C01', relation: 'CONTRADICTS' },
        { source: 'EV03', target: 'EV02', relation: 'SUPERSEDES' },
        { source: 'EV04', target: 'EV01', relation: 'DUPLICATES' },
        { source: 'C02', target: 'C01', relation: 'DERIVED_FROM' },
      ],
    },
  },
  root_cause_graph: {
    rule: 'A root cause is CONFIRMED only with a rule match plus direct evidence and confidence >= 0.85; otherwise it is INFERRED. Shared connectivity alone never confirms a cause.',
    confirmed_threshold: 0.85,
    sample: {
      finding: 'MISSING_TITLE',
      pages: ['PAGE_01', 'PAGE_02', 'PAGE_03'],
      template: 'SERVICE_TEMPLATE',
      component: 'PAGE_METADATA',
      rule_match: '3 of 3 pages with MISSING_TITLE use SERVICE_TEMPLATE; 0 of 14 other pages have it',
      inferred: { confidence: 0.62, direct_evidence: false, status: 'INFERRED', wording: 'Likely cause, not yet confirmed' },
      confirmed: { confidence: 0.91, direct_evidence: 'template config file shows an empty title field', status: 'CONFIRMED', wording: 'Cause: template metadata configuration' },
    },
  },
  recommendation_graph: {
    formula: 'score = 0.35 * impact + 0.25 * urgency + 0.25 * evidence confidence + 0.15 * (1 - effort)',
    weights: { impact: 0.35, urgency: 0.25, confidence: 0.25, effort: 0.15 },
    ordering: 'Topological sort over DEPENDS_ON only; ties broken by score descending. SUPPORTS and CONTRIBUTES_TO never block.',
    sample: [
      { id: 'R001', title: 'FIX_INDEXABILITY', impact: 0.9, urgency: 0.9, confidence: 0.92, effort: 0.3, resolves: 'F1', finding: 'Pages blocked by noindex' },
      { id: 'R002', title: 'IMPROVE_INTERNAL_LINKING', impact: 0.7, urgency: 0.6, confidence: 0.85, effort: 0.4, resolves: 'F2', finding: 'Orphan service pages' },
      { id: 'R003', title: 'IMPROVE_SERVICE_PAGE_CONTENT', impact: 0.8, urgency: 0.5, confidence: 0.78, effort: 0.7, resolves: 'F3', finding: 'Thin service content' },
      { id: 'R004', title: 'IMPLEMENT_SCHEMA', impact: 0.5, urgency: 0.4, confidence: 0.9, effort: 0.3, resolves: 'F4', finding: 'No structured data' },
      { id: 'R005', title: 'MEASURE_SEARCH_PERFORMANCE', impact: 0.6, urgency: 0.5, confidence: 0.95, effort: 0.2, resolves: 'F5', finding: 'No tracking baseline' },
    ],
  },
};
writeFileSync(join(dir, 'intelligence-graph.json'), JSON.stringify(registry, null, 2) + '\n');
console.log(`nodes=${nodes.length} edges=${edges.length} states=${registry.states.states.length} entities=${registry.knowledge_graph.entities.length} relationships=${registry.knowledge_graph.relationships.length}`);
