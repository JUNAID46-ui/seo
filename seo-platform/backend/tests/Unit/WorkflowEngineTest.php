<?php

namespace Tests\Unit;

use App\Support\EvidenceGraph;
use App\Support\KnowledgeGraph;
use App\Support\RecommendationGraph;
use App\Support\RootCauseGraph;
use App\Support\StateMachine;
use App\Support\WorkflowEngine;
use PHPUnit\Framework\TestCase;

/**
 * Mirrors the engine checks in frontend/test-workflow.mjs.
 * Written only — NOT run here: no PHP/Composer in this VM (see task note),
 * and PHP syntax is unlinted here. The Node suite (36 tests) covers the
 * same semantics against the JS mirror and passes.
 */
class WorkflowEngineTest extends TestCase
{
    /** Default stub runner: every stage completes. */
    private function okRunner(array $overrides = []): callable
    {
        $calls = [];
        $runner = function (string $nodeId, array $ctx) use ($overrides, &$calls): array {
            $calls[$nodeId] = ($calls[$nodeId] ?? 0) + 1;
            if (isset($overrides[$nodeId])) {
                return $overrides[$nodeId]($nodeId, $ctx, $calls[$nodeId]);
            }
            switch ($nodeId) {
                case 'N014':
                    return ['status' => 'completed', 'output' => ['verification_status' => 'verified']];
                case 'N023':
                    return ['status' => 'completed', 'output' => ['pass' => true, 'min_confidence' => 0.95, 'issues' => [], 'flagged_claims' => []]];
                case 'N025':
                    return ['status' => 'completed', 'output' => ['error_class' => $ctx['error_class'] ?? 'recoverable']];
                case 'N026':
                    return ['status' => 'completed', 'output' => ['repair_target' => 'rendering']];
                case 'N028':
                    return ['status' => 'completed', 'output' => []];
                case 'N024':
                    return ['status' => 'completed', 'output' => ['published' => true]];
                default:
                    return ['status' => 'completed', 'output' => []];
            }
        };
        return $runner;
    }

    public function test_registry_counts_and_validation(): void
    {
        $this->assertSame([], WorkflowEngine::validateRegistry());
        $this->assertCount(28, WorkflowEngine::nodes());
        $this->assertCount(37, WorkflowEngine::edges());
        $this->assertSame('MERGE', WorkflowEngine::node('N012')['node_type']);
        $this->assertSame('600s soft deadline for optional inputs', WorkflowEngine::node('N012')['timeout']);
        $this->assertSame(2, WorkflowEngine::feedbackMaxAttempts('E031'));
        $this->assertSame(3, WorkflowEngine::feedbackMaxAttempts('E037'));
    }

    public function test_topological_levels_and_feedback_cycle(): void
    {
        $levels = WorkflowEngine::topologicalLevels();
        $levelOf = [];
        foreach ($levels as $i => $ids) {
            foreach ($ids as $id) {
                $levelOf[$id] = $i;
            }
        }
        $this->assertSame(0, $levelOf['N001']);
        $this->assertSame($levelOf['N008'], $levelOf['N009']);
        $this->assertGreaterThan($levelOf['N008'], $levelOf['N012']);
        $this->assertSame(count($levels) - 1, $levelOf['N024']);
        $this->expectException(\RuntimeException::class);
        WorkflowEngine::topologicalLevels(true);
    }

    public function test_happy_path_completes_and_outbox_transitions_are_declared(): void
    {
        $engine = new WorkflowEngine();
        $result = $engine->run(['business_name' => 'Acme'], $this->okRunner());
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame('COMPLETED', $result['states']['N024']);
        $this->assertSame('COMPLETED', $result['states']['N012']);
        $this->assertSame('SKIPPED', $result['states']['N027']);
        $this->assertSame('SKIPPED', $result['states']['N025']);
        foreach ($result['outbox'] as $event) {
            $this->assertSame('node_state_changed', $event['event']);
            $this->assertTrue(
                StateMachine::canTransition($event['from'], $event['to']),
                "{$event['node_id']}: {$event['from']} -> {$event['to']}"
            );
        }
    }

