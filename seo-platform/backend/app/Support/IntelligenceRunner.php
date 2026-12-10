<?php

namespace App\Support;

use App\Services\DocumentRenderer;
use App\Support\Pipeline\PipelineRunner;
use App\Support\Pipeline\WatManifestMapper;

/**
 * IntelligenceRunner — the N020→N024 wiring for the AI Report
 * Intelligence Engine, plus the stageRunner the WorkflowEngine drives.
 *
 * The engine calls one callable fn(nodeId, ctx) for every node. This class
 * is that callable:
 *   - N001–N019 delegate to PipelineRunner (rule-based stages + the
 *     Website Analysis Tool client; LLM-labelled stages fall back to
 *     rules when no AI_API_* key is configured, WAT stages fall back to
 *     the flagged sample when the service is unreachable).
 *   - N020 builds the report manifest (WatManifestMapper + ReportManifest).
 *   - N021 runs the existing DesignEngine adapter (design spec per report).
 *   - N022 renders via the existing Paperform path (DocumentRenderer /
 *     Dompdf) when a renderer was injected; without one it records the
 *     artifact as pending instead of pretending a PDF exists. It ALSO
 *     requests the WAT v3 designed PDF (GET /api/crawls/{id}/
 *     report-designed.pdf) best-effort when the run used a live crawl:
 *     the tool renders that PDF by POSTing to the platform's own
 *     Paperform API (PAPERFORM_URL=http://paperform-api), and the bytes
 *     are saved beside the run as report-designed.pdf. The designed PDF
 *     is an extra artifact, never a replacement for the standard render,
 *     and its absence never fails the run.
 *   - N023 runs the QA gate (layout completeness, missing sections, chart
 *     data present, no unsupported claims — every claim verified or
 *     flagged unverified; min_confidence >= 0.8 to publish directly).
 *   - N024 publishes the manifest + PDF; only verified claims are
 *     labelled verified.
 *
 * Stage-result contract with the engine (lowercase statuses, log as a
 * string — the PipelineRunner returns uppercase statuses and a log array,
 * so the adapter maps both; see stageRunner()).
 *
 * Manifest note: ReportManifest only accepts evidence sources
 * user / google_places / google_knowledge_graph / example, so the core
 * manifest is built and validated with no business-fact evidence, and the
 * WAT evidence (source website_analysis_tool, with confidence + claim
 * links) is then attached as the manifest's evidence/findings/claims
 * keys, exactly as WatManifestMapper defines them. The published manifest
 * therefore carries full provenance; the core v1 fields stay valid.
 *
 * The JS mirror is frontend/src/lib/intelligence.js — keep the manifest
 * shape, the QA checks and the publish labelling in sync.
 */
final class IntelligenceRunner
{
    /** QA gate threshold, from the graph (E027 / N023). */
    public const QA_MIN_CONFIDENCE = 0.8;

    /** Sections the N020 manifest must contain (WatManifestMapper). */
    public const EXPECTED_SECTIONS = [
        'Executive summary',
        'Site health',
        'Technical findings',
        'Root causes',
        'Performance',
        'Search visibility',
        'Action plan',
    ];

    private PipelineRunner $pipeline;

    private ?DocumentRenderer $renderer;

    private string $runId;

    private string $runDir;

    private array $input;

    /** Pipeline ctx threaded through N001–N019 (N001.. outputs + stage_results). */
    private array $pipelineCtx = [];

    private ?array $manifest = null;

    private ?array $design = null;

    private ?array $qa = null;

    private ?string $artifactId = null;

    private ?string $pdfPath = null;

    /** WAT v3 designed-PDF path (report-designed.pdf), when N022 fetched one. */
    private ?string $designedPdfPath = null;

    /** Website Analysis Tool client (v3 designed-PDF fetch at N022). */
    private WebsiteAnalysisClient $wat;

