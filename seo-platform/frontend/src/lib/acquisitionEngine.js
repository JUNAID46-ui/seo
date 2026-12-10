// Acquisition graph engine + N017-N024 pipeline for the Multi-Source
// Business Intelligence Data Acquisition Engine.
//
// JS mirror of backend/app/Support/Acquisition/{AcquisitionGraph,
// QualityEngine, AcquisitionPipeline, AcquisitionRunner}.php. Same
// semantics, same registry. The registry below is a snapshot of
// backend/resources/data/acquisition-graph.json (spec sections 1-23);
// test-acquisition-graph.mjs asserts it stays identical to that file.
//
// Deterministic: no LLM, no network, no API key. Adapters are NOT here --
// the caller supplies an adapter map source_id => fn(input) returning
// the COMMON ADAPTER RESPONSE. The runner contains no provider-specific
// logic. See the PHP AcquisitionRunner docblock for the full semantics
// (identity chain, fallback chains, meaning guard, merge join,
// completeness gate, resume after interruption, outbox events).
//
// Workflow edges (execution control) and knowledge-graph edges (facts,
// spec section 20) are separate systems and are never mixed: this file
// declares execution edges only; buildKnowledgeRelationships() returns
// fact edges for the existing KnowledgeGraph.

export const ACQUISITION_GRAPH = {
  "meta": {
    "name": "Multi-Source Business Intelligence Data Acquisition Engine — acquisition graph",
    "version": "1.0.0",
    "source": "workspace/paperform/acquisition-spec.md (Johna, 2026-11-29, sections 1-23)",
    "notes": [
      "Canonical registry for G_ACQUISITION: 26 nodes, 57 edges. The JS mirror frontend/src/lib/acquisitionEngine.js embeds an identical snapshot; test-acquisition-graph.mjs asserts identity with this file.",
      "N003 fans out the independent source branches in parallel; N017 is the MERGE join. N017 requires identity (N002) plus at least one successful source branch.",
      "N007 (website crawl) is optional-but-preferred: its failure degrades the run to partial, never fails it. All other source branches are optional: their failure skips only that branch.",
      "Failure edges (kind=failure) and fallback edges (kind=fallback) carry no forward control for topological ordering; only control/conditional edges do. N025/N026 are driven by the failure handler.",
      "Workflow edges (execution control) and knowledge-graph edges (facts, spec section 20) are separate systems and are never mixed: this file declares execution edges only.",
      "No API keys are stored here or anywhere in this engine. Key-gated sources report status needs_key and are never faked.",
      "Spec sections 18 (cost/quota), 19 (freshness per data type), 21 (API) and 22 (dashboard) are not implemented in this step: the registry records cost_mode/quota/freshness metadata per adapter so those engines can be built on it, but no cost/quota/freshness engine, API route or dashboard is claimed here."
    ]
  },
  "nodes": [
    {
      "id": "N001",
      "name": "BUSINESS_INPUT_NODE",
      "node_type": "INPUT",
      "execution_type": "api.request",
      "mandatory": true,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "Receives company name, location, known website URL and user instructions.",
      "input_schema": "BusinessInput",
      "output_schema": "BusinessInput",
      "version": "1.0.0"
    },
    {
      "id": "N002",
      "name": "BUSINESS_IDENTITY_RESOLUTION_NODE",
      "node_type": "AI",
      "execution_type": "llm.structured_output",
      "mandatory": true,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": "identity",
      "fallback_source_id": null,
      "description": "Resolves the exact business entity (spec section 3, 8 steps); below-threshold confidence pauses for human confirmation. Never invents contact info.",
      "input_schema": "BusinessInput",
      "output_schema": "BusinessIdentity {business_id, names[], official_domain, identity_confidence, verification_status}",
      "version": "1.0.0"
    },
    {
      "id": "N003",
      "name": "SOURCE_PLANNING_NODE",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "mandatory": true,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "Plans which source branches run for this business (cost mode, authorizations, available adapters). Fans out the independent branches.",
      "input_schema": "BusinessIdentity",
      "output_schema": "AcquisitionPlan {branches[]}",
      "version": "1.0.0"
    },
    {
      "id": "N004",
      "name": "COMPANY_REGISTRY_CONNECTOR_NODE",
      "node_type": "CONNECTOR",
      "execution_type": "adapter.company_registry",
      "mandatory": false,
      "optional": true,
      "preferred": false,
      "branch": true,
      "source_id": "company_registry",
      "fallback_source_id": "N005",
      "description": "Company registry adapter (OpenCorporates / government registries, spec section 6). Optional branch.",
      "input_schema": "AcquisitionPlan",
      "output_schema": "CommonAdapterResponse",
      "version": "1.0.0"
    },
    {
      "id": "N005",
      "name": "GOOGLE_PLACES_CONNECTOR_NODE",
      "node_type": "CONNECTOR",
      "execution_type": "adapter.google_places",
      "mandatory": false,
      "optional": true,
      "preferred": false,
      "branch": true,
      "source_id": "google_places",
      "fallback_source_id": "N004",
      "description": "Google Places API (New) adapter (spec section 5). Optional branch.",
      "input_schema": "AcquisitionPlan",
      "output_schema": "CommonAdapterResponse",
      "version": "1.0.0"
    },
    {
      "id": "N006",
      "name": "DOMAIN_DISCOVERY_NODE",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "mandatory": false,
      "optional": true,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "Domain discovery (spec sections 3 step 4 and 7): user domain, search result, directory result, then manual. RDAP preferred over WHOIS; DNS/hosting is not proof of ownership.",
      "input_schema": "BusinessIdentity",
      "output_schema": "Domain[]",
      "version": "1.0.0"
    },
    {
      "id": "N007",
      "name": "WEBSITE_CRAWLER_NODE",
      "node_type": "CONNECTOR",
      "execution_type": "adapter.website_crawler",
      "mandatory": false,
      "optional": true,
      "preferred": true,
      "branch": true,
      "source_id": "website_crawler",
      "fallback_source_id": "N016",
      "description": "Official-website crawler reusing the existing Website Analysis Tool (spec section 4). Optional-but-preferred: failure degrades the run to partial, never fails it.",
      "input_schema": "Domain[]",
      "output_schema": "CommonAdapterResponse",
      "version": "1.0.0"
    },
    {
      "id": "N008",
      "name": "TECHNICAL_SEO_CONNECTOR_NODE",
      "node_type": "CONNECTOR",
      "execution_type": "adapter.pagespeed",
      "mandatory": false,
      "optional": true,
      "preferred": false,
      "branch": true,
      "source_id": "pagespeed",
      "fallback_source_id": "N007",
      "description": "Technical SEO / PageSpeed adapter (spec sections 4F-4G). Requires a completed N007 crawl. Optional branch.",
      "input_schema": "CrawlResult",
      "output_schema": "CommonAdapterResponse",
      "version": "1.0.0"
    },
    {
      "id": "N009",
      "name": "GOOGLE_SEARCH_CONSOLE_CONNECTOR_NODE",
      "node_type": "CONNECTOR",
      "execution_type": "adapter.search_console",
      "mandatory": false,
      "optional": true,
      "preferred": false,
      "branch": true,
      "source_id": "search_console",
      "fallback_source_id": "N010",
      "description": "Google Search Console OAuth connector (spec section 8). First-party property data only; never estimate clicks/impressions. Optional branch.",
      "input_schema": "AcquisitionPlan",
      "output_schema": "CommonAdapterResponse",
      "version": "1.0.0"
    },
    {
      "id": "N010",
      "name": "BING_WEBMASTER_CONNECTOR_NODE",
      "node_type": "CONNECTOR",
      "execution_type": "adapter.bing_webmaster",
      "mandatory": false,
      "optional": true,
      "preferred": false,
      "branch": true,
      "source_id": "bing_webmaster",
      "fallback_source_id": "N011",
      "description": "Bing Webmaster Tools REST connector (spec section 9). Metrics are Bing-specific and never merged with Google metrics. Optional branch.",
      "input_schema": "AcquisitionPlan",
      "output_schema": "CommonAdapterResponse",
      "version": "1.0.0"
    },
    {
      "id": "N011",
      "name": "SERP_RESEARCH_CONNECTOR_NODE",
      "node_type": "CONNECTOR",
      "execution_type": "adapter.dataforseo_serp",
      "mandatory": false,
      "optional": true,
      "preferred": false,
      "branch": true,
      "source_id": "serp_research",
      "fallback_source_id": null,
      "description": "SERP research adapter, provider-independent (DataForSEO or another licensed provider, spec section 10). No fallback node: failure ends in an unavailable-data status. Optional branch.",
      "input_schema": "AcquisitionPlan",
      "output_schema": "CommonAdapterResponse",
      "version": "1.0.0"
    },
    {
      "id": "N012",
      "name": "KEYWORD_RESEARCH_CONNECTOR_NODE",
      "node_type": "CONNECTOR",
      "execution_type": "adapter.dataforseo_keyword",
      "mandatory": false,
      "optional": true,
      "preferred": false,
      "branch": true,
      "source_id": "keyword_research",
      "fallback_source_id": "N011",
      "description": "Keyword research adapter (spec section 10). Estimated volume/difficulty are labelled estimated, never presented as actual performance. Optional branch.",
      "input_schema": "AcquisitionPlan",
      "output_schema": "CommonAdapterResponse",
      "version": "1.0.0"
    },
    {
      "id": "N013",
      "name": "COMPETITOR_DISCOVERY_NODE",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "mandatory": false,
      "optional": true,
      "preferred": false,
      "branch": true,
      "source_id": null,
      "fallback_source_id": null,
      "description": "Competitor discovery derived from N011 SERP output (spec section 11). Candidates carry evidence + confidence; search results are not auto-classified as competitors. No adapter of its own, no fallback node.",
      "input_schema": "SERPResult[]",
      "output_schema": "CompetitorCandidate[]",
      "version": "1.0.0"
    },
    {
      "id": "N014",
      "name": "SOCIAL_PROFILE_DISCOVERY_NODE",
      "node_type": "CONNECTOR",
      "execution_type": "adapter.social_discovery",
      "mandatory": false,
      "optional": true,
      "preferred": false,
      "branch": true,
      "source_id": "social_discovery",
      "fallback_source_id": "N007",
      "description": "Social profile discovery (spec section 12): official-website links, authorized APIs, public search. No scraping private profiles. Optional branch.",
      "input_schema": "AcquisitionPlan",
      "output_schema": "CommonAdapterResponse",
      "version": "1.0.0"
    },
    {
      "id": "N015",
      "name": "REVIEW_SOURCE_CONNECTOR_NODE",
      "node_type": "CONNECTOR",
      "execution_type": "adapter.review_source",
      "mandatory": false,
      "optional": true,
      "preferred": false,
      "branch": true,
      "source_id": "review_source",
      "fallback_source_id": "N005",
      "description": "Review / reputation adapter (spec section 13). Aggregate insights when full review text cannot be retained. Optional branch.",
      "input_schema": "AcquisitionPlan",
      "output_schema": "CommonAdapterResponse",
      "version": "1.0.0"
    },
    {
      "id": "N016",
      "name": "HISTORICAL_WEB_DATA_NODE",
      "node_type": "CONNECTOR",
      "execution_type": "adapter.common_crawl",
      "mandatory": false,
      "optional": true,
      "preferred": false,
      "branch": true,
      "source_id": "historical_web",
      "fallback_source_id": "N007",
      "description": "Historical web data via Common Crawl (spec section 14). Snapshots are never proof of current status. Optional branch.",
      "input_schema": "AcquisitionPlan",
      "output_schema": "CommonAdapterResponse",
      "version": "1.0.0"
    },
    {
      "id": "N017",
      "name": "DATA_NORMALIZATION_NODE",
      "node_type": "MERGE",
      "execution_type": "barrier.join",
      "mandatory": true,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "Merge join: waits for all non-failed branches; requires identity (N002) plus at least one successful source branch. Normalizes adapter outputs to the common schema (spec section 15).",
      "input_schema": "CommonAdapterResponse[]",
      "output_schema": "NormalizedEntity[]",
      "version": "1.0.0"
    },
    {
      "id": "N018",
      "name": "ENTITY_RESOLUTION_NODE",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "mandatory": true,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "Matches entities across sources by domain / name / phone / address using deterministic signals only (spec section 15).",
      "input_schema": "NormalizedEntity[]",
      "output_schema": "ResolvedEntity[]",
      "version": "1.0.0"
    },
    {
      "id": "N019",
      "name": "DEDUPLICATION_NODE",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "mandatory": true,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "Same fact from 2+ sources becomes one fact with merged sources, counted once. Originals are always preserved alongside the merged record.",
      "input_schema": "ResolvedEntity[]",
      "output_schema": "DeduplicatedEntity[]",
      "version": "1.0.0"
    },
    {
      "id": "N020",
      "name": "DATA_QUALITY_VALIDATION_NODE",
      "node_type": "VALIDATION",
      "execution_type": "deterministic.rules",
      "mandatory": true,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "Quality engine (spec section 16): source reliability, claim confidence and data completeness are three separate measurements. A fact without a source is rejected.",
      "input_schema": "DeduplicatedEntity[]",
      "output_schema": "QualityReport {valid, issues[], rejected[]}",
      "version": "1.0.0"
    },
    {
      "id": "N021",
      "name": "EVIDENCE_GENERATION_NODE",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "mandatory": true,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "One evidence record per fact: {evidence_id, fact, source_id, fetched_at, confidence}.",
      "input_schema": "DeduplicatedEntity[]",
      "output_schema": "Evidence[]",
      "version": "1.0.0"
    },
    {
      "id": "N022",
      "name": "SOURCE_VERIFICATION_NODE",
      "node_type": "VALIDATION",
      "execution_type": "deterministic.rules",
      "mandatory": true,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "A fact is verified only with >=1 independent SUPPORTS at confidence >= 0.8 and no unresolved CONTRADICTS (EvidenceGraph semantics). LLM self-reported confidence is not verification.",
      "input_schema": "Evidence[]",
      "output_schema": "VerificationReport {verified[], unverified[]}",
      "version": "1.0.0"
    },
    {
      "id": "N023",
      "name": "DATA_PERSISTENCE_NODE",
      "node_type": "DATA",
      "execution_type": "db.transaction",
      "mandatory": true,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "Writes normalized entities + evidence into the run JSON and hands them to the existing KnowledgeGraph / EvidenceGraph (spec section 20 relationships). No parallel graph is built.",
      "input_schema": "Evidence[] + VerificationReport",
      "output_schema": "PersistedRecord {relationships[], evidence_ids[]}",
      "version": "1.0.0"
    },
    {
      "id": "N024",
      "name": "DATA_COMPLETENESS_NODE",
      "node_type": "VALIDATION",
      "execution_type": "deterministic.rules",
      "mandatory": true,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "Completeness gate: {complete, missing_mandatory[], missing_optional[], coverage}. A run is marked partial, never complete, when a mandatory branch is missing or a mandatory field is missing.",
      "input_schema": "PersistedRecord",
      "output_schema": "CompletenessReport",
      "version": "1.0.0"
    },
    {
      "id": "N025",
      "name": "ACQUISITION_FAILURE_NODE",
      "node_type": "ERROR",
      "execution_type": "classifier.rules",
      "mandatory": false,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "Classifies a connector failure as transient / recoverable / fatal. Error-path node: driven by the failure handler, not by level order.",
      "input_schema": "NodeFailure",
      "output_schema": "ErrorClass",
      "version": "1.0.0"
    },
    {
      "id": "N026",
      "name": "FALLBACK_SOURCE_NODE",
      "node_type": "DECISION",
      "execution_type": "rules.router",
      "mandatory": false,
      "optional": false,
      "preferred": false,
      "branch": false,
      "source_id": null,
      "fallback_source_id": null,
      "description": "Routes a classified failure to the failed node's configured fallback source (spec section 17). A fallback must never silently change data meaning.",
      "input_schema": "ErrorClass",
      "output_schema": "FallbackDecision",
      "version": "1.0.0"
    }
  ],
  "edges": [
    {
      "id": "E001",
      "source": "N001",
      "target": "N002",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E002",
      "source": "N002",
      "target": "N003",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E003",
      "source": "N002",
      "target": "N006",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "identity resolved",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E004",
      "source": "N003",
      "target": "N004",
      "kind": "conditional",
      "edge_type": "PARALLEL",
      "condition": "planned by N003",
      "execution_rule": "fan_out"
    },
    {
      "id": "E005",
      "source": "N003",
      "target": "N005",
      "kind": "conditional",
      "edge_type": "PARALLEL",
      "condition": "planned by N003",
      "execution_rule": "fan_out"
    },
    {
      "id": "E006",
      "source": "N003",
      "target": "N009",
      "kind": "conditional",
      "edge_type": "PARALLEL",
      "condition": "planned by N003",
      "execution_rule": "fan_out"
    },
    {
      "id": "E007",
      "source": "N003",
      "target": "N010",
      "kind": "conditional",
      "edge_type": "PARALLEL",
      "condition": "planned by N003",
      "execution_rule": "fan_out"
    },
    {
      "id": "E008",
      "source": "N003",
      "target": "N011",
      "kind": "conditional",
      "edge_type": "PARALLEL",
      "condition": "planned by N003",
      "execution_rule": "fan_out"
    },
    {
      "id": "E009",
      "source": "N003",
      "target": "N012",
      "kind": "conditional",
      "edge_type": "PARALLEL",
      "condition": "planned by N003",
      "execution_rule": "fan_out"
    },
    {
      "id": "E010",
      "source": "N003",
      "target": "N014",
      "kind": "conditional",
      "edge_type": "PARALLEL",
      "condition": "planned by N003",
      "execution_rule": "fan_out"
    },
    {
      "id": "E011",
      "source": "N003",
      "target": "N015",
      "kind": "conditional",
      "edge_type": "PARALLEL",
      "condition": "planned by N003",
      "execution_rule": "fan_out"
    },
    {
      "id": "E012",
      "source": "N003",
      "target": "N016",
      "kind": "conditional",
      "edge_type": "PARALLEL",
      "condition": "planned by N003",
      "execution_rule": "fan_out"
    },
    {
      "id": "E013",
      "source": "N006",
      "target": "N007",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "domain discovered",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E014",
      "source": "N007",
      "target": "N008",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "crawl COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E015",
      "source": "N011",
      "target": "N013",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "SERP output available",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E016",
      "source": "N004",
      "target": "N017",
      "kind": "control",
      "edge_type": "MERGE",
      "condition": "branch output ready for normalization",
      "execution_rule": "join"
    },
    {
      "id": "E017",
      "source": "N005",
      "target": "N017",
      "kind": "control",
      "edge_type": "MERGE",
      "condition": "branch output ready for normalization",
      "execution_rule": "join"
    },
    {
      "id": "E018",
      "source": "N007",
      "target": "N017",
      "kind": "control",
      "edge_type": "MERGE",
      "condition": "branch output ready for normalization",
      "execution_rule": "join"
    },
    {
      "id": "E019",
      "source": "N008",
      "target": "N017",
      "kind": "control",
      "edge_type": "MERGE",
      "condition": "branch output ready for normalization",
      "execution_rule": "join"
    },
    {
      "id": "E020",
      "source": "N009",
      "target": "N017",
      "kind": "control",
      "edge_type": "MERGE",
      "condition": "branch output ready for normalization",
      "execution_rule": "join"
    },
    {
      "id": "E021",
      "source": "N010",
      "target": "N017",
      "kind": "control",
      "edge_type": "MERGE",
      "condition": "branch output ready for normalization",
      "execution_rule": "join"
    },
    {
      "id": "E022",
      "source": "N011",
      "target": "N017",
      "kind": "control",
      "edge_type": "MERGE",
      "condition": "branch output ready for normalization",
      "execution_rule": "join"
    },
    {
      "id": "E023",
      "source": "N012",
      "target": "N017",
      "kind": "control",
      "edge_type": "MERGE",
      "condition": "branch output ready for normalization",
      "execution_rule": "join"
    },
    {
      "id": "E024",
      "source": "N013",
      "target": "N017",
      "kind": "control",
      "edge_type": "MERGE",
      "condition": "branch output ready for normalization",
      "execution_rule": "join"
    },
    {
      "id": "E025",
      "source": "N014",
      "target": "N017",
      "kind": "control",
      "edge_type": "MERGE",
      "condition": "branch output ready for normalization",
      "execution_rule": "join"
    },
    {
      "id": "E026",
      "source": "N015",
      "target": "N017",
      "kind": "control",
      "edge_type": "MERGE",
      "condition": "branch output ready for normalization",
      "execution_rule": "join"
    },
    {
      "id": "E027",
      "source": "N016",
      "target": "N017",
      "kind": "control",
      "edge_type": "MERGE",
      "condition": "branch output ready for normalization",
      "execution_rule": "join"
    },
    {
      "id": "E028",
      "source": "N017",
      "target": "N018",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E029",
      "source": "N018",
      "target": "N019",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E030",
      "source": "N019",
      "target": "N020",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E031",
      "source": "N020",
      "target": "N021",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E032",
      "source": "N021",
      "target": "N022",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E033",
      "source": "N022",
      "target": "N023",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E034",
      "source": "N023",
      "target": "N024",
      "kind": "control",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "F001",
      "source": "N004",
      "target": "N025",
      "kind": "failure",
      "edge_type": "ERROR",
      "condition": "source failed (any error class)",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "F002",
      "source": "N005",
      "target": "N025",
      "kind": "failure",
      "edge_type": "ERROR",
      "condition": "source failed (any error class)",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "F003",
      "source": "N007",
      "target": "N025",
      "kind": "failure",
      "edge_type": "ERROR",
      "condition": "source failed (any error class)",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "F004",
      "source": "N008",
      "target": "N025",
      "kind": "failure",
      "edge_type": "ERROR",
      "condition": "source failed (any error class)",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "F005",
      "source": "N009",
      "target": "N025",
      "kind": "failure",
      "edge_type": "ERROR",
      "condition": "source failed (any error class)",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "F006",
      "source": "N010",
      "target": "N025",
      "kind": "failure",
      "edge_type": "ERROR",
      "condition": "source failed (any error class)",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "F007",
      "source": "N011",
      "target": "N025",
      "kind": "failure",
      "edge_type": "ERROR",
      "condition": "source failed (any error class)",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "F008",
      "source": "N012",
      "target": "N025",
      "kind": "failure",
      "edge_type": "ERROR",
      "condition": "source failed (any error class)",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "F009",
      "source": "N013",
      "target": "N025",
      "kind": "failure",
      "edge_type": "ERROR",
      "condition": "source failed (any error class)",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "F010",
      "source": "N014",
      "target": "N025",
      "kind": "failure",
      "edge_type": "ERROR",
      "condition": "source failed (any error class)",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "F011",
      "source": "N015",
      "target": "N025",
      "kind": "failure",
      "edge_type": "ERROR",
      "condition": "source failed (any error class)",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "F012",
      "source": "N016",
      "target": "N025",
      "kind": "failure",
      "edge_type": "ERROR",
      "condition": "source failed (any error class)",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "F013",
      "source": "N025",
      "target": "N026",
      "kind": "conditional",
      "edge_type": "CONDITIONAL",
      "condition": "a fallback source is configured for the failed node",
      "execution_rule": "on_condition_true"
    },
    {
      "id": "G001",
      "source": "N026",
      "target": "N005",
      "kind": "fallback",
      "edge_type": "FALLBACK",
      "condition": "N004 failed with a recoverable error; fallback source N005 is configured",
      "execution_rule": "retry_alternative_source"
    },
    {
      "id": "G002",
      "source": "N026",
      "target": "N004",
      "kind": "fallback",
      "edge_type": "FALLBACK",
      "condition": "N005 failed with a recoverable error; fallback source N004 is configured",
      "execution_rule": "retry_alternative_source"
    },
    {
      "id": "G003",
      "source": "N026",
      "target": "N016",
      "kind": "fallback",
      "edge_type": "FALLBACK",
      "condition": "N007 failed with a recoverable error; fallback source N016 is configured",
      "execution_rule": "retry_alternative_source"
    },
    {
      "id": "G004",
      "source": "N026",
      "target": "N007",
      "kind": "fallback",
      "edge_type": "FALLBACK",
      "condition": "N008 failed with a recoverable error; fallback source N007 is configured",
      "execution_rule": "retry_alternative_source"
    },
    {
      "id": "G005",
      "source": "N026",
      "target": "N010",
      "kind": "fallback",
      "edge_type": "FALLBACK",
      "condition": "N009 failed with a recoverable error; fallback source N010 is configured",
      "execution_rule": "retry_alternative_source"
    },
    {
      "id": "G006",
      "source": "N026",
      "target": "N011",
      "kind": "fallback",
      "edge_type": "FALLBACK",
      "condition": "N010 failed with a recoverable error; fallback source N011 is configured",
      "execution_rule": "retry_alternative_source"
    },
    {
      "id": "G007",
      "source": "N026",
      "target": "N011",
      "kind": "fallback",
      "edge_type": "FALLBACK",
      "condition": "N012 failed with a recoverable error; fallback source N011 is configured",
      "execution_rule": "retry_alternative_source"
    },
    {
      "id": "G008",
      "source": "N026",
      "target": "N007",
      "kind": "fallback",
      "edge_type": "FALLBACK",
      "condition": "N014 failed with a recoverable error; fallback source N007 is configured",
      "execution_rule": "retry_alternative_source"
    },
    {
      "id": "G009",
      "source": "N026",
      "target": "N005",
      "kind": "fallback",
      "edge_type": "FALLBACK",
      "condition": "N015 failed with a recoverable error; fallback source N005 is configured",
      "execution_rule": "retry_alternative_source"
    },
    {
      "id": "G010",
      "source": "N026",
      "target": "N007",
      "kind": "fallback",
      "edge_type": "FALLBACK",
      "condition": "N016 failed with a recoverable error; fallback source N007 is configured",
      "execution_rule": "retry_alternative_source"
    }
  ],
  "states": {
    "states": [
      "PENDING",
      "READY",
      "RUNNING",
      "COMPLETED",
      "FAILED",
      "RETRYING",
      "BLOCKED",
      "SKIPPED",
      "CANCELLED",
      "WAITING_FOR_APPROVAL"
    ],
    "terminal": [
      "COMPLETED",
      "SKIPPED",
      "CANCELLED"
    ],
    "cancellation": "valid from every non-terminal state",
    "transitions": [
      {
        "from": "PENDING",
        "to": "READY",
        "when": "all required dependencies completed"
      },
      {
        "from": "PENDING",
        "to": "BLOCKED",
        "when": "a required upstream node is failing or waiting"
      },
      {
        "from": "BLOCKED",
        "to": "READY",
        "when": "upstream recovered"
      },
      {
        "from": "PENDING",
        "to": "SKIPPED",
        "when": "incoming condition false, or optional deadline passed"
      },
      {
        "from": "READY",
        "to": "RUNNING",
        "when": "worker takes the lease (idempotency key checked)"
      },
      {
        "from": "RUNNING",
        "to": "COMPLETED",
        "when": "output passes output_schema"
      },
      {
        "from": "RUNNING",
        "to": "FAILED",
        "when": "error or timeout"
      },
      {
        "from": "RUNNING",
        "to": "WAITING_FOR_APPROVAL",
        "when": "human approval node reached"
      },
      {
        "from": "WAITING_FOR_APPROVAL",
        "to": "COMPLETED",
        "when": "approved"
      },
      {
        "from": "WAITING_FOR_APPROVAL",
        "to": "CANCELLED",
        "when": "rejected or expired after 72h"
      },
      {
        "from": "FAILED",
        "to": "RETRYING",
        "when": "attempts below max"
      },
      {
        "from": "RETRYING",
        "to": "READY",
        "when": "backoff elapsed"
      },
      {
        "from": "RUNNING",
        "to": "CANCELLED",
        "when": "run cancelled by operator"
      }
    ]
  },
  "failure_policy": {
    "mandatory_nodes": [
      "N001",
      "N002",
      "N003",
      "N017",
      "N018",
      "N019",
      "N020",
      "N021",
      "N022",
      "N023",
      "N024"
    ],
    "optional_branches": [
      "N004",
      "N005",
      "N008",
      "N009",
      "N010",
      "N011",
      "N012",
      "N013",
      "N014",
      "N015",
      "N016"
    ],
    "optional_but_preferred": [
      "N007"
    ],
    "identity_failure": "Run FAILED, unless a human confirmation resolves it (runner pauses in pending_identity and resumeWithConfirmedIdentity() continues the run).",
    "identity_below_threshold": "Run pauses in pending_identity (N002 WAITING_FOR_APPROVAL) until a human confirms the identity; the confirmation endpoint is built by another agent.",
    "identity_threshold_default": 0.8,
    "website_crawl_failure": "Run continues as partial with the website branch marked missing; never fails the run.",
    "other_source_failure": "Branch skipped, run continues; a configured fallback source is tried first via N025 -> N026.",
    "mandatory_pipeline_failure": "A mandatory pipeline node (N017-N024) failing ends the run as FAILED with partial artifacts kept.",
    "completeness_gate": "At N024 a run is marked partial, never complete, when any mandatory branch is missing or any mandatory field is missing. Partial runs are stored and labelled partial, never published as complete.",
    "error_classes": [
      "transient",
      "recoverable",
      "fatal"
    ],
    "error_classification": "timeout / temporary / rate-limit / 502 / 503 / connection errors are transient; invalid / unsupported / not-found / fatal errors are fatal; everything else is recoverable. A needs_key response is recoverable (the source is unconfigured, not broken). Fatal errors skip the fallback (no point retrying an unrecoverable source).",
    "skipped_status": "An adapter returning status 'skipped' is a clean non-failure: the branch contributes nothing, the run continues, it is NOT recorded as a failure, and it is NOT counted as missing data for the N024 completeness gate (a skipped optional source is not incomplete)."
  },
  "fallback_chains": {
    "identity": [
      "official_website",
      "company_registry",
      "google_places",
      "licensed_provider",
      "manual_confirmation"
    ],
    "website_discovery": [
      "user_domain",
      "search_result",
      "directory",
      "manual"
    ],
    "search_intelligence": [
      "search_console",
      "bing_webmaster",
      "licensed_serp",
      "unavailable"
    ],
    "meaning_guard": "A fallback must never silently change data meaning. Estimated keyword volume can never substitute for real Search Console clicks: every metric carries evidence_type observed | estimated | first-party, and a fallback that can only supply a different evidence type leaves the original fields NOT_AVAILABLE instead of filling them with the wrong kind of number."
  },
  "contracts": {
    "adapter_response": {
      "status": "ok | partial | failed | needs_key | skipped",
      "source_id": "string",
      "fetched_at": "ISO8601",
      "data": "object",
      "evidence": [
        {
          "fact": "string",
          "value": "mixed",
          "confidence": "float 0..1"
        }
      ],
      "errors": [
        "string"
      ],
      "quota_used": "int",
      "note": "needs_key means the source is key-gated and unconfigured -- never fake data in that case. skipped means the adapter cleanly declined (e.g. historical data not needed for the run): not a failure, contributes nothing, and is not missing data at N024."
    },
    "normalized_fact": {
      "field": "string",
      "value": "mixed",
      "source_id": "string",
      "fetched_at": "string",
      "confidence": "float 0..1"
    },
    "normalized_entity": {
      "type": "business | website | service | product | review | keyword | competitor | social_profile",
      "fields": "object",
      "facts": "[normalized_fact]"
    },
    "evidence_record": {
      "evidence_id": "string",
      "fact": "normalized_fact",
      "source_id": "string",
      "fetched_at": "string",
      "confidence": "float 0..1"
    },
    "completeness_report": {
      "complete": "bool",
      "missing_mandatory": "[string]",
      "missing_optional": "[string]",
      "coverage": "float 0..1"
    }
  },
  "schema_section_15": {
    "entities": [
      "Business",
      "BusinessLocation",
      "BusinessDomain",
      "Website",
      "WebsitePage",
      "BusinessService",
      "BusinessProduct",
      "SocialProfile",
      "Competitor",
      "Keyword",
      "SearchMetric",
      "ReviewAggregate",
      "ResearchSource",
      "RawSourceRecord",
      "BusinessFact",
      "Evidence",
      "AcquisitionJob"
    ],
    "common_fields": [
      "tenant_id",
      "business_id",
      "source_id",
      "source_record_id",
      "retrieved_at",
      "source_timestamp",
      "data_version",
      "verification_status",
      "provenance"
    ],
    "dedup_rule": "Company A / Company A LLC / Company A Services must NOT merge on name similarity alone. Merge only on deterministic signals (shared domain, shared phone, shared address, shared registry id). Deduplication keeps the merged record PLUS the source originals.",
    "entity_type_map": {
      "business": "Business",
      "website": "Website",
      "service": "BusinessService",
      "product": "BusinessProduct",
      "review": "ReviewAggregate",
      "keyword": "Keyword",
      "competitor": "Competitor",
      "social_profile": "SocialProfile"
    }
  },
  "quality_section_16": {
    "measurements": [
      "source_reliability",
      "claim_confidence",
      "data_completeness"
    ],
    "measurements_note": "Three separate measurements. They are never collapsed into one number.",
    "statuses": [
      "VERIFIED",
      "PARTIALLY_VERIFIED",
      "UNVERIFIED",
      "CONFLICTING",
      "STALE",
      "REJECTED",
      "NOT_AVAILABLE"
    ],
    "llm_confidence_note": "An LLM's self-reported confidence is NOT verification: a claim with only llm_confidence and no independent evidence is UNVERIFIED.",
    "conflict_procedure": [
      "preserve both records",
      "record timestamps",
      "compare source authority",
      "check direct evidence",
      "apply resolution policy (higher-authority direct source wins; equal authority -> escalate)",
      "escalate unresolved conflicts to human review; never silently overwrite"
    ]
  },
  "knowledge_relationships_section_20": [
    {
      "source": "Business",
      "target": "CompanyRegistryRecord",
      "relationship": "IDENTIFIED_BY"
    },
    {
      "source": "Business",
      "target": "GooglePlacesRecord",
      "relationship": "DISCOVERED_THROUGH"
    },
    {
      "source": "Business",
      "target": "Domain",
      "relationship": "OWNS_DOMAIN"
    },
    {
      "source": "Domain",
      "target": "Website",
      "relationship": "RESOLVES_TO"
    },
    {
      "source": "Website",
      "target": "WebsitePage",
      "relationship": "CONTAINS"
    },
    {
      "source": "WebsitePage",
      "target": "BusinessService",
      "relationship": "DESCRIBES"
    },
    {
      "source": "WebsitePage",
      "target": "Keyword",
      "relationship": "TARGETS"
    },
    {
      "source": "Business",
      "target": "SocialProfile",
      "relationship": "HAS_PROFILE"
    },
    {
      "source": "Business",
      "target": "Competitor",
      "relationship": "HAS_COMPETITOR"
    },
    {
      "source": "ResearchSource",
      "target": "BusinessFact",
      "relationship": "SUPPORTS"
    },
    {
      "source": "ResearchSource",
      "target": "RawSourceRecord",
      "relationship": "PRODUCED"
    },
    {
      "source": "RawSourceRecord",
      "target": "BusinessFact",
      "relationship": "NORMALIZED_TO"
    },
    {
      "source": "BusinessFact",
      "target": "Evidence",
      "relationship": "VERIFIED_BY"
    }
  ],
  "knowledge_relationship_note": "The existing KnowledgeGraph registry has 20 entity types and no CompanyRegistryRecord, GooglePlacesRecord or RawSourceRecord type, so at N023 those three endpoints are stored under the closest registered types (ResearchSource for the two record types, Evidence for RawSourceRecord) with the section-20 endpoint name preserved in the relationship name and in provenance.record_kind. The relationship names themselves are exactly the 13 from section 20.",
  "source_registry": [
    {
      "source_id": "company_registry",
      "adapter": "CompanyRegistryAdapter",
      "node": "N004",
      "provider": "OpenCorporates / government registries",
      "authentication_type": "api_key (env only, none stored here)",
      "cost_model": "varies by provider",
      "reliability_score": 0.95,
      "enabled_status": "configurable",
      "priority": 2,
      "fallback_sources": [
        "google_places"
      ]
    },
    {
      "source_id": "google_places",
      "adapter": "GooglePlacesAdapter",
      "node": "N005",
      "provider": "Google Places API (New)",
      "authentication_type": "api_key (env only, none stored here)",
      "cost_model": "per-request SKU",
      "reliability_score": 0.85,
      "enabled_status": "configurable",
      "priority": 3,
      "fallback_sources": [
        "company_registry"
      ]
    },
    {
      "source_id": "website_crawler",
      "adapter": "WebsiteCrawlerAdapter",
      "node": "N007",
      "provider": "Website Analysis Tool (existing crawler)",
      "authentication_type": "confirm_permission per crawl",
      "cost_model": "free / existing infra",
      "reliability_score": 0.9,
      "enabled_status": "configurable",
      "priority": 1,
      "fallback_sources": [
        "historical_web"
      ]
    },
    {
      "source_id": "pagespeed",
      "adapter": "PageSpeedAdapter",
      "node": "N008",
      "provider": "PageSpeed Insights",
      "authentication_type": "api_key optional (env only)",
      "cost_model": "free tier",
      "reliability_score": 0.9,
      "enabled_status": "configurable",
      "priority": 2,
      "fallback_sources": [
        "website_crawler"
      ]
    },
    {
      "source_id": "search_console",
      "adapter": "SearchConsoleAdapter",
      "node": "N009",
      "provider": "Google Search Console",
      "authentication_type": "OAuth (authorized properties only)",
      "cost_model": "free / authorized access",
      "reliability_score": 0.95,
      "enabled_status": "configurable",
      "priority": 1,
      "fallback_sources": [
        "bing_webmaster"
      ]
    },
    {
      "source_id": "bing_webmaster",
      "adapter": "BingWebmasterAdapter",
      "node": "N010",
      "provider": "Bing Webmaster Tools (REST)",
      "authentication_type": "OAuth (authorized properties only)",
      "cost_model": "free / authorized access",
      "reliability_score": 0.9,
      "enabled_status": "configurable",
      "priority": 2,
      "fallback_sources": [
        "serp_research"
      ]
    },
    {
      "source_id": "serp_research",
      "adapter": "DataForSEOAdapter",
      "node": "N011",
      "provider": "DataForSEO / licensed SERP provider",
      "authentication_type": "api_key (env only, none stored here)",
      "cost_model": "per-request",
      "reliability_score": 0.7,
      "enabled_status": "configurable",
      "priority": 3,
      "fallback_sources": []
    },
    {
      "source_id": "keyword_research",
      "adapter": "DataForSEOAdapter",
      "node": "N012",
      "provider": "DataForSEO / licensed keyword provider",
      "authentication_type": "api_key (env only, none stored here)",
      "cost_model": "per-request",
      "reliability_score": 0.7,
      "enabled_status": "configurable",
      "priority": 3,
      "fallback_sources": [
        "serp_research"
      ]
    },
    {
      "source_id": "social_discovery",
      "adapter": "SocialDiscoveryAdapter",
      "node": "N014",
      "provider": "platform APIs / official website links",
      "authentication_type": "varies; authorized access only",
      "cost_model": "varies",
      "reliability_score": 0.7,
      "enabled_status": "configurable",
      "priority": 3,
      "fallback_sources": [
        "website_crawler"
      ]
    },
    {
      "source_id": "review_source",
      "adapter": "ReviewSourceAdapter",
      "node": "N015",
      "provider": "Google Business Profile / licensed review platforms",
      "authentication_type": "OAuth / api_key (env only)",
      "cost_model": "varies",
      "reliability_score": 0.75,
      "enabled_status": "configurable",
      "priority": 3,
      "fallback_sources": [
        "google_places"
      ]
    },
    {
      "source_id": "historical_web",
      "adapter": "CommonCrawlAdapter",
      "node": "N016",
      "provider": "Common Crawl",
      "authentication_type": "none (public index)",
      "cost_model": "free",
      "reliability_score": 0.6,
      "enabled_status": "configurable",
      "priority": 4,
      "fallback_sources": [
        "website_crawler"
      ]
    }
  ],
  "freshness_section_19": {
    "website_content": "refresh on new analysis",
    "technical_seo": "measure during current audit",
    "dns": "cache for appropriate TTL",
    "company_registration": "refresh by jurisdiction / use case",
    "serp": "defined observation window",
    "search_console": "selected date range",
    "historical_data": "immutable snapshot with capture date",
    "review_aggregates": "refresh per source availability / permitted use",
    "note": "No universal cache duration. Freshness TTLs per record type live in QualityEngine::FRESHNESS_TTL_SECONDS; stale data is marked STALE, never silently treated as current."
  }
};