    public function test_merge_proceeds_without_n011_after_deadline(): void
    {
        $engine = new WorkflowEngine();
        $seenMerge = null;
        $runner = $this->okRunner([
            'N011' => static fn (): array => ['status' => 'skipped', 'error' => 'competitor branch timed out'],
            'N012' => static function (string $id, array $ctx) use (&$seenMerge): array {
                $seenMerge = $ctx['merge'];
                return ['status' => 'completed', 'output' => []];
            },
        ]);
        $result = $engine->run([], $runner, ['deadline_passed' => true]);
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame('COMPLETED', $result['states']['N012']);
        $this->assertSame('SKIPPED', $result['states']['N011']);
        $this->assertTrue($seenMerge['deadline_passed']);
        $this->assertSame(600, $seenMerge['deadline_seconds']);
        $this->assertNotContains('N011', $seenMerge['optional_included']);
    }

    public function test_merge_blocks_without_n008(): void
    {
        $engine = new WorkflowEngine();
        $runner = $this->okRunner([
            'N008' => static fn (): array => ['status' => 'failed', 'error' => 'crawl data missing', 'error_class' => 'fatal'],
        ]);
        $result = $engine->run([], $runner);
        $this->assertSame('FAILED', $result['status']);
        $this->assertNotSame('COMPLETED', $result['states']['N012']);
        $this->assertSame('FAILED', $result['states']['N008']);
    }

    public function test_feedback_e037_retries_transient_n014_then_succeeds(): void
    {
        $engine = new WorkflowEngine();
        $runner = $this->okRunner([
            'N014' => static function (string $id, array $ctx, int $n): array {
                return $n <= 2
                    ? ['status' => 'failed', 'error' => 'source timeout during cross check', 'error_class' => 'transient']
                    : ['status' => 'completed', 'output' => ['verification_status' => 'verified']];
            },
        ]);
        $result = $engine->run([], $runner);
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame(2, $result['attempts']['E037']);
        $this->assertSame('COMPLETED', $result['states']['N014']);
    }

    public function test_feedback_e037_max_attempts_exceeded_fails(): void
    {
        $engine = new WorkflowEngine();
        $runner = $this->okRunner([
            'N014' => static fn (): array => ['status' => 'failed', 'error' => 'source timeout', 'error_class' => 'transient'],
        ]);
        $result = $engine->run([], $runner);
        $this->assertSame('FAILED', $result['status']);
        $this->assertSame(3, $result['attempts']['E037']);
        $this->assertSame('FAILED', $result['states']['N014']);
    }

    public function test_feedback_e031_repairs_render_failure(): void
    {
        $engine = new WorkflowEngine();
        $runner = $this->okRunner([
            'N022' => static function (string $id, array $ctx, int $n): array {
                return $n === 1
                    ? ['status' => 'failed', 'error' => 'renderer returned an error', 'error_class' => 'recoverable']
                    : ['status' => 'completed', 'output' => ['artifact_id' => 'art-2']];
            },
        ]);
        $result = $engine->run([], $runner);
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame(1, $result['attempts']['E031']);
        $this->assertSame('COMPLETED', $result['states']['N022']);
    }

    public function test_feedback_e031_max_attempts_exceeded_fails(): void
    {
        $engine = new WorkflowEngine();
        $runner = $this->okRunner([
            'N022' => static fn (): array => ['status' => 'failed', 'error' => 'renderer returned an error', 'error_class' => 'recoverable'],
        ]);
        $result = $engine->run([], $runner);
        $this->assertSame('FAILED', $result['status']);
        $this->assertSame(2, $result['attempts']['E031']);
    }

