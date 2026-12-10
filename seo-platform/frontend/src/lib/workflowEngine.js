// Workflow engine + six graphs for the AI Report Intelligence Engine.
//
// JS mirror of backend/app/Support/{WorkflowEngine,StateMachine,
// KnowledgeGraph,EvidenceGraph,RootCauseGraph,RecommendationGraph}.php.
// Same semantics, same registry. The registry below is a snapshot of
// backend/resources/data/intelligence-graph.json (copied from
// Report_Intelligence_Graph.html); test-workflow.mjs asserts it stays
// identical to that JSON file.
//
// Deterministic: no LLM, no network, no API key. Pipeline stages are NOT
// here — the caller supplies a stageRunner fn(nodeId, ctx) returning
// {status: 'completed'|'failed'|'skipped', output, evidence, claims, log,
//  error, error_class, min_confidence, pass, flagged_claims,
//  verification_status, repair_target}. The engine works with a stub
// runner too. See the PHP WorkflowEngine docblock for the full semantics
// (merge join, feedback limits, error classes, QA gate, approval gate,
// publishing only verified claims, outbox events as data).

export const INTELLIGENCE_GRAPH = {
  "meta": {
    "name": "AI Report Intelligence Engine — intelligence graph",
    "version": "1.1.0",
    "source": "Report_Intelligence_Graph.html (Johna, 2026-11-29)",
    "notes": [
      "N004 fans out through PARALLEL edges E004, E005, E011, so research, crawl and competitor branches run at the same time.",
      "N005, N010 and N011 are optional. N012 is a MERGE node: it requires N008 and N009 and takes optional inputs only until a 600s soft deadline, so a slow branch never blocks the run.",
      "E006 is a DEPENDENCY edge: website discovery needs confirmed domains, but no data is mapped through it.",
      "E033 (REFERENCE) carries evidence ids to the report manifest; it passes no control.",
      "E027 is conditional. N027 Human approval with E034/E035 covers reports that pass QA but still hold flagged or low confidence claims.",
      "N028 Retry scheduler with E036/E037 covers transient errors; N026 keeps the recoverable ones. Fatal errors end the run as FAILED with partial artifacts kept.",
      "Both loops (E031 max 2, E037 max 3) are declared FEEDBACK edges with limits. Any other cycle is rejected at registration.",
      "Cancellation: valid from every non-terminal state. The HTML checker script additionally excludes FAILED from its generic-cancel check, but the spec text (\"Cancellation is valid from every non terminal state\") and the task contract treat FAILED as non-terminal, so FAILED -> CANCELLED is valid here.",
      "Feedback re-run of a previously COMPLETED node (E031 targets N021, which completed before N022 failed) is an engine-internal loop step recorded as COMPLETED -> RETRYING -> READY; the HTML simulation does the same (N021 RETRYING, attempt 2 of 2). The declared state machine has no COMPLETED -> RETRYING transition, so the engine logs this as a feedback_rerun event, not a plain state-machine transition.",
      "Outbox: every node state change is recorded in the run log and in an outbox event list {event, node_id, from, to, at} kept as data on the run result. A real queue table is out of scope for this step."
    ]
  },
  "nodes": [
    {
      "id": "N001",
      "name": "Business input",
      "node_type": "INPUT",
      "execution_type": "api.request",
      "retry_policy": "0",
      "timeout": "5s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Receives business name, URLs, location, configuration and user instructions.",
      "input_schema": "AnalysisRequest",
      "output_schema": "BusinessInput",
      "version": "1.0.0"
    },
    {
      "id": "N002",
      "name": "Business identity resolution",
      "node_type": "AI",
      "execution_type": "llm.structured_output",
      "retry_policy": "3 attempts, exponential 2s to 30s",
      "timeout": "120s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Resolves the exact business entity and separates it from similar names.",
      "input_schema": "BusinessInput",
      "output_schema": "BusinessIdentity {business_id, names[], confidence}",
      "version": "1.0.0"
    },
    {
      "id": "N003",
      "name": "Domain discovery",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "retry_policy": "2 attempts, linear 5s",
      "timeout": "60s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "DNS, WHOIS and redirect checks to confirm owned domains.",
      "input_schema": "BusinessIdentity",
      "output_schema": "Domain[]",
      "version": "1.0.0"
    },
    {
      "id": "N004",
      "name": "Research planner",
      "node_type": "AI",
      "execution_type": "llm.structured_output",
      "retry_policy": "3 attempts, exponential 2s to 30s",
      "timeout": "120s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Builds the research plan and fans out the independent branches.",
      "input_schema": "BusinessIdentity",
      "output_schema": "ResearchPlan {branches[]}",
      "version": "1.0.0"
    },
    {
      "id": "N005",
      "name": "Company research",
      "node_type": "AI",
      "execution_type": "llm.structured_output",
      "retry_policy": "3 attempts, exponential 2s to 30s",
      "timeout": "120s",
      "optional": true,
      "added_in_version_1_1_0": false,
      "description": "Collects external facts about the business from public sources. Optional branch.",
      "input_schema": "ResearchPlan",
      "output_schema": "BusinessFact[] + ResearchSource[]",
      "version": "1.0.0"
    },
    {
      "id": "N006",
      "name": "Website discovery",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "retry_policy": "2 attempts, linear 5s",
      "timeout": "60s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Finds sitemaps, canonical host and the page inventory.",
      "input_schema": "Domain[] + ResearchPlan",
      "output_schema": "SiteInventory",
      "version": "1.0.0"
    },
    {
      "id": "N007",
      "name": "Website crawler",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "retry_policy": "2 attempts, linear 5s",
      "timeout": "900s per crawl",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Crawls pages through the existing Website Analysis Tool.",
      "input_schema": "SiteInventory",
      "output_schema": "CrawlResult {pages[], status_codes, html_refs}",
      "version": "1.0.0"
    },
    {
      "id": "N008",
      "name": "Technical SEO analysis",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "retry_policy": "2 attempts, linear 5s",
      "timeout": "60s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Rule based checks: indexability, titles, canonicals, speed, schema presence.",
      "input_schema": "CrawlResult",
      "output_schema": "TechFinding[]",
      "version": "1.0.0"
    },
    {
      "id": "N009",
      "name": "Content analysis",
      "node_type": "AI",
      "execution_type": "llm.structured_output",
      "retry_policy": "3 attempts, exponential 2s to 30s",
      "timeout": "120s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Topic coverage, search intent match and service page quality.",
      "input_schema": "CrawlResult",
      "output_schema": "ContentFinding[]",
      "version": "1.0.0"
    },
    {
      "id": "N010",
      "name": "Competitor discovery",
      "node_type": "AI",
      "execution_type": "llm.structured_output",
      "retry_policy": "3 attempts, exponential 2s to 30s",
      "timeout": "120s",
      "optional": true,
      "added_in_version_1_1_0": false,
      "description": "Finds likely competitors from search results and location. Optional branch.",
      "input_schema": "ResearchPlan",
      "output_schema": "Competitor[]",
      "version": "1.0.0"
    },
    {
      "id": "N011",
      "name": "Competitor analysis",
      "node_type": "AI",
      "execution_type": "llm.structured_output",
      "retry_policy": "3 attempts, exponential 2s to 30s",
      "timeout": "120s",
      "optional": true,
      "added_in_version_1_1_0": false,
      "description": "Compares competitors on content, keywords and authority. Optional branch.",
      "input_schema": "Competitor[]",
      "output_schema": "CompetitorInsight[]",
      "version": "1.0.0"
    },
    {
      "id": "N012",
      "name": "Data normalization",
      "node_type": "MERGE",
      "execution_type": "barrier.join",
      "retry_policy": "0",
      "timeout": "600s soft deadline for optional inputs",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Join node. Waits for required N008 and N009. Takes N005 and N011 if they finish before the soft deadline.",
      "input_schema": "TechFinding[] + ContentFinding[] + optional inputs",
      "output_schema": "NormalizedDataset",
      "version": "1.0.0"
    },
    {
      "id": "N013",
      "name": "Evidence extraction",
      "node_type": "AI",
      "execution_type": "llm.structured_output",
      "retry_policy": "3 attempts, exponential 2s to 30s",
      "timeout": "120s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Extracts claim and evidence pairs, each with a source URL.",
      "input_schema": "NormalizedDataset",
      "output_schema": "Claim[] + Evidence[]",
      "version": "1.0.0"
    },
    {
      "id": "N014",
      "name": "Evidence verification",
      "node_type": "VALIDATION",
      "execution_type": "deterministic.rules",
      "retry_policy": "0",
      "timeout": "30s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Cross checks evidence, detects conflicts, sets verification_status and confidence.",
      "input_schema": "Claim[] + Evidence[]",
      "output_schema": "VerifiedEvidence[]",
      "version": "1.0.0"
    },
    {
      "id": "N015",
      "name": "Evidence storage",
      "node_type": "DATA",
      "execution_type": "db.transaction",
      "retry_policy": "5 attempts, exponential 1s to 16s",
      "timeout": "10s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Persists the evidence graph with provenance.",
      "input_schema": "VerifiedEvidence[]",
      "output_schema": "evidence_ids[]",
      "version": "1.0.0"
    },
    {
      "id": "N016",
      "name": "Intelligence analysis",
      "node_type": "AI",
      "execution_type": "llm.structured_output",
      "retry_policy": "3 attempts, exponential 2s to 30s",
      "timeout": "120s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Turns verified evidence into findings.",
      "input_schema": "evidence_ids[]",
      "output_schema": "Finding[]",
      "version": "1.0.0"
    },
    {
      "id": "N017",
      "name": "Root cause analysis",
      "node_type": "AI",
      "execution_type": "llm.structured_output",
      "retry_policy": "3 attempts, exponential 2s to 30s",
      "timeout": "120s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Traverses the root cause graph; marks causes confirmed or inferred.",
      "input_schema": "Finding[]",
      "output_schema": "RootCause[]",
      "version": "1.0.0"
    },
    {
      "id": "N018",
      "name": "Recommendation generation",
      "node_type": "AI",
      "execution_type": "llm.structured_output",
      "retry_policy": "3 attempts, exponential 2s to 30s",
      "timeout": "120s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Creates recommendations, each linked to findings and evidence.",
      "input_schema": "Finding[] + RootCause[]",
      "output_schema": "Recommendation[]",
      "version": "1.0.0"
    },
    {
      "id": "N019",
      "name": "Priority scoring",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "retry_policy": "2 attempts, linear 5s",
      "timeout": "60s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Deterministic score from impact, urgency, confidence, effort and dependencies.",
      "input_schema": "Recommendation[]",
      "output_schema": "RankedRecommendation[]",
      "version": "1.0.0"
    },
    {
      "id": "N020",
      "name": "Report data composition",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "retry_policy": "2 attempts, linear 5s",
      "timeout": "60s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Builds the report manifest: sections, chart datasets, evidence references.",
      "input_schema": "RankedRecommendation[] + evidence_ids[]",
      "output_schema": "ReportManifest",
      "version": "1.0.0"
    },
    {
      "id": "N021",
      "name": "Design engine adapter",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "retry_policy": "2 attempts, linear 5s",
      "timeout": "60s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Validates the manifest, maps sections to existing PDF Design Engine components, picks approved template, applies brand.",
      "input_schema": "ReportManifest",
      "output_schema": "DesignJob",
      "version": "1.0.0"
    },
    {
      "id": "N022",
      "name": "PDF rendering",
      "node_type": "PROCESSING",
      "execution_type": "deterministic.worker",
      "retry_policy": "2 attempts, linear 5s",
      "timeout": "180s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Calls the existing Paperform Document Studio engine. Not rebuilt.",
      "input_schema": "DesignJob",
      "output_schema": "artifact_id",
      "version": "1.0.0"
    },
    {
      "id": "N023",
      "name": "Report quality assurance",
      "node_type": "VALIDATION",
      "execution_type": "deterministic.rules",
      "retry_policy": "0",
      "timeout": "30s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Checks layout, missing sections, chart data and unsupported claims.",
      "input_schema": "artifact_id + ReportManifest",
      "output_schema": "QAResult {pass, issues[], min_confidence}",
      "version": "1.0.0"
    },
    {
      "id": "N027",
      "name": "Human approval",
      "node_type": "HUMAN_APPROVAL",
      "execution_type": "approval.wait",
      "retry_policy": "0",
      "timeout": "72h, then CANCELLED",
      "optional": false,
      "added_in_version_1_1_0": true,
      "description": "Pauses when QA passes but flagged claims or low confidence remain.",
      "input_schema": "QAResult",
      "output_schema": "ApprovalDecision",
      "version": "1.1.0"
    },
    {
      "id": "N024",
      "name": "Report publishing",
      "node_type": "OUTPUT",
      "execution_type": "publisher",
      "retry_policy": "3 attempts, exponential",
      "timeout": "60s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Publishes PDF and JSON. Only verified claims are labelled verified.",
      "input_schema": "artifact_id",
      "output_schema": "PublishedReport",
      "version": "1.0.0"
    },
    {
      "id": "N028",
      "name": "Retry scheduler",
      "node_type": "RETRY",
      "execution_type": "scheduler.delay",
      "retry_policy": "0",
      "timeout": "backoff window",
      "optional": false,
      "added_in_version_1_1_0": true,
      "description": "Schedules a backoff retry of only the failed node (shown for N014).",
      "input_schema": "ErrorClass",
      "output_schema": "RetryTicket",
      "version": "1.1.0"
    },
    {
      "id": "N025",
      "name": "Error classification",
      "node_type": "ERROR",
      "execution_type": "classifier.rules",
      "retry_policy": "0",
      "timeout": "5s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Classifies a failure as transient, recoverable or fatal. Fatal ends the run as FAILED with partial artifacts kept.",
      "input_schema": "NodeFailure",
      "output_schema": "ErrorClass",
      "version": "1.0.0"
    },
    {
      "id": "N026",
      "name": "Targeted recovery",
      "node_type": "DECISION",
      "execution_type": "rules.router",
      "retry_policy": "0",
      "timeout": "5s",
      "optional": false,
      "added_in_version_1_1_0": false,
      "description": "Picks the smallest repair: re-map a section, drop an optional chart, re-render.",
      "input_schema": "ErrorClass or QAResult",
      "output_schema": "RepairPlan",
      "version": "1.0.0"
    }
  ],
  "edges": [
    {
      "id": "E001",
      "source": "N001",
      "target": "N002",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E002",
      "source": "N002",
      "target": "N003",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E003",
      "source": "N002",
      "target": "N004",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E004",
      "source": "N004",
      "target": "N005",
      "edge_type": "PARALLEL",
      "condition": "plan includes company research",
      "execution_rule": "fan_out"
    },
    {
      "id": "E005",
      "source": "N004",
      "target": "N006",
      "edge_type": "PARALLEL",
      "condition": "source COMPLETED",
      "execution_rule": "fan_out"
    },
    {
      "id": "E006",
      "source": "N003",
      "target": "N006",
      "edge_type": "DEPENDENCY",
      "condition": "domains confirmed",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E007",
      "source": "N006",
      "target": "N007",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E008",
      "source": "N005",
      "target": "N012",
      "edge_type": "MERGE",
      "condition": "optional input",
      "execution_rule": "join"
    },
    {
      "id": "E009",
      "source": "N007",
      "target": "N008",
      "edge_type": "PARALLEL",
      "condition": "source COMPLETED",
      "execution_rule": "fan_out"
    },
    {
      "id": "E010",
      "source": "N007",
      "target": "N009",
      "edge_type": "PARALLEL",
      "condition": "source COMPLETED",
      "execution_rule": "fan_out"
    },
    {
      "id": "E011",
      "source": "N004",
      "target": "N010",
      "edge_type": "PARALLEL",
      "condition": "plan includes competitors",
      "execution_rule": "fan_out"
    },
    {
      "id": "E012",
      "source": "N010",
      "target": "N011",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E013",
      "source": "N008",
      "target": "N012",
      "edge_type": "MERGE",
      "condition": "required input",
      "execution_rule": "join"
    },
    {
      "id": "E014",
      "source": "N009",
      "target": "N012",
      "edge_type": "MERGE",
      "condition": "required input",
      "execution_rule": "join"
    },
    {
      "id": "E015",
      "source": "N011",
      "target": "N012",
      "edge_type": "MERGE",
      "condition": "optional input",
      "execution_rule": "join"
    },
    {
      "id": "E016",
      "source": "N012",
      "target": "N013",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E017",
      "source": "N013",
      "target": "N014",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E018",
      "source": "N014",
      "target": "N015",
      "edge_type": "DATA",
      "condition": "verification_status = verified or partial",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E019",
      "source": "N015",
      "target": "N016",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E020",
      "source": "N016",
      "target": "N017",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E021",
      "source": "N017",
      "target": "N018",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E022",
      "source": "N018",
      "target": "N019",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E023",
      "source": "N019",
      "target": "N020",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E024",
      "source": "N020",
      "target": "N021",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E025",
      "source": "N021",
      "target": "N022",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E026",
      "source": "N022",
      "target": "N023",
      "edge_type": "DATA",
      "condition": "source COMPLETED",
      "execution_rule": "on_source_completed"
    },
    {
      "id": "E027",
      "source": "N023",
      "target": "N024",
      "edge_type": "CONDITIONAL",
      "condition": "QA pass and min_confidence ≥ 0.8",
      "execution_rule": "on_condition_true"
    },
    {
      "id": "E028",
      "source": "N014",
      "target": "N025",
      "edge_type": "ERROR",
      "condition": "verification failed",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "E029",
      "source": "N022",
      "target": "N025",
      "edge_type": "ERROR",
      "condition": "rendering failed",
      "execution_rule": "on_source_failed"
    },
    {
      "id": "E030",
      "source": "N023",
      "target": "N026",
      "edge_type": "CONDITIONAL",
      "condition": "QA failed",
      "execution_rule": "on_condition_true"
    },
    {
      "id": "E031",
      "source": "N026",
      "target": "N021",
      "edge_type": "FEEDBACK",
      "condition": "repair plan targets rendering; max 2 attempts",
      "execution_rule": "loop_with_limit"
    },
    {
      "id": "E032",
      "source": "N025",
      "target": "N026",
      "edge_type": "CONDITIONAL",
      "condition": "error class = recoverable",
      "execution_rule": "on_condition_true"
    },
    {
      "id": "E033",
      "source": "N015",
      "target": "N020",
      "edge_type": "REFERENCE",
      "condition": "evidence ids for report citations",
      "execution_rule": "none (no control)"
    },
    {
      "id": "E034",
      "source": "N023",
      "target": "N027",
      "edge_type": "CONDITIONAL",
      "condition": "QA pass but flagged claims or min_confidence < 0.8",
      "execution_rule": "on_condition_true"
    },
    {
      "id": "E035",
      "source": "N027",
      "target": "N024",
      "edge_type": "APPROVAL",
      "condition": "approved by authorised operator",
      "execution_rule": "on_approval"
    },
    {
      "id": "E036",
      "source": "N025",
      "target": "N028",
      "edge_type": "CONDITIONAL",
      "condition": "error class = transient",
      "execution_rule": "on_condition_true"
    },
    {
      "id": "E037",
      "source": "N028",
      "target": "N014",
      "edge_type": "FEEDBACK",
      "condition": "retry failed node; max 3 attempts",
      "execution_rule": "loop_with_limit"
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
  "knowledge_graph": {
    "entities": [
      {
        "type": "Business",
        "group": "Identity",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Brand",
        "group": "Identity",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Industry",
        "group": "Market",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Location",
        "group": "Market",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "SocialProfile",
        "group": "Identity",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Competitor",
        "group": "Market",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Domain",
        "group": "Identity",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Website",
        "group": "Identity",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "WebsitePage",
        "group": "Identity",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Keyword",
        "group": "Market",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "SearchIntent",
        "group": "Market",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Service",
        "group": "Market",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Product",
        "group": "Market",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "BusinessFact",
        "group": "Research",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "ResearchSource",
        "group": "Research",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Evidence",
        "group": "Research",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Finding",
        "group": "Intelligence",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "RootCause",
        "group": "Intelligence",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Recommendation",
        "group": "Intelligence",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      },
      {
        "type": "Report",
        "group": "Intelligence",
        "key_fields": [
          "id",
          "tenant_id",
          "business_id",
          "created_at",
          "updated_at"
        ]
      }
    ],
    "relationships": [
      {
        "source": "Business",
        "target": "Domain",
        "relationship": "BUSINESS_OWNS_DOMAIN",
        "label": "owns",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Domain",
        "target": "Website",
        "relationship": "DOMAIN_POINTS_TO_WEBSITE",
        "label": "points to",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Website",
        "target": "WebsitePage",
        "relationship": "WEBSITE_CONTAINS_PAGE",
        "label": "contains",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Business",
        "target": "Service",
        "relationship": "BUSINESS_OFFERS_SERVICE",
        "label": "offers",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Business",
        "target": "Location",
        "relationship": "BUSINESS_SERVES_LOCATION",
        "label": "serves",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Business",
        "target": "Industry",
        "relationship": "BUSINESS_OPERATES_IN_INDUSTRY",
        "label": "operates in",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Business",
        "target": "SocialProfile",
        "relationship": "BUSINESS_HAS_SOCIAL_PROFILE",
        "label": "has profile",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Business",
        "target": "Competitor",
        "relationship": "BUSINESS_COMPETES_WITH",
        "label": "competes with",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "WebsitePage",
        "target": "Keyword",
        "relationship": "PAGE_TARGETS_KEYWORD",
        "label": "targets",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "WebsitePage",
        "target": "SearchIntent",
        "relationship": "PAGE_MATCHES_SEARCH_INTENT",
        "label": "matches",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "WebsitePage",
        "target": "Service",
        "relationship": "PAGE_DESCRIBES_SERVICE",
        "label": "describes",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "ResearchSource",
        "target": "BusinessFact",
        "relationship": "SOURCE_SUPPORTS_FACT",
        "label": "supports",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Evidence",
        "target": "Finding",
        "relationship": "EVIDENCE_SUPPORTS_FINDING",
        "label": "supports",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Finding",
        "target": "WebsitePage",
        "relationship": "FINDING_AFFECTS_PAGE",
        "label": "affects",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Finding",
        "target": "RootCause",
        "relationship": "FINDING_HAS_ROOT_CAUSE",
        "label": "has cause",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "RootCause",
        "target": "Finding",
        "relationship": "ROOT_CAUSE_EXPLAINS_FINDING",
        "label": "explains",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Recommendation",
        "target": "Finding",
        "relationship": "RECOMMENDATION_RESOLVES_FINDING",
        "label": "resolves",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Recommendation",
        "target": "Recommendation",
        "relationship": "RECOMMENDATION_DEPENDS_ON",
        "label": "depends on",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Report",
        "target": "Finding",
        "relationship": "REPORT_CONTAINS_FINDING",
        "label": "contains",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Report",
        "target": "Recommendation",
        "relationship": "REPORT_CONTAINS_RECOMMENDATION",
        "label": "contains",
        "added_in_refinement": false,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Business",
        "target": "Brand",
        "relationship": "BUSINESS_HAS_BRAND",
        "label": "has brand",
        "added_in_refinement": true,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Business",
        "target": "Product",
        "relationship": "BUSINESS_SELLS_PRODUCT",
        "label": "sells",
        "added_in_refinement": true,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "BusinessFact",
        "target": "Business",
        "relationship": "FACT_DESCRIBES_BUSINESS",
        "label": "describes",
        "added_in_refinement": true,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Evidence",
        "target": "ResearchSource",
        "relationship": "EVIDENCE_EXTRACTED_FROM",
        "label": "extracted from",
        "added_in_refinement": true,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      },
      {
        "source": "Keyword",
        "target": "SearchIntent",
        "relationship": "KEYWORD_HAS_INTENT",
        "label": "has intent",
        "added_in_refinement": true,
        "provenance_fields": [
          "source_id",
          "evidence_id",
          "created_by_node",
          "analysis_id"
        ],
        "timestamp_fields": [
          "observed_at",
          "valid_from",
          "valid_to",
          "created_at"
        ],
        "cycles_allowed": true
      }
    ]
  },
  "evidence_graph": {
    "rule": "A claim is published as verified only with at least one independent SUPPORTS at confidence 0.8 or higher and no unresolved CONTRADICTS.",
    "relations": [
      "SUPPORTS",
      "CONTRADICTS",
      "SUPERSEDES",
      "DUPLICATES",
      "EXTRACTED_FROM",
      "REFERENCES",
      "DERIVED_FROM"
    ],
    "min_support_confidence": 0.8,
    "supersedes_resolves_contradiction": true,
    "duplicates_counted_once": true,
    "node_fields": {
      "claim": [
        "claim_id",
        "verification_status"
      ],
      "evidence": [
        "evidence_id",
        "source_id",
        "business_id",
        "claim_id",
        "source_url",
        "extracted_value",
        "extraction_timestamp",
        "verification_status",
        "confidence",
        "freshness",
        "verification_method"
      ]
    },
    "sample": {
      "claims": [
        {
          "id": "C01",
          "text": "Founded in 2012",
          "verification_status": "VERIFIED"
        },
        {
          "id": "C02",
          "text": "14 years in business",
          "verification_status": "VERIFIED",
          "derived_from": "C01"
        }
      ],
      "evidence": [
        {
          "id": "EV01",
          "source_id": "S01",
          "claim_id": "C01",
          "source_url": "https://example.com/about",
          "extracted_value": "2012",
          "verification_status": "verified",
          "confidence": 0.86,
          "freshness": "fresh (12 days)",
          "verification_method": "text match + entity check"
        },
        {
          "id": "EV02",
          "source_id": "S02",
          "claim_id": "C01",
          "source_url": "https://directory.example/biz",
          "extracted_value": "2015",
          "verification_status": "superseded",
          "confidence": 0.41,
          "freshness": "stale (3 years)",
          "verification_method": "listing scrape"
        },
        {
          "id": "EV03",
          "source_id": "S03",
          "claim_id": "C01",
          "source_url": "https://registry.example/123",
          "extracted_value": "2012",
          "verification_status": "verified",
          "confidence": 0.97,
          "freshness": "fresh (30 days)",
          "verification_method": "authoritative registry lookup"
        },
        {
          "id": "EV04",
          "source_id": "S01",
          "claim_id": "C01",
          "source_url": "https://example.com/",
          "extracted_value": "2012",
          "verification_status": "duplicate",
          "confidence": 0.86,
          "freshness": "fresh (12 days)",
          "verification_method": "text match"
        }
      ],
      "links": [
        {
          "source": "C01",
          "target": "EV01",
          "relation": "SUPPORTS"
        },
        {
          "source": "C01",
          "target": "EV03",
          "relation": "SUPPORTS"
        },
        {
          "source": "EV02",
          "target": "C01",
          "relation": "CONTRADICTS"
        },
        {
          "source": "EV03",
          "target": "EV02",
          "relation": "SUPERSEDES"
        },
        {
          "source": "EV04",
          "target": "EV01",
          "relation": "DUPLICATES"
        },
        {
          "source": "C02",
          "target": "C01",
          "relation": "DERIVED_FROM"
        }
      ]
    }
  },
  "root_cause_graph": {
    "rule": "A root cause is CONFIRMED only with a rule match plus direct evidence and confidence >= 0.85; otherwise it is INFERRED. Shared connectivity alone never confirms a cause.",
    "confirmed_threshold": 0.85,
    "sample": {
      "finding": "MISSING_TITLE",
      "pages": [
        "PAGE_01",
        "PAGE_02",
        "PAGE_03"
      ],
      "template": "SERVICE_TEMPLATE",
      "component": "PAGE_METADATA",
      "rule_match": "3 of 3 pages with MISSING_TITLE use SERVICE_TEMPLATE; 0 of 14 other pages have it",
      "inferred": {
        "confidence": 0.62,
        "direct_evidence": false,
        "status": "INFERRED",
        "wording": "Likely cause, not yet confirmed"
      },
      "confirmed": {
        "confidence": 0.91,
        "direct_evidence": "template config file shows an empty title field",
        "status": "CONFIRMED",
        "wording": "Cause: template metadata configuration"
      }
    }
  },
  "recommendation_graph": {
    "formula": "score = 0.35 * impact + 0.25 * urgency + 0.25 * evidence confidence + 0.15 * (1 - effort)",
    "weights": {
      "impact": 0.35,
      "urgency": 0.25,
      "confidence": 0.25,
      "effort": 0.15
    },
    "ordering": "Topological sort over DEPENDS_ON only; ties broken by score descending. SUPPORTS and CONTRIBUTES_TO never block.",
    "sample": [
      {
        "id": "R001",
        "title": "FIX_INDEXABILITY",
        "impact": 0.9,
        "urgency": 0.9,
        "confidence": 0.92,
        "effort": 0.3,
        "resolves": "F1",
        "finding": "Pages blocked by noindex"
      },
      {
        "id": "R002",
        "title": "IMPROVE_INTERNAL_LINKING",
        "impact": 0.7,
        "urgency": 0.6,
        "confidence": 0.85,
        "effort": 0.4,
        "resolves": "F2",
        "finding": "Orphan service pages"
      },
      {
        "id": "R003",
        "title": "IMPROVE_SERVICE_PAGE_CONTENT",
        "impact": 0.8,
        "urgency": 0.5,
        "confidence": 0.78,
        "effort": 0.7,
        "resolves": "F3",
        "finding": "Thin service content"
      },
      {
        "id": "R004",
        "title": "IMPLEMENT_SCHEMA",
        "impact": 0.5,
        "urgency": 0.4,
        "confidence": 0.9,
        "effort": 0.3,
        "resolves": "F4",
        "finding": "No structured data"
      },
      {
        "id": "R005",
        "title": "MEASURE_SEARCH_PERFORMANCE",
        "impact": 0.6,
        "urgency": 0.5,
        "confidence": 0.95,
        "effort": 0.2,
        "resolves": "F5",
        "finding": "No tracking baseline"
      }
    ]
  }
};

// ---------------------------------------------------------------- state machine
export const STATES = INTELLIGENCE_GRAPH.states.states;
export const TERMINAL_STATES = INTELLIGENCE_GRAPH.states.terminal;

const DECLARED = new Map();
for (const t of INTELLIGENCE_GRAPH.states.transitions) {
  if (!DECLARED.has(t.from)) DECLARED.set(t.from, new Map());
  DECLARED.get(t.from).set(t.to, t.when);
}

export function isState(state) { return STATES.includes(state); }
export function isTerminal(state) { return TERMINAL_STATES.includes(state); }

/** True only for a declared transition, plus cancellation from any non-terminal state. */
export function canTransition(from, to) {
  if (!isState(from) || !isState(to) || from === to) return false;
  if (DECLARED.has(from) && DECLARED.get(from).has(to)) return true;
  // The HTML's checker script excludes FAILED from generic cancel; the spec
  // text ("Cancellation is valid from every non terminal state") governs,
  // and FAILED is non-terminal, so FAILED -> CANCELLED is valid here.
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
export const NODES = INTELLIGENCE_GRAPH.nodes;
export const EDGES = INTELLIGENCE_GRAPH.edges;

export function getNode(id) { return NODES.find((n) => n.id === id) || null; }
export function getEdge(id) { return EDGES.find((e) => e.id === id) || null; }
export function incoming(id) { return EDGES.filter((e) => e.target === id); }
export function outgoing(id) { return EDGES.filter((e) => e.source === id); }
/** Edges that pass control forward. FEEDBACK, ERROR and REFERENCE do not. */
export function controlEdges() {
  return EDGES.filter((e) => !['FEEDBACK', 'ERROR', 'REFERENCE'].includes(e.edge_type));
}

export function feedbackMaxAttempts(edgeId) {
  const edge = getEdge(edgeId);
  if (!edge || edge.edge_type !== 'FEEDBACK') return null;
  const m = /max (\d+)/.exec(edge.condition);
  return m ? Number(m[1]) : null;
}

/**
 * Topological levels over control edges. Nodes in one level have no
 * dependency on each other and run in parallel. With includeFeedback,
 * throws on a cycle (cycles exist only through declared FEEDBACK edges).
 */
export function topologicalLevels(includeFeedback = false) {
  const edges = includeFeedback
    ? EDGES.filter((e) => !['ERROR', 'REFERENCE'].includes(e.edge_type))
    : controlEdges();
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
    throw new Error(`Workflow graph has a cycle involving: ${left.join(', ')}. Only declared FEEDBACK edges may form cycles.`);
  }
  const levels = [];
  for (const id of ids) {
    levels[level[id]] = levels[level[id]] || [];
    levels[level[id]].push(id);
  }
  return levels;
}

export function topologicalOrder() { return topologicalLevels().flat(); }

/** Registry self-checks: counts, dangling edges, feedback limits. */
export function validateRegistry() {
  const errors = [];
  const reg = INTELLIGENCE_GRAPH;
  if (reg.nodes.length !== 28) errors.push(`Expected 28 nodes, found ${reg.nodes.length}.`);
  if (reg.edges.length !== 37) errors.push(`Expected 37 edges, found ${reg.edges.length}.`);
  if (reg.states.states.length !== 10) errors.push('Expected 10 states.');
  if (reg.knowledge_graph.entities.length !== 20) errors.push('Expected 20 knowledge entities.');
  if (reg.knowledge_graph.relationships.length !== 25) errors.push('Expected 25 knowledge relationships.');
  const nodeIds = new Set(reg.nodes.map((n) => n.id));
  for (const e of reg.edges) {
    if (!nodeIds.has(e.source) || !nodeIds.has(e.target)) errors.push(`Edge ${e.id} points at an unregistered node.`);
    if (e.edge_type === 'FEEDBACK' && feedbackMaxAttempts(e.id) === null) errors.push(`Feedback edge ${e.id} carries no max attempt limit.`);
  }
  try { topologicalLevels(false); } catch (err) { errors.push(err.message); }
  try { topologicalLevels(true); errors.push('Expected a cycle when feedback edges are included; none found.'); }
  catch { /* Expected: cycles exist only through declared FEEDBACK edges. */ }
  return errors;
}

// ---------------------------------------------------------------- knowledge graph
export function knowledgeEntities() { return INTELLIGENCE_GRAPH.knowledge_graph.entities; }
export function knowledgeEntityTypes() { return knowledgeEntities().map((e) => e.type); }
export function knowledgeEntityGroup(type) {
  return knowledgeEntities().find((e) => e.type === type)?.group ?? null;
}
export function knowledgeRelationships() { return INTELLIGENCE_GRAPH.knowledge_graph.relationships; }
export function knowledgeOutgoing(type) { return knowledgeRelationships().filter((r) => r.source === type); }
export function knowledgeIncoming(type) { return knowledgeRelationships().filter((r) => r.target === type); }
export function validateKnowledgeGraph() {
  const errors = [];
  const types = new Set(knowledgeEntityTypes());
  for (const r of knowledgeRelationships()) {
    if (!types.has(r.source)) errors.push(`Relationship ${r.relationship} has unknown source ${r.source}.`);
    if (!types.has(r.target)) errors.push(`Relationship ${r.relationship} has unknown target ${r.target}.`);
  }
  return errors;
}
/** A concrete relationship instance, stored with provenance + timestamps. */
export function makeKnowledgeRelationship(sourceType, targetType, relationship, provenance = {}) {
  if (!knowledgeEntityGroup(sourceType)) return { ok: false, error: `Unknown entity type '${sourceType}'.` };
  if (!knowledgeEntityGroup(targetType)) return { ok: false, error: `Unknown entity type '${targetType}'.` };
  const now = new Date().toISOString();
  return {
    ok: true, source: sourceType, target: targetType, relationship,
    provenance: { source_id: null, evidence_id: null, created_by_node: null, analysis_id: null, ...provenance },
    timestamps: { observed_at: now, valid_from: now, valid_to: null, created_at: now },
  };
}

// ---------------------------------------------------------------- evidence graph
export const MIN_SUPPORT_CONFIDENCE = 0.8;

/**
 * Verify one claim against its evidence links. Each link:
 * {evidence_id, relation: 'SUPPORTS'|'CONTRADICTS'|'SUPERSEDES'|'DUPLICATES',
 *  confidence, source_id, target_evidence_id}
 * SUPERSEDES removes the superseded evidence (resolving its CONTRADICTS);
 * DUPLICATES counts once (the duplicate support adds no second source).
 */
export function verifyClaim(claimId, links) {
  const superseded = new Set();
  const duplicates = new Set();
  for (const link of links) {
    if (link.relation === 'SUPERSEDES' && link.target_evidence_id) superseded.add(link.target_evidence_id);
    if (link.relation === 'DUPLICATES' && link.evidence_id) duplicates.add(link.evidence_id);
  }
  const supportSources = new Set();
  const unresolved = [];
  const reasons = [];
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
      } else {
        reasons.push(`Evidence ${evidenceId} supports at confidence ${confidence}, below 0.8.`);
      }
    } else if (link.relation === 'CONTRADICTS') {
      unresolved.push(evidenceId);
    }
  }
  const independentSupports = supportSources.size;
  const verified = independentSupports >= 1 && unresolved.length === 0;
  if (independentSupports < 1) reasons.push('No independent SUPPORTS at confidence >= 0.8.');
  if (unresolved.length) reasons.push(`Unresolved CONTRADICTS: ${unresolved.join(', ')}.`);
  return { verified, status: verified ? 'verified' : 'unverified', independent_supports: independentSupports, unresolved_contradicts: unresolved, reasons };
}