// ---------------------------------------------------------------- state machine
export const STATES = ACQUISITION_GRAPH.states.states;
export const TERMINAL_STATES = ACQUISITION_GRAPH.states.terminal;

const DECLARED = new Map();
for (const t of ACQUISITION_GRAPH.states.transitions) {
  if (!DECLARED.has(t.from)) DECLARED.set(t.from, new Map());
  DECLARED.get(t.from).set(t.to, t.when);
}

export function isState(state) { return STATES.includes(state); }
export function isTerminal(state) { return TERMINAL_STATES.includes(state); }

/** True only for a declared transition, plus cancellation from any non-terminal state. */
export function canTransition(from, to) {
  if (!isState(from) || !isState(to) || from === to) return false;
  if (DECLARED.has(from) && DECLARED.get(from).has(to)) return true;
  if (to === 'CANCELLED' && !isTerminal(from)) return true;
  return false;
}

export function transitionReason(from, to) {
  if (DECLARED.has(from) && DECLARED.get(from).has(to)) return DECLARED.get(from).get(to);
  if (to === 'CANCELLED' && isState(from) && !isTerminal(from)) return 'cancellation from a non terminal state';
  return null;
}

export function validateTransition(from, to) {
  if (!isState(from)) return { ok: false, error: `Unknown from-state '${from}'.` };
  if (!isState(to)) return { ok: false, error: `Unknown to-state '${to}'.` };
  if (canTransition(from, to)) return { ok: true };
  return { ok: false, error: `${from} -> ${to} is not a declared transition.` };
}

