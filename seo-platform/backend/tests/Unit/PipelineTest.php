<?php

namespace Tests\Unit;

use App\Support\Pipeline\LlmAdapter;
use App\Support\Pipeline\PipelineRunner;
use App\Support\Pipeline\WatManifestMapper;
use App\Support\WebsiteAnalysisClient;
use PHPUnit\Framework\TestCase;

/**
 * Unit tests for the intelligence pipeline stages N001–N019.
 *
 * WRITTEN ONLY — NOT RUN HERE: this VM has no PHP/Composer and no apt-get
 * installs are allowed, so `vendor/bin/phpunit` could not be executed.
 * Run with:  cd backend && vendor/bin/phpunit --filter PipelineTest
 *
 * Mirrors frontend/test-pipeline.mjs — keep the two in sync.
 */
class PipelineTest extends TestCase
{
    private function runner(?callable $watFetcher = null): PipelineRunner
    {
        $wat = new WebsiteAnalysisClient('http://localhost:8000', $watFetcher ?? function () {
            throw new \RuntimeException('connect ECONNREFUSED 127.0.0.1:8000');
        });
        return new PipelineRunner($wat, new LlmAdapter(null, null), sys_get_temp_dir().'/pipeline-test-runs');
    }

    public function test_stage_result_shape_matches_the_engine_contract(): void
    {
        $r = PipelineRunner::stageResult('COMPLETED', ['a' => 1], [['id' => 'ev-1']], [['id' => 'claim-1']], ['log']);
        $this->assertSame(['status', 'output', 'evidence', 'claims', 'log'], array_keys($r));
        $this->assertSame('COMPLETED', $r['status']);
        $this->assertSame('SKIPPED', PipelineRunner::skipped('nope')['status']);
        $this->assertSame('FAILED', PipelineRunner::failed('boom')['status']);
    }

    public function test_all_nineteen_stages_registered_with_optionals(): void
    {
        $this->assertCount(19, PipelineRunner::STAGES);
        $this->assertArrayHasKey('N001', PipelineRunner::STAGES);
        $this->assertArrayHasKey('N019', PipelineRunner::STAGES);
        $this->assertTrue(PipelineRunner::STAGES['N005'][2]);
        $this->assertTrue(PipelineRunner::STAGES['N010'][2]);
        $this->assertTrue(PipelineRunner::STAGES['N011'][2]);
        $this->assertFalse(PipelineRunner::STAGES['N012'][2]);
    }

    public function test_n001_needs_a_name_or_url(): void
    {
        $runner = $this->runner();
        $this->assertSame('FAILED', $runner->runStage('N001', ['input' => []])['status']);
        $ok = $runner->runStage('N001', ['input' => ['business_name' => 'Example Ltd', 'website' => 'https://example.com']]);
        $this->assertSame('COMPLETED', $ok['status']);
        $this->assertSame('Example Ltd', $ok['output']['business_name']);
    }

    public function test_n002_rule_based_identity_match(): void
    {
        $runner = $this->runner();
        $r = $runner->runStage('N002', [
            'N001' => ['business_name' => 'Acme', 'urls' => ['https://acme.example/']],
            'identity_candidates' => [
                ['business_id' => 'biz-1', 'name' => 'Acme', 'domain' => 'acme.example'],
                ['business_id' => 'biz-2', 'name' => 'Other Co', 'domain' => 'other.example'],
            ],
        ]);
        $this->assertSame('COMPLETED', $r['status']);
        $this->assertSame('biz-1', $r['output']['business_id']);
        $this->assertTrue($r['output']['matched_candidate']);
        $this->assertGreaterThanOrEqual(0.9, $r['output']['confidence']);
    }

    public function test_n012_merge_requires_n008_and_n009(): void
    {
        $runner = $this->runner();
        $this->assertSame('FAILED', $runner->runStage('N012', [])['status']);
        $r = $runner->runStage('N012', [
            'N008' => ['tech_findings' => [['id' => 'tech-1']], 'wat_source' => 'fallback'],
            'N009' => ['content_findings' => [['id' => 'content-1']]],
            'stage_results' => ['N005' => ['status' => 'SKIPPED'], 'N011' => ['status' => 'SKIPPED']],
        ]);
        $this->assertSame('COMPLETED', $r['status']);
        $ds = $r['output']['normalized_dataset'];
        $this->assertCount(1, $ds['tech_findings']);
        $this->assertCount(1, $ds['content_findings']);
        $this->assertSame([], $ds['company_facts']); // optional excluded
        $this->assertFalse($ds['optional_included']['company_research']);
    }