/** Keep only claims whose verification_status is 'verified'. */
export function verifiedClaimsOnly(claims) {
  return claims.filter((c) => c.verification_status === 'verified');
}

// ---------------------------------------------------------------- root cause graph
export const ROOT_CAUSE_CONFIRMED_THRESHOLD = 0.85;

/**
 * CONFIRMED only with a rule match plus direct evidence and confidence
 * >= 0.85; otherwise INFERRED. Shared connectivity alone never confirms.
 */
export function inferRootCause(finding) {
  const ruleMatch = Boolean(finding.rule_match);
  const directEvidence = Boolean(finding.direct_evidence);
  const confidence = Number(finding.confidence ?? 0);
  const cause = finding.cause ?? null;
  const confirmed = ruleMatch && directEvidence && confidence >= ROOT_CAUSE_CONFIRMED_THRESHOLD;
  return {
    status: confirmed ? 'CONFIRMED' : 'INFERRED',
    confidence, rule_match: ruleMatch, direct_evidence: directEvidence, cause,
    wording: confirmed ? `Cause: ${cause ?? 'root cause confirmed'}` : 'Likely cause, not yet confirmed',
  };
}

// ---------------------------------------------------------------- recommendation graph
export const RECOMMENDATION_WEIGHTS = { impact: 0.35, urgency: 0.25, confidence: 0.25, effort: 0.15 };