    public function __construct(
        string $runId,
        array $input,
        string $runDir,
        ?PipelineRunner $pipeline = null,
        ?DocumentRenderer $renderer = null,
        ?WebsiteAnalysisClient $wat = null
    ) {
        $this->runId = $runId;
        $this->input = $input;
        $this->runDir = rtrim($runDir, '/');
        $this->pipeline = $pipeline ?? new PipelineRunner(
            null,
            null,
            dirname($this->runDir)
        );
        $this->renderer = $renderer;
        $this->wat = $wat ?? new WebsiteAnalysisClient();
        $this->pipelineCtx = ['input' => $input, 'run_id' => $runId];
        foreach (array_merge($input['config'] ?? [], $input) as $k => $v) {
            if (! isset($this->pipelineCtx[$k])) {
                $this->pipelineCtx[$k] = $v;
            }
        }
    }

    public function manifest(): ?array
    {
        return $this->manifest;
    }

    public function design(): ?array
    {
        return $this->design;
    }

    public function qa(): ?array
    {
        return $this->qa;
    }

    public function artifactId(): ?string
    {
        return $this->artifactId;
    }

    public function pdfPath(): ?string
    {
        return $this->pdfPath;
    }

    /** Storage path of the WAT designed PDF fetched at N022, or null. */
    public function designedPdfPath(): ?string
    {
        return $this->designedPdfPath;
    }

    /** The callable the WorkflowEngine drives: fn(nodeId, ctx) => result. */
    public function stageRunner(): callable
    {
        return function (string $nodeId, array $ctx): array {
            try {
                return $this->runNode($nodeId, $ctx);
            } catch (\Throwable $e) {
                return ['status' => 'failed', 'error' => "Node {$nodeId} threw: ".$e->getMessage()];
            }
        };
    }

    // ------------------------------------------------------------------
    // Node dispatch
    // ------------------------------------------------------------------

    private function runNode(string $nodeId, array $ctx): array
    {
        if (isset(PipelineRunner::STAGES[$nodeId])) {
            return $this->runPipelineStage($nodeId);
        }
        return match ($nodeId) {
            'N020' => $this->runManifest($ctx),
            'N021' => $this->runDesign($ctx),
            'N022' => $this->runRender($ctx),
            'N023' => $this->runQa($ctx),
            'N024' => $this->runPublish($ctx),
            // Error-path nodes, driven by the engine's failure handler.
            'N025' => ['status' => 'completed', 'output' => ['error_class' => $ctx['error_class'] ?? 'recoverable']],
            'N026' => ['status' => 'completed', 'output' => ['repair_target' => 'rendering']],
            'N028' => ['status' => 'completed', 'output' => []],
            default => ['status' => 'failed', 'error' => "Unknown intelligence node {$nodeId}."],
        };
    }

    /** Pipeline stages return UPPERCASE statuses + a log array; the engine wants lowercase + a string. */
    private function runPipelineStage(string $nodeId): array
    {
        $result = $this->pipeline->runStage($nodeId, $this->pipelineCtx);
        $status = strtolower((string) ($result['status'] ?? 'completed'));
        if ($status === 'completed') {
            $this->pipelineCtx[$nodeId] = $result['output'] ?? [];
            $this->pipelineCtx['stage_results'][$nodeId] = $result;
        }
        $output = $result['output'] ?? [];
        // N014: the engine routes on output.verification_status (E018).
        if ($nodeId === 'N014') {
            $verified = (int) ($output['verified_count'] ?? 0);
            $total = (int) ($output['total_claims'] ?? 0);
            $output['verification_status'] = $verified === 0 ? 'unverified' : ($verified === $total ? 'verified' : 'partial');
        }
        return [
            'status' => $status,
            'output' => $output,
            'evidence' => $result['evidence'] ?? [],
            'claims' => $result['claims'] ?? [],
            'log' => implode("\n", (array) ($result['log'] ?? [])),
            'error' => $status === 'failed' ? implode("\n", (array) ($result['log'] ?? ['stage failed'])) : null,
        ];
    }

    // ------------------------------------------------------------------
    // N020 — report manifest
    // ------------------------------------------------------------------