    public function test_n012_merge_includes_optional_inputs_when_completed(): void
    {
        $runner = $this->runner();
        $r = $runner->runStage('N012', [
            'N008' => ['tech_findings' => [], 'wat_source' => 'fallback'],
            'N009' => ['content_findings' => []],
            'N005' => ['facts' => [['id' => 'fact-1']]],
            'stage_results' => ['N005' => ['status' => 'COMPLETED'], 'N011' => ['status' => 'SKIPPED']],
        ]);
        $ds = $r['output']['normalized_dataset'];
        $this->assertCount(1, $ds['company_facts']);
        $this->assertTrue($ds['optional_included']['company_research']);
    }

    public function test_n014_verification_rule(): void
    {
        $ok = PipelineRunner::verifyClaim([['source' => 'Website Analysis Tool', 'confidence' => 0.9]], []);
        $this->assertTrue($ok['verified']);
        $this->assertSame('verified', $ok['verification_status']);

        $weak = PipelineRunner::verifyClaim([['source' => 'Website Analysis Tool', 'confidence' => 0.65]], []);
        $this->assertFalse($weak['verified']);

        $blocked = PipelineRunner::verifyClaim(
            [['source' => 'Website Analysis Tool', 'confidence' => 0.97]],
            [['type' => 'CONTRADICTS', 'resolved' => false]]
        );
        $this->assertFalse($blocked['verified']);
        $this->assertSame(1, $blocked['unresolved_contradictions']);

        $resolved = PipelineRunner::verifyClaim(
            [['source' => 'Website Analysis Tool', 'confidence' => 0.97]],
            [['type' => 'CONTRADICTS', 'resolved' => true]]
        );
        $this->assertTrue($resolved['verified']);
    }

    public function test_n014_confidence_label_mapping(): void
    {
        $this->assertSame(0.90, WatManifestMapper::confidenceToNumeric('Confirmed'));
        $this->assertSame(0.65, WatManifestMapper::confidenceToNumeric('Likely'));
        $this->assertSame(0.40, WatManifestMapper::confidenceToNumeric('Needs manual check'));
        // Only Confirmed reaches the 0.8 graph threshold on its own.
        $this->assertGreaterThanOrEqual(0.8, WatManifestMapper::confidenceToNumeric('Confirmed'));
        $this->assertLessThan(0.8, WatManifestMapper::confidenceToNumeric('Likely'));
    }

    public function test_n017_inferred_vs_confirmed(): void
    {
        $this->assertSame('confirmed', PipelineRunner::rootCauseStatus(0.91, true)['status']);
        $this->assertSame('inferred', PipelineRunner::rootCauseStatus(0.62, true)['status']);
        $this->assertSame('inferred', PipelineRunner::rootCauseStatus(0.91, false)['status']);
        $this->assertSame('confirmed', PipelineRunner::rootCauseStatus(0.85, true)['status']);
        $this->assertSame('inferred', PipelineRunner::rootCauseStatus(0.849, true)['status']);
        $this->assertStringContainsString('Likely cause, not yet confirmed', PipelineRunner::rootCauseStatus(0.62, false)['report_wording']);
    }

    public function test_n019_graph_scoring_formula(): void
    {
        // 0.35*0.9 + 0.25*0.9 + 0.25*0.92 + 0.15*(1-0.3) = 0.875
        $this->assertSame(0.875, PipelineRunner::scoreRecommendation(0.9, 0.9, 0.92, 0.3));
        $this->assertSame(0.0, PipelineRunner::scoreRecommendation(0, 0, 0, 1));
        $this->assertSame(1.0, PipelineRunner::scoreRecommendation(1, 1, 1, 0));
        $this->assertGreaterThan(
            PipelineRunner::scoreRecommendation(0.8, 0.8, 0.8, 0.9),
            PipelineRunner::scoreRecommendation(0.8, 0.8, 0.8, 0.2)
        );
        $this->assertSame(1.0, PipelineRunner::watScaleToUnit(5));
        $this->assertSame(0.2, PipelineRunner::watScaleToUnit(1));
    }