export function scoreRecommendation(rec) {
  return 0.35 * Number(rec.impact ?? 0)
    + 0.25 * Number(rec.urgency ?? 0)
    + 0.25 * Number(rec.confidence ?? 0)
    + 0.15 * (1 - Number(rec.effort ?? 0));
}

export function scoreAllRecommendations(recs) {
  return recs.map((r) => ({ ...r, score: scoreRecommendation(r) }));
}

/**
 * Topological order over DEPENDS_ON only; ties broken by score descending.
 * SUPPORTS and CONTRIBUTES_TO never block. Throws on a DEPENDS_ON cycle.
 */
export function orderRecommendations(recs) {
  const scored = new Map(scoreAllRecommendations(recs).map((r) => [r.id, r]));
  const ordered = [];
  const done = new Set();
  let remaining = [...scored.keys()];
  while (remaining.length) {
    const ready = remaining
      .filter((id) => (scored.get(id).depends_on ?? []).every((d) => done.has(d)))
      .sort((a, b) => scored.get(b).score - scored.get(a).score);
    if (!ready.length) throw new Error(`Recommendation DEPENDS_ON cycle among: ${remaining.join(', ')}.`);
    const next = ready[0];
    ordered.push(scored.get(next));
    done.add(next);
    remaining = remaining.filter((id) => id !== next);
  }
  return ordered;
}