    /**
     * Build the N020 manifest from the pipeline outputs.
     * Static + pure (no filesystem except the manifest write in runManifest)
     * so the JS mirror and the tests can exercise the same mapping.
     */
    public static function buildManifest(array $pipelineOutputs, array $input, string $runId): array
    {
        $tech = $pipelineOutputs['N008']['tech_findings'] ?? [];
        $causes = $pipelineOutputs['N017']['root_causes'] ?? [];
        $issues = [];
        foreach (array_values($tech) as $f) {
            $issues[] = [
                'key' => $f['key'] ?? '', 'module' => $f['module'] ?? '',
                'title' => $f['title'] ?? '', 'detail' => $f['detail'] ?? '',
                'fix' => $f['fix'] ?? '', 'severity' => $f['severity'] ?? '',
                'impact' => (int) ($f['impact'] ?? 3), 'effort' => (int) ($f['effort'] ?? 2),
                'confidence' => $f['confidence'] ?? 'Needs manual check',
                'pages' => $f['pages'] ?? [], 'templates' => $f['templates'] ?? [],
                'priority' => $f['wat_priority'] ?? null, 'category' => $f['wat_category'] ?? null,
                'evidence' => [],
            ];
        }
        $rootCauses = [];
        foreach (array_values($causes) as $c) {
            $rootCauses[] = [
                'key' => $c['key'] ?? '', 'title' => $c['title'] ?? '',
                'summary' => $c['summary'] ?? '', 'mechanism' => $c['mechanism'] ?? '',
                'fix_steps' => $c['fix_steps'] ?? [], 'evidence' => $c['evidence'] ?? [],
                'issue_keys' => $c['issue_keys'] ?? [],
                'pages_affected' => (int) ($c['pages_affected'] ?? 0),
                'impact' => (int) ($c['impact'] ?? 3), 'effort' => (int) ($c['effort'] ?? 2),
                'confidence' => $c['confidence_label'] ?? 'Needs manual check',
                'rank' => $c['wat_rank'] ?? null,
            ];
        }
        $urls = $input['urls'] ?? ($input['website'] ? [$input['website']] : []);
        $domain = null;
        if (isset($pipelineOutputs['N003']['domains'][0]['domain'])) {
            $domain = $pipelineOutputs['N003']['domains'][0]['domain'];
        } elseif (isset($urls[0])) {
            $domain = parse_url((string) $urls[0], PHP_URL_HOST) ?: (string) $urls[0];
        }
        $wat = [
            'summary' => $pipelineOutputs['N007']['summary'] ?? [],
            'issues' => $issues,
            'root_causes' => $rootCauses,
            'pages' => $pipelineOutputs['N007']['pages'] ?? [],
            'source' => $pipelineOutputs['N008']['wat_source'] ?? 'fallback',
            // v3 SEO Spider summary from N007 (counts only; full rows stay
            // in the WAT dashboard / CSV export).
            'spider' => $pipelineOutputs['N007']['spider'] ?? [],
            // Designed PDF is fetched later, at N022 (after the manifest
            // is built), so it is NOT in the manifest — it is recorded in
            // the N022 output and the run record instead.
        ];
        $fields = WatManifestMapper::mapToManifestFields($wat, [
            'company_name' => $input['business_name'] ?? $input['company_name'] ?? '',
            'website' => $domain ?? '',
        ]);

        $doc = [
            'category' => 'seo',
            'title' => $fields['document']['title'],
            'subtitle' => '',
            'company_name' => $input['business_name'] ?? $input['company_name'] ?? '',
            'client_name' => '',
            'company_details' => $input['location'] ?? '',
            'client_details' => '',
            'author' => 'AI Report Intelligence Engine',
            'template_id' => 'northstar',
            'accent' => null,
            'secondary' => '',
            'cover_style' => 'template',
            'typography' => 'Modern Sans',
            'orientation' => 'portrait',
            'paper' => 'A4',
            'sections' => $fields['sections'],
        ];
        $manifest = ReportManifest::build($doc, [], 'intelligence-run');
        $errors = ReportManifest::validate($manifest);
        if ($errors !== []) {
            throw new \RuntimeException('N020 manifest failed validation: '.implode('; ', $errors));
        }
        // Mapper sections carry the evidence refs; the core build (no
        // business-fact evidence) leaves them empty.
        $manifest['sections'] = $fields['sections'];
        $manifest['chart_datasets'] = $fields['chart_datasets'];
        $manifest['findings'] = $fields['findings'];
        $manifest['root_causes'] = $fields['root_causes'];
        $manifest['evidence'] = $fields['evidence'];
        $manifest['claims'] = $pipelineOutputs['N014']['verified_evidence'] ?? [];
        $manifest['ranked_recommendations'] = $pipelineOutputs['N019']['ranked_recommendations'] ?? [];
        $manifest['wat_source'] = $fields['wat_source'];
        $manifest['spider'] = $fields['spider'];
        $manifest['designed_pdf'] = $fields['designed_pdf'];
        $manifest['run_id'] = $runId;
        $manifest['design'] = null;
        $manifest['published_claims'] = [];
        return $manifest;
    }

