<?php

namespace Tests\Unit;

use App\Support\DesignEngine;
use App\Support\IntelligenceRunner;
use App\Support\WorkflowEngine;
use PHPUnit\Framework\TestCase;

/**
 * Intelligence-run wiring: N020 manifest, N021 design, N023 QA gate,
 * N024 publishing, engine snapshot/restore (the approve() resume path
 * the controller uses), and the full run with a stub stageRunner.
 *
 * Written only — NOT run here: no PHP/Composer in this VM (see task
 * note), and PHP syntax is unlinted here. The Node suite
 * (frontend/test-intelligence.mjs) covers the same wiring against the JS
 * mirror and runs. HTTP-level tests (POST /api/intelligence/runs, the
 * approve/report endpoints) need a booted Laravel app — run them with
 * `php artisan test` on a machine with PHP/Composer; they are not in
 * this file because Tests\Unit here extends the plain PHPUnit TestCase.
 */
class IntelligenceRunTest extends TestCase
{
    // ------------------------------------------------------------------
    // Fixtures (mirror the WAT fallback sample the pipeline returns
    // when the Website Analysis Tool service is unreachable)
    // ------------------------------------------------------------------

    private function fakePipelineOutputs(): array
    {
        return [
            'N003' => ['domains' => [['domain' => 'acme-studio.example', 'url' => 'https://acme-studio.example', 'reachable' => false]]],
            'N007' => [
                'summary' => [
                    'site' => ['domain' => 'acme-studio.example', 'start_url' => 'https://acme-studio.example'],
                    'totals' => ['crawled' => 12, 'indexable' => 10, 'redirects' => 1, 'errors' => 1, 'sitemap' => 12],
                    'stats' => ['health' => 82, 'counts' => ['Critical' => 0, 'Quick win' => 2, 'Strategic' => 1, 'Nice to have' => 1]],
                    'psi' => [], 'gsc' => null,
                ],
                'pages' => [
                    ['url' => 'https://acme-studio.example/', 'status' => 200],
                    ['url' => 'https://acme-studio.example/services/a', 'status' => 200],
                    ['url' => 'https://acme-studio.example/old-page', 'status' => 404],
                ],
            ],
            'N008' => [
                'tech_findings' => [
                    ['id' => 'tech-1', 'key' => 'title-missing', 'module' => 'On-page', 'title' => '2 pages have no title',
                        'detail' => 'Pages without a <title> cannot rank properly.', 'fix' => 'Add a unique descriptive title.',
                        'severity' => 'high', 'impact' => 4, 'effort' => 1, 'confidence' => 'Confirmed', 'confidence_numeric' => 0.90,
                        'source' => 'Website Analysis Tool', 'pages' => ['https://acme-studio.example/services/a'],
                        'templates' => [], 'wat_priority' => 12.0, 'wat_category' => 'Quick win'],
                    ['id' => 'tech-2', 'key' => 'broken-internal', 'module' => 'On-page', 'title' => '1 broken internal link',
                        'detail' => 'A link points to a page that returns 404.', 'fix' => 'Update or remove the link.',
                        'severity' => 'medium', 'impact' => 3, 'effort' => 1, 'confidence' => 'Confirmed', 'confidence_numeric' => 0.90,
                        'source' => 'Website Analysis Tool', 'pages' => ['https://acme-studio.example/old-page'],
                        'templates' => [], 'wat_priority' => 7.5, 'wat_category' => 'Quick win'],
                    ['id' => 'tech-3', 'key' => 'slow-ttfb', 'module' => 'Performance', 'title' => 'Slow server response on 3 pages',
                        'detail' => 'Median response over 800 ms.', 'fix' => 'Enable full page caching.',
                        'severity' => 'medium', 'impact' => 3, 'effort' => 3, 'confidence' => 'Likely', 'confidence_numeric' => 0.65,
                        'source' => 'Website Analysis Tool', 'pages' => ['https://acme-studio.example/services/a'],
                        'templates' => [], 'wat_priority' => 3.1, 'wat_category' => 'Strategic'],
                ],
                'wat_source' => 'fallback',
            ],
            'N009' => ['content_findings' => [
                ['id' => 'content-1', 'key' => 'thin-content', 'module' => 'Content', 'title' => 'Thin content: https://acme-studio.example/services/a (210 words)',
                    'detail' => 'Page has under 300 words.', 'fix' => 'Expand the page.', 'severity' => 'medium',
                    'impact' => 3, 'effort' => 3, 'confidence' => 'Likely', 'confidence_numeric' => 0.65,
                    'source' => 'Website Analysis Tool', 'pages' => ['https://acme-studio.example/services/a']],
            ]],
            'N013' => ['evidence' => [
                ['id' => 'ev-1', 'claim_id' => 'claim-1', 'type' => 'SUPPORTS', 'source' => 'Website Analysis Tool', 'confidence' => 0.90],
                ['id' => 'ev-2', 'claim_id' => 'claim-2', 'type' => 'SUPPORTS', 'source' => 'Website Analysis Tool', 'confidence' => 0.90],
                ['id' => 'ev-3', 'claim_id' => 'claim-3', 'type' => 'SUPPORTS', 'source' => 'Website Analysis Tool', 'confidence' => 0.65],
                ['id' => 'ev-4', 'claim_id' => 'claim-4', 'type' => 'SUPPORTS', 'source' => 'Website Analysis Tool', 'confidence' => 0.65],
                ['id' => 'ev-5', 'claim_id' => 'claim-5', 'type' => 'SUPPORTS', 'source' => 'Website Analysis Tool', 'confidence' => 0.90],
            ]],
            'N014' => ['verified_evidence' => [
                ['id' => 'claim-1', 'text' => '2 pages have no title', 'verification_status' => 'verified', 'verified' => true],
                ['id' => 'claim-2', 'text' => '1 broken internal link', 'verification_status' => 'verified', 'verified' => true],
                ['id' => 'claim-3', 'text' => 'Slow server response on 3 pages', 'verification_status' => 'unverified', 'verified' => false],
                ['id' => 'claim-4', 'text' => 'Thin content: https://acme-studio.example/services/a (210 words)', 'verification_status' => 'unverified', 'verified' => false],
                ['id' => 'claim-5', 'text' => 'Missing title: https://acme-studio.example/services/a', 'verification_status' => 'verified', 'verified' => true],
            ], 'verified_count' => 3, 'total_claims' => 5],
            'N017' => ['root_causes' => [
                ['id' => 'root-cause-1', 'key' => 'template-gap-2', 'title' => 'The "/services/ pages" template does not output: title tag',
                    'summary' => '6 pages use this template.', 'mechanism' => 'One template file, not individual pages.',
                    'fix_steps' => ['Open the template that renders /services/* and add a title tag.'],
                    'evidence' => [['Missing' => 'title tag', 'Pages affected' => 2, 'Of' => 6]],
                    'issue_keys' => ['title-missing'], 'pages_affected' => 6, 'impact' => 4, 'effort' => 2,
                    'confidence' => 0.65, 'confidence_label' => 'Likely', 'status' => 'inferred', 'wat_rank' => 5.6],
            ]],
            'N019' => ['ranked_recommendations' => [
                ['id' => 'rec-1', 'title' => 'Fix: The "/services/ pages" template does not output: title tag', 'rank' => 1, 'score' => 0.6825],
                ['id' => 'rec-2', 'title' => 'Address: 2 pages have no title', 'rank' => 2, 'score' => 0.65],
                ['id' => 'rec-3', 'title' => 'Address: 1 broken internal link', 'rank' => 3, 'score' => 0.65],
                ['id' => 'rec-4', 'title' => 'Address: Missing title: https://acme-studio.example/services/a', 'rank' => 4, 'score' => 0.65],
            ]],
        ];
    }