// ---------------------------------------------------------------- workflow engine
const MERGE_NODE = 'N012';
const MERGE_DEADLINE_SECONDS = 600;
const QA_MIN_CONFIDENCE = 0.8;
const ITERATION_GUARD = 500;

export class WorkflowEngine {
  constructor() {
    this.states = {};
    this.outputs = {};
    this.claims = [];
    this.evidence = [];
    this.attempts = {};
    this.log = [];
    this.outbox = [];
    this.status = 'PENDING';
    this.paused = false;
    this.pausedNode = null;
    this.error = null;
    this.runner = null;
    this.opts = {};
    this.ctx = {};
  }

  run(input, stageRunner, opts = {}) {
    this.runner = stageRunner;
    this.opts = opts;
    this.states = Object.fromEntries(NODES.map((n) => [n.id, 'PENDING']));
    this.outputs = {};
    this.claims = [...(input.claims ?? [])];
    this.evidence = [...(input.evidence ?? [])];
    this.attempts = {};
    this.log = [];
    this.outbox = [];
    this.status = 'RUNNING';
    this.paused = false;
    this.pausedNode = null;
    this.error = null;
    this.ctx = { input };
    this.log.push('Run started.');
    this.drive();
    return this.result();
  }

  /** Resume a run paused at N027. approve(false) rejects and cancels. */
  approve(approved = true, by = null) {
    if (!this.paused || !this.pausedNode) return { ok: false, error: 'No run is waiting for approval.' };
    const nodeId = this.pausedNode;
    this.paused = false;
    this.pausedNode = null;
    if (approved) {
      this.transitionTo(nodeId, 'COMPLETED', `approved${by ? ` by ${by}` : ''}`);
      this.log.push(`${nodeId} Human approval: approved${by ? ` by ${by}` : ''}.`);
      this.drive();
    } else {
      this.transitionTo(nodeId, 'CANCELLED', `rejected${by ? ` by ${by}` : ''}`);
      this.status = 'CANCELLED';
      this.log.push(`${nodeId} Human approval: rejected; run CANCELLED.`);
    }
    return { ok: true, ...this.result() };
  }