    private function runManifest(array $ctx): array
    {
        $outputs = $ctx['outputs'] ?? $this->pipelineCtx;
        $manifest = self::buildManifest($outputs, $this->input, $this->runId);
        $this->manifest = $manifest;
        $this->writeJson('manifest.json', $manifest);
        return ['status' => 'completed', 'output' => ['manifest' => $manifest], 'log' => 'N020 manifest built: '.count($manifest['sections']).' sections, '.count($manifest['chart_datasets']).' chart datasets, '.count($manifest['claims']).' claims (wat_source: '.$manifest['wat_source'].').'];
    }

    // ------------------------------------------------------------------
    // N021 — design engine adapter
    // ------------------------------------------------------------------

    private function runDesign(array $ctx): array
    {
        $manifest = $this->manifest ?? self::buildManifest($ctx['outputs'] ?? [], $this->input, $this->runId);
        $design = DesignEngine::designDocument([
            'category' => 'seo',
            'tone' => 'formal',
            'company' => $this->input['business_name'] ?? '',
            'title' => $manifest['document']['title'] ?? '',
            'seed' => $this->runId,
        ]);
        $errors = DesignEngine::validateDesignSpec($design);
        if ($errors !== []) {
            return ['status' => 'failed', 'error' => 'Design spec invalid: '.implode('; ', $errors), 'error_class' => 'recoverable'];
        }
        $this->design = $design;
        $this->manifest = array_merge($manifest, ['design' => $design]);
        $this->writeJson('design.json', $design);
        $this->writeJson('manifest.json', $this->manifest);
        return ['status' => 'completed', 'output' => ['design' => $design], 'log' => "N021 design composed: {$design['tone']} tone, {$design['cover']['composition']} cover, {$design['typography']['pairing_label']} — charts stay on the standard palette."];
    }

    // ------------------------------------------------------------------
    // N022 — Paperform render (Dompdf via DocumentRenderer)
    // ------------------------------------------------------------------

