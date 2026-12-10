<?php

namespace Tests\Unit;

use App\Support\Acquisition\AcquisitionPipeline;
use PHPUnit\Framework\TestCase;

/**
 * Mirrors the pipeline checks in frontend/test-acquisition-graph.mjs.
 * Written only — NOT run here: no PHP/Composer in this VM (see task note),
 * and PHP syntax is unlinted here. The Node suite (39 tests) covers the
 * same semantics against the JS mirror and passes.
 */
class AcquisitionPipelineTest extends TestCase
{
    private const NOW = '2026-11-29T10:00:00Z';

    private function resp(string $sourceId, array $data, array $extra = []): array
    {
        return array_merge([
            'status' => 'ok', 'source_id' => $sourceId, 'fetched_at' => self::NOW,
            'data' => $data, 'evidence' => [], 'errors' => [], 'quota_used' => 1,
        ], $extra);
    }

    private function fact(string $field, mixed $value, string $sourceId, float $confidence = 0.9): array
    {
        return ['field' => $field, 'value' => $value, 'source_id' => $sourceId, 'fetched_at' => self::NOW, 'confidence' => $confidence];
    }

    public function test_validate_adapter_response_accepts_all_five_statuses(): void
    {
        foreach (['ok', 'partial', 'failed', 'needs_key', 'skipped'] as $status) {
            $this->assertSame([], AcquisitionPipeline::validateAdapterResponse($this->resp('x', [], ['status' => $status])));
        }
        $this->assertNotSame([], AcquisitionPipeline::validateAdapterResponse($this->resp('x', [], ['status' => 'bogus'])));
        $this->assertNotSame([], AcquisitionPipeline::validateAdapterResponse(['status' => 'ok']));
    }

    public function test_normalize_only_ok_and_partial_contribute(): void
    {
        $result = AcquisitionPipeline::normalizeEntities([
            'N004' => $this->resp('company_registry', ['business_name' => 'Acme', 'website' => 'https://acme.example']),
            'N005' => array_merge($this->resp('google_places', []), ['status' => 'needs_key']),
            'N016' => array_merge($this->resp('historical_web', []), ['status' => 'skipped']),
        ]);
        $this->assertSame([], $result['errors']);
        $types = array_column($result['entities'], 'type');
        $this->assertContains('business', $types);
        $this->assertContains('website', $types);
        $sources = array_column($result['entities'], 'source_id');
        $this->assertNotContains('google_places', $sources);
        $this->assertNotContains('historical_web', $sources);
    }

    public function test_name_similarity_alone_never_merges(): void
    {
        $mk = static fn (string $name, string $website): array => [
            'type' => 'business', 'fields' => ['name' => $name, 'website' => $website], 'facts' => [], 'source_id' => 'company_registry',
        ];
        $result = AcquisitionPipeline::resolveEntities([
            $mk('Company A', 'https://companya.example'),
            $mk('Company A LLC', 'https://company-a-llc.example'),
            $mk('Company A Services', 'https://companya.example'),
        ]);
        $this->assertCount(2, $result['entities']);
        $this->assertSame(1, $result['merges']);
        $merged = null;
        foreach ($result['entities'] as $entity) {
            if (isset($entity['originals']) && count($entity['originals']) === 2) {
                $merged = $entity;
            }
        }
        $this->assertNotNull($merged, 'Merged record must keep the source originals.');
        $this->assertFalse(AcquisitionPipeline::entitiesMatch($mk('Company A', 'https://a.example'), $mk('Company A LLC', 'https://b.example')));
        $this->assertTrue(AcquisitionPipeline::entitiesMatch($mk('Company A', 'https://a.example'), $mk('Company A', 'https://a.example')));
    }

    public function test_dedup_merges_sources_and_counts_once(): void
    {
        $entity = [
            'type' => 'business', 'fields' => ['name' => 'Acme', 'phone' => '+92-300-1234567'],
            'facts' => [
                $this->fact('phone', '+92-300-1234567', 'google_places', 0.8),
                $this->fact('phone', '+92-300-1234567', 'website_crawler', 0.9),
                $this->fact('name', 'Acme', 'google_places', 0.8),
            ],
            'source_id' => 'google_places',
        ];
        $result = AcquisitionPipeline::dedupFacts([$entity]);
        $this->assertSame(1, $result['duplicates_removed']);
        $this->assertCount(2, $result['entities'][0]['facts']);
        $phone = null;
        foreach ($result['entities'][0]['facts'] as $fact) {
            if ($fact['field'] === 'phone') {
                $phone = $fact;
            }
        }
        $this->assertNotNull($phone);
        $sourceIds = $phone['source_ids'];
        sort($sourceIds);
        $this->assertSame(['google_places', 'website_crawler'], $sourceIds);
        $this->assertSame(0.9, $phone['confidence']);
    }