  cancelPaused(reason = null) {
    if (!this.paused || !this.pausedNode) return { ok: false, error: 'No run is waiting for approval.' };
    const nodeId = this.pausedNode;
    this.paused = false;
    this.pausedNode = null;
    this.transitionTo(nodeId, 'CANCELLED', reason ?? 'approval expired after 72h');
    this.status = 'CANCELLED';
    return { ok: true, ...this.result() };
  }

  result() {
    return {
      status: this.status,
      states: { ...this.states },
      outputs: { ...this.outputs },
      claims: [...this.claims],
      published_claims: verifiedClaimsOnly(this.claims),
      attempts: { ...this.attempts },
      paused_node: this.pausedNode,
      error: this.error,
      log: [...this.log],
      outbox: [...this.outbox],
    };
  }

  // -- drive loop ------------------------------------------------------
  drive() {
    let guard = 0;
    while (guard++ < ITERATION_GUARD) {
      if (this.paused || this.status === 'FAILED' || this.status === 'CANCELLED') return;
      let progress = false;
      for (const id of topologicalOrder()) {
        if (this.paused || this.status === 'FAILED' || this.status === 'CANCELLED') return;
        if (this.states[id] !== 'PENDING' && this.states[id] !== 'READY') continue;
        if (id === 'N025') continue; // ERROR edges only: runs from the failure handler.
        if (this.hasFalseRequiredCondition(id)) {
          this.transitionTo(id, 'SKIPPED', 'incoming condition false');
          progress = true;
          break;
        }
        if (this.hasFailedRequiredPredecessor(id)) {
          if (this.isOptionalNode(id)) {
            this.transitionTo(id, 'SKIPPED', 'optional branch skipped: required upstream failed');
          } else {
            this.transitionTo(id, 'BLOCKED', 'a required upstream node failed');
            this.failRun(`Node ${id} BLOCKED: a required upstream node failed.`);
          }
          progress = true;
          break;
        }
        if (this.hasSkippedRequiredPredecessor(id)) {
          this.transitionTo(id, 'SKIPPED', 'required upstream skipped');
          progress = true;
          break;
        }
        if (!this.isEligible(id)) continue;
        this.runNode(id);
        progress = true;
        break; // Re-scan from the top: eligibility changed.
      }
      if (!progress) break;
    }
    if (guard >= ITERATION_GUARD) {
      this.failRun('Iteration guard reached; possible loop in the workflow.');
      return;
    }
    if (this.paused || this.status === 'FAILED' || this.status === 'CANCELLED') return;
    if (this.states.N024 === 'COMPLETED') {
      // Nodes never triggered (error path, approval) end SKIPPED,
      // as in the HTML simulation ('condition not met').
      for (const id of topologicalOrder()) {
        if (this.states[id] === 'PENDING') this.transitionTo(id, 'SKIPPED', 'condition not met');
      }
      this.status = 'COMPLETED';
      this.log.push('Run COMPLETED: report published (N024).');
    } else if (Object.values(this.states).includes('FAILED')) {
      this.status = 'FAILED';
    } else if (Object.values(this.states).includes('BLOCKED')) {
      this.status = 'BLOCKED';
      this.failRun('Run BLOCKED: a required node could not proceed.');
    } else {
      this.status = 'BLOCKED';
      this.error = 'Run stalled: N024 never completed and no node failed.';
      this.log.push(this.error);
    }
  }