    /** Manifest sections + chart datasets -> the document input generate-pdf takes. */
    public static function manifestToDocument(array $manifest, ?array $design = null): array
    {
        $design = $design ?? $manifest['design'] ?? null;
        $sections = [];
        foreach ($manifest['sections'] ?? [] as $s) {
            $body = (string) ($s['body'] ?? '');
            foreach ($manifest['chart_datasets'] ?? [] as $ds) {
                $target = match ($ds['id'] ?? '') {
                    'issues-by-priority' => 'Technical findings',
                    'site-inventory', 'pages-by-status' => 'Site health',
                    default => null,
                };
                if ($target === ($s['heading'] ?? '')) {
                    $rows = [];
                    foreach (($ds['labels'] ?? []) as $i => $label) {
                        $rows[] = $label.' | '.($ds['values'][$i] ?? 0);
                    }
                    $body .= "\n\n::: column ".($ds['title'] ?? 'Chart')."\n".implode("\n", $rows)."\n:::";
                }
            }
            if (($s['heading'] ?? '') === 'Action plan') {
                $rows = ['Rank | Recommendation | Score'];
                foreach ($manifest['ranked_recommendations'] ?? [] as $r) {
                    $rows[] = ($r['rank'] ?? '').' | '.str_replace('|', '/', (string) ($r['title'] ?? '')).' | '.number_format((float) ($r['score'] ?? 0), 4);
                }
                $body .= "\n\n".implode("\n", array_map(static fn (string $row): string => '| '.$row.' |', $rows));
            }
            $sections[] = ['heading' => $s['heading'] ?? '', 'body' => $body];
        }
        return [
            'category' => 'seo',
            'title' => $manifest['document']['title'] ?? 'Website Technical Audit',
            'subtitle' => $manifest['document']['subtitle'] ?? '',
            'company_name' => $manifest['business']['company_name'] ?? '',
            'company_details' => $manifest['business']['company_details'] ?? '',
            'client_name' => '',
            'client_details' => '',
            'author' => $manifest['business']['author'] ?? 'AI Report Intelligence Engine',
            'document_date' => gmdate('Y-m-d'),
            'reference' => $manifest['run_id'] ?? '',
            'footer_note' => 'AI Report Intelligence Engine — figures labelled by verification status; see the published manifest.',
            'template_id' => 'northstar',
            'accent' => $design['palette']['primary'] ?? '#1D65B8',
            'secondary' => $design['palette']['secondary'] ?? '',
            'cover_style' => $design['cover']['fallback_cover_style'] ?? 'template',
            'chart_palette' => 'standard',
            'typography' => $design['typography']['typography'] ?? 'Modern Sans',
            'orientation' => 'portrait',
            'paper' => 'A4',
            // Sample-data runs (Website Analysis Tool unreachable) are stamped DRAFT on every page.
            'status' => ($manifest['wat_source'] ?? 'live') === 'fallback' ? 'draft' : 'none',
            'include_cover' => true,
            'include_toc' => true,
            'page_numbers' => true,
            'include_signoff' => false,
            'sections' => $sections,
        ];
    }

    private function runRender(array $ctx): array
    {
        $manifest = $this->manifest ?? self::buildManifest($ctx['outputs'] ?? [], $this->input, $this->runId);
        $this->artifactId = 'art-'.$this->runId;
        // v3 designed PDF (best-effort, never fails the run): only when
        // the run used a live WAT crawl — the tool renders it by POSTing
        // crawl data to the platform's own Paperform API, so a fallback
        // run has nothing to design from. Options come from
        // input['designed_pdf'] (template_id, cover_style, accent,
        // typography, chart_palette, paper, company, author).
        $designed = $this->fetchDesignedPdf($ctx);
        if ($this->renderer === null) {
            return ['status' => 'completed', 'output' => [
                'artifact_id' => $this->artifactId, 'pdf_path' => null,
                'renderer' => 'paperform-dompdf',
                'designed_pdf' => $designed,
                'designed_pdf_path' => $this->designedPdfPath,
                'note' => 'No DocumentRenderer was injected, so no PDF bytes were rendered in this process; the published manifest is complete and the PDF is rendered by POST /api/generate-pdf from the same manifest document.',
            ], 'log' => 'N022 render deferred: no renderer injected (artifact '.$this->artifactId.' recorded, no PDF bytes).'.$designed['log']];
        }
        $doc = self::manifestToDocument($manifest, $this->design);
        $data = $this->renderer->prepare($doc, null, 'pdf');
        $pdf = $this->renderer->pdf($data);
        $this->pdfPath = 'storage/app/intelligence/runs/'.$this->runId.'/report.pdf';
        file_put_contents($this->runDir.'/report.pdf', $pdf);
        return ['status' => 'completed', 'output' => [
            'artifact_id' => $this->artifactId, 'pdf_path' => $this->pdfPath, 'renderer' => 'paperform-dompdf',
            'designed_pdf' => $designed,
            'designed_pdf_path' => $this->designedPdfPath,
        ], 'log' => 'N022 rendered '.$this->artifactId.' via Paperform Dompdf ('.strlen($pdf).' bytes).'.$designed['log']];
    }

