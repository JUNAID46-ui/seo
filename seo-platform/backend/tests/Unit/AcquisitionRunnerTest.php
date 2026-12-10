<?php

namespace Tests\Unit;

use App\Support\Acquisition\AcquisitionRunner;
use PHPUnit\Framework\TestCase;

/**
 * Mirrors the runner checks in frontend/test-acquisition-graph.mjs.
 * Written only — NOT run here: no PHP/Composer in this VM (see task note),
 * and PHP syntax is unlinted here. The Node suite (39 tests) covers the
 * same semantics against the JS mirror and passes.
 *
 * Adapter stubs return the common adapter response; the 'skipped'
 * status (CommonCrawl historical data not needed) is a clean
 * non-failure, not missing data.
 */
class AcquisitionRunnerTest extends TestCase
{
    private const NOW = '2026-11-29T10:00:00Z';

    private array $input = ['company_name' => 'Acme Studio', 'location' => 'Lahore, Pakistan', 'website' => 'https://acme.example'];

    private function resp(string $sourceId, array $data, array $extra = []): array
    {
        return array_merge([
            'status' => 'ok', 'source_id' => $sourceId, 'fetched_at' => self::NOW,
            'data' => $data, 'evidence' => [], 'errors' => [], 'quota_used' => 1,
        ], $extra);
    }

    private function failedResp(string $sourceId, string $message): array
    {
        return ['status' => 'failed', 'source_id' => $sourceId, 'fetched_at' => self::NOW,
            'data' => [], 'evidence' => [], 'errors' => [$message], 'quota_used' => 0];
    }

    /** @return array{0: array<string, callable>, 1: \stdClass} adapters + call tracker */
    private function okAdapters(array $overrides = []): array
    {
        $tracker = new \stdClass();
        $tracker->calls = [];
        $wrap = function (string $sourceId, callable $fn) use ($tracker): callable {
            return function (array $input) use ($tracker, $sourceId, $fn): array {
                $tracker->calls[$sourceId] = ($tracker->calls[$sourceId] ?? 0) + 1;
                return $fn($input);
            };
        };
        $adapters = [
            'identity' => $wrap('identity', fn (): array => $this->resp('identity', [
                'business_name' => 'Acme Studio', 'official_domain' => 'https://acme.example',
                'website' => 'https://acme.example', 'identity_confidence' => 0.92, 'location' => 'Lahore, Pakistan',
            ])),
            'company_registry' => $wrap('company_registry', fn (): array => $this->resp('company_registry', [
                'business_name' => 'Acme Studio', 'legal_name' => 'Acme Studio (Pvt) Ltd',
                'registration_number' => 'REG-123', 'jurisdiction' => 'Pakistan',
                'website' => 'https://acme.example', 'address' => 'Main Boulevard, Lahore, Pakistan',
            ], ['evidence' => [['fact' => 'legal_name', 'value' => 'Acme Studio (Pvt) Ltd', 'confidence' => 0.95]]])),
            'google_places' => $wrap('google_places', fn (): array => $this->resp('google_places', [
                'display_name' => 'Acme Studio', 'formatted_address' => 'Main Boulevard, Lahore, Pakistan',
                'rating' => 4.5, 'user_rating_count' => 120, 'website' => 'https://acme.example', 'phone' => '+92 300 1234567',
            ])),
            'website_crawler' => $wrap('website_crawler', fn (): array => $this->resp('website_crawler', [
                'name' => 'Acme Studio', 'website' => 'https://acme.example', 'phone' => '+92-300-1234567',
                'email' => 'hello@acme.example', 'description' => 'A web design studio in Lahore.',
                'services' => [['name' => 'Web Design', 'description' => 'Design', 'url' => 'https://acme.example/services/web-design', 'category' => 'Design']],
                'pages' => [['url' => 'https://acme.example/'], ['url' => 'https://acme.example/about']],
            ])),
            'pagespeed' => $wrap('pagespeed', fn (): array => $this->resp('pagespeed', ['website' => 'https://acme.example', 'performance_score' => 92])),
            'search_console' => $wrap('search_console', fn (): array => $this->resp('search_console', [
                'clicks' => 1200, 'impressions' => 45000, 'ctr' => 0.027, 'position' => 8.2,
                'metrics' => [['query' => 'web design', 'clicks' => 100, 'impressions' => 2000]],
            ])),
            'bing_webmaster' => $wrap('bing_webmaster', fn (): array => $this->resp('bing_webmaster', ['clicks' => 300, 'impressions' => 9000])),
            'serp_research' => $wrap('serp_research', fn (): array => $this->resp('serp_research', [
                'competitors' => [['name' => 'Rival Co', 'domain' => 'rival.example', 'service_overlap' => 0.8, 'confidence' => 0.85, 'discovery_source' => 'serp']],
                'rankings' => [['url' => 'https://acme.example/', 'position' => 3, 'keyword' => 'web design lahore']],
            ])),
            'keyword_research' => $wrap('keyword_research', fn (): array => $this->resp('keyword_research', [
                'keywords' => [['keyword' => 'web design lahore', 'search_volume' => 880, 'difficulty' => 0.4, 'cpc' => 1.2]],
            ])),
            'social_discovery' => $wrap('social_discovery', fn (): array => $this->resp('social_discovery', [
                'social_profiles' => [['platform' => 'LinkedIn', 'url' => 'https://linkedin.com/company/acme-studio', 'name' => 'Acme Studio']],
            ])),
            'review_source' => $wrap('review_source', fn (): array => $this->resp('review_source', [
                'aggregate_rating' => 4.5, 'review_count' => 120,
                'reviews' => [['rating' => 5, 'text' => 'Great service', 'date' => '2026-11-01', 'url' => 'https://reviews.example/r1', 'author' => 'Ayesha']],
            ])),
            'historical_web' => $wrap('historical_web', fn (): array => $this->resp('historical_web', ['domain' => 'acme.example', 'captures' => 12, 'first_capture' => '2020-01-15'])),
        ];
        foreach ($overrides as $key => $fn) {
            $adapters[$key] = $wrap($key, $fn);
        }
        return [$adapters, $tracker];
    }