    public function test_quality_rejects_sourceless_fact(): void
    {
        $result = AcquisitionPipeline::validateQuality([[
            'type' => 'business', 'fields' => [],
            'facts' => [
                $this->fact('phone', '123', '', 0.9),
                $this->fact('name', 'Acme', 'google_places', 0.9),
            ],
            'source_id' => 'google_places',
        ]]);
        $this->assertFalse($result['valid']);
        $this->assertCount(1, $result['rejected']);
        $this->assertStringContainsString('no source_id', $result['rejected'][0]['reason']);
        $this->assertCount(1, $result['entities'][0]['facts']);
    }

    public function test_evidence_one_record_per_fact(): void
    {
        $evidence = AcquisitionPipeline::generateEvidence([[
            'type' => 'business', 'fields' => ['name' => 'Acme'],
            'facts' => [$this->fact('name', 'Acme', 'google_places', 0.9)],
            'source_id' => 'google_places',
        ]]);
        $this->assertCount(1, $evidence);
        $this->assertSame('EV-0001', $evidence[0]['evidence_id']);
        $this->assertSame('name', $evidence[0]['fact']['field']);
        $this->assertSame('google_places', $evidence[0]['source_id']);
    }

    public function test_verification_supports_and_conflicts(): void
    {
        $good = AcquisitionPipeline::verifySources([[
            'type' => 'business', 'fields' => ['name' => 'Acme', 'website' => 'https://acme.example'],
            'facts' => [$this->fact('name', 'Acme', 'google_places', 0.9)],
            'source_id' => 'google_places',
        ]], []);
        $this->assertCount(1, $good['verified']);
        $this->assertCount(0, $good['unverified']);
        $conflicted = AcquisitionPipeline::verifySources([
            ['type' => 'business', 'fields' => ['name' => 'Acme', 'website' => 'https://x.example'], 'facts' => [$this->fact('phone', '111', 'google_places', 0.9)], 'source_id' => 'google_places'],
            ['type' => 'business', 'fields' => ['name' => 'Acme', 'website' => 'https://x.example'], 'facts' => [$this->fact('phone', '222', 'google_places', 0.9)], 'source_id' => 'google_places'],
        ], []);
        $this->assertCount(0, $conflicted['verified']);
        $this->assertGreaterThanOrEqual(1, count($conflicted['conflicts']));
        $this->assertTrue($conflicted['conflicts'][0]['resolution']['escalated']);
        $this->assertCount(2, $conflicted['conflicts'][0]['resolution']['preserved']);
    }

    public function test_completeness_gate_cases(): void
    {
        $entities = [[
            'type' => 'business', 'fields' => ['name' => 'Acme', 'website' => 'https://acme.example'],
            'facts' => [$this->fact('name', 'Acme', 'google_places'), $this->fact('website', 'https://acme.example', 'google_places')],
            'source_id' => 'google_places',
        ]];
        $states = ['N004' => 'COMPLETED', 'N005' => 'COMPLETED'];
        $ok = AcquisitionPipeline::completeness($entities, $states, ['business_name' => 'Acme'], false, ['N004', 'N005']);
        $this->assertTrue($ok['complete']);
        $this->assertSame(1.0, $ok['coverage']);
        $skipped = AcquisitionPipeline::completeness($entities, ['N004' => 'COMPLETED', 'N005' => 'SKIPPED'], ['business_name' => 'Acme'], false, ['N004', 'N005'], ['N005']);
        $this->assertTrue($skipped['complete']);
        $this->assertSame(1.0, $skipped['coverage']);
        $this->assertSame(1, $skipped['branches_skipped']);
        $noWebsite = AcquisitionPipeline::completeness($entities, $states, ['business_name' => 'Acme'], true, ['N004', 'N005']);
        $this->assertFalse($noWebsite['complete']);
        $this->assertContains('website_crawl', $noWebsite['missing_mandatory']);
    }