    private function fakeInput(): array
    {
        return [
            'business_name' => 'Acme Studio',
            'business_id' => 'biz-acme',
            'urls' => ['https://acme-studio.example'],
            'location' => 'Lahore',
            'config' => [],
            'plan' => ['includes_company_research' => false, 'includes_competitors' => false],
        ];
    }

    /** Stub stageRunner: N001–N019 complete from the fixture; N020–N024 use the real wiring. */
    private function stubRunner(array $qaOverrides = [], ?callable $qaFactory = null): callable
    {
        $calls = [];
        return function (string $nodeId, array $ctx) use ($qaOverrides, $qaFactory, &$calls): array {
            $calls[$nodeId] = ($calls[$nodeId] ?? 0) + 1;
            $outputs = $this->fakePipelineOutputs();
            switch ($nodeId) {
                case 'N014':
                    return ['status' => 'completed', 'output' => array_merge($outputs['N014'], ['verification_status' => 'partial']), 'claims' => $outputs['N014']['verified_evidence']];
                case 'N020':
                    $manifest = IntelligenceRunner::buildManifest($outputs, $this->fakeInput(), 'run-test');
                    return ['status' => 'completed', 'output' => ['manifest' => $manifest]];
                case 'N021':
                    $design = DesignEngine::designDocument(['category' => 'seo', 'tone' => 'formal', 'company' => 'Acme Studio', 'title' => 'Website Technical Audit', 'seed' => 'run-test']);
                    return ['status' => 'completed', 'output' => ['design' => $design]];
                case 'N022':
                    return ['status' => 'completed', 'output' => ['artifact_id' => 'art-run-test', 'pdf_path' => null, 'renderer' => 'paperform-dompdf']];
                case 'N023':
                    if ($qaFactory !== null) {
                        return ['status' => 'completed', 'output' => $qaFactory($nodeId, $ctx, $calls[$nodeId])];
                    }
                    $manifest = IntelligenceRunner::buildManifest($outputs, $this->fakeInput(), 'run-test');
                    $qa = IntelligenceRunner::qaCheck($manifest, $outputs['N014']['verified_evidence'], $outputs['N013']['evidence']);
                    return ['status' => 'completed', 'output' => array_merge($qa, $qaOverrides)];
                case 'N024':
                    $manifest = IntelligenceRunner::buildManifest($outputs, $this->fakeInput(), 'run-test');
                    $published = IntelligenceRunner::publishManifest($manifest, $ctx['verified_claims'] ?? []);
                    return ['status' => 'completed', 'output' => ['published' => true, 'published_claims' => array_column($published['published_claims'], 'id')]];
                case 'N025':
                    return ['status' => 'completed', 'output' => ['error_class' => $ctx['error_class'] ?? 'recoverable']];
                case 'N026':
                    return ['status' => 'completed', 'output' => ['repair_target' => 'rendering']];
                case 'N028':
                    return ['status' => 'completed', 'output' => []];
                default:
                    return ['status' => 'completed', 'output' => $outputs[$nodeId] ?? []];
            }
        };
    }