    public function test_classify_error_hook_and_fatal_run(): void
    {
        $engine = new WorkflowEngine();
        $runner = $this->okRunner([
            'N014' => static function (string $id, array $ctx, int $n): array {
                if ($n === 1) {
                    throw new \RuntimeException('source timeout during cross check');
                }
                return ['status' => 'completed', 'output' => ['verification_status' => 'verified']];
            },
        ]);
        $result = $engine->run([], $runner, [
            'classifyError' => static fn (string $nodeId, string $error): string => str_contains($error, 'timeout') ? 'transient' : 'recoverable',
        ]);
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame(1, $result['attempts']['E037']);

        $fatal = new WorkflowEngine();
        $fatalRunner = $this->okRunner([
            'N022' => static fn (): array => ['status' => 'failed', 'error' => 'unsupported chart type', 'error_class' => 'fatal'],
        ]);
        $fatalResult = $fatal->run([], $fatalRunner);
        $this->assertSame('FAILED', $fatalResult['status']);
        $this->assertStringContainsString('fatal', $fatalResult['error']);
        $this->assertArrayHasKey('N021', $fatalResult['outputs'], 'partial artifacts kept');
    }

    public function test_qa_gate_pauses_and_approve_resumes_or_cancels(): void
    {
        $lowQa = static fn (): array => ['status' => 'completed', 'output' => ['pass' => true, 'min_confidence' => 0.7, 'issues' => [], 'flagged_claims' => ['C01']]];

        $engine = new WorkflowEngine();
        $paused = $engine->run([], $this->okRunner(['N023' => $lowQa]));
        $this->assertSame('WAITING_FOR_APPROVAL', $paused['status']);
        $this->assertSame('N027', $paused['paused_node']);
        $resumed = $engine->approve(true, 'operator@example.test');
        $this->assertTrue($resumed['ok']);
        $this->assertSame('COMPLETED', $resumed['status']);
        $this->assertSame('COMPLETED', $resumed['states']['N024']);

        $engine2 = new WorkflowEngine();
        $engine2->run([], $this->okRunner(['N023' => $lowQa]));
        $rejected = $engine2->approve(false);
        $this->assertSame('CANCELLED', $rejected['status']);
        $this->assertSame('CANCELLED', $rejected['states']['N027']);
        $this->assertNotSame('COMPLETED', $rejected['states']['N024']);
    }

    public function test_publishing_labels_only_verified_claims(): void
    {
        $engine = new WorkflowEngine();
        $seenVerified = null;
        $runner = $this->okRunner([
            'N024' => static function (string $id, array $ctx) use (&$seenVerified): array {
                $seenVerified = $ctx['verified_claims'];
                return ['status' => 'completed', 'output' => ['published' => true]];
            },
        ]);
        $result = $engine->run([
            'claims' => [
                ['id' => 'C01', 'verification_status' => 'verified'],
                ['id' => 'C02', 'verification_status' => 'unverified'],
            ],
        ], $runner);
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame(['C01'], array_column($seenVerified, 'id'));
        $this->assertSame(['C01'], array_column($result['published_claims'], 'id'));
    }

    public function test_evidence_rule(): void
    {
        $sample = [
            ['evidence_id' => 'EV01', 'relation' => 'SUPPORTS', 'confidence' => 0.86, 'source_id' => 'S01'],
            ['evidence_id' => 'EV03', 'relation' => 'SUPPORTS', 'confidence' => 0.97, 'source_id' => 'S03'],
            ['evidence_id' => 'EV02', 'relation' => 'CONTRADICTS', 'confidence' => 0.41, 'source_id' => 'S02'],
            ['evidence_id' => 'EV03', 'relation' => 'SUPERSEDES', 'target_evidence_id' => 'EV02'],
            ['evidence_id' => 'EV04', 'relation' => 'DUPLICATES', 'target_evidence_id' => 'EV01'],
        ];
        $verified = EvidenceGraph::verifyClaim('C01', $sample);
        $this->assertTrue($verified['verified']);
        $this->assertSame(2, $verified['independent_supports']);
        $this->assertSame([], $verified['unresolved_contradicts']);

        $blocked = EvidenceGraph::verifyClaim('C01', [
            ['evidence_id' => 'EV01', 'relation' => 'SUPPORTS', 'confidence' => 0.86, 'source_id' => 'S01'],
            ['evidence_id' => 'EV02', 'relation' => 'CONTRADICTS', 'confidence' => 0.41, 'source_id' => 'S02'],
        ]);
        $this->assertFalse($blocked['verified']);
        $this->assertSame(['EV02'], $blocked['unresolved_contradicts']);

        $dupes = EvidenceGraph::verifyClaim('C01', [
            ['evidence_id' => 'EV01', 'relation' => 'SUPPORTS', 'confidence' => 0.86, 'source_id' => 'S01'],
            ['evidence_id' => 'EV04', 'relation' => 'SUPPORTS', 'confidence' => 0.86, 'source_id' => 'S01'],
            ['evidence_id' => 'EV04', 'relation' => 'DUPLICATES', 'target_evidence_id' => 'EV01'],
        ]);
        $this->assertTrue($dupes['verified']);
        $this->assertSame(1, $dupes['independent_supports']);
    }