export function transition(from, to) {
  const check = validateTransition(from, to);
  if (!check.ok) throw new Error(check.error);
  return to;
}

// ---------------------------------------------------------------- registry access
export const NODES = ACQUISITION_GRAPH.nodes;
export const EDGES = ACQUISITION_GRAPH.edges;
export const MERGE_NODE = 'N017';
export const IDENTITY_THRESHOLD_DEFAULT = 0.8;
export const MANDATORY_NODES = ['N001', 'N002', 'N003', 'N017', 'N018', 'N019', 'N020', 'N021', 'N022', 'N023', 'N024'];
export const OPTIONAL_BRANCHES = ['N004', 'N005', 'N008', 'N009', 'N010', 'N011', 'N012', 'N013', 'N014', 'N015', 'N016'];
export const PREFERRED_BRANCHES = ['N007'];
export const BRANCH_NODES = ['N004', 'N005', 'N007', 'N008', 'N009', 'N010', 'N011', 'N012', 'N013', 'N014', 'N015', 'N016'];
export const PIPELINE_CHAIN = ['N017', 'N018', 'N019', 'N020', 'N021', 'N022', 'N023', 'N024'];
export const FALLBACK_CHAINS = {
  identity: ['official_website', 'company_registry', 'google_places', 'licensed_provider', 'manual_confirmation'],
  website_discovery: ['user_domain', 'search_result', 'directory', 'manual'],
  search_intelligence: ['search_console', 'bing_webmaster', 'licensed_serp', 'unavailable'],
};

export function getNode(id) { return NODES.find((n) => n.id === id) || null; }
export function getEdge(id) { return EDGES.find((e) => e.id === id) || null; }
export function incoming(id) { return EDGES.filter((e) => e.target === id); }
export function outgoing(id) { return EDGES.filter((e) => e.source === id); }
/** Edges that pass control forward: control + conditional only. Failure/fallback edges never do. */
export function controlEdges() {
  return EDGES.filter((e) => ['control', 'conditional'].includes(e.kind));
}
export function failureEdges() { return EDGES.filter((e) => e.kind === 'failure'); }
export function fallbackEdges() { return EDGES.filter((e) => e.kind === 'fallback'); }
export function mandatoryNodes() { return NODES.filter((n) => n.mandatory).map((n) => n.id); }
export function optionalNodes() { return NODES.filter((n) => n.optional).map((n) => n.id); }
export function branchNodes() { return NODES.filter((n) => n.branch).map((n) => n.id); }
export function isMandatory(id) { return MANDATORY_NODES.includes(id); }
export function isOptional(id) { return Boolean(getNode(id)?.optional); }
export function isBranch(id) { return BRANCH_NODES.includes(id); }
export function sourceId(nodeId) { return getNode(nodeId)?.source_id ?? null; }
export function fallbackFor(nodeId) {
  const fb = getNode(nodeId)?.fallback_source_id ?? null;
  return fb ? getNode(fb) : null;
}
export function fallbackChain(name) {
  return ACQUISITION_GRAPH.fallback_chains?.[name] ?? FALLBACK_CHAINS[name] ?? [];
}
export function failurePolicy() { return ACQUISITION_GRAPH.failure_policy ?? {}; }

/**
 * Topological levels over control/conditional edges only. Nodes in one
 * level have no dependency on each other and run in parallel. Throws
 * on a cycle in the control graph.
 */