  failRun(error) {
    this.status = 'FAILED';
    this.error = error;
    this.log.push(`${error} Partial artifacts kept.`);
  }

  // -- eligibility -----------------------------------------------------
  isOptionalNode(id) { return Boolean(getNode(id)?.optional); }

  requiredIncoming(id) {
    return incoming(id).filter((e) => {
      if (['FEEDBACK', 'ERROR', 'REFERENCE'].includes(e.edge_type)) return false;
      if (e.edge_type === 'MERGE' && e.condition.includes('optional')) return false;
      return ['DATA', 'DEPENDENCY', 'PARALLEL', 'MERGE'].includes(e.edge_type);
    });
  }

  conditionalIncoming(id) {
    return incoming(id).filter((e) => ['CONDITIONAL', 'APPROVAL'].includes(e.edge_type));
  }

  hasFailedRequiredPredecessor(id) {
    return this.requiredIncoming(id).some((e) => this.states[e.source] === 'FAILED');
  }

  hasSkippedRequiredPredecessor(id) {
    return this.requiredIncoming(id).some((e) => this.states[e.source] === 'SKIPPED');
  }

  hasFalseRequiredCondition(id) {
    return this.requiredIncoming(id).some(
      (e) => this.states[e.source] === 'COMPLETED' && !this.evaluateCondition(e),
    );
  }