    public function test_metrics_carry_evidence_type(): void
    {
        $gsc = AcquisitionPipeline::metricsFromResponse('N009', $this->resp('search_console', ['clicks' => 10, 'impressions' => 100]));
        foreach ($gsc as $metric) {
            $this->assertSame('first-party', $metric['evidence_type']);
            $this->assertSame('google', $metric['search_engine']);
        }
        $serp = AcquisitionPipeline::metricsFromResponse('N011', $this->resp('serp_research', ['rankings' => [['url' => 'https://x.example/', 'position' => 2]]]));
        $this->assertSame('observed', $serp[0]['evidence_type']);
        $kw = AcquisitionPipeline::metricsFromResponse('N012', $this->resp('keyword_research', ['keywords' => [['keyword' => 'x', 'search_volume' => 100]]]));
        $this->assertSame('estimated', $kw[0]['evidence_type']);
    }

    public function test_schema_records_carry_common_fields(): void
    {
        $entities = [[
            'type' => 'business', 'fields' => ['name' => 'Acme', 'website' => 'https://acme.example'],
            'facts' => [$this->fact('name', 'Acme', 'google_places'), $this->fact('website', 'https://acme.example', 'google_places')],
            'source_id' => 'google_places',
        ]];
        $records = AcquisitionPipeline::toSchemaRecords(
            $entities,
            ['N005' => $this->resp('google_places', ['display_name' => 'Acme'])],
            ['run_id' => 'run-1', 'tenant_id' => 't-1', 'business_id' => 'b-1'],
            ['results' => []]
        );
        $this->assertSame(AcquisitionPipeline::SCHEMA_ENTITIES, array_keys($records));
        foreach ($records as $type => $list) {
            foreach ($list as $record) {
                foreach (AcquisitionPipeline::COMMON_FIELDS as $field) {
                    $this->assertArrayHasKey($field, $record, "{$type} record missing {$field}.");
                }
                $this->assertSame($type, $record['entity_type']);
            }
        }
        $this->assertCount(1, $records['Business']);
        $this->assertCount(1, $records['ResearchSource']);
        $this->assertCount(1, $records['RawSourceRecord']);
        $this->assertCount(1, $records['AcquisitionJob']);
    }

    public function test_persist_adds_all_thirteen_relationships(): void
    {
        $entities = [
            ['type' => 'business', 'fields' => ['name' => 'Acme', 'website' => 'https://acme.example'], 'facts' => [$this->fact('name', 'Acme', 'company_registry', 0.95)], 'source_id' => 'company_registry'],
            ['type' => 'website', 'fields' => ['domain' => 'acme.example', 'pages' => ['https://acme.example/']], 'facts' => [], 'source_id' => 'website_crawler'],
            ['type' => 'service', 'fields' => ['name' => 'Web Design', 'url' => 'https://acme.example/services'], 'facts' => [$this->fact('name', 'Web Design', 'website_crawler', 0.9)], 'source_id' => 'website_crawler'],
            ['type' => 'keyword', 'fields' => ['keyword' => 'web design'], 'facts' => [$this->fact('keyword', 'web design', 'keyword_research', 0.9)], 'source_id' => 'keyword_research'],
            ['type' => 'social_profile', 'fields' => ['platform' => 'LinkedIn', 'url' => 'https://linkedin.com/company/acme'], 'facts' => [], 'source_id' => 'social_discovery'],
            ['type' => 'competitor', 'fields' => ['name' => 'Rival', 'domain' => 'rival.example'], 'facts' => [], 'source_id' => 'serp_research'],
        ];
        $evidence = AcquisitionPipeline::generateEvidence($entities);
        $verification = AcquisitionPipeline::verifySources($entities, $evidence);
        $persisted = AcquisitionPipeline::persist($entities, $evidence, $verification, [
            'run_id' => 'run-1', 'tenant_id' => 't-1', 'business_id' => 'b-1',
            'identity' => ['business_name' => 'Acme'],
            'branch_results' => [
                'N004' => $this->resp('company_registry', []),
                'N005' => $this->resp('google_places', []),
            ],
        ]);
        $names = array_column($persisted['relationships'], 'relationship');
        foreach (['IDENTIFIED_BY', 'DISCOVERED_THROUGH', 'OWNS_DOMAIN', 'RESOLVES_TO', 'CONTAINS', 'DESCRIBES', 'TARGETS', 'HAS_PROFILE', 'HAS_COMPETITOR', 'SUPPORTS', 'PRODUCED', 'NORMALIZED_TO', 'VERIFIED_BY'] as $name) {
            $this->assertContains($name, $names, "Missing relationship {$name}.");
        }
        foreach ($persisted['relationships'] as $relationship) {
            $this->assertSame('N023', $relationship['provenance']['created_by_node']);
        }
    }
}