export function topologicalLevels() {
  const edges = controlEdges();
  const ids = NODES.map((n) => n.id);
  const inDegree = Object.fromEntries(ids.map((id) => [id, 0]));
  const level = Object.fromEntries(ids.map((id) => [id, 0]));
  for (const e of edges) inDegree[e.target]++;
  const queue = ids.filter((id) => inDegree[id] === 0);
  const order = [];
  while (queue.length) {
    const n = queue.shift();
    order.push(n);
    for (const e of edges) {
      if (e.source !== n) continue;
      level[e.target] = Math.max(level[e.target], level[n] + 1);
      if (--inDegree[e.target] === 0) queue.push(e.target);
    }
  }
  if (order.length !== ids.length) {
    const left = ids.filter((id) => !order.includes(id));
    throw new Error(`Acquisition graph has a cycle in control edges involving: ${left.join(', ')}.`);
  }
  const levels = [];
  for (const id of ids) {
    levels[level[id]] = levels[level[id]] || [];
    levels[level[id]].push(id);
  }
  return levels;
}

export function topologicalOrder() { return topologicalLevels().flat(); }

/** Registry self-checks: counts, dangling edges, fan-in, chain, fallbacks, cycles. */
export function validateRegistry() {
  const errors = [];
  const reg = ACQUISITION_GRAPH;
  if (reg.nodes.length !== 26) errors.push(`Expected 26 nodes, found ${reg.nodes.length}.`);
  if (reg.edges.length !== 57) errors.push(`Expected 57 edges, found ${reg.edges.length}.`);
  const nodeIds = reg.nodes.map((n) => n.id);
  const expectedIds = Array.from({ length: 26 }, (_, i) => `N${String(i + 1).padStart(3, '0')}`);
  if (JSON.stringify(nodeIds) !== JSON.stringify(expectedIds)) errors.push('Node ids must be exactly N001-N026 in order.');
  const idSet = new Set(nodeIds);
  for (const e of reg.edges) {
    if (!idSet.has(e.source) || !idSet.has(e.target)) errors.push(`Edge ${e.id} points at an unregistered node.`);
    if (!['control', 'conditional', 'failure', 'fallback'].includes(e.kind)) errors.push(`Edge ${e.id} has an unknown kind '${e.kind}'.`);
  }
  const mandatory = [...mandatoryNodes()].sort();
  if (JSON.stringify(mandatory) !== JSON.stringify([...MANDATORY_NODES].sort())) {
    errors.push(`Mandatory nodes must be exactly: ${MANDATORY_NODES.join(', ')}.`);
  }
  const fanIn = incoming('N017').filter((e) => e.kind === 'control').map((e) => e.source).sort();
  if (JSON.stringify(fanIn) !== JSON.stringify([...BRANCH_NODES].sort())) {
    errors.push(`N017 must have exactly the 12 branch nodes as incoming control edges; found: ${fanIn.join(', ')}.`);
  }
  for (let i = 0; i < PIPELINE_CHAIN.length - 1; i++) {
    const ok = outgoing(PIPELINE_CHAIN[i]).some((e) => e.target === PIPELINE_CHAIN[i + 1] && e.kind === 'control');
    if (!ok) errors.push(`Pipeline chain is broken: no control edge ${PIPELINE_CHAIN[i]} -> ${PIPELINE_CHAIN[i + 1]}.`);
  }
  const failureSources = failureEdges().map((e) => e.source).sort();
  if (JSON.stringify(failureSources) !== JSON.stringify([...BRANCH_NODES].sort())) {
    errors.push(`Every branch node must have a failure edge to N025; found sources: ${failureSources.join(', ')}.`);
  }
  if (!outgoing('N025').some((e) => e.target === 'N026')) errors.push('Missing route edge N025 -> N026.');
  for (const n of reg.nodes) {
    const fb = n.fallback_source_id ?? null;
    if (fb && !fallbackEdges().some((e) => e.source === 'N026' && e.target === fb)) {
      errors.push(`Node ${n.id} declares fallback ${fb} but no N026 -> ${fb} fallback edge exists.`);
    }
  }
  for (const branch of BRANCH_NODES) {
    if (branch !== 'N013' && !sourceId(branch)) errors.push(`Branch node ${branch} has no adapter source_id.`);
  }
  try { topologicalLevels(); } catch (err) { errors.push(err.message); }
  return errors;
}

// ---------------------------------------------------------------- error classification + fallback decisions

/** Same rules as WorkflowEngine: timeout-like -> transient, invalid/unsupported -> fatal, else recoverable. needs_key -> recoverable. */
export function classifyError(error, given = null) {
  if (['transient', 'recoverable', 'fatal'].includes(given)) return given;
  if (given === 'needs_key') return 'recoverable';
  const message = String(error ?? '').toLowerCase();
  if (message.includes('timeout') || message.includes('temporar') || message.includes('rate limit')
    || message.includes('503') || message.includes('502') || message.includes('connection')) return 'transient';
  if (message.includes('invalid') || message.includes('unsupported') || message.includes('not found')
    || message.includes('fatal')) return 'fatal';
  return 'recoverable';
}

/**
 * Fallback decision for a failed node (pure: no I/O).
 * Mandatory node failure -> 'fail'; fatal error -> 'skip' (no point
 * retrying an unrecoverable source); configured fallback + non-fatal
 * class -> 'fallback'; otherwise -> 'skip'.
 */
export function decideFallback(nodeId, errorClass) {
  if (isMandatory(nodeId)) {
    return { route: 'fail', fallback_node_id: null, fallback_source_id: null, reason: `Node ${nodeId} is mandatory; its failure fails the run (subject to the identity-confirmation pause for N002).` };
  }
  if (errorClass === 'fatal') {
    return { route: 'skip', fallback_node_id: null, fallback_source_id: null, reason: `Node ${nodeId} failed fatally; no fallback is attempted.` };
  }
  const fallback = fallbackFor(nodeId);
  if (fallback) {
    return { route: 'fallback', fallback_node_id: fallback.id, fallback_source_id: fallback.source_id ?? null, reason: `Node ${nodeId} failed (${errorClass}); trying configured fallback ${fallback.id}.` };
  }
  return { route: 'skip', fallback_node_id: null, fallback_source_id: null, reason: `Node ${nodeId} failed (${errorClass}) and has no configured fallback; branch skipped.` };
}

/**
 * Meaning guard (spec section 17): a fallback must never silently
 * change data meaning. First-party (N009/N010) -> licensed SERP (N011)
 * is allowed only with downgrade: clicks / impressions / CTR are
 * first-party fields and stay NOT_AVAILABLE; SERP supplies observed
 * rankings and estimated volumes under their own evidence type.
 */
export function guardFallbackMeaning(failedNodeId, fallbackNodeId) {
  const firstParty = ['N009', 'N010'];
  if (firstParty.includes(failedNodeId) && fallbackNodeId === 'N011') {
    return {
      allowed: true,
      downgraded_fields: ['clicks', 'impressions', 'ctr'],
      note: 'Fallback supplies estimated/observed SERP metrics only. First-party clicks, impressions and CTR are NOT_AVAILABLE; estimated keyword volume never substitutes for real Search Console clicks.',
    };
  }
  if (failedNodeId === 'N009' && fallbackNodeId === 'N010') {
    return {
      allowed: true,
      downgraded_fields: [],
      note: 'Fallback metrics are Bing-specific first-party data and are labelled as Bing, never merged with Google metrics.',
    };
  }
  return { allowed: true, downgraded_fields: [], note: 'Fallback supplies the same kind of data.' };
}

// ---------------------------------------------------------------- quality engine (spec section 16)
export const QUALITY_STATUSES = ['VERIFIED', 'PARTIALLY_VERIFIED', 'UNVERIFIED', 'CONFLICTING', 'STALE', 'REJECTED', 'NOT_AVAILABLE'];
export const MIN_SUPPORT_CONFIDENCE = 0.8;

/** Default per-source authority (0..1); the Source Registry reliability_score overrides it. */
export const DEFAULT_AUTHORITY = {
  official_website: 0.95, website_crawler: 0.9, company_registry: 0.95, google_places: 0.85,
  search_console: 0.95, bing_webmaster: 0.9, pagespeed: 0.9, serp_research: 0.7,
  keyword_research: 0.7, social_discovery: 0.7, review_source: 0.75, historical_web: 0.6,
  identity: 0.9, unknown: 0.5,
};

/** Freshness TTL in seconds per record type (spec section 19); null = never stale by age. */
export const FRESHNESS_TTL_SECONDS = {
  Business: null, Website: null, WebsitePage: null, BusinessService: null, BusinessProduct: null,
  BusinessDomain: 86400, BusinessLocation: null, SocialProfile: 604800, Competitor: 2592000,
  Keyword: 604800, SearchMetric: 2592000, ReviewAggregate: 2592000, ResearchSource: null,
  RawSourceRecord: null, BusinessFact: null, Evidence: null, AcquisitionJob: null,
};

/**
 * Source reliability (0..1) from authority, directness and recency.
 * Three measurements -- source reliability, claim confidence, data
 * completeness -- are kept separate and never collapsed into one number.
 */
export function evaluateSource(source, recordType = null) {
  const sourceId = source.source_id ?? 'unknown';
  let authority = source.reliability_score !== undefined
    ? Number(source.reliability_score)
    : Number(DEFAULT_AUTHORITY[sourceId] ?? DEFAULT_AUTHORITY.unknown);
  authority = Math.max(0, Math.min(1, authority));
  const direct = Boolean(source.direct)
    || ['official_website', 'website_crawler', 'search_console', 'company_registry'].includes(sourceId);
  const directness = direct ? 1.0 : 0.7;
  let recency = 1.0;
  const ts = source.source_timestamp ?? source.retrieved_at ?? null;
  if (ts && recordType) {
    const ttl = FRESHNESS_TTL_SECONDS[recordType] ?? null;
    if (ttl !== null) {
      const age = Date.now() / 1000 - Date.parse(ts) / 1000;
      if (age > ttl) recency = Math.max(0.1, 1.0 - ((age - ttl) / ttl));
    }
  }
  return { source_reliability: Math.round((0.6 * authority + 0.2 * directness + 0.2 * recency) * 10000) / 10000, authority, directness, recency };
}

/**
 * Claim confidence from supporting evidence links. Only independent
 * SUPPORTS at >= 0.8 count. An llm_confidence value on the fact is
 * IGNORED: LLM self-reported confidence is not verification.
 */
export function evaluateClaim(fact, links) {
  const superseded = new Set();
  const duplicates = new Set();
  for (const link of links) {
    if (link.relation === 'SUPERSEDES' && link.target_evidence_id) superseded.add(link.target_evidence_id);
    if (link.relation === 'DUPLICATES' && link.evidence_id) duplicates.add(link.evidence_id);
  }
  const supportSources = new Set();
  const unresolved = [];
  const reasons = [];
  let bestSupport = 0;
  for (const link of links) {
    const evidenceId = link.evidence_id;
    if (evidenceId && superseded.has(evidenceId)) {
      reasons.push(`Evidence ${evidenceId} is superseded and does not count.`);
      continue;
    }
    if (link.relation === 'SUPPORTS') {
      const confidence = Number(link.confidence ?? 0);
      if (confidence >= MIN_SUPPORT_CONFIDENCE) {
        if (evidenceId && duplicates.has(evidenceId)) {
          reasons.push(`Evidence ${evidenceId} duplicates another support and is counted once.`);
          continue;
        }
        supportSources.add(link.source_id ?? evidenceId);
        bestSupport = Math.max(bestSupport, confidence);
      } else {
        reasons.push(`Evidence ${evidenceId} supports at confidence ${confidence}, below 0.8.`);
      }
    } else if (link.relation === 'CONTRADICTS') {
      unresolved.push(evidenceId);
    }
  }
  const independentSupports = supportSources.size;
  let status;
  if (unresolved.length > 0) {
    status = 'CONFLICTING';
    reasons.push(`Unresolved CONTRADICTS: ${unresolved.join(', ')}.`);
  } else if (independentSupports >= 1) {
    status = 'VERIFIED';
  } else if (links.length > 0) {
    status = 'PARTIALLY_VERIFIED';
    reasons.push('Support exists but no independent SUPPORTS at confidence >= 0.8.');
  } else {
    status = 'UNVERIFIED';
    reasons.push('No supporting evidence.');
  }
  if (fact && fact.llm_confidence !== undefined) {
    reasons.push('llm_confidence present in the fact was ignored: LLM self-reported confidence is not verification.');
  }
  return { claim_confidence: Math.round(bestSupport * 10000) / 10000, independent_supports: independentSupports, unresolved_contradicts: [...unresolved], status, reasons };
}

/** Verify one claim against its evidence links (EvidenceGraph semantics). */
export function verifyClaim(claimId, links) {
  const r = evaluateClaim({}, links);
  return { verified: r.status === 'VERIFIED', status: r.status === 'VERIFIED' ? 'verified' : 'unverified', independent_supports: r.independent_supports, unresolved_contradicts: r.unresolved_contradicts, reasons: r.reasons };
}

/** Data completeness (0..1): fraction of expected fields present. */
export function evaluateCompleteness(present, expected) {
  const missing = expected.filter((f) => !present.includes(f));
  const total = expected.length;
  return { data_completeness: total === 0 ? 1.0 : Math.round((present.length / total) * 10000) / 10000, present: present.length, expected: total, missing };
}

/** Is a record stale? Types with a null TTL are never stale by age. */
export function isStale(record, nowMs = Date.now()) {
  const type = record.entity_type ?? record.type ?? null;
  const ttl = type ? (FRESHNESS_TTL_SECONDS[type] ?? null) : null;
  if (ttl === null) return false;
  const ts = record.source_timestamp ?? record.retrieved_at ?? null;
  if (!ts) return false;
  return (nowMs - Date.parse(ts)) / 1000 > ttl;
}

/** Full quality assessment of one fact: three separate measurements plus a status. */
export function assessFact(fact, links, source, presentFields, expectedFields, recordType = null) {
  const sourceEval = evaluateSource(source, recordType);
  const claimEval = evaluateClaim(fact, links);
  const completeEval = evaluateCompleteness(presentFields, expectedFields);
  let status = claimEval.status;
  if (!fact.source_id) status = 'REJECTED';
  return {
    source_reliability: sourceEval.source_reliability,
    claim_confidence: claimEval.claim_confidence,
    data_completeness: completeEval.data_completeness,
    status,
    reasons: [...claimEval.reasons, ...(completeEval.missing.length ? [`Missing fields: ${completeEval.missing.join(', ')}.`] : [])],
    components: { source: sourceEval, claim: claimEval, completeness: completeEval },
  };
}

/**
 * Conflict procedure (spec section 16, steps 1-6). Policy: the
 * higher-authority DIRECT source wins; equal authority + equal
 * directness -> escalate to human review. Both records are preserved
 * either way; nothing is ever silently overwritten.
 */
