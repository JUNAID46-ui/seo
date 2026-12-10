<?php

namespace App\Http\Controllers;

use App\Services\DocumentRenderer;
use App\Support\IntelligenceRunner;
use App\Support\WorkflowEngine;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

/**
 * Intelligence runs — HTTP API for the AI Report Intelligence Engine
 * (Report_Intelligence_Graph.html: 28 nodes, 37 edges).
 *
 *   POST /api/intelligence/runs              start a run (synchronous for now)
 *   GET  /api/intelligence/runs/{id}         run status: per-node states, log, outbox
 *   GET  /api/intelligence/graph             nodes + edges registries
 *   POST /api/intelligence/runs/{id}/approve resume a WAITING_FOR_APPROVAL run
 *   GET  /api/intelligence/runs/{id}/report  published report (manifest + PDF artifact)
 *
 * Runs are stored as JSON under storage/app/intelligence/runs/{run_id}/
 * (run.json + evidence-graph.json + manifest.json + design.json + qa.json
 * + published-manifest.json + report.pdf when rendered). No database
 * migration was added for this step.
 *
 * Tenant scoping: every run record carries a `business_id` field, and
 * runs are looked up within it — but there is NO authentication on these
 * endpoints yet (same trust as /api/ai-chat and /api/import-data: keep
 * the API private or put your own auth in front of it). Real multi-tenant
 * auth (per-tenant API keys / login + a check that the caller owns the
 * run's business_id) is a production step, not done here.
 *
 * A run executes synchronously in the request: with the Website Analysis
 * Tool reachable a live crawl can take minutes, so a queue worker is the
 * production shape; the engine itself is already written to be driven
 * asynchronously (see WorkflowEngine::snapshot/restore, used by approve()).
 * A run paused at N027 (human approval) is resumed by approve(): the
 * engine state is restored from the stored snapshot and continues.
 *
 * Never claims live crawling or LLM use: pipeline stages fall back to
 * rules / the flagged WAT sample when no key or service is available,
 * and the run log says so.
 */
class IntelligenceRunController extends Controller
{
    public function __construct(private readonly DocumentRenderer $renderer) {}

    private function runDir(string $runId): string
    {
        return storage_path('app/intelligence/runs/'.$runId);
    }

    private function loadRun(string $runId): ?array
    {
        if (! preg_match('/^run-[A-Za-z0-9\-]+$/', $runId)) {
            return null;
        }
        $path = $this->runDir($runId).'/run.json';
        if (! is_readable($path)) {
            return null;
        }
        $data = json_decode((string) file_get_contents($path), true);
        return is_array($data) ? $data : null;
    }

    private function saveRun(array $record): void
    {
        $dir = $this->runDir($record['run_id']);
        if (! is_dir($dir)) {
            mkdir($dir, 0775, true);
        }
        file_put_contents($dir.'/run.json', json_encode($record, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES));
    }

    /** Public view of a run record (the engine snapshot is internal). */
    private function publicRun(array $record): array
    {
        $out = $record;
        unset($out['engine_snapshot'], $out['input']);
        return $out;
    }

    private function recordFromResult(string $runId, array $input, WorkflowEngine $engine, array $result, ?IntelligenceRunner $runner): array
    {
        $manifest = $runner?->manifest();
        return [
            'run_id' => $runId,
            'business_id' => $input['business_id'] ?? null,
            'business_name' => $input['business_name'] ?? '',
            'urls' => $input['urls'] ?? [],
            'location' => $input['location'] ?? null,
            'config' => $input['config'] ?? [],
            'status' => $result['status'],
            'states' => $result['states'],
            'attempts' => $result['attempts'],
            'paused_node' => $result['paused_node'],
            'error' => $result['error'],
            'log' => $result['log'],
            'outbox' => $result['outbox'],
            'claims' => $result['claims'],
            'published_claims' => $result['published_claims'],
            'manifest_path' => $manifest !== null ? 'storage/app/intelligence/runs/'.$runId.'/manifest.json' : null,
            'pdf_path' => $runner?->pdfPath(),
            'designed_pdf_path' => $runner?->designedPdfPath(),
            'artifact_id' => $runner?->artifactId(),
            'qa' => $runner?->qa(),
            'created_at' => gmdate('c'),
            'updated_at' => gmdate('c'),
            'input' => $input,
            'engine_snapshot' => $engine->snapshot(),
        ];
    }

