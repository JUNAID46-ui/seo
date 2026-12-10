<?php

namespace Tests\Unit;

use App\Support\Acquisition\QualityEngine;
use PHPUnit\Framework\TestCase;

/**
 * Mirrors the quality-engine checks in frontend/test-acquisition-graph.mjs.
 * Written only — NOT run here: no PHP/Composer in this VM (see task note),
 * and PHP syntax is unlinted here. The Node suite (39 tests) covers the
 * same semantics against the JS mirror and passes.
 */
class AcquisitionQualityTest extends TestCase
{
    public function test_statuses_are_the_seven_spec_statuses(): void
    {
        $this->assertSame(
            ['VERIFIED', 'PARTIALLY_VERIFIED', 'UNVERIFIED', 'CONFLICTING', 'STALE', 'REJECTED', 'NOT_AVAILABLE'],
            QualityEngine::STATUSES
        );
    }

    public function test_three_measurements_stay_separate(): void
    {
        $assessment = QualityEngine::assessFact(
            ['field' => 'name', 'value' => 'Acme', 'source_id' => 'company_registry', 'fetched_at' => '2026-11-29T10:00:00Z', 'confidence' => 0.95],
            [['evidence_id' => 'EV01', 'relation' => 'SUPPORTS', 'confidence' => 0.95, 'source_id' => 'company_registry']],
            ['source_id' => 'company_registry'],
            ['name', 'website'],
            ['name', 'website']
        );
        $this->assertArrayHasKey('source_reliability', $assessment);
        $this->assertArrayHasKey('claim_confidence', $assessment);
        $this->assertArrayHasKey('data_completeness', $assessment);
        $this->assertArrayNotHasKey('score', $assessment);
        $this->assertArrayNotHasKey('quality_score', $assessment);
        $this->assertSame('VERIFIED', $assessment['status']);
        $this->assertSame(1.0, $assessment['data_completeness']);
        $source = QualityEngine::evaluateSource(['source_id' => 'company_registry']);
        $this->assertGreaterThanOrEqual(0.9, $source['source_reliability']);
    }

    public function test_llm_confidence_is_not_verification(): void
    {
        $result = QualityEngine::evaluateClaim(
            ['field' => 'name', 'value' => 'Acme', 'llm_confidence' => 0.99],
            []
        );
        $this->assertSame('UNVERIFIED', $result['status']);
        $this->assertContains(
            'llm_confidence present in the fact was ignored: LLM self-reported confidence is not verification.',
            $result['reasons']
        );
    }

    public function test_claim_confidence_thresholds(): void
    {
        $verified = QualityEngine::evaluateClaim([], [
            ['evidence_id' => 'EV01', 'relation' => 'SUPPORTS', 'confidence' => 0.9, 'source_id' => 'S01'],
        ]);
        $this->assertSame('VERIFIED', $verified['status']);
        $this->assertSame(1, $verified['independent_supports']);
        $partial = QualityEngine::evaluateClaim([], [
            ['evidence_id' => 'EV01', 'relation' => 'SUPPORTS', 'confidence' => 0.5, 'source_id' => 'S01'],
        ]);
        $this->assertSame('PARTIALLY_VERIFIED', $partial['status']);
        $conflicting = QualityEngine::evaluateClaim([], [
            ['evidence_id' => 'EV01', 'relation' => 'SUPPORTS', 'confidence' => 0.9, 'source_id' => 'S01'],
            ['evidence_id' => 'EV02', 'relation' => 'CONTRADICTS', 'confidence' => 0.9, 'source_id' => 'S02'],
        ]);
        $this->assertSame('CONFLICTING', $conflicting['status']);
        $this->assertSame(['EV02'], $conflicting['unresolved_contradicts']);
    }

    public function test_sourceless_fact_is_rejected(): void
    {
        $assessment = QualityEngine::assessFact(
            ['field' => 'phone', 'value' => '123', 'source_id' => '', 'fetched_at' => '2026-11-29T10:00:00Z', 'confidence' => 0.9],
            [],
            ['source_id' => 'unknown'],
            ['phone'],
            ['phone']
        );
        $this->assertSame('REJECTED', $assessment['status']);
    }

    public function test_conflict_equal_authority_escalates(): void
    {
        $now = gmdate('Y-m-d\TH:i:s\Z');
        $result = QualityEngine::resolveConflict([
            ['record_id' => 'R1', 'value' => '2012', 'source_id' => 'company_registry', 'retrieved_at' => $now, 'direct' => true],
            ['record_id' => 'R2', 'value' => '2015', 'source_id' => 'company_registry', 'retrieved_at' => $now, 'direct' => true],
        ]);
        $this->assertSame('escalated', $result['resolution']);
        $this->assertTrue($result['escalated']);
        $this->assertTrue($result['human_review']);
        $this->assertSame('CONFLICTING', $result['status']);
        $this->assertNull($result['winning_record']);
        $this->assertCount(2, $result['preserved']);
        $this->assertCount(6, $result['steps']);
    }

    public function test_conflict_higher_authority_direct_source_wins(): void
    {
        $now = gmdate('Y-m-d\TH:i:s\Z');
        $result = QualityEngine::resolveConflict([
            ['record_id' => 'R1', 'value' => '2012', 'source_id' => 'company_registry', 'retrieved_at' => $now, 'direct' => true],
            ['record_id' => 'R2', 'value' => '2015', 'source_id' => 'google_places', 'retrieved_at' => $now, 'direct' => false],
        ]);
        $this->assertSame('resolved', $result['resolution']);
        $this->assertFalse($result['escalated']);
        $this->assertSame('company_registry', $result['winning_record']['source_id']);
        $this->assertCount(2, $result['preserved'], 'The losing record is preserved, not deleted.');
    }

    public function test_freshness_per_type(): void
    {
        $twoDaysAgo = gmdate('Y-m-d\TH:i:s\Z', time() - 2 * 86400);
        $this->assertTrue(QualityEngine::isStale(['entity_type' => 'BusinessDomain', 'source_timestamp' => $twoDaysAgo]));
        $this->assertFalse(QualityEngine::isStale(['entity_type' => 'Business', 'source_timestamp' => $twoDaysAgo]));
        $this->assertFalse(QualityEngine::isStale(['entity_type' => 'RawSourceRecord', 'source_timestamp' => $twoDaysAgo]));
    }

    public function test_completeness_measurement(): void
    {
        $result = QualityEngine::evaluateCompleteness(['name'], ['name', 'website']);
        $this->assertSame(0.5, $result['data_completeness']);
        $this->assertSame(['website'], $result['missing']);
    }
}