  isEligible(id) {
    const required = this.requiredIncoming(id);
    for (const e of required) {
      if (this.states[e.source] !== 'COMPLETED') return false;
      if (!this.evaluateCondition(e)) return false;
    }
    const conditional = this.conditionalIncoming(id);
    if (!required.length && conditional.length) {
      return conditional.some(
        (e) => this.states[e.source] === 'COMPLETED' && this.evaluateCondition(e),
      );
    }
    return true;
  }

  evaluateCondition(edge) {
    const overrides = this.opts.conditions ?? {};
    if (Object.prototype.hasOwnProperty.call(overrides, edge.id)) {
      const value = overrides[edge.id];
      return typeof value === 'function' ? Boolean(value(edge, this.ctx)) : Boolean(value);
    }
    const qa = this.ctx.qa ?? {};
    switch (edge.id) {
      case 'E004': return (this.ctx.input?.plan?.includes_company_research ?? true) !== false;
      case 'E011': return (this.ctx.input?.plan?.includes_competitors ?? true) !== false;
      case 'E018': {
        const status = this.ctx.verification_status ?? null;
        return status === null || ['verified', 'partial'].includes(status);
      }
      case 'E027': return Boolean(qa.pass) && Number(qa.min_confidence ?? 0) >= QA_MIN_CONFIDENCE;
      case 'E030': return 'pass' in qa && !qa.pass;
      case 'E032': return (this.ctx.error_class ?? null) === 'recoverable';
      case 'E034': return Boolean(qa.pass)
        && (Boolean(qa.flagged_claims?.length) || Number(qa.min_confidence ?? 1) < QA_MIN_CONFIDENCE);
      case 'E036': return (this.ctx.error_class ?? null) === 'transient';
      default: return true;
    }
  }

  deadlinePassed() {
    if ('deadline_passed' in this.opts) return Boolean(this.opts.deadline_passed);
    if ('deadline' in this.opts) {
      if (this.opts.deadline === true) return true;
      if (typeof this.opts.deadline === 'number' && typeof this.opts.now === 'number') {
        return this.opts.now >= this.opts.deadline;
      }
    }
    return false;
  }

  // -- node execution --------------------------------------------------
  transitionTo(nodeId, to, reason = null) {
    const from = this.states[nodeId];
    this.states[nodeId] = transition(from, to); // Throws on undeclared transitions.
    this.record(nodeId, from, to, reason);
  }

  record(nodeId, from, to, reason = null) {
    const at = new Date().toISOString();
    this.outbox.push({ event: 'node_state_changed', node_id: nodeId, from, to, at });
    this.log.push(`${nodeId} ${from} -> ${to}${reason ? ` (${reason})` : ''}.`);
  }

  /** Engine-internal event, not a declared state transition (feedback re-run / reset). */
  recordEvent(event, nodeId, from, to) {
    const at = new Date().toISOString();
    this.outbox.push({ event, node_id: nodeId, from, to, at });
    this.log.push(`${event}: ${nodeId} ${from} -> ${to}.`);
  }