    /** Start a run: business name, URLs, location, config. Runs synchronously. */
    public function store(Request $request): JsonResponse
    {
        $data = $request->validate([
            'business_name' => ['nullable', 'string', 'max:200'],
            'business_id' => ['nullable', 'string', 'max:200'],
            'website' => ['nullable', 'string', 'max:2000'],
            'urls' => ['nullable', 'array', 'max:10'],
            'urls.*' => ['string', 'max:2000'],
            'location' => ['nullable', 'string', 'max:200'],
            'instructions' => ['nullable', 'string', 'max:5000'],
            'config' => ['nullable', 'array'],
            'include_company_research' => ['nullable', 'boolean'],
            'include_competitors' => ['nullable', 'boolean'],
            'max_pages' => ['nullable', 'integer', 'min:1', 'max:1000'],
            'company_facts' => ['nullable', 'array'],
            'competitors' => ['nullable', 'array'],
            'competitor_insights' => ['nullable', 'array'],
            'identity_candidates' => ['nullable', 'array'],
        ]);
        $urls = $data['urls'] ?? (isset($data['website']) ? [$data['website']] : []);
        if (empty(trim((string) ($data['business_name'] ?? ''))) && $urls === []) {
            return response()->json(['message' => 'Provide at least a business_name or a website URL.'], 422);
        }
        $runId = 'run-'.gmdate('Ymd-His').'-'.bin2hex(random_bytes(4));
        $input = [
            'business_name' => $data['business_name'] ?? '',
            'business_id' => $data['business_id'] ?? null,
            'urls' => array_values($urls),
            'location' => $data['location'] ?? null,
            'instructions' => $data['instructions'] ?? null,
            'config' => $data['config'] ?? [],
            'include_company_research' => (bool) ($data['include_company_research'] ?? false),
            'include_competitors' => (bool) ($data['include_competitors'] ?? false),
            'max_pages' => (int) ($data['max_pages'] ?? 300),
            'company_facts' => $data['company_facts'] ?? [],
            'competitors' => $data['competitors'] ?? [],
            'competitor_insights' => $data['competitor_insights'] ?? [],
            'identity_candidates' => $data['identity_candidates'] ?? [],
            'plan' => [
                'includes_company_research' => (bool) ($data['include_company_research'] ?? false),
                'includes_competitors' => (bool) ($data['include_competitors'] ?? false),
            ],
        ];
        $runner = new IntelligenceRunner($runId, $input, $this->runDir($runId), null, $this->renderer);
        $engine = new WorkflowEngine();
        $result = $engine->run($input, $runner->stageRunner());
        $record = $this->recordFromResult($runId, $input, $engine, $result, $runner);
        $this->saveRun($record);
        return response()->json($this->publicRun($record), $result['status'] === 'WAITING_FOR_APPROVAL' ? 202 : 201);
    }

    /** Run status: per-node states, run log, outbox events, claims. */
    public function show(string $id): JsonResponse
    {
        $record = $this->loadRun($id);
        if ($record === null) {
            return response()->json(['message' => "Intelligence run {$id} not found."], 404);
        }
        return response()->json($this->publicRun($record));
    }

    /** The graph registries: nodes, edges, states, knowledge entities. */
    public function graph(): JsonResponse
    {
        $registry = WorkflowEngine::registry();
        return response()->json([
            'nodes' => $registry['nodes'],
            'edges' => $registry['edges'],
            'states' => $registry['states'],
            'knowledge_graph' => $registry['knowledge_graph'],
            'evidence_graph' => $registry['evidence_graph'],
            'root_cause_graph' => $registry['root_cause_graph'],
            'recommendation_graph' => $registry['recommendation_graph'],
            'meta' => $registry['meta'],
        ]);
    }

    /**
     * Resume a WAITING_FOR_APPROVAL run. Body {approved: true|false}.
     * true resumes to publishing; false cancels the run (N027 CANCELLED).
     */
    public function approve(Request $request, string $id): JsonResponse
    {
        $data = $request->validate([
            'approved' => ['required', 'boolean'],
            'by' => ['nullable', 'string', 'max:200'],
        ]);
        $record = $this->loadRun($id);
        if ($record === null) {
            return response()->json(['message' => "Intelligence run {$id} not found."], 404);
        }
        if (($record['status'] ?? '') !== 'WAITING_FOR_APPROVAL' || empty($record['engine_snapshot'])) {
            return response()->json([
                'message' => 'Run is not waiting for approval.',
                'status' => $record['status'] ?? null,
            ], 409);
        }
        $runner = new IntelligenceRunner($id, $record['input'] ?? [], $this->runDir($id), null, $this->renderer);
        $engine = new WorkflowEngine();
        $engine->restore($record['engine_snapshot'], $runner->stageRunner());
        $result = $engine->approve((bool) $data['approved'], $data['by'] ?? null);
        if (empty($result['ok'])) {
            return response()->json(['message' => $result['error'] ?? 'Approval failed.'], 409);
        }
        $updated = $this->recordFromResult($id, $record['input'] ?? [], $engine, $result, $runner);
        $updated['created_at'] = $record['created_at'] ?? $updated['created_at'];
        $this->saveRun($updated);
        return response()->json($this->publicRun($updated));
    }

    /** Published report: manifest JSON + PDF artifact id/path. */
    public function report(string $id): JsonResponse
    {
        $record = $this->loadRun($id);
        if ($record === null) {
            return response()->json(['message' => "Intelligence run {$id} not found."], 404);
        }
        if (($record['status'] ?? '') !== 'COMPLETED') {
            return response()->json([
                'message' => 'Report is not published yet.',
                'status' => $record['status'] ?? null,
                'paused_node' => $record['paused_node'] ?? null,
            ], 409);
        }
        $manifestPath = $this->runDir($id).'/published-manifest.json';
        $manifest = is_readable($manifestPath)
            ? json_decode((string) file_get_contents($manifestPath), true)
            : null;
        return response()->json([
            'run_id' => $id,
            'status' => 'COMPLETED',
            'business_id' => $record['business_id'] ?? null,
            'manifest' => $manifest,
            'artifact_id' => $record['artifact_id'] ?? ('art-'.$id),
            'pdf_path' => $record['pdf_path'] ?? null,
            'pdf_exists' => $record['pdf_path'] !== null && is_readable($this->runDir($id).'/report.pdf'),
            'designed_pdf_path' => $record['designed_pdf_path'] ?? null,
            'designed_pdf_exists' => ($record['designed_pdf_path'] ?? null) !== null && is_readable($this->runDir($id).'/report-designed.pdf'),
            'published_claims' => $record['published_claims'] ?? [],
        ]);
    }
}
