<?php

namespace Tests\Unit;

use App\Support\Acquisition\AcquisitionGraph;
use PHPUnit\Framework\TestCase;

/**
 * Mirrors the registry checks in frontend/test-acquisition-graph.mjs.
 * Written only — NOT run here: no PHP/Composer in this VM (see task note),
 * and PHP syntax is unlinted here. The Node suite (39 tests) covers the
 * same semantics against the JS mirror and passes.
 */
class AcquisitionGraphTest extends TestCase
{
    public function test_registry_counts_and_validation(): void
    {
        $this->assertSame([], AcquisitionGraph::validateRegistry());
        $this->assertCount(26, AcquisitionGraph::nodes());
        $this->assertCount(57, AcquisitionGraph::edges());
        // 34 control edges (E001-E034) plus the conditional F013 (N025 -> N026), which controlEdges() includes.
        $this->assertCount(35, AcquisitionGraph::controlEdges());
        $this->assertCount(12, AcquisitionGraph::failureEdges());
        $this->assertCount(10, AcquisitionGraph::fallbackEdges());
    }

    public function test_registry_node_ids_and_names(): void
    {
        $ids = array_map(static fn (array $n): string => $n['id'], AcquisitionGraph::nodes());
        $expected = [];
        for ($i = 1; $i <= 26; $i++) {
            $expected[] = 'N' . str_pad((string) $i, 3, '0', STR_PAD_LEFT);
        }
        $this->assertSame($expected, $ids);
        $this->assertSame('BUSINESS_INPUT_NODE', AcquisitionGraph::node('N001')['name']);
        $this->assertSame('DATA_NORMALIZATION_NODE', AcquisitionGraph::node('N017')['name']);
        $this->assertSame('DATA_COMPLETENESS_NODE', AcquisitionGraph::node('N024')['name']);
        $this->assertSame('ACQUISITION_FAILURE_NODE', AcquisitionGraph::node('N025')['name']);
        $this->assertSame('FALLBACK_SOURCE_NODE', AcquisitionGraph::node('N026')['name']);
    }

    public function test_mandatory_and_optional_nodes(): void
    {
        $this->assertSame(
            ['N001', 'N002', 'N003', 'N017', 'N018', 'N019', 'N020', 'N021', 'N022', 'N023', 'N024'],
            AcquisitionGraph::mandatoryNodes()
        );
        $this->assertSame(
            ['N004', 'N005', 'N007', 'N008', 'N009', 'N010', 'N011', 'N012', 'N013', 'N014', 'N015', 'N016'],
            AcquisitionGraph::branchNodes()
        );
        $this->assertTrue(AcquisitionGraph::node('N007')['preferred']);
        $this->assertTrue(AcquisitionGraph::isMandatory('N002'));
        $this->assertFalse(AcquisitionGraph::isMandatory('N005'));
        $this->assertTrue(AcquisitionGraph::isOptional('N005'));
    }

    public function test_n017_fan_in_and_pipeline_chain(): void
    {
        $fanIn = array_map(
            static fn (array $e): string => $e['source'],
            array_filter(AcquisitionGraph::incoming('N017'), static fn (array $e): bool => $e['kind'] === 'control')
        );
        sort($fanIn);
        $branches = AcquisitionGraph::branchNodes();
        sort($branches);
        $this->assertSame($branches, $fanIn);
        $chain = AcquisitionGraph::PIPELINE_CHAIN;
        for ($i = 0; $i < count($chain) - 1; $i++) {
            $found = false;
            foreach (AcquisitionGraph::outgoing($chain[$i]) as $e) {
                if ($e['target'] === $chain[$i + 1] && $e['kind'] === 'control') {
                    $found = true;
                }
            }
            $this->assertTrue($found, "Missing chain edge {$chain[$i]} -> {$chain[$i + 1]}.");
        }
    }

    public function test_failure_and_fallback_edges(): void
    {
        $failureSources = array_map(static fn (array $e): string => $e['source'], AcquisitionGraph::failureEdges());
        sort($failureSources);
        $branches = AcquisitionGraph::branchNodes();
        sort($branches);
        $this->assertSame($branches, $failureSources);
        $route = false;
        foreach (AcquisitionGraph::outgoing('N025') as $e) {
            if ($e['target'] === 'N026') {
                $route = true;
            }
        }
        $this->assertTrue($route, 'Missing route edge N025 -> N026.');
        $this->assertNull(AcquisitionGraph::fallbackFor('N011'));
        $this->assertNull(AcquisitionGraph::fallbackFor('N013'));
        $this->assertSame('N010', AcquisitionGraph::fallbackFor('N009')['id']);
        $this->assertSame('N011', AcquisitionGraph::fallbackFor('N010')['id']);
        $this->assertSame('N005', AcquisitionGraph::fallbackFor('N004')['id']);
    }

    public function test_topological_levels(): void
    {
        $levels = AcquisitionGraph::topologicalLevels();
        $levelOf = [];
        foreach ($levels as $i => $ids) {
            foreach ($ids as $id) {
                $levelOf[$id] = $i;
            }
        }
        $this->assertSame(0, $levelOf['N001']);
        foreach (AcquisitionGraph::branchNodes() as $branch) {
            $this->assertGreaterThan($levelOf[$branch], $levelOf['N017'], "N017 must come after {$branch}.");
        }
        $this->assertSame(count($levels) - 1, $levelOf['N024']);
        $this->assertCount(26, AcquisitionGraph::topologicalOrder());
    }

    public function test_fallback_chains_are_in_order(): void
    {
        $this->assertSame(
            ['official_website', 'company_registry', 'google_places', 'licensed_provider', 'manual_confirmation'],
            AcquisitionGraph::fallbackChain('identity')
        );
        $this->assertSame(
            ['user_domain', 'search_result', 'directory', 'manual'],
            AcquisitionGraph::fallbackChain('website_discovery')
        );
        $this->assertSame(
            ['search_console', 'bing_webmaster', 'licensed_serp', 'unavailable'],
            AcquisitionGraph::fallbackChain('search_intelligence')
        );
    }

    public function test_decide_fallback(): void
    {
        $this->assertSame('fail', AcquisitionGraph::decideFallback('N002', 'fatal')['route']);
        $this->assertSame('skip', AcquisitionGraph::decideFallback('N005', 'fatal')['route']);
        $decision = AcquisitionGraph::decideFallback('N005', 'recoverable');
        $this->assertSame('fallback', $decision['route']);
        $this->assertSame('N004', $decision['fallback_node_id']);
        $this->assertSame('skip', AcquisitionGraph::decideFallback('N011', 'recoverable')['route']);
        $this->assertSame('N010', AcquisitionGraph::decideFallback('N009', 'transient')['fallback_node_id']);
    }

    public function test_classify_error(): void
    {
        $this->assertSame('transient', AcquisitionGraph::classifyError('source timeout after 30s'));
        $this->assertSame('transient', AcquisitionGraph::classifyError('rate limit exceeded'));
        $this->assertSame('fatal', AcquisitionGraph::classifyError('invalid api key'));
        $this->assertSame('recoverable', AcquisitionGraph::classifyError('something odd happened'));
        $this->assertSame('recoverable', AcquisitionGraph::classifyError('key not configured', 'needs_key'));
        $this->assertSame('fatal', AcquisitionGraph::classifyError('x', 'fatal'));
    }
}