    // ------------------------------------------------------------------
    // N020 manifest
    // ------------------------------------------------------------------

    public function test_manifest_contains_evidence_refs_and_chart_datasets(): void
    {
        $manifest = IntelligenceRunner::buildManifest($this->fakePipelineOutputs(), $this->fakeInput(), 'run-test');
        $this->assertSame(1, $manifest['manifest_version']);
        $this->assertSame('intelligence-run', $manifest['source']);
        $this->assertSame('Acme Studio', $manifest['business']['company_name']);
        $this->assertSame('fallback', $manifest['wat_source']);
        // A fallback (sample data) run opens with a notice so it can never pass as a real audit.
        $this->assertSame(['Sample data notice', ...IntelligenceRunner::EXPECTED_SECTIONS], array_column($manifest['sections'], 'heading'));
        $this->assertStringStartsWith('SAMPLE DATA', $manifest['document']['title']);
        $technical = null;
        foreach ($manifest['sections'] as $s) {
            if ($s['heading'] === 'Technical findings') $technical = $s;
        }
        $this->assertNotNull($technical);
        $this->assertNotEmpty($technical['evidence_refs'], 'Technical findings section must reference evidence.');
        $this->assertSame(['issues-by-priority', 'site-inventory', 'pages-by-status'], array_column($manifest['chart_datasets'], 'id'));
        foreach ($manifest['chart_datasets'] as $ds) {
            $this->assertSame('standard', $ds['chart_palette'], 'Chart datasets always use the standard palette.');
            $this->assertNotEmpty($ds['labels']);
            $this->assertSame(count($ds['labels']), count($ds['values']));
        }
        $this->assertCount(5, $manifest['claims']);
        $this->assertCount(4, $manifest['ranked_recommendations']);
        $this->assertSame(0.6825, $manifest['ranked_recommendations'][0]['score']);
        $this->assertNotEmpty($manifest['evidence']);
    }