export function resolveConflict(records) {
  const steps = [];
  steps.push('Step 1: both conflicting records preserved; neither overwritten.');
  const preserved = records.map((r) => ({
    ...r, preserved_at: new Date().toISOString(), conflict_timestamp: r.source_timestamp ?? r.retrieved_at ?? null,
  }));
  steps.push('Step 2: timestamps recorded for each record.');
  const scored = preserved.map((r) => {
    const ev = evaluateSource(r);
    return { record: r, authority: ev.authority, direct: Boolean(r.direct) };
  });
  steps.push(`Step 3: source authority compared (${scored.map((s) => `${s.record.source_id ?? '?'}=${s.authority}`).join(', ')}).`);
  const directCount = scored.filter((s) => s.direct).length;
  steps.push(`Step 4: direct evidence checked (${directCount} of ${scored.length} record(s) are direct).`);
  const sorted = [...scored].sort((a, b) => {
    if (a.authority !== b.authority) return b.authority - a.authority;
    if (a.direct !== b.direct) return (b.direct ? 1 : 0) - (a.direct ? 1 : 0);
    return 0;
  });
  const top = sorted[0];
  const second = sorted[1] ?? null;
  const tie = second && top.authority === second.authority && top.direct === second.direct;
  if (tie) {
    steps.push('Step 5: equal authority and equal directness -- no winner under the resolution policy.');
    steps.push('Step 6: escalated to human review; both records kept as CONFLICTING.');
    return { resolution: 'escalated', winning_record: null, winning_reason: null, escalated: true, status: 'CONFLICTING', preserved, human_review: true, steps };
  }
  const reason = `Higher-authority ${top.direct ? 'direct' : 'indirect'} source wins: ${top.record.source_id ?? '?'} (authority ${top.authority}).`;
  steps.push(`Step 5: resolution policy applied -- ${reason}`);
  steps.push('Step 6: no escalation needed; the losing record is preserved, not deleted.');
  return { resolution: 'resolved', winning_record: top.record, winning_reason: reason, escalated: false, status: 'VERIFIED', preserved, human_review: false, steps };
}