    public function test_root_cause_inferred_vs_confirmed(): void
    {
        $inferred = RootCauseGraph::inferRootCause([
            'finding' => 'MISSING_TITLE', 'cause' => 'METADATA_CONFIGURATION',
            'rule_match' => true, 'direct_evidence' => null, 'confidence' => 0.62,
        ]);
        $this->assertSame('INFERRED', $inferred['status']);
        $this->assertSame('Likely cause, not yet confirmed', $inferred['wording']);

        $confirmed = RootCauseGraph::inferRootCause([
            'finding' => 'MISSING_TITLE', 'cause' => 'METADATA_CONFIGURATION',
            'rule_match' => true, 'direct_evidence' => 'template config file shows an empty title field', 'confidence' => 0.91,
        ]);
        $this->assertSame('CONFIRMED', $confirmed['status']);
        $this->assertSame(0.85, RootCauseGraph::CONFIRMED_THRESHOLD);
        $this->assertSame('INFERRED', RootCauseGraph::inferRootCause([
            'rule_match' => true, 'direct_evidence' => 'x', 'confidence' => 0.84,
        ])['status']);
    }

    public function test_recommendation_scoring_and_order(): void
    {
        $registry = WorkflowEngine::registry();
        $sample = $registry['recommendation_graph']['sample'];
        $this->assertEqualsWithDelta(0.875, RecommendationGraph::scoreRecommendation($sample[0]), 0.001);

        $withDep = array_map(static function (array $r): array {
            $r['depends_on'] = $r['id'] === 'R001' ? ['R002'] : [];
            return $r;
        }, $sample);
        $this->assertSame(['R002', 'R001', 'R005', 'R003', 'R004'], array_column(RecommendationGraph::orderRecommendations($withDep), 'id'));

        $noDep = array_map(static function (array $r): array {
            $r['depends_on'] = [];
            return $r;
        }, $sample);
        $this->assertSame(['R001', 'R002', 'R005', 'R003', 'R004'], array_column(RecommendationGraph::orderRecommendations($noDep), 'id'));

        $this->expectException(\RuntimeException::class);
        RecommendationGraph::orderRecommendations([
            ['id' => 'A', 'impact' => 1, 'urgency' => 1, 'confidence' => 1, 'effort' => 0, 'depends_on' => ['B']],
            ['id' => 'B', 'impact' => 1, 'urgency' => 1, 'confidence' => 1, 'effort' => 0, 'depends_on' => ['A']],
        ]);
    }

    public function test_knowledge_graph(): void
    {
        $graph = new KnowledgeGraph();
        $this->assertCount(20, $graph->entities());
        $this->assertCount(25, $graph->relationships());
        $this->assertSame([], $graph->validate());
        $this->assertCount(8, $graph->outgoing('Business'));
        $this->assertNotNull($graph->findRelationship('BUSINESS_OWNS_DOMAIN'));
        $record = $graph->addRelationship('Evidence', 'Finding', 'EVIDENCE_SUPPORTS_FINDING', ['created_by_node' => 'N015']);
        $this->assertTrue($record['ok']);
        $this->assertSame('N015', $record['provenance']['created_by_node']);
        $this->assertNotEmpty($record['timestamps']['created_at']);
        $this->assertFalse($graph->addRelationship('Nope', 'Finding', 'X')['ok']);
    }
}