    public function test_manifest_to_document_keeps_standard_chart_palette(): void
    {
        $manifest = IntelligenceRunner::buildManifest($this->fakePipelineOutputs(), $this->fakeInput(), 'run-test');
        $design = DesignEngine::designDocument(['category' => 'seo', 'tone' => 'formal', 'company' => 'Acme Studio', 'seed' => 'run-test']);
        $doc = IntelligenceRunner::manifestToDocument($manifest, $design);
        $this->assertSame('seo', $doc['category']);
        $this->assertSame('standard', $doc['chart_palette']);
        $this->assertCount(8, $doc['sections']); // 7 report sections + the sample data notice (fallback fixture)
        $this->assertSame('Sample data notice', $doc['sections'][0]['heading']);
        $this->assertSame('draft', $doc['status'], 'Sample-data runs are stamped DRAFT.');
        $this->assertStringContainsString('::: column Issues by priority', $doc['sections'][3]['body']);
        $this->assertStringContainsString('0.6825', $doc['sections'][7]['body'], 'Action plan carries the ranked recommendation scores.');
    }

    // ------------------------------------------------------------------
    // N023 QA gate
    // ------------------------------------------------------------------

    public function test_qa_check_flags_unverified_claims_but_passes_layout(): void
    {
        $outputs = $this->fakePipelineOutputs();
        $manifest = IntelligenceRunner::buildManifest($outputs, $this->fakeInput(), 'run-test');
        $qa = IntelligenceRunner::qaCheck($manifest, $outputs['N014']['verified_evidence'], $outputs['N013']['evidence']);
        $this->assertTrue($qa['pass'], 'Layout, sections and chart data are complete.');
        $this->assertSame(['claim-3', 'claim-4'], $qa['flagged_claims']);
        $this->assertSame(0.9, $qa['min_confidence'], 'Min confidence is over verified claims only.');
    }

    public function test_qa_check_fails_on_missing_section_and_empty_chart(): void
    {
        $manifest = ['sections' => [['heading' => 'Executive summary', 'body' => 'x', 'evidence_refs' => []]], 'chart_datasets' => []];
        $qa = IntelligenceRunner::qaCheck($manifest, [], []);
        $this->assertFalse($qa['pass']);
        $this->assertStringContainsString('Missing section', implode(' ', $qa['issues']));
        $this->assertStringContainsString('No chart datasets', implode(' ', $qa['issues']));
    }

    public function test_qa_gate_blocks_publish_below_0_8(): void
    {
        $engine = new WorkflowEngine();
        $result = $engine->run($this->fakeInput(), $this->stubRunner([
            'pass' => true, 'min_confidence' => 0.7, 'issues' => [], 'flagged_claims' => [],
        ]));
        $this->assertSame('WAITING_FOR_APPROVAL', $result['status'], 'QA pass at 0.7 must pause, not publish.');
        $this->assertSame('N027', $result['paused_node']);
        $this->assertNotSame('COMPLETED', $result['states']['N024']);
    }

    public function test_qa_gate_pauses_on_flagged_claims_and_approve_resumes_or_cancels(): void
    {
        $engine = new WorkflowEngine();
        $paused = $engine->run($this->fakeInput(), $this->stubRunner());
        $this->assertSame('WAITING_FOR_APPROVAL', $paused['status'], 'Unverified claims flag the run for approval.');
        $this->assertSame(['claim-3', 'claim-4'], $paused['outputs']['N023']['flagged_claims'] ?? null);
        $resumed = $engine->approve(true, 'operator@example.test');
        $this->assertTrue($resumed['ok']);
        $this->assertSame('COMPLETED', $resumed['status']);
        $this->assertSame('COMPLETED', $resumed['states']['N024']);

        $engine2 = new WorkflowEngine();
        $engine2->run($this->fakeInput(), $this->stubRunner());
        $rejected = $engine2->approve(false);
        $this->assertSame('CANCELLED', $rejected['status']);
        $this->assertSame('CANCELLED', $rejected['states']['N027']);
        $this->assertNotSame('COMPLETED', $rejected['states']['N024']);
    }