    /**
     * Fetch the WAT v3 designed PDF for this run's crawl, best-effort.
     * Returns ['available' => bool, 'source' => 'live'|'fallback'|'skipped',
     * 'options' => [...], 'log' => '...']. On success the bytes are saved
     * as report-designed.pdf beside report.pdf and designedPdfPath is set.
     * Skipped when the crawl was a fallback (no live crawl to design from)
     * or no crawl id is known. Any failure is recorded, never thrown.
     */
    private function fetchDesignedPdf(array $ctx): array
    {
        $outputs = $ctx['outputs'] ?? [];
        $crawlId = (int) ($outputs['N007']['crawl_id'] ?? $this->pipelineCtx['N006']['crawl_id'] ?? 0);
        $watSource = $outputs['N008']['wat_source'] ?? $this->pipelineCtx['N008']['wat_source'] ?? 'fallback';
        $options = (array) ($this->input['designed_pdf'] ?? $this->input['config']['designed_pdf'] ?? []);
        if ($crawlId <= 0 || $watSource !== 'live') {
            return ['available' => false, 'source' => 'skipped', 'options' => $options,
                'log' => ' Designed PDF skipped: no live WAT crawl for this run.'];
        }
        try {
            $res = $this->wat->getDesignedReportPdf($crawlId, $options);
        } catch (\Throwable $e) {
            return ['available' => false, 'source' => 'fallback', 'options' => $options,
                'log' => ' Designed PDF unavailable: '.$e->getMessage()];
        }
        if (($res['source'] ?? 'fallback') !== 'live' || empty($res['pdf'])) {
            return ['available' => false, 'source' => 'fallback', 'options' => $options,
                'log' => ' Designed PDF unavailable: '.($res['fallback_reason'] ?? $res['note'] ?? 'WAT designed PDF not returned.').' The standard Paperform render above is unaffected.'];
        }
        if (! is_dir($this->runDir)) mkdir($this->runDir, 0775, true);
        file_put_contents($this->runDir.'/report-designed.pdf', $res['pdf']);
        $this->designedPdfPath = 'storage/app/intelligence/runs/'.$this->runId.'/report-designed.pdf';
        return ['available' => true, 'source' => 'live', 'options' => $res['options'] ?? $options,
            'path' => $this->designedPdfPath,
            'log' => ' Designed PDF fetched from the Website Analysis Tool (rendered via the platform Paperform, '.strlen($res['pdf']).' bytes).'];
    }

    // ------------------------------------------------------------------
    // N023 — QA gate
    // ------------------------------------------------------------------

    /**
     * QA checks (same list in frontend/src/lib/intelligence.js):
     * layout completeness (all expected sections present), chart data
     * present (every dataset has labels/values and at least one non-zero
     * value), and no unsupported claims (every claim verified or listed
     * in flagged_claims). min_confidence is the lowest supporting-evidence
     * confidence among verified claims (1.0 when there are no claims).
     */
    public static function qaCheck(array $manifest, array $claims, array $evidence): array
    {
        $issues = [];
        $have = array_column($manifest['sections'] ?? [], 'heading');
        foreach (self::EXPECTED_SECTIONS as $expected) {
            if (! in_array($expected, $have, true)) {
                $issues[] = "Missing section: {$expected}.";
            }
        }
        $datasets = $manifest['chart_datasets'] ?? [];
        if ($datasets === []) {
            $issues[] = 'No chart datasets in the manifest.';
        }
        foreach ($datasets as $ds) {
            if (empty($ds['labels']) || empty($ds['values'])) {
                $issues[] = "Chart dataset '".($ds['id'] ?? '?')."' has no data.";
            } elseif (array_sum(array_map('floatval', $ds['values'])) <= 0) {
                $issues[] = "Chart dataset '".($ds['id'] ?? '?')."' is all zeros.";
            }
        }
        $flagged = [];
        $verifiedConfidences = [];
        foreach ($claims as $claim) {
            if (($claim['verification_status'] ?? '') !== 'verified') {
                $flagged[] = $claim['id'] ?? '?';
                continue;
            }
            $best = 0.0;
            foreach ($evidence as $e) {
                if (($e['claim_id'] ?? null) === ($claim['id'] ?? null) && ($e['type'] ?? 'SUPPORTS') === 'SUPPORTS') {
                    $best = max($best, (float) ($e['confidence'] ?? 0));
                }
            }
            $verifiedConfidences[] = $best;
        }
        foreach ($claims as $claim) {
            if (! isset($claim['verification_status'])) {
                $issues[] = "Claim '".($claim['id'] ?? '?')."' has no verification status.";
            }
        }
        return [
            'pass' => $issues === [],
            'min_confidence' => $verifiedConfidences === [] ? 1.0 : round(min($verifiedConfidences), 4),
            'issues' => $issues,
            'flagged_claims' => $flagged,
        ];
    }