// ---------------------------------------------------------------- pipeline: normalizers
export function normalizeDomain(value) {
  let v = String(value ?? '').toLowerCase().trim();
  v = v.replace(/^https?:\/\//, '').replace(/^www\./, '');
  v = v.split('/')[0].split('?')[0];
  return v.trim();
}
export function normalizeName(value) {
  return String(value ?? '').toLowerCase().trim().replace(/[^a-z0-9]+/g, ' ').replace(/\s+/g, ' ').trim();
}
export function normalizePhone(value) { return String(value ?? '').replace(/\D+/g, ''); }
export function normalizeAddress(value) { return normalizeName(value); }
export function normalizeValue(value) {
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (typeof value === 'number') return String(value);
  return normalizeName(value);
}

function looksLikeDomainOrUrl(value) {
  const v = String(value ?? '').trim();
  if (!v) return false;
  return /^https?:\/\//.test(v) || /^[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?(\/.*)?$/i.test(v);
}

// ---------------------------------------------------------------- pipeline: N017-N024
export const ENTITY_TYPES = ['business', 'website', 'service', 'product', 'review', 'keyword', 'competitor', 'social_profile'];
export const SCHEMA_ENTITIES = ['Business', 'BusinessLocation', 'BusinessDomain', 'Website', 'WebsitePage', 'BusinessService', 'BusinessProduct', 'SocialProfile', 'Competitor', 'Keyword', 'SearchMetric', 'ReviewAggregate', 'ResearchSource', 'RawSourceRecord', 'BusinessFact', 'Evidence', 'AcquisitionJob'];
export const COMMON_FIELDS = ['tenant_id', 'business_id', 'source_id', 'source_record_id', 'retrieved_at', 'source_timestamp', 'data_version', 'verification_status', 'provenance'];
export const ENTITY_TYPE_MAP = { business: 'Business', website: 'Website', service: 'BusinessService', product: 'BusinessProduct', review: 'ReviewAggregate', keyword: 'Keyword', competitor: 'Competitor', social_profile: 'SocialProfile' };
export const REQUIRED_FIELDS = ['business.name', 'business.website'];
export const OPTIONAL_FIELDS = ['business.phone', 'business.email', 'business.address', 'business.industry', 'business.description'];
export const EVIDENCE_TYPES = ['observed', 'estimated', 'first-party'];

export const FIELD_ALIASES = {
  business_name: 'name', name: 'name', display_name: 'name', legal_name: 'legal_name',
  website: 'website', website_uri: 'website', official_domain: 'website', domain: 'website', url: 'website',
  phone: 'phone', formatted_phone_number: 'phone', email: 'email', official_email: 'email',
  address: 'address', formatted_address: 'address', registered_address: 'registered_address',
  location: 'location', industry: 'industry', business_category: 'industry', primary_type: 'industry', category: 'industry',
  description: 'description', about: 'description', tagline: 'tagline',
  founded: 'founded', incorporation_date: 'founded',
  rating: 'rating', user_rating_count: 'review_count', review_count: 'review_count',
  aggregate_rating: 'rating', business_status: 'status',
  registration_number: 'registration_number', jurisdiction: 'jurisdiction',
  place_id: 'place_id', logo: 'logo',
};
const STRING_FIELDS = ['name', 'website', 'phone', 'email', 'address', 'location', 'industry', 'description', 'domain', 'url', 'platform'];

/** Validate a common adapter response. [] means well-formed. needs_key is well-formed (never faked data). */
export function validateAdapterResponse(response) {
  const errors = [];
  if (!response || typeof response !== 'object' || Array.isArray(response)) return ['Adapter response is not an array.'];
  if (!['ok', 'partial', 'failed', 'needs_key', 'skipped'].includes(response.status)) errors.push(`Adapter response status must be ok|partial|failed|needs_key|skipped; got '${response.status}'.`);
  if (!response.source_id || typeof response.source_id !== 'string') errors.push('Adapter response is missing source_id.');
  if (!response.fetched_at || Number.isNaN(Date.parse(response.fetched_at))) errors.push('Adapter response is missing a valid fetched_at (ISO8601).');
  if (!response.data || typeof response.data !== 'object' || Array.isArray(response.data)) errors.push('Adapter response data must be an object.');
  if (response.evidence !== undefined && !Array.isArray(response.evidence)) errors.push('Adapter response evidence must be an array.');
  if (response.quota_used !== undefined && !Number.isInteger(response.quota_used)) errors.push('Adapter response quota_used must be an int.');
  return errors;
}

export function makeFact(field, value, sourceId, fetchedAt, confidence) {
  if (value === null || value === undefined || value === '' || Array.isArray(value)) return null;
  return { field, value, source_id: sourceId, fetched_at: fetchedAt, confidence: Math.max(0, Math.min(1, Number(confidence))) };
}

function listItems(data, key) {
  if (!data || !Array.isArray(data[key])) return [];
  return data[key].map((item) => (typeof item === 'string' ? { name: item } : item)).filter((i) => i && typeof i === 'object');
}
function pickFields(item, keys) {
  const out = {};
  for (const k of keys) if (item[k] !== undefined && item[k] !== '' && item[k] !== null) out[k] = item[k];
  return out;
}
function entityFromFields(type, fields, sourceId, fetchedAt, nodeId) {
  if (!Object.keys(fields).length) return null;
  const facts = [];
  for (const [field, value] of Object.entries(fields)) {
    if (Array.isArray(value)) continue;
    const fact = makeFact(field, value, sourceId, fetchedAt, 0.5);
    if (fact) facts.push(fact);
  }
  return { type, fields, facts, source_id: sourceId, node_id: nodeId };
}

function entitiesFromData(data, sourceId, fetchedAt, nodeId) {
  const entities = [];
  const businessFields = {};
  const skipKeys = ['services', 'products', 'keywords', 'competitors', 'social_profiles', 'social_links', 'reviews', 'pages', 'metrics', 'queries', 'landing_pages'];
  for (const [key, value] of Object.entries(data)) {
    if (skipKeys.includes(key)) continue;
    if (value !== null && typeof value === 'object') continue;
    const field = FIELD_ALIASES[key] ?? key;
    if (value !== null && value !== '') businessFields[field] = value;
  }
  if (Object.keys(businessFields).length) {
    const e = entityFromFields('business', businessFields, sourceId, fetchedAt, nodeId);
    if (e) entities.push(e);
  }
  for (const item of listItems(data, 'services')) {
    const e = entityFromFields('service', pickFields(item, ['name', 'description', 'url', 'category', 'service_area']), sourceId, fetchedAt, nodeId);
    if (e) entities.push(e);
  }
  for (const item of listItems(data, 'products')) {
    const e = entityFromFields('product', pickFields(item, ['name', 'description', 'url', 'price', 'category']), sourceId, fetchedAt, nodeId);
    if (e) entities.push(e);
  }
  for (const item of listItems(data, 'keywords')) {
    const fields = pickFields(item, ['keyword', 'search_volume', 'difficulty', 'cpc', 'competition', 'search_engine', 'country', 'device', 'intent']);
    fields.evidence_type = item.evidence_type ?? 'estimated';
    const e = entityFromFields('keyword', fields, sourceId, fetchedAt, nodeId);
    if (e) entities.push(e);
  }
  for (const item of listItems(data, 'competitors')) {
    const fields = pickFields(item, ['name', 'domain', 'industry', 'service_overlap', 'location_overlap', 'confidence', 'discovery_source']);
    fields.evidence_type = item.evidence_type ?? 'observed';
    const e = entityFromFields('competitor', fields, sourceId, fetchedAt, nodeId);
    if (e) entities.push(e);
  }
  let socials = listItems(data, 'social_profiles');
  if (!socials.length && data.social_links && typeof data.social_links === 'object') {
    socials = Object.entries(data.social_links).map(([platform, url]) => ({ platform, url }));
  }
  for (const item of socials) {
    const e = entityFromFields('social_profile', pickFields(item, ['platform', 'url', 'name', 'description', 'category', 'followers']), sourceId, fetchedAt, nodeId);
    if (e) entities.push(e);
  }
  for (const item of listItems(data, 'reviews')) {
    const e = entityFromFields('review', pickFields(item, ['rating', 'text', 'date', 'url', 'author', 'source']), sourceId, fetchedAt, nodeId);
    if (e) entities.push(e);
  }
  if (Array.isArray(data.pages)) {
    const websiteFields = { domain: normalizeDomain(String(businessFields.website ?? data.domain ?? '')) };
    websiteFields.pages = data.pages.map((p) => String(typeof p === 'object' ? (p.url ?? '') : p)).filter(Boolean);
    if (websiteFields.domain !== '' || websiteFields.pages.length) {
      const e = entityFromFields('website', websiteFields, sourceId, fetchedAt, nodeId);
      if (e) entities.push(e);
    }
  } else if (businessFields.website !== undefined) {
    const e = entityFromFields('website', { domain: normalizeDomain(String(businessFields.website)) }, sourceId, fetchedAt, nodeId);
    if (e) entities.push(e);
  }
  return entities;
}

/** N017: normalize adapter outputs into entities. Only ok/partial responses contribute; failed/needs_key contribute none, and 'skipped' contributes nothing either (a clean decline, not a failure). */
export function normalizeEntities(branchResults) {
  const entities = [];
  const errors = [];
  for (const [nodeId, response] of Object.entries(branchResults)) {
    const validationErrors = validateAdapterResponse(response);
    if (validationErrors.length) { errors.push(`${nodeId}: ${validationErrors.join('; ')}`); continue; }
    if (!['ok', 'partial'].includes(response.status)) continue;
    const sourceId = String(response.source_id);
    const fetchedAt = String(response.fetched_at);
    entities.push(...entitiesFromData(response.data, sourceId, fetchedAt, nodeId));
    for (const ev of response.evidence ?? []) {
      if (!ev || typeof ev !== 'object' || ev.fact === undefined) continue;
      const fact = makeFact(String(ev.fact), ev.value ?? null, sourceId, fetchedAt, Number(ev.confidence ?? 0.5));
      if (fact) entities.push({ type: 'business', fields: { [fact.field]: fact.value }, facts: [fact], source_id: sourceId, node_id: null });
    }
  }
  return { entities, errors };
}

export function entityKey(entity) {
  const fields = entity.fields ?? {};
  const type = entity.type;
  if (type === 'business') {
    const domain = normalizeDomain(String(fields.website ?? fields.domain ?? ''));
    if (domain) return `business:domain:${domain}`;
    const phone = normalizePhone(String(fields.phone ?? ''));
    if (phone) return `business:phone:${phone}`;
    return `business:name:${normalizeName(String(fields.name ?? ''))}`;
  }
  if (type === 'website') return `website:${normalizeDomain(String(fields.domain ?? ''))}`;
  if (type === 'keyword') return `keyword:${normalizeName(String(fields.keyword ?? ''))}`;
  if (type === 'competitor') {
    const domain = normalizeDomain(String(fields.domain ?? ''));
    return `competitor:${domain || normalizeName(String(fields.name ?? ''))}`;
  }
  return `${type}:${normalizeName(String(fields.name ?? fields.url ?? fields.keyword ?? ''))}`;
}

export function factKey(entity, fact) {
  return `${entityKey(entity)}|${fact.field}|${normalizeValue(fact.value)}`;
}

/** Deterministic match test for two entities of the same type. Name similarity alone NEVER merges. */
export function entitiesMatch(a, b) {
  const fa = a.fields ?? {};
  const fb = b.fields ?? {};
  const type = a.type;
  if (type === 'business') {
    const da = normalizeDomain(String(fa.website ?? fa.domain ?? ''));
    const db = normalizeDomain(String(fb.website ?? fb.domain ?? ''));
    if (da && da === db) return true;
    const pa = normalizePhone(String(fa.phone ?? ''));
    const pb = normalizePhone(String(fb.phone ?? ''));
    if (pa && pa === pb) return true;
    const aa = normalizeAddress(String(fa.address ?? ''));
    const ab = normalizeAddress(String(fb.address ?? ''));
    if (aa && aa === ab) return true;
    const ra = String(fa.registration_number ?? '');
    const rb = String(fb.registration_number ?? '');
    if (ra && ra === rb) return true;
    return false;
  }
  if (type === 'website') {
    const da = normalizeDomain(String(fa.domain ?? ''));
    const db = normalizeDomain(String(fb.domain ?? ''));
    return Boolean(da && da === db);
  }
  if (type === 'keyword') {
    const ka = normalizeName(String(fa.keyword ?? ''));
    const kb = normalizeName(String(fb.keyword ?? ''));
    return Boolean(ka && ka === kb);
  }
  if (type === 'competitor') {
    const da = normalizeDomain(String(fa.domain ?? ''));
    const db = normalizeDomain(String(fb.domain ?? ''));
    return Boolean(da && da === db);
  }
  if (type === 'social_profile') {
    const ua = String(fa.url ?? '').toLowerCase().trim();
    const ub = String(fb.url ?? '').toLowerCase().trim();
    return Boolean(ua && ua === ub);
  }
  if (['service', 'product'].includes(type)) {
    const na = normalizeName(String(fa.name ?? ''));
    const nb = normalizeName(String(fb.name ?? ''));
    const ua = String(fa.url ?? '').toLowerCase().trim();
    const ub = String(fb.url ?? '').toLowerCase().trim();
    return Boolean(na && na === nb && ua && ua === ub);
  }
  if (type === 'review') {
    const ua = String(fa.url ?? '').toLowerCase().trim();
    const ub = String(fb.url ?? '').toLowerCase().trim();
    return Boolean(ua && ua === ub);
  }
  return false;
}

function mergeEntityPair(a, b) {
  const fields = { ...(a.fields ?? {}) };
  for (const [k, v] of Object.entries(b.fields ?? {})) {
    if (fields[k] === undefined || fields[k] === '' || fields[k] === null) fields[k] = v;
  }
  const strip = (o) => { const c = { ...o }; delete c.originals; return c; };
  const originals = [...(a.originals ?? []), strip(a), strip(b)];
  const merged = { ...a, fields, facts: [...(a.facts ?? []), ...(b.facts ?? [])], originals };
  merged.merged_from = [...new Set([...(a.merged_from ?? [a.source_id ?? null]), b.source_id ?? null])];
  return merged;
}

/** N018: merge entities on deterministic signals only; originals are preserved. */
export function resolveEntities(entities) {
  const merged = [];
  let merges = 0;
  for (const entity of entities) {
    let placed = false;
    for (let i = 0; i < merged.length; i++) {
      if (merged[i].type !== entity.type) continue;
      if (entitiesMatch(merged[i], entity)) {
        merged[i] = mergeEntityPair(merged[i], entity);
        merges++;
        placed = true;
        break;
      }
    }
    if (!placed) merged.push(entity);
  }
  return { entities: merged, merges };
}

/** N019: same fact from 2+ sources -> one fact, sources merged, counted once. */
export function dedupFacts(entities) {
  let removed = 0;
  const out = entities.map((entity) => {
    const seen = new Map();
    const facts = [];
    for (const fact of entity.facts ?? []) {
      const key = factKey(entity, fact);
      if (!seen.has(key)) {
        const f = { ...fact, source_ids: [fact.source_id] };
        seen.set(key, facts.length);
        facts.push(f);
        continue;
      }
      const existing = facts[seen.get(key)];
      existing.source_ids = [...new Set([...(existing.source_ids ?? [existing.source_id]), fact.source_id])];
      existing.confidence = Math.max(Number(existing.confidence), Number(fact.confidence));
      if (String(fact.fetched_at) > String(existing.fetched_at)) existing.fetched_at = fact.fetched_at;
      removed++;
    }
    const fields = {};
    for (const fact of facts) if (fields[fact.field] === undefined) fields[fact.field] = fact.value;
    for (const [k, v] of Object.entries(entity.fields ?? {})) {
      if (Array.isArray(v) && fields[k] === undefined) fields[k] = v;
    }
    return { ...entity, facts, fields };
  });
  return { entities: out, duplicates_removed: removed };
}

function factProblem(fact) {
  if (!fact.source_id) return 'fact has no source_id (a fact without a source is rejected; no invented values).';
  if (fact.value === undefined || fact.value === '' || fact.value === null) return 'fact has an empty value.';
  const confidence = fact.confidence;
  if (typeof confidence !== 'number' || Number.isNaN(confidence) || confidence < 0 || confidence > 1) return 'fact confidence is outside 0..1.';
  if (STRING_FIELDS.includes(fact.field) && typeof fact.value !== 'string' && typeof fact.value !== 'number') return `fact field '${fact.field}' must be a string.`;
  if (fact.field === 'website' && !looksLikeDomainOrUrl(String(fact.value))) return "fact field 'website' does not look like a domain or URL.";
  if (fact.field === 'rating' && (typeof fact.value !== 'number' || fact.value < 0 || fact.value > 5)) return 'rating must be numeric between 0 and 5.';
  return null;
}

/** N020: structural quality validation. Rejected facts are listed with a reason, never silently dropped. */
export function validateQuality(entities) {
  const issues = [];
  const rejected = [];
  const out = entities.map((entity) => {
    const kept = [];
    for (const fact of entity.facts ?? []) {
      const problem = factProblem(fact);
      if (problem) {
        rejected.push({ fact, reason: problem, entity_type: entity.type });
        issues.push(`${entity.type}.${fact.field}: ${problem}`);
        continue;
      }
      kept.push(fact);
    }
    return { ...entity, facts: kept };
  });
  return { entities: out, valid: rejected.length === 0, issues, rejected };
}

/** N021: one evidence record per fact. */
export function generateEvidence(entities) {
  const evidence = [];
  let n = 0;
  for (const entity of entities) {
    for (const fact of entity.facts ?? []) {
      n++;
      evidence.push({
        evidence_id: `EV-${String(n).padStart(4, '0')}`,
        fact,
        source_id: fact.source_id,
        fetched_at: fact.fetched_at,
        confidence: Number(fact.confidence),
        entity_type: entity.type,
      });
    }
  }
  return evidence;
}

/** N022: verify every fact (EvidenceGraph semantics) + quality status + conflict records. */
export function verifySources(entities, evidence) {
  const groups = new Map();
  for (const entity of entities) {
    for (const fact of entity.facts ?? []) {
      const key = `${entityKey(entity)}|${fact.field}`;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push({ entity, fact });
    }
  }
  const results = [];
  const verified = [];
  const unverified = [];
  const conflicts = [];
  let claimNo = 0;
  for (const members of groups.values()) {
    for (const member of members) {
      const fact = member.fact;
      claimNo++;
      const claimId = `CLM-${String(claimNo).padStart(4, '0')}`;
      const links = [];
      for (const sourceId of fact.source_ids ?? [fact.source_id]) {
        links.push({ evidence_id: `EV-${claimId}`, relation: 'SUPPORTS', confidence: Number(fact.confidence), source_id: sourceId });
      }
      for (const other of members) {
        if (other.fact === fact) continue;
        if (normalizeValue(other.fact.value) === normalizeValue(fact.value)) continue;
        links.push({ evidence_id: `EV-OTHER-${claimId}`, relation: 'CONTRADICTS', confidence: Number(other.fact.confidence), source_id: other.fact.source_id });
      }
      const check = verifyClaim(claimId, links);
      const quality = evaluateClaim(fact, links);
      let conflict = null;
      if (check.unresolved_contradicts.length) {
        const conflictRecords = members.map((m) => ({
          record_id: claimId, value: m.fact.value, source_id: m.fact.source_id,
          source_timestamp: m.fact.fetched_at, retrieved_at: m.fact.fetched_at,
          direct: ['website_crawler', 'company_registry', 'search_console'].includes(m.fact.source_id),
        }));
        conflict = resolveConflict(conflictRecords);
        conflicts.push({ claim_id: claimId, field: fact.field, entity_type: member.entity.type, resolution: conflict });
      }
      const row = {
        claim_id: claimId, entity_type: member.entity.type, field: fact.field, value: fact.value, fact,
        verified: check.verified, verification_status: check.status, quality_status: quality.status,
        claim_confidence: quality.claim_confidence, independent_supports: check.independent_supports,
        unresolved_contradicts: check.unresolved_contradicts, reasons: check.reasons, conflict,
      };
      results.push(row);
      if (check.verified) verified.push(row); else unverified.push(row);
    }
  }
  return { results, verified, unverified, conflicts };
}

/** Search metrics from one adapter response, each labelled with its evidence type. */
export function metricsFromResponse(nodeId, response) {
  const data = response.data ?? {};
  const metrics = [];
  if (nodeId === 'N009' || nodeId === 'N010') {
    for (const m of listItems(data, 'metrics')) metrics.push({ ...m, evidence_type: 'first-party', search_engine: nodeId === 'N009' ? 'google' : 'bing' });
    for (const field of ['clicks', 'impressions', 'ctr', 'position']) {
      if (data[field] !== undefined) metrics.push({ metric: field, value: data[field], evidence_type: 'first-party', search_engine: nodeId === 'N009' ? 'google' : 'bing' });
    }
    return metrics;
  }
  if (nodeId === 'N011') {
    for (const r of listItems(data, 'rankings')) metrics.push({ ...r, evidence_type: 'observed' });
    return metrics;
  }
  if (nodeId === 'N012') {
    for (const k of listItems(data, 'keywords')) {
      if (k.search_volume !== undefined) metrics.push({ metric: 'search_volume', keyword: k.keyword ?? null, value: k.search_volume, evidence_type: 'estimated' });
    }
    return metrics;
  }
  return metrics;
}

/**
 * Section 15: map normalized entities + branch results onto the 17
 * record types. Every record carries the 9 common fields.
 */
export function toSchemaRecords(entities, branchResults, context, verification = {}) {
  const runId = context.run_id ?? 'unknown';
  const tenantId = context.tenant_id ?? 'default';
  const businessId = context.business_id ?? context.identity?.business_id ?? 'unknown';
  const now = new Date().toISOString();
  const records = Object.fromEntries(SCHEMA_ENTITIES.map((t) => [t, []]));
  const verifiedByField = {};
  for (const row of verification.results ?? []) verifiedByField[`${row.entity_type}|${row.field}`] = row.verification_status;
  const businessEntity = entities.find((e) => e.type === 'business') ?? null;
  const businessFields = businessEntity?.fields ?? {};
  const domain = normalizeDomain(String(businessFields.website ?? ''));
  const mk = (type, sourceId, sourceRecordId, data, status, retrievedAt = null) => ({
    record_id: `${type}-${sourceRecordId ?? Math.random().toString(36).slice(2)}`,
    entity_type: type, tenant_id: tenantId, business_id: businessId, source_id: sourceId,
    source_record_id: sourceRecordId, retrieved_at: retrievedAt ?? now, source_timestamp: retrievedAt,
    data_version: '1', verification_status: status,
    provenance: { created_by_node: 'N023', analysis_id: runId, run_id: runId },
    data,
  });
  if (businessEntity) {
    records.Business.push(mk('Business', businessEntity.source_id ?? 'identity', 'business-1', businessFields, 'unverified'));
    if (businessFields.address || businessFields.location) {
      records.BusinessLocation.push(mk('BusinessLocation', businessEntity.source_id ?? 'identity', 'location-1', { address: businessFields.address ?? null, location: businessFields.location ?? null }, 'unverified'));
    }
    if (domain) records.BusinessDomain.push(mk('BusinessDomain', businessEntity.source_id ?? 'identity', `domain-${domain}`, { domain }, 'unverified'));
  }
  let pageNo = 0;
  for (const entity of entities) {
    const type = ENTITY_TYPE_MAP[entity.type];
    if (!type || entity.type === 'business') continue; // Business is built once above from the primary business entity.
    if (entity.type === 'website') {
      records.Website.push(mk('Website', entity.source_id ?? 'website_crawler', `website-${domain || '1'}`, entity.fields, 'unverified'));
      for (const pageUrl of entity.fields.pages ?? []) {
        pageNo++;
        records.WebsitePage.push(mk('WebsitePage', entity.source_id ?? 'website_crawler', `page-${pageNo}`, { url: pageUrl, domain }, 'unverified'));
      }
      continue;
    }
    let status = 'unverified';
    for (const fact of entity.facts ?? []) {
      if ((verifiedByField[`${entity.type}|${fact.field}`] ?? '') === 'verified') { status = 'verified'; break; }
    }
    records[type].push(mk(type, entity.source_id ?? 'unknown', `${entity.type}-${records[type].length + 1}`, entity.fields, status));
  }
  for (const [nodeId, response] of Object.entries(branchResults)) {
    if (!response || !['ok', 'partial'].includes(response.status)) continue;
    const sourceId = String(response.source_id ?? nodeId);
    const fetchedAt = String(response.fetched_at ?? now);
    for (const metric of metricsFromResponse(nodeId, response)) {
      records.SearchMetric.push(mk('SearchMetric', sourceId, `metric-${records.SearchMetric.length + 1}`, metric, 'unverified', fetchedAt));
    }
    records.ResearchSource.push(mk('ResearchSource', sourceId, `source-${sourceId}`, { source_id: sourceId, node_id: nodeId, adapter_status: response.status, quota_used: response.quota_used ?? 0 }, 'unverified', fetchedAt));
    records.RawSourceRecord.push(mk('RawSourceRecord', sourceId, `raw-${sourceId}`, { source_id: sourceId, node_id: nodeId, raw_data: response.data }, 'unverified', fetchedAt));
  }
  for (const entity of entities) {
    for (const fact of entity.facts ?? []) {
      const key = `${entity.type}|${fact.field}`;
      records.BusinessFact.push(mk('BusinessFact', fact.source_id, `fact-${records.BusinessFact.length + 1}`, { entity_type: entity.type, field: fact.field, value: fact.value, confidence: fact.confidence }, verifiedByField[key] ?? 'unverified', fact.fetched_at));
    }
  }
  for (const ev of generateEvidence(entities)) {
    records.Evidence.push(mk('Evidence', ev.source_id, ev.evidence_id, { evidence_id: ev.evidence_id, fact: ev.fact, confidence: ev.confidence }, 'unverified', ev.fetched_at));
  }
  records.AcquisitionJob.push(mk('AcquisitionJob', 'acquisition_runner', `job-${runId}`, { run_id: runId, tenant_id: tenantId, business_id: businessId, branches_attempted: Object.keys(branchResults) }, 'unverified', now));
  return records;
}

/**
 * N023 persistence (pure part): the 13 section-20 knowledge
 * relationships. NOTE on endpoint types: the existing KnowledgeGraph
 * registry has 20 entity types and no CompanyRegistryRecord,
 * GooglePlacesRecord or RawSourceRecord type, so those three endpoints
 * are stored under the closest registered types (ResearchSource for
 * the two record types, Evidence for RawSourceRecord) with the
 * section-20 endpoint name preserved in the relationship name and in
 * provenance.record_kind. Workflow edges and knowledge edges stay
 * separate systems: these are fact edges only.
 */
export function buildKnowledgeRelationships(entities, evidence, verification, context) {
  const runId = context.run_id ?? 'unknown';
  const now = new Date().toISOString();
  const relationships = [];
  const add = (source, target, relationship, provenance = {}) => {
    relationships.push({
      ok: true, source, target, relationship,
      provenance: { source_id: null, evidence_id: null, created_by_node: 'N023', analysis_id: runId, ...provenance },
      timestamps: { observed_at: now, valid_from: now, valid_to: null, created_at: now },
    });
  };
  const branchResults = context.branch_results ?? {};
  const successfulSources = Object.values(branchResults)
    .filter((r) => r && ['ok', 'partial'].includes(r.status))
    .map((r) => String(r.source_id));
  let domain = '';
  for (const entity of entities) {
    if (entity.type === 'business') { domain = normalizeDomain(String(entity.fields.website ?? '')); break; }
  }
  if (successfulSources.includes('company_registry')) add('Business', 'ResearchSource', 'IDENTIFIED_BY', { source_id: 'company_registry', record_kind: 'company_registry_record' });
  if (successfulSources.includes('google_places')) add('Business', 'ResearchSource', 'DISCOVERED_THROUGH', { source_id: 'google_places', record_kind: 'google_places_record' });
  if (domain) {
    add('Business', 'Domain', 'OWNS_DOMAIN', { source_id: 'website_crawler' });
    add('Domain', 'Website', 'RESOLVES_TO', { source_id: 'website_crawler' });
  }
  let pageCount = 0;
  for (const entity of entities) if (entity.type === 'website') pageCount += (entity.fields.pages ?? []).length;
  for (let i = 0; i < pageCount; i++) add('Website', 'WebsitePage', 'CONTAINS', { source_id: 'website_crawler' });
  for (const entity of entities) {
    if (entity.type === 'service') add('WebsitePage', 'Service', 'DESCRIBES', { source_id: entity.source_id ?? 'website_crawler' });
    if (entity.type === 'keyword') add('WebsitePage', 'Keyword', 'TARGETS', { source_id: entity.source_id ?? 'keyword_research' });
    if (entity.type === 'social_profile') add('Business', 'SocialProfile', 'HAS_PROFILE', { source_id: entity.source_id ?? 'social_discovery' });
    if (entity.type === 'competitor') add('Business', 'Competitor', 'HAS_COMPETITOR', { source_id: entity.source_id ?? 'serp_research' });
  }
  for (const row of verification.results ?? []) {
    const sourceId = row.fact?.source_id ?? 'unknown';
    add('ResearchSource', 'BusinessFact', 'SUPPORTS', { source_id: sourceId, evidence_id: `${row.claim_id}-EV` });
    add('ResearchSource', 'Evidence', 'PRODUCED', { source_id: sourceId, record_kind: 'raw_source_record' });
    add('Evidence', 'BusinessFact', 'NORMALIZED_TO', { source_id: sourceId, evidence_id: `${row.claim_id}-EV` });
    if (row.verified) add('BusinessFact', 'Evidence', 'VERIFIED_BY', { source_id: sourceId, evidence_id: `${row.claim_id}-EV` });
  }
  return relationships;
}

/** N023: persistence result (schema records + knowledge relationships + evidence). */
export function persist(entities, evidence, verification, context) {
  return {
    relationships: buildKnowledgeRelationships(entities, evidence, verification, context),
    relationship_errors: [],
    evidence_records: evidence,
    claims: verification.results ?? [],
    schema_records: toSchemaRecords(entities, context.branch_results ?? {}, context, verification),
  };
}

/** N024: completeness report. complete=false whenever a mandatory branch/field is missing. Coverage excludes cleanly skipped branches: a skipped optional source is not incomplete and is not counted as missing data. */
export function completeness(entities, branchStates, identity = null, websiteMissing = false, plannedBranches = [], cleanSkipped = []) {
  const present = [];
  for (const entity of entities) for (const fact of entity.facts ?? []) present.push(`${entity.type}.${fact.field}`);
  const missingMandatory = [];
  for (const field of REQUIRED_FIELDS) if (!present.includes(field)) missingMandatory.push(field);
  if (!identity) missingMandatory.push('identity');
  if (websiteMissing) missingMandatory.push('website_crawl');
  const missingOptional = OPTIONAL_FIELDS.filter((f) => !present.includes(f));
  const planned = plannedBranches.length ? plannedBranches : Object.keys(branchStates);
  const counted = planned.filter((n) => !cleanSkipped.includes(n));
  let completed = 0;
  for (const nodeId of counted) if (branchStates[nodeId] === 'COMPLETED') completed++;
  return {
    complete: missingMandatory.length === 0,
    missing_mandatory: missingMandatory,
    missing_optional: missingOptional,
    coverage: counted.length === 0 ? 0 : Math.round((completed / counted.length) * 10000) / 10000,
    branches_completed: completed,
    branches_planned: counted.length,
    branches_skipped: planned.filter((n) => cleanSkipped.includes(n)).length,
  };
}

/** In-memory run store (default). A test or host may inject an fs-backed store with the same {read, write} shape. */
export function createMemoryStore() {
  const map = new Map();
  return {
    read: (runId) => (map.has(runId) ? JSON.parse(JSON.stringify(map.get(runId))) : null),
    write: (runId, data) => { map.set(runId, JSON.parse(JSON.stringify(data))); },
  };
}

// ---------------------------------------------------------------- acquisition runner
export class AcquisitionRunner {
  constructor(runId, input, opts = {}) {
    this.runId = runId;
    this.input = input;
    this.opts = opts;
    this.store = opts.store ?? createMemoryStore();
    this.states = Object.fromEntries(NODES.map((n) => [n.id, 'PENDING']));
    this.outputs = {};
    this.branchResults = {};
    this.failures = {};
    this.cleanSkipped = []; // branches whose adapter cleanly returned 'skipped' (not failures, not missing data)
    this.identity = null;
    this.domain = null;
    this.domainStep = null;
    this.plan = [];
    this.attempts = {};
    this.log = [];
    this.outbox = [];
    this.status = 'PENDING';
    this.paused = false;
    this.pausedNode = null;
    this.error = null;
    this.started = false;
    this.completeness = null;
    this.verification = null;
    this.persistence = null;
    this.adapters = {};
  }

  run(adapters, opts = {}) {
    this.adapters = { ...this.adapters, ...adapters };
    this.opts = { ...this.opts, ...opts };
    if (['COMPLETED', 'PARTIAL', 'FAILED', 'CANCELLED'].includes(this.status)) return this.result();
    if (!this.started) {
      this.started = true;
      this.status = 'RUNNING';
      this.log.push('Acquisition run started.');
    } else if (this.status === 'INTERRUPTED') {
      this.status = 'RUNNING';
      this.log.push('Acquisition run resumed after interruption.');
    }
    this.drive();
    this.persistRun();
    return this.result();
  }

  /** Resume a run paused at N002 with a human-confirmed identity. */
  resumeWithConfirmedIdentity(identity, adapters = {}) {
    if (!this.paused || this.pausedNode !== 'N002') return { ok: false, error: 'No run is waiting for identity confirmation.' };
    if (!identity.business_name && !identity.company_name) return { ok: false, error: 'Confirmed identity needs a business_name.' };
    this.identity = {
      ...identity,
      business_name: identity.business_name ?? identity.company_name,
      identity_confidence: Number(identity.identity_confidence ?? 1.0),
      verification_status: identity.verification_status ?? 'human_confirmed',
      confirmed_by: 'human',
    };
    this.paused = false;
    this.pausedNode = null;
    this.transitionTo('N002', 'COMPLETED', 'identity confirmed by human');
    this.status = 'RUNNING';
    this.log.push('N002 identity confirmed by human; continuing.');
    this.adapters = { ...this.adapters, ...adapters };
    this.drive();
    this.persistRun();
    return { ok: true, ...this.result() };
  }

  /** Resume an interrupted run from its persisted store. Continues from the last completed node. */
  static resume(runId, adapters, opts = {}) {
    const store = opts.store ?? createMemoryStore();
    const data = store.read(runId);
    if (!data || !data.snapshot) return { ok: false, error: `No persisted acquisition run found for ${runId}.` };
    const runner = new AcquisitionRunner(runId, data.input ?? {}, { ...opts, store });
    runner.restore(data.snapshot);
    return runner.run(adapters, opts);
  }

  snapshot() {
    return {
      states: { ...this.states }, outputs: { ...this.outputs }, branch_results: { ...this.branchResults },
      failures: { ...this.failures }, clean_skipped: [...this.cleanSkipped], identity: this.identity, domain: this.domain, domain_step: this.domainStep,
      plan: this.plan, attempts: { ...this.attempts }, log: [...this.log], outbox: [...this.outbox],
      status: this.status, paused: this.paused, paused_node: this.pausedNode, error: this.error,
      started: this.started, completeness: this.completeness, verification: this.verification,
      persistence: this.persistence,
    };
  }

  restore(snapshot) {
    this.states = snapshot.states ?? this.states;
    this.outputs = snapshot.outputs ?? {};
    this.branchResults = snapshot.branch_results ?? {};
    this.failures = snapshot.failures ?? {};
    this.cleanSkipped = snapshot.clean_skipped ?? [];
    this.identity = snapshot.identity ?? null;
    this.domain = snapshot.domain ?? null;
    this.domainStep = snapshot.domain_step ?? null;
    this.plan = snapshot.plan ?? [];
    this.attempts = snapshot.attempts ?? {};
    this.log = snapshot.log ?? [];
    this.outbox = snapshot.outbox ?? [];
    this.status = snapshot.status ?? 'PENDING';
    this.paused = Boolean(snapshot.paused ?? false);
    this.pausedNode = snapshot.paused_node ?? null;
    this.error = snapshot.error ?? null;
    this.started = Boolean(snapshot.started ?? false);
    this.completeness = snapshot.completeness ?? null;
    this.verification = snapshot.verification ?? null;
    this.persistence = snapshot.persistence ?? null;
  }

  result() {
    const complete = this.completeness?.complete ?? null;
    return {
      run_id: this.runId, status: this.status,
      completeness: complete === null ? null : (complete ? 'complete' : 'partial'),
      completeness_report: this.completeness, states: { ...this.states }, outputs: { ...this.outputs },
      branch_results: { ...this.branchResults }, failures: { ...this.failures }, clean_skipped: [...this.cleanSkipped], identity: this.identity,
      domain: this.domain, domain_step: this.domainStep, plan: this.plan, verification: this.verification,
      persistence: this.persistence, attempts: { ...this.attempts }, paused_node: this.pausedNode,
      error: this.error, log: [...this.log], outbox: [...this.outbox],
    };
  }

  // -- drive ------------------------------------------------------------
  drive() {
    const steps = ['N001', 'N002', 'N003', 'N006'];
    for (const id of topologicalOrder()) if (isBranch(id)) steps.push(id);
    for (const id of PIPELINE_CHAIN) steps.push(id);
    for (const nodeId of steps) {
      if (this.status === 'FAILED' || this.status === 'CANCELLED' || this.paused || this.status === 'INTERRUPTED') return;
      const state = this.states[nodeId] ?? 'PENDING';
      if (['COMPLETED', 'SKIPPED'].includes(state)) continue; // Resume: never redo completed work.
      this.runStep(nodeId);
      if ((this.opts.interrupt_after_node ?? null) === nodeId
        && this.states[nodeId] === 'COMPLETED'
        && !['FAILED', 'COMPLETED', 'PARTIAL'].includes(this.status)) {
        this.status = 'INTERRUPTED';
        this.log.push(`Run INTERRUPTED after ${nodeId} (simulated interruption; state persisted).`);
        this.persistRun();
        return;
      }
    }
    if (this.paused || this.status === 'FAILED' || this.status === 'INTERRUPTED') return;
    for (const id of ['N025', 'N026']) {
      if (this.states[id] === 'PENDING') this.transitionTo(id, 'SKIPPED', 'condition not met');
    }
    if (this.states.N024 === 'COMPLETED') {
      this.status = this.completeness?.complete ? 'COMPLETED' : 'PARTIAL';
      this.log.push(this.status === 'COMPLETED'
        ? 'Run COMPLETED: acquisition complete.'
        : 'Run PARTIAL: acquisition finished with missing mandatory data; labelled partial, never published as complete.');
    } else if (this.status === 'RUNNING') {
      this.failRun('Run stalled: N024 never completed and no node failed.');
    }
  }

  runStep(nodeId) {
    switch (nodeId) {
      case 'N001': return this.stepInput();
      case 'N002': return this.stepIdentity();
      case 'N003': return this.stepPlanning();
      case 'N006': return this.stepDomainDiscovery();
      case 'N017': return this.stepNormalize();
      case 'N018': return this.stepResolve();
      case 'N019': return this.stepDedup();
      case 'N020': return this.stepQuality();
      case 'N021': return this.stepEvidence();
      case 'N022': return this.stepVerify();
      case 'N023': return this.stepPersist();
      case 'N024': return this.stepCompleteness();
      default: return this.stepBranch(nodeId);
    }
  }

  // -- steps N001-N006 ----------------------------------------------------
  stepInput() {
    this.beginNode('N001');
    const name = this.input.company_name ?? this.input.business_name ?? null;
    const website = this.input.website ?? null;
    if ((!name || typeof name !== 'string') && (!website || typeof website !== 'string')) {
      this.transitionTo('N001', 'FAILED', 'input needs company_name or website');
      this.failRun('N001 input invalid: company_name or website is required.');
      return;
    }
    this.outputs.N001 = { company_name: name, website, location: this.input.location ?? null };
    this.transitionTo('N001', 'COMPLETED', 'input valid');
  }

  stepIdentity() {
    this.beginNode('N002');
    if (this.input.confirmed_identity && typeof this.input.confirmed_identity === 'object') {
      const confirmed = this.input.confirmed_identity;
      this.identity = {
        ...confirmed,
        business_name: confirmed.business_name ?? confirmed.company_name ?? null,
        identity_confidence: Number(confirmed.identity_confidence ?? 1.0),
        verification_status: confirmed.verification_status ?? 'human_confirmed',
      };
      this.outputs.N002 = this.identity;
      this.transitionTo('N002', 'COMPLETED', 'identity supplied pre-confirmed');
      return;
    }
    const threshold = Number(this.opts.identity_threshold ?? IDENTITY_THRESHOLD_DEFAULT);
    const chain = this.opts.identity_chain ?? fallbackChain('identity');
    const candidates = [];
    let lastError = null;
    const attempted = [];
    const steps = [];
    if (this.adapters.identity) steps.push({ step: 'official_website', adapter: 'identity' });
    for (const step of chain) {
      if (step === 'manual_confirmation') continue;
      const key = `identity.${step}`;
      if (this.adapters[key]) steps.push({ step, adapter: key });
    }
    for (let i = 0; i < steps.length; i++) {
      const attempt = steps[i];
      attempted.push(attempt.step);
      const call = this.invokeAdapter(attempt.adapter, 'N002');
      if (!call.response) { lastError = call.error; continue; }
      const response = call.response;
      if (response.status === 'skipped') {
        // A clean decline, not a failure: try the next chain step.
        lastError = `identity source skipped at step ${attempt.step}`;
        continue;
      }
      if (response.status === 'failed') {
        lastError = (response.errors ?? ['identity adapter failed']).join('; ');
        if (i === 0 && steps.length === 1) {
          this.transitionTo('N002', 'FAILED', lastError);
          this.failRun(`N002 identity resolution failed: ${lastError}`);
          return;
        }
        continue;
      }
      if (!['ok', 'partial'].includes(response.status)) {
        lastError = `identity source needs_key / unavailable at step ${attempt.step}`;
        continue;
      }
      const data = response.data ?? {};
      const confidence = Number(data.identity_confidence ?? 0.5);
      const candidate = {
        ...data,
        business_name: data.business_name ?? data.company_name ?? data.name ?? this.input.company_name ?? null,
        identity_confidence: confidence,
        verification_status: data.verification_status ?? 'unverified',
        identity_step: attempt.step,
        source_ids: [...(data.source_ids ?? []), response.source_id],
      };
      candidates.push(candidate);
      if (confidence >= threshold) {
        this.identity = candidate;
        this.outputs.N002 = candidate;
        this.transitionTo('N002', 'COMPLETED', `identity resolved at step ${attempt.step} (confidence ${confidence})`);
        return;
      }
      lastError = `identity confidence ${confidence} below threshold ${threshold} at step ${attempt.step}`;
    }
    if (!candidates.length && lastError && lastError.includes('failed') && steps.length <= 1) {
      this.transitionTo('N002', 'FAILED', lastError);
      this.failRun(`N002 identity resolution failed: ${lastError}`);
      return;
    }
    this.outputs.N002 = { candidates, attempted_steps: attempted, threshold };
    this.transitionTo('N002', 'WAITING_FOR_APPROVAL', 'identity confidence below threshold; manual confirmation required');
    this.paused = true;
    this.pausedNode = 'N002';
    this.status = 'PENDING_IDENTITY';
    this.log.push(`Run PAUSED: pending_identity at N002 (candidates: ${candidates.length}, attempted: ${attempted.join(', ')}).`);
  }

  stepPlanning() {
    this.beginNode('N003');
    const disabled = this.opts.disabled_branches ?? [];
    const planned = [];
    for (const branch of BRANCH_NODES) {
      if (disabled.includes(branch)) continue;
      if (branch === 'N013') {
        if (planned.includes('N011')) planned.push(branch);
        continue;
      }
      const sid = sourceId(branch);
      if (sid && this.adapters[sid]) planned.push(branch);
    }
    this.plan = { branches: planned, cost_mode: this.opts.cost_mode ?? 'FREE-FIRST', identity: this.identity?.business_name ?? null };
    this.outputs.N003 = this.plan;
    this.transitionTo('N003', 'COMPLETED', `planned ${planned.length} branches`);
  }

  stepDomainDiscovery() {
    this.beginNode('N006');
    const steps = {
      user_domain: this.input.website ?? null,
      search_result: this.identity?.official_domain ?? this.identity?.website ?? null,
      directory: this.identity?.directory_website ?? this.identity?.place_website ?? null,
    };
    for (const [step, value] of Object.entries(steps)) {
      const domain = normalizeDomain(String(value ?? ''));
      if (domain) {
        this.domain = domain;
        this.domainStep = step;
        this.outputs.N006 = { domain, discovery_step: step };
        this.transitionTo('N006', 'COMPLETED', `domain ${domain} via ${step}`);
        return;
      }
    }
    this.domain = null;
    this.domainStep = 'manual';
    this.outputs.N006 = { domain: null, discovery_step: 'manual', note: 'No domain found; manual confirmation needed. Website branch will be skipped and the run marked partial.' };
    this.transitionTo('N006', 'SKIPPED', 'no domain found in any discovery step');
    this.log.push('N006 domain discovery: no domain; website branch skipped (manual step outstanding).');
  }

  // -- branch steps -------------------------------------------------------
  stepBranch(nodeId) {
    this.beginNode(nodeId);
    if (!(this.plan.branches ?? []).includes(nodeId)) {
      this.cleanSkipNode(nodeId, 'not planned (no adapter configured or branch disabled)');
      return;
    }
    if (nodeId === 'N007' && this.states.N006 !== 'COMPLETED') {
      this.skipNode(nodeId, 'requires completed N006 domain discovery');
      return;
    }
    if (nodeId === 'N008' && this.states.N007 !== 'COMPLETED') {
      this.skipNode(nodeId, 'requires completed N007 crawl');
      return;
    }
    if (nodeId === 'N013') { this.stepCompetitorDiscovery(); return; }
    const sid = sourceId(nodeId);
    if (!sid || !this.adapters[sid]) { this.cleanSkipNode(nodeId, 'no adapter configured'); return; }
    const call = this.invokeAdapter(sid, nodeId);
    if (call.response && ['ok', 'partial'].includes(call.response.status)) {
      this.completeBranch(nodeId, call.response, null);
      return;
    }
    if (call.response && call.response.status === 'skipped') {
      // Contract update (sibling adapter agent): 'skipped' is a clean
      // non-failure -- the branch contributes nothing, the run
      // continues, it is NOT a failure and NOT missing data.
      this.cleanSkipped.push(nodeId);
      this.cleanSkipNode(nodeId, 'source skipped: not needed for this run');
      return;
    }
    const error = call.error ?? (call.response?.errors ?? ['source failed']).join('; ');
    const errorClass = classifyError(error, (call.response?.status ?? null) === 'needs_key' ? 'recoverable' : null);
    this.handleBranchFailure(nodeId, error, errorClass);
  }

  stepCompetitorDiscovery() {
    const serp = this.branchResults.N011 ?? null;
    const candidates = serp?.data?.competitors ?? [];
    if (!Array.isArray(candidates) || !candidates.length) {
      this.skipNode('N013', 'no competitor candidates in N011 SERP output');
      return;
    }
    const classified = [];
    for (const c of candidates) {
      if (!c || typeof c !== 'object' || !c.name) continue;
      const overlap = Number(c.service_overlap ?? 0);
      classified.push({
        ...c,
        competitor_type: overlap >= 0.5 ? 'direct' : 'indirect',
        competitor_confidence: Number(c.confidence ?? c.competitor_confidence ?? 0.5),
        evidence: c.discovery_source ?? 'serp_research',
      });
    }
    if (!classified.length) { this.skipNode('N013', 'no classifiable competitor candidates'); return; }
    this.outputs.N013 = { competitors: classified };
    this.transitionTo('N013', 'COMPLETED', `${classified.length} competitor candidate(s) classified with evidence + confidence`);
  }

  completeBranch(nodeId, response, fallbackInfo) {
    this.branchResults[nodeId] = response;
    this.outputs[nodeId] = {
      source_id: response.source_id, status: response.status, quota_used: response.quota_used ?? 0,
      fallback_from: fallbackInfo?.fallback_node_id ?? null,
      fallback_chain: fallbackInfo?.chain ?? null,
      meaning_guard: fallbackInfo?.meaning_guard ?? null,
    };
    this.transitionTo(nodeId, 'COMPLETED', fallbackInfo ? `completed via fallback ${fallbackInfo.fallback_node_id}` : 'output received');
  }

  skipNode(nodeId, reason) {
    this.recordEvent('stage_skipped', nodeId, 'RUNNING', 'PENDING');
    this.states[nodeId] = 'PENDING';
    this.transitionTo(nodeId, 'SKIPPED', reason);
    this.failures[nodeId] = { error: reason, error_class: 'skipped', route: 'skip' };
  }

  /**
   * Clean skip: the branch is not part of this run (not planned, no
   * adapter, or the adapter cleanly returned 'skipped'). Unlike
   * skipNode() it records NOTHING in failures: a clean skip is not a
   * failure and not missing data.
   */
  cleanSkipNode(nodeId, reason) {
    this.recordEvent('stage_skipped', nodeId, 'RUNNING', 'PENDING');
    this.states[nodeId] = 'PENDING';
    this.transitionTo(nodeId, 'SKIPPED', reason);
    this.log.push(`${nodeId} cleanly skipped (${reason}); not a failure and not missing data.`);
  }

  handleBranchFailure(nodeId, error, errorClass) {
    this.runErrorPathNode('N025', { error_class: errorClass, failed_node: nodeId });
    this.failures[nodeId] = { error, error_class: errorClass };
    const visited = [nodeId];
    let current = nodeId;
    let currentClass = errorClass;
    const chain = [];
    for (;;) {
      const decision = decideFallback(current, currentClass);
      if (decision.route !== 'fallback' || !decision.fallback_node_id) {
        this.failures[nodeId].route = decision.route;
        this.failures[nodeId].reason = decision.reason;
        break;
      }
      const fallbackNode = decision.fallback_node_id;
      if (visited.includes(fallbackNode)) {
        this.failures[nodeId].route = 'skip';
        this.failures[nodeId].reason = `Fallback chain loops back to ${fallbackNode}; stopping.`;
        break;
      }
      visited.push(fallbackNode);
      chain.push(fallbackNode);
      this.runErrorPathNode('N026', { error_class: currentClass, failed_node: current, fallback_node: fallbackNode });
      const fallbackSource = decision.fallback_source_id;
      if (!fallbackSource || !this.adapters[fallbackSource]) {
        this.failures[nodeId].route = 'skip';
        this.failures[nodeId].reason = `Fallback ${fallbackNode} has no configured adapter.`;
        break;
      }
      const guard = guardFallbackMeaning(current, fallbackNode);
      const call = this.invokeAdapter(fallbackSource, fallbackNode);
      if (call.response && call.response.status === 'skipped') {
        // The fallback cleanly declined: the branch contributes
        // nothing, but that is not a failure either.
        this.cleanSkipped.push(nodeId);
        this.cleanSkipNode(nodeId, `fallback ${fallbackNode} skipped; no data needed from this branch`);
        return;
      }
      if (call.response && ['ok', 'partial'].includes(call.response.status)) {
        const response = { ...call.response };
        if (guard.downgraded_fields.length) response.meaning_guard = guard;
        this.completeBranch(nodeId, response, { fallback_node_id: fallbackNode, chain, meaning_guard: guard.downgraded_fields.length ? guard : null });
        this.log.push(`${nodeId} recovered via fallback chain: ${chain.join(' -> ')}.`);
        return;
      }
      const nextError = call.error ?? (call.response?.errors ?? ['fallback source failed']).join('; ');
      currentClass = classifyError(nextError, (call.response?.status ?? null) === 'needs_key' ? 'recoverable' : null);
      current = fallbackNode;
      if (currentClass === 'fatal') {
        this.failures[nodeId].route = 'skip';
        this.failures[nodeId].reason = `Fallback ${fallbackNode} failed fatally.`;
        break;
      }
    }
    if (['N009', 'N010', 'N011'].includes(nodeId)) {
      this.outputs[nodeId] = { search_intelligence_status: 'unavailable', note: 'Search-intelligence chain exhausted; no metrics estimated.' };
    }
    this.skipNode(nodeId, this.failures[nodeId].reason ?? `source failed (${errorClass}); branch skipped`);
    if (nodeId === 'N007') this.log.push('N007 website crawl failed; run continues as partial with the website branch marked missing.');
  }

  runErrorPathNode(nodeId, output) {
    if (this.states[nodeId] === 'PENDING') {
      this.transitionTo(nodeId, 'READY');
      this.transitionTo(nodeId, 'RUNNING');
      this.outputs[nodeId] = output;
      this.transitionTo(nodeId, 'COMPLETED', 'error path step done');
      return;
    }
    this.recordEvent('failure_classified', nodeId, this.states[nodeId] ?? null, this.states[nodeId] ?? null);
    this.log.push(`${nodeId} already completed; failure recorded as an event.`);
  }

  invokeAdapter(sourceId, nodeId) {
    const fn = this.adapters[sourceId];
    if (typeof fn !== 'function') return { response: null, error: `No adapter configured for source '${sourceId}'.` };
    this.attempts[nodeId] = (this.attempts[nodeId] ?? 0) + 1;
    let response;
    try {
      response = fn({ input: this.input, identity: this.identity, domain: this.domain, node_id: nodeId, source_id: sourceId, run_id: this.runId });
    } catch (err) {
      return { response: null, error: err?.message ?? String(err) };
    }
    if (!response || typeof response !== 'object') return { response: null, error: `Adapter '${sourceId}' returned a non-array response.` };
    const errors = validateAdapterResponse(response);
    if (errors.length) return { response: null, error: `Malformed adapter response: ${errors.join('; ')}` };
    return { response, error: null };
  }

  // -- pipeline steps N017-N024 -------------------------------------------
  stepNormalize() {
    this.beginNode('N017');
    const successful = Object.values(this.branchResults).filter((r) => ['ok', 'partial'].includes(r.status ?? ''));
    if (!this.identity || !successful.length) {
      this.transitionTo('N017', 'FAILED', 'merge requires identity plus at least one successful source branch');
      this.failRun('N017 merge failed: identity plus at least one successful source branch is required.');
      return;
    }
    const normalized = normalizeEntities(this.branchResults);
    this.outputs.N017 = { entities: normalized.entities, errors: normalized.errors, branches_merged: successful.length };
    for (const e of normalized.errors) this.log.push(`N017 normalization warning: ${e}`);
    this.transitionTo('N017', 'COMPLETED', `${normalized.entities.length} entities from ${successful.length} branch(es)`);
  }

  stepResolve() {
    this.beginNode('N018');
    const resolved = resolveEntities(this.outputs.N017?.entities ?? []);
    this.outputs.N018 = resolved;
    this.transitionTo('N018', 'COMPLETED', `${resolved.merges} entit(ies) merged on deterministic signals`);
  }

  stepDedup() {
    this.beginNode('N019');
    const deduped = dedupFacts(this.outputs.N018?.entities ?? []);
    this.outputs.N019 = deduped;
    this.transitionTo('N019', 'COMPLETED', `${deduped.duplicates_removed} duplicate fact(s) removed (counted once)`);
  }

  stepQuality() {
    this.beginNode('N020');
    const checked = validateQuality(this.outputs.N019?.entities ?? []);
    this.outputs.N020 = checked;
    if (!checked.valid) this.log.push(`N020 quality: ${checked.rejected.length} fact(s) rejected: ${checked.issues.join('; ')}`);
    this.transitionTo('N020', 'COMPLETED', checked.valid ? 'all facts pass quality' : `${checked.rejected.length} fact(s) rejected`);
  }

  stepEvidence() {
    this.beginNode('N021');
    const evidence = generateEvidence(this.outputs.N020?.entities ?? []);
    this.outputs.N021 = { evidence };
    this.transitionTo('N021', 'COMPLETED', `${evidence.length} evidence record(s)`);
  }

  stepVerify() {
    this.beginNode('N022');
    const verification = verifySources(this.outputs.N020?.entities ?? [], this.outputs.N021?.evidence ?? []);
    this.verification = verification;
    this.outputs.N022 = { verified: verification.verified.length, unverified: verification.unverified.length, conflicts: verification.conflicts.length };
    this.transitionTo('N022', 'COMPLETED', `${verification.verified.length} verified, ${verification.unverified.length} unverified, ${verification.conflicts.length} conflict(s)`);
  }

  stepPersist() {
    this.beginNode('N023');
    const persistence = persist(
      this.outputs.N020?.entities ?? [],
      this.outputs.N021?.evidence ?? [],
      this.verification ?? { results: [] },
      {
        run_id: this.runId,
        tenant_id: this.opts.tenant_id ?? this.input.tenant_id ?? 'default',
        business_id: this.identity?.business_id ?? this.identity?.business_name ?? 'unknown',
        identity: this.identity,
        branch_results: this.branchResults,
      },
    );
    this.persistence = persistence;
    this.outputs.N023 = {
      relationships: persistence.relationships.length,
      relationship_errors: persistence.relationship_errors,
      schema_records: Object.fromEntries(Object.entries(persistence.schema_records).map(([k, v]) => [k, v.length])),
    };
    this.transitionTo('N023', 'COMPLETED', `${persistence.relationships.length} knowledge relationship(s) persisted`);
  }

  stepCompleteness() {
    this.beginNode('N024');
    const branchStates = {};
    for (const branch of BRANCH_NODES) branchStates[branch] = this.states[branch] ?? 'PENDING';
    const websiteMissing = this.states.N007 !== 'COMPLETED' && !this.cleanSkipped.includes('N007');
    const report = completeness(this.outputs.N020?.entities ?? [], branchStates, this.identity, websiteMissing, this.plan.branches ?? [], this.cleanSkipped);
    this.completeness = report;
    this.outputs.N024 = report;
    this.transitionTo('N024', 'COMPLETED', report.complete ? 'complete' : `partial (missing: ${report.missing_mandatory.join(', ')})`);
  }

  // -- state machine plumbing (every change persists the run) --------------
  beginNode(nodeId) {
    if (this.states[nodeId] === 'PENDING') this.transitionTo(nodeId, 'READY');
    this.transitionTo(nodeId, 'RUNNING');
  }

  transitionTo(nodeId, to, reason = null) {
    const from = this.states[nodeId];
    this.states[nodeId] = transition(from, to); // Throws on undeclared transitions.
    const at = new Date().toISOString();
    this.outbox.push({ event: 'node_state_changed', node_id: nodeId, from, to, at });
    this.log.push(`${nodeId} ${from} -> ${to}${reason ? ` (${reason})` : ''}.`);
    // Spec 23.16: persist after EVERY node transition so an
    // interruption never loses completed work.
    this.persistRun();
  }

  recordEvent(event, nodeId, from, to) {
    const at = new Date().toISOString();
    this.outbox.push({ event, node_id: nodeId, from, to, at });
    this.log.push(`${event}: ${nodeId} ${from} -> ${to}.`);
  }

  failRun(error) {
    this.status = 'FAILED';
    this.error = error;
    this.log.push(`${error} Partial artifacts kept.`);
    this.persistRun();
  }

  persistRun() {
    const data = this.result();
    data.input = this.input;
    data.snapshot = this.snapshot();
    this.store.write(this.runId, data);
  }
}