  runNode(id) {
    if (this.states[id] === 'PENDING') this.transitionTo(id, 'READY');
    this.transitionTo(id, 'RUNNING');

    let merge = null;
    if (id === MERGE_NODE) merge = this.prepareMerge();
    if (id === 'N024') this.ctx.verified_claims = verifiedClaimsOnly(this.claims);
    if (id === 'N027') {
      this.transitionTo(id, 'WAITING_FOR_APPROVAL', 'QA pass but flagged claims or low confidence remain');
      this.paused = true;
      this.pausedNode = id;
      this.status = 'WAITING_FOR_APPROVAL';
      this.log.push('Run PAUSED: waiting for human approval at N027.');
      return;
    }

    const ctx = {
      ...this.ctx,
      outputs: { ...this.outputs },
      claims: [...this.claims],
      evidence: [...this.evidence],
      attempts: { ...this.attempts },
      deadline_passed: this.deadlinePassed(),
      merge,
    };
    let result;
    try {
      result = this.runner(id, ctx);
    } catch (err) {
      result = { status: 'failed', error: err?.message ?? String(err) };
    }
    if (result === null || typeof result !== 'object') result = { status: 'completed', output: result };
    const status = result.status ?? 'completed';
    if (result.log) this.log.push(`${id}: ${result.log}`);
    if (status === 'skipped') {
      // No RUNNING -> SKIPPED transition is declared; a stage that reports
      // nothing to do is reset to PENDING (logged as an engine-internal
      // event, like a feedback reset) and then skipped from PENDING.
      this.recordEvent('stage_skipped', id, 'RUNNING', 'PENDING');
      this.states[id] = 'PENDING';
      this.transitionTo(id, 'SKIPPED', result.error ?? 'stage skipped');
      return;
    }
    if (status === 'failed') {
      this.transitionTo(id, 'FAILED', result.error ?? 'stage failed');
      this.handleFailure(id, result);
      return;
    }
    if ('output' in result) this.outputs[id] = result.output;
    if (Array.isArray(result.claims)) this.claims.push(...result.claims);
    if (Array.isArray(result.evidence)) this.evidence.push(...result.evidence);
    if (id === 'N014') this.ctx.verification_status = result.output?.verification_status ?? result.verification_status ?? this.ctx.verification_status;
    if (id === 'N023' && result.output) this.ctx.qa = result.output;
    if (id === 'N025' && result.output?.error_class) this.ctx.error_class = result.output.error_class;
    this.transitionTo(id, 'COMPLETED', 'output passes output_schema');

    if (id === 'N014') {
      const vs = this.ctx.verification_status ?? null;
      if (vs !== null && !['verified', 'partial'].includes(vs)) {
        this.log.push(`N014 verification_status is '${vs}'; routing to error classification.`);
        this.handleFailure(id, { error: `verification_status is '${vs}'`, error_class: result.error_class ?? 'recoverable' });
        return;
      }
    }
    if (id === 'N023' && this.ctx.qa && !this.ctx.qa.pass) {
      this.log.push('N023 QA failed; routing to targeted recovery (N026).');
    }
    if (id === 'N026') this.afterRecovery(result);
  }

  prepareMerge() {
    const included = [];
    const deadlinePassed = this.deadlinePassed();
    for (const optionalId of ['N005', 'N011']) {
      if (this.states[optionalId] === 'COMPLETED') {
        included.push(optionalId);
      } else if (this.states[optionalId] === 'PENDING') {
        if (deadlinePassed) {
          this.transitionTo(optionalId, 'SKIPPED', 'merge soft deadline (600s) passed; optional input skipped');
        } else {
          this.log.push(`N012 merge: optional input ${optionalId} not ready; proceeding without it.`);
        }
      }
    }
    return {
      required: ['N008', 'N009'],
      optional_included: included,
      deadline_seconds: MERGE_DEADLINE_SECONDS,
      deadline_passed: deadlinePassed,
    };
  }

  classifyError(nodeId, error, given) {
    if (['transient', 'recoverable', 'fatal'].includes(given)) return given;
    const hook = this.opts.classifyError;
    if (typeof hook === 'function') {
      const cls = hook(nodeId, error ?? '');
      if (['transient', 'recoverable', 'fatal'].includes(cls)) return cls;
    }
    const message = String(error ?? '').toLowerCase();
    if (message.includes('timeout') || message.includes('temporar') || message.includes('rate limit')
      || message.includes('503') || message.includes('502') || message.includes('connection')) return 'transient';
    if (message.includes('invalid') || message.includes('unsupported') || message.includes('not found')
      || message.includes('fatal')) return 'fatal';
    return 'recoverable';
  }

  handleFailure(failedId, result) {
    if (this.isOptionalNode(failedId)) {
      this.log.push(`${failedId} is optional; continuing without it.`);
      return;
    }
    if (['N025', 'N026', 'N028'].includes(failedId)) {
      this.failRun(`Error-path node ${failedId} failed.`);
      return;
    }
    if (failedId === 'N023' && result.output && 'pass' in result.output && !result.output.pass) {
      this.ctx.qa = result.output;
      this.log.push('N023 QA failed; routing to targeted recovery (N026).');
      return;
    }
    let errorClass = this.classifyError(failedId, result.error ?? null, result.error_class ?? null);
    this.ctx.error_class = errorClass;
    this.ctx.failed_node = failedId;
    this.log.push(`${failedId} classified as ${errorClass}.`);
    if (errorClass === 'fatal') {
      this.failRun(`Node ${failedId} failed (fatal).`);
      return;
    }
    this.runNode('N025');
    if (this.status === 'FAILED') return;
    errorClass = this.ctx.error_class ?? errorClass;
    if (errorClass === 'transient') {
      this.runNode('N028');
      if (this.status === 'FAILED') return;
      if (!this.requeueNode(failedId, 'E037')) {
        this.failRun(`Node ${failedId} failed: feedback E037 max 3 attempts exceeded.`);
      }
      return;
    }
    this.runNode('N026');
    if (this.status === 'FAILED') return;
    if (!this.attempts.E031) {
      this.failRun(`Node ${failedId} failed (recoverable) and no rendering repair was produced.`);
    }
  }

  /** After N026 completes: a rendering repair loops back to N021 (E031, max 2). */
  afterRecovery(result) {
    const target = result.output?.repair_target ?? result.repair_target ?? null;
    if (target === 'rendering') {
      if (this.states.N021 !== 'COMPLETED') {
        this.failRun('Repair targets rendering but N021 has not run; cannot loop back.');
        return;
      }
      if (!this.requeueNode('N021', 'E031')) this.failRun('Repair loop E031 max 2 attempts exceeded.');
      return;
    }
    this.log.push('N026 repair target is not rendering; no feedback path applies.');
  }

  /** Requeue a node for another attempt via a FEEDBACK edge; false when max attempts exceeded. */
  requeueNode(nodeId, edgeId) {
    const max = feedbackMaxAttempts(edgeId);
    this.attempts[edgeId] = (this.attempts[edgeId] ?? 0) + 1;
    if (max !== null && this.attempts[edgeId] >= max) return false;
    const from = this.states[nodeId];
    if (from === 'FAILED') {
      this.transitionTo(nodeId, 'RETRYING', `feedback ${edgeId} attempt ${this.attempts[edgeId]} of ${max}`);
      this.transitionTo(nodeId, 'READY', 'backoff elapsed');
    } else if (from === 'COMPLETED') {
      // Engine-internal loop step (see header): the HTML simulation
      // re-runs N021 as RETRYING after it completed.
      this.recordEvent('feedback_rerun', nodeId, from, 'RETRYING');
      this.states[nodeId] = 'RETRYING';
      this.transitionTo(nodeId, 'READY', 'backoff elapsed');
    } else {
      this.states[nodeId] = 'READY';
      this.recordEvent('feedback_rerun', nodeId, from, 'READY');
    }
    this.resetDownstream(nodeId);
    delete this.ctx.error_class;
    delete this.ctx.failed_node;
    delete this.ctx.qa;
    delete this.ctx.verification_status;
    return true;
  }

  /** Reset nodes downstream of a requeued node so they run again. */
  resetDownstream(nodeId) {
    const seen = new Set([nodeId]);
    const queue = [nodeId];
    while (queue.length) {
      const current = queue.shift();
      for (const e of outgoing(current)) {
        // FEEDBACK edges loop back to earlier stages and REFERENCE edges
        // pass no control: neither is a downstream reset.
        if (['FEEDBACK', 'REFERENCE'].includes(e.edge_type)) continue;
        if (seen.has(e.target)) continue;
        seen.add(e.target);
        queue.push(e.target);
        const state = this.states[e.target];
        if (['FAILED', 'COMPLETED', 'BLOCKED', 'SKIPPED'].includes(state)) {
          this.recordEvent('reset_for_feedback', e.target, state, 'PENDING');
          this.states[e.target] = 'PENDING';
        }
      }
    }
  }
}