    private function runQa(array $ctx): array
    {
        $manifest = $this->manifest ?? self::buildManifest($ctx['outputs'] ?? [], $this->input, $this->runId);
        $claims = $manifest['claims'] ?? [];
        $evidence = $ctx['outputs']['N013']['evidence'] ?? $manifest['evidence'] ?? [];
        // N013 evidence carries claim_id + confidence; mapper evidence does
        // not — prefer the N013 rows when the engine has them.
        if (isset($ctx['outputs']['N013']['evidence'])) {
            $evidence = $ctx['outputs']['N013']['evidence'];
        }
        $qa = self::qaCheck($manifest, $claims, $evidence);
        $this->qa = $qa;
        $this->writeJson('qa.json', $qa);
        return ['status' => 'completed', 'output' => $qa,
            'log' => 'N023 QA '.($qa['pass'] ? 'passed' : 'FAILED').': min_confidence '.$qa['min_confidence'].', '.count($qa['flagged_claims']).' flagged claim(s), '.count($qa['issues']).' issue(s).'];
    }

    // ------------------------------------------------------------------
    // N024 — publishing (only verified claims labelled verified)
    // ------------------------------------------------------------------

    /** Label every claim for publication; verified ones keep 'verified', the rest are 'unverified'. */
    public static function publishManifest(array $manifest, array $verifiedClaims): array
    {
        $verifiedIds = array_column($verifiedClaims, 'id');
        $published = $manifest;
        $published['claims'] = array_map(static function (array $c) use ($verifiedIds): array {
            $c['published_label'] = in_array($c['id'] ?? null, $verifiedIds, true) ? 'verified' : 'unverified';
            return $c;
        }, $manifest['claims'] ?? []);
        $published['published_claims'] = array_values(array_filter(
            $published['claims'],
            static fn (array $c): bool => ($c['published_label'] ?? '') === 'verified'
        ));
        $published['published_at'] = gmdate('c');
        return $published;
    }

    private function runPublish(array $ctx): array
    {
        $manifest = $this->manifest ?? self::buildManifest($ctx['outputs'] ?? [], $this->input, $this->runId);
        $verified = $ctx['verified_claims'] ?? EvidenceGraph::verifiedClaimsOnly($manifest['claims'] ?? []);
        $published = self::publishManifest($manifest, $verified);
        $this->manifest = $published;
        $this->writeJson('published-manifest.json', $published);
        $this->writeJson('manifest.json', $published);
        return ['status' => 'completed', 'output' => [
            'published' => true,
            'artifact_id' => $this->artifactId ?? ('art-'.$this->runId),
            'pdf_path' => $this->pdfPath,
            'manifest_path' => 'storage/app/intelligence/runs/'.$this->runId.'/published-manifest.json',
            'published_claims' => array_column($published['published_claims'], 'id'),
        ], 'log' => 'N024 published: '.count($published['published_claims']).' verified claim(s) labelled verified, '.(count($published['claims']) - count($published['published_claims'])).' labelled unverified.'];
    }

    // ------------------------------------------------------------------

    private function writeJson(string $name, array $data): void
    {
        if (! is_dir($this->runDir)) {
            mkdir($this->runDir, 0775, true);
        }
        file_put_contents($this->runDir.'/'.$name, json_encode($data, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES));
    }
}