    public function test_qa_failure_routes_to_recovery_and_rerenders(): void
    {
        $engine = new WorkflowEngine();
        $result = $engine->run($this->fakeInput(), $this->stubRunner([], static function (string $id, array $ctx, int $n): array {
            return $n === 1
                ? ['pass' => false, 'min_confidence' => 0.4, 'issues' => ['Missing section: Action plan.'], 'flagged_claims' => []]
                : ['pass' => true, 'min_confidence' => 0.95, 'issues' => [], 'flagged_claims' => []];
        }));
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame(1, $result['attempts']['E031']);
        $this->assertSame('COMPLETED', $result['states']['N023']);
    }

    // ------------------------------------------------------------------
    // N024 publishing
    // ------------------------------------------------------------------

    public function test_publishing_labels_only_verified_claims_verified(): void
    {
        $outputs = $this->fakePipelineOutputs();
        $manifest = IntelligenceRunner::buildManifest($outputs, $this->fakeInput(), 'run-test');
        $verified = array_values(array_filter($outputs['N014']['verified_evidence'], static fn (array $c): bool => $c['verified']));
        $published = IntelligenceRunner::publishManifest($manifest, $verified);
        $this->assertSame(['claim-1', 'claim-2', 'claim-5'], array_column($published['published_claims'], 'id'));
        $labels = [];
        foreach ($published['claims'] as $c) {
            $labels[$c['id']] = $c['published_label'];
        }
        $this->assertSame('verified', $labels['claim-1']);
        $this->assertSame('unverified', $labels['claim-3']);
        $this->assertSame('unverified', $labels['claim-4']);
        $this->assertNotEmpty($published['published_at']);
    }

    // ------------------------------------------------------------------
    // Full run + snapshot/restore (the controller's approve path)
    // ------------------------------------------------------------------

    public function test_run_start_completes_all_nodes_with_stub_stage_runner(): void
    {
        $engine = new WorkflowEngine();
        $result = $engine->run($this->fakeInput(), $this->stubRunner([
            'pass' => true, 'min_confidence' => 0.95, 'issues' => [], 'flagged_claims' => [],
        ]));
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame('COMPLETED', $result['states']['N024']);
        $this->assertSame('COMPLETED', $result['states']['N020']);
        $this->assertSame('COMPLETED', $result['states']['N021']);
        $this->assertSame('COMPLETED', $result['states']['N022']);
        $this->assertSame('COMPLETED', $result['states']['N023']);
        $this->assertSame('SKIPPED', $result['states']['N027']);
        $this->assertSame(['claim-1', 'claim-2', 'claim-5'], array_column($result['published_claims'], 'id'));
    }

    public function test_engine_snapshot_restore_resumes_paused_run(): void
    {
        $runner = $this->stubRunner();
        $engine = new WorkflowEngine();
        $paused = $engine->run($this->fakeInput(), $runner);
        $this->assertSame('WAITING_FOR_APPROVAL', $paused['status']);
        $snapshot = $engine->snapshot();
        $this->assertSame('WAITING_FOR_APPROVAL', $snapshot['status']);
        $this->assertSame('N027', $snapshot['paused_node']);

        $resumed = new WorkflowEngine();
        $resumed->restore($snapshot, $this->stubRunner());
        $result = $resumed->approve(true, 'operator@example.test');
        $this->assertTrue($result['ok']);
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame('COMPLETED', $result['states']['N024']);
        $this->assertSame('COMPLETED', $result['states']['N027']);
    }

    public function test_design_engine_adapter_produces_valid_spec(): void
    {
        $design = DesignEngine::designDocument([
            'category' => 'seo', 'tone' => 'formal', 'company' => 'Acme Studio',
            'title' => 'Website Technical Audit — acme-studio.example', 'seed' => 'run-test',
        ]);
        $this->assertSame([], DesignEngine::validateDesignSpec($design));
        $this->assertSame('formal', $design['tone']);
        $this->assertSame('standard', $design['components']['chart_palette']);
    }
}