    private function runDir(string $suffix): string
    {
        return sys_get_temp_dir() . '/acq-test-' . $suffix . '-' . uniqid();
    }

    public function test_happy_path_completes(): void
    {
        [$adapters] = $this->okAdapters();
        $runner = new AcquisitionRunner('run-happy', $this->input, $this->runDir('happy'));
        $result = $runner->run($adapters);
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame('complete', $result['completeness']);
        $this->assertSame(1.0, $result['completeness_report']['coverage']);
        $this->assertSame('COMPLETED', $result['states']['N024']);
        foreach (['N004', 'N005', 'N007', 'N008', 'N009', 'N010', 'N011', 'N012', 'N013', 'N014', 'N015', 'N016'] as $branch) {
            $this->assertSame('COMPLETED', $result['states'][$branch], "{$branch} should complete.");
        }
        $this->assertSame('acme.example', $result['domain']);
        $this->assertSame('user_domain', $result['domain_step']);
        $this->assertGreaterThan(0, count($result['verification']['verified']));
    }

    public function test_optional_failure_does_not_stop_branches(): void
    {
        [$adapters] = $this->okAdapters([
            'company_registry' => fn (): array => $this->failedResp('company_registry', 'registry timeout'),
            'google_places' => fn (): array => $this->failedResp('google_places', 'places timeout'),
        ]);
        $runner = new AcquisitionRunner('run-opt-fail', $this->input, $this->runDir('opt'));
        $result = $runner->run($adapters);
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame('SKIPPED', $result['states']['N004']);
        $this->assertSame('SKIPPED', $result['states']['N005']);
        $this->assertSame('COMPLETED', $result['states']['N007']);
        $this->assertArrayHasKey('N004', $result['failures']);
    }

    public function test_pagespeed_needs_key_recovers_via_crawler(): void
    {
        [$adapters] = $this->okAdapters([
            'pagespeed' => fn (): array => array_merge($this->resp('pagespeed', []), ['status' => 'needs_key', 'errors' => ['PageSpeed key not configured']]),
        ]);
        $runner = new AcquisitionRunner('run-fallback', $this->input, $this->runDir('fb'));
        $result = $runner->run($adapters);
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame('COMPLETED', $result['states']['N008']);
        $this->assertSame('N007', $result['outputs']['N008']['fallback_from']);
        $this->assertSame('website_crawler', $result['branch_results']['N008']['source_id']);
    }

    public function test_search_intelligence_chain_and_meaning_guard(): void
    {
        [$adapters] = $this->okAdapters([
            'search_console' => fn (): array => $this->failedResp('search_console', 'GSC timeout'),
            'bing_webmaster' => fn (): array => $this->failedResp('bing_webmaster', 'Bing timeout'),
        ]);
        $runner = new AcquisitionRunner('run-search-chain', $this->input, $this->runDir('search'));
        $result = $runner->run($adapters);
        $this->assertSame('COMPLETED', $result['states']['N009']);
        $this->assertSame(['N010', 'N011'], $result['outputs']['N009']['fallback_chain']);
        $this->assertContains('clicks', $result['outputs']['N009']['meaning_guard']['downgraded_fields']);
        $this->assertSame('serp_research', $result['branch_results']['N009']['source_id']);
    }

    public function test_search_chain_exhausted_marks_unavailable(): void
    {
        [$adapters] = $this->okAdapters([
            'search_console' => fn (): array => $this->failedResp('search_console', 'GSC timeout'),
            'bing_webmaster' => fn (): array => $this->failedResp('bing_webmaster', 'Bing timeout'),
            'serp_research' => fn (): array => $this->failedResp('serp_research', 'SERP provider down'),
        ]);
        $runner = new AcquisitionRunner('run-search-unavail', $this->input, $this->runDir('unavail'));
        $result = $runner->run($adapters);
        $this->assertSame('SKIPPED', $result['states']['N009']);
        $this->assertSame('unavailable', $result['outputs']['N009']['search_intelligence_status']);
        $this->assertArrayNotHasKey('N009', $result['branch_results']);
    }