    public function test_n019_ranks_by_graph_score_not_wat_priority_label(): void
    {
        $runner = $this->runner();
        $r = $runner->runStage('N019', ['N018' => ['recommendations' => [
            ['id' => 'rec-1', 'impact' => 0.5, 'urgency' => 0.5, 'confidence' => 0.5, 'effort' => 0.5, 'wat_priority' => 99.9, 'wat_category' => 'Critical'],
            ['id' => 'rec-2', 'impact' => 0.9, 'urgency' => 0.9, 'confidence' => 0.9, 'effort' => 0.2, 'wat_priority' => 1.0, 'wat_category' => 'Nice to have'],
        ]]]);
        $this->assertSame('COMPLETED', $r['status']);
        $ranked = $r['output']['ranked_recommendations'];
        $this->assertSame('rec-2', $ranked[0]['id']);
        $this->assertSame(1, $ranked[0]['rank']);
        $this->assertSame(99.9, $ranked[1]['wat_priority']); // label carried, not used
        $this->assertGreaterThan($ranked[1]['score'], $ranked[0]['score']);
    }

    public function test_llm_adapter_falls_back_without_a_key(): void
    {
        $llm = new LlmAdapter(null, null);
        $this->assertFalse($llm->isConfigured());
        $this->assertNull($llm->completeJson('system', 'user'));
    }

    public function test_n015_persists_evidence_graph_json(): void
    {
        $base = sys_get_temp_dir().'/pipeline-test-runs-'.uniqid();
        $runner = new PipelineRunner(null, new LlmAdapter(null, null), $base);
        $r = $runner->runStage('N015', [
            'run_id' => 'run-test-1',
            'N014' => ['verified_evidence' => [['id' => 'claim-1', 'verified' => true]]],
            'N013' => ['evidence' => [['id' => 'ev-1']]],
            'N008' => ['wat_source' => 'fallback'],
        ]);
        $this->assertSame('COMPLETED', $r['status']);
        $this->assertStringContainsString('evidence-graph.json', $r['output']['path']);
        $this->assertFileExists($r['output']['path']);
        $graph = json_decode((string) file_get_contents($r['output']['path']), true);
        $this->assertSame('run-test-1', $graph['run_id']);
        $this->assertSame('fallback', $graph['provenance']['wat_source']);
    }

    public function test_run_all_completes_on_fallback_data(): void
    {
        $results = $this->runner()->runAll([
            'input' => ['business_name' => 'Example Ltd', 'website' => 'https://example.com'],
            'run_id' => 'run-test-all',
        ]);
        $this->assertSame('COMPLETED', $results['N001']['status']);
        $this->assertSame('SKIPPED', $results['N005']['status']);
        $this->assertSame('SKIPPED', $results['N010']['status']);
        $this->assertSame('SKIPPED', $results['N011']['status']);
        $this->assertSame('fallback', $results['N007']['output']['wat_source']);
        $this->assertSame('COMPLETED', $results['N012']['status']);
        $this->assertSame('COMPLETED', $results['N014']['status']);
        $this->assertGreaterThanOrEqual(1, $results['N014']['output']['total_claims']);
        $this->assertSame('COMPLETED', $results['N019']['status']);
        $this->assertNotEmpty($results['N019']['output']['ranked_recommendations']);
    }

    public function test_manifest_mapper_maps_tool_output_to_manifest_fields(): void
    {
        $mapped = WatManifestMapper::mapToManifestFields([
            'source' => 'live',
            'summary' => json_decode((string) file_get_contents(dirname(__DIR__, 2).'/resources/data/wat-manifest-contract.json'), true)['tool_output_example']['summary'],
            'issues' => json_decode((string) file_get_contents(dirname(__DIR__, 2).'/resources/data/wat-manifest-contract.json'), true)['tool_output_example']['issues_example'],
            'root_causes' => json_decode((string) file_get_contents(dirname(__DIR__, 2).'/resources/data/wat-manifest-contract.json'), true)['tool_output_example']['root_causes_example'],
            'pages' => WebsiteAnalysisClient::samplePages(),
        ], ['company_name' => 'Example Ltd']);
        $this->assertSame('seo', $mapped['document']['category']);
        $this->assertCount(7, $mapped['sections']);
        $this->assertCount(3, $mapped['chart_datasets']);
        $this->assertSame('Quick win', $mapped['findings'][0]['wat_category']);
        $this->assertSame(12.0, $mapped['findings'][0]['wat_priority']);
        $this->assertSame(0.9, $mapped['findings'][0]['evidence_confidence']);
        $this->assertSame('live', $mapped['wat_source']);
    }
}