    public function test_skipped_is_a_clean_non_failure(): void
    {
        [$adapters] = $this->okAdapters([
            'historical_web' => fn (): array => array_merge($this->resp('historical_web', []), ['status' => 'skipped']),
        ]);
        $runner = new AcquisitionRunner('run-skipped', $this->input, $this->runDir('skipped'));
        $result = $runner->run($adapters);
        $this->assertSame('COMPLETED', $result['status']);
        $this->assertSame('complete', $result['completeness']);
        $this->assertSame('SKIPPED', $result['states']['N016']);
        $this->assertArrayNotHasKey('N016', $result['failures']);
        $this->assertSame(['N016'], $result['clean_skipped']);
        $this->assertSame(1.0, $result['completeness_report']['coverage']);
        $this->assertArrayNotHasKey('N016', $result['branch_results']);
    }

    public function test_identity_failure_fails_run(): void
    {
        [$adapters] = $this->okAdapters([
            'identity' => fn (): array => $this->failedResp('identity', 'identity resolver failed'),
        ]);
        $runner = new AcquisitionRunner('run-ident-fail', $this->input, $this->runDir('ident'));
        $result = $runner->run($adapters);
        $this->assertSame('FAILED', $result['status']);
        $this->assertSame('FAILED', $result['states']['N002']);
    }

    public function test_identity_below_threshold_pauses_then_resumes(): void
    {
        [$adapters] = $this->okAdapters([
            'identity' => fn (): array => $this->resp('identity', [
                'business_name' => 'Acme Studio', 'official_domain' => 'https://acme.example',
                'website' => 'https://acme.example', 'identity_confidence' => 0.5,
            ]),
        ]);
        $runner = new AcquisitionRunner('run-pending-ident', $this->input, $this->runDir('pending'));
        $paused = $runner->run($adapters);
        $this->assertSame('PENDING_IDENTITY', $paused['status']);
        $this->assertSame('N002', $paused['paused_node']);
        $resumed = $runner->resumeWithConfirmedIdentity(['business_name' => 'Acme Studio', 'website' => 'https://acme.example'], $adapters);
        $this->assertTrue($resumed['ok']);
        $this->assertSame('COMPLETED', $resumed['status']);
        $this->assertSame('human_confirmed', $resumed['identity']['verification_status']);
    }

    public function test_website_crawl_failure_is_partial_never_complete(): void
    {
        [$adapters] = $this->okAdapters([
            'website_crawler' => fn (): array => $this->failedResp('website_crawler', 'crawl failed'),
            'historical_web' => fn (): array => $this->failedResp('historical_web', 'no captures'),
        ]);
        $runner = new AcquisitionRunner('run-partial', $this->input, $this->runDir('partial'));
        $result = $runner->run($adapters);
        $this->assertSame('PARTIAL', $result['status']);
        $this->assertSame('partial', $result['completeness']);
        $this->assertContains('website_crawl', $result['completeness_report']['missing_mandatory']);
        $this->assertSame('COMPLETED', $result['states']['N024']);
    }

    public function test_merge_gate_all_branches_fail(): void
    {
        $failAll = [];
        foreach (['company_registry', 'google_places', 'website_crawler', 'pagespeed', 'search_console', 'bing_webmaster', 'serp_research', 'keyword_research', 'social_discovery', 'review_source', 'historical_web'] as $sid) {
            $failAll[$sid] = fn () => $this->failedResp($sid, "{$sid} down");
        }
        [$adapters] = $this->okAdapters($failAll);
        $runner = new AcquisitionRunner('run-merge-fail', $this->input, $this->runDir('merge'));
        $result = $runner->run($adapters);
        $this->assertSame('FAILED', $result['status']);
        $this->assertSame('FAILED', $result['states']['N017']);
    }

    public function test_resume_after_interruption_does_not_repeat_completed_branches(): void
    {
        [$adapters, $tracker] = $this->okAdapters();
        $dir = $this->runDir('resume');
        $runner = new AcquisitionRunner('run-resume', $this->input, $dir, ['interrupt_after_node' => 'N005']);
        $interrupted = $runner->run($adapters);
        $this->assertSame('INTERRUPTED', $interrupted['status']);
        $this->assertSame(1, $tracker->calls['company_registry']);
        $this->assertSame(1, $tracker->calls['google_places']);
        $this->assertSame(0, $tracker->calls['website_crawler'] ?? 0);
        $this->assertFileExists($dir . '/run.json');
        $resumed = AcquisitionRunner::resume('run-resume', $adapters, ['run_dir' => $dir]);
        $this->assertSame('COMPLETED', $resumed['status']);
        $this->assertSame(1, $tracker->calls['company_registry'], 'Completed branch must not be re-fetched.');
        $this->assertSame(1, $tracker->calls['google_places'], 'Completed branch must not be re-fetched.');
        $this->assertSame(1, $tracker->calls['website_crawler']);
    }
}
