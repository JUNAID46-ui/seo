<?php

namespace Tests\Unit;

use App\Support\Acquisition\CostController;
use App\Support\Acquisition\FreshnessEngine;
use PHPUnit\Framework\TestCase;

/**
 * Unit tests for the acquisition cost + freshness engines
 * (backend/app/Support/Acquisition/CostController.php +
 *  backend/app/Support/Acquisition/FreshnessEngine.php).
 *
 * WRITTEN ONLY — NOT RUN HERE: this VM has no PHP/Composer runtime, so
 * `vendor/bin/phpunit` could not be executed.
 * Run with:  cd backend && vendor/bin/phpunit --filter AcquisitionOpsTest
 *
 * Mirrors frontend/test-acquisition-ops.mjs — keep the two in sync
 * (same modes, same per-type policies, same decision statuses).
 *
 * Covers: mode source lists (FREE_FIRST / BALANCED / PREMIUM), quota
 * enforcement (daily/monthly caps from the registry), rate limiting
 * (too-soon call -> rate_limited), budget cap disables paid sources,
 * cost alerts at 50/80/100%, cache hit returns cached data, domain dedup
 * (one billable call per run), needs_key (never fake data), freshness per
 * type (website always stale, DNS within TTL fresh, historical never
 * fresh-as-current, SERP 7-day window), stale marking, measured
 * cost-per-business, field masks, incremental retrieval.
 */
class AcquisitionOpsTest extends TestCase
{
    private const NOW = 1800000000;
    private const DAY = 86400;

    private string $tmpDir;
    private string $registryPath;
    private string $usagePath;
    private int $now;
    /** @var callable():int */
    private $clock;

    protected function setUp(): void
    {
        $this->tmpDir = sys_get_temp_dir() . '/acquisition-ops-test-' . uniqid();
        mkdir($this->tmpDir, 0777, true);
        $this->registryPath = $this->tmpDir . '/sources.json';
        $this->usagePath = $this->tmpDir . '/cost-usage.json';
        // Test registry mirroring backend/resources/data/sources.json
        // (same source_ids, cost_models, quotas, enabled_status).
        file_put_contents($this->registryPath, (string) json_encode(['sources' => [
            ['source_id' => 'google_places', 'cost_model' => 'pay_per_use_free_tier', 'daily_quota' => 100, 'monthly_quota' => 3000, 'enabled_status' => true, 'authentication_type' => 'api_key', 'rate_limit' => 'Deployment cap: 10 requests/second.'],
            ['source_id' => 'company_registry', 'cost_model' => 'free', 'daily_quota' => 10000, 'monthly_quota' => 300000, 'enabled_status' => true, 'authentication_type' => 'none', 'rate_limit' => '10 requests/second (SEC fair-access policy).'],
            ['source_id' => 'website_crawler', 'cost_model' => 'free_self_hosted', 'daily_quota' => 1000, 'monthly_quota' => 30000, 'enabled_status' => true, 'authentication_type' => 'none_local_service', 'rate_limit' => 'Deployment cap: 1 concurrent crawl.'],
            ['source_id' => 'pagespeed', 'cost_model' => 'free', 'daily_quota' => 25000, 'monthly_quota' => 750000, 'enabled_status' => false, 'authentication_type' => 'api_key', 'rate_limit' => '25,000 requests/day.'],
            ['source_id' => 'dataforseo', 'cost_model' => 'pay_as_you_go', 'daily_quota' => 100, 'monthly_quota' => 3000, 'enabled_status' => true, 'authentication_type' => 'basic_auth', 'rate_limit' => 'Deployment cap 100 requests/minute.'],
            ['source_id' => 'common_crawl', 'cost_model' => 'free', 'daily_quota' => 1000, 'monthly_quota' => 30000, 'enabled_status' => true, 'authentication_type' => 'none', 'rate_limit' => 'Deployment cap: 10 requests/second.'],
            ['source_id' => 'social_discovery', 'cost_model' => 'free', 'daily_quota' => 1000, 'monthly_quota' => 30000, 'enabled_status' => true, 'authentication_type' => 'none', 'rate_limit' => 'Deployment cap: 10 requests/second.'],
        ]]));
        $this->now = self::NOW;
        $this->clock = function (): int { return $this->now; };
    }

    protected function tearDown(): void
    {
        foreach (glob($this->tmpDir . '/*') ?: [] as $file) {
            unlink($file);
        }
        rmdir($this->tmpDir);
    }

    private function controller(float $cap = 0.0, array $costPerRequest = []): CostController
    {
        return new CostController($this->registryPath, $this->usagePath, $cap, $costPerRequest, $this->clock);
    }

    private function freshness(): FreshnessEngine
    {
        return new FreshnessEngine([], $this->clock);
    }

    /** Authorize + record one successful billable call; asserts status 'ok'. */
    private function billable(CostController $ctrl, string $sourceId, string $runId, array $request, array $options = []): array
    {
        $this->now += 1; // stay outside the 0.1s min interval
        $dec = $ctrl->authorize($sourceId, $runId, $request, $options);
        $this->assertSame('ok', $dec['status'], 'expected ok, got ' . $dec['status'] . ': ' . $dec['reason']);
        $this->assertTrue($dec['billable']);
        $ctrl->recordCall($sourceId, $runId, $dec, [
            'success' => true,
            'response' => ['echoed' => $request],
            'business_key' => $options['business_key'] ?? null,
            'domain' => $options['domain'] ?? null,
        ]);
        return $dec;
    }

    // ------------------------------------------------------------------
    // Modes
    // ------------------------------------------------------------------

    public function test_free_first_lists_only_enabled_no_cost_sources(): void
    {
        $ctrl = $this->controller();
        $sources = $ctrl->modeSources(CostController::MODE_FREE_FIRST);
        sort($sources);
        $this->assertSame(['common_crawl', 'company_registry', 'social_discovery', 'website_crawler'], $sources);
    }

    public function test_balanced_adds_google_places_but_not_dataforseo(): void
    {
        $ctrl = $this->controller();
        $sources = $ctrl->modeSources(CostController::MODE_BALANCED);
        sort($sources);
        $this->assertSame(['common_crawl', 'company_registry', 'google_places', 'social_discovery', 'website_crawler'], $sources);
        $this->assertContains('google_places', CostController::BALANCED_PAID_SOURCES);
        $this->assertNotContains('dataforseo', CostController::BALANCED_PAID_SOURCES);
    }

    public function test_premium_includes_every_enabled_source(): void
    {
        $ctrl = $this->controller();
        $sources = $ctrl->modeSources(CostController::MODE_PREMIUM);
        sort($sources);
        $this->assertSame(['common_crawl', 'company_registry', 'dataforseo', 'google_places', 'social_discovery', 'website_crawler'], $sources);
    }

    public function test_unknown_mode_falls_back_to_free_first(): void
    {
        $ctrl = $this->controller();
        $this->assertSame($ctrl->modeSources(CostController::MODE_FREE_FIRST), $ctrl->modeSources('WHATEVER'));
    }

    public function test_disabled_sources_are_removed_per_run(): void
    {
        $ctrl = $this->controller();
        $this->assertNotContains('google_places', $ctrl->modeSources(CostController::MODE_PREMIUM, ['google_places']));
        $dec = $ctrl->authorize('google_places', 'run-1', ['q' => 'x'], ['mode' => CostController::MODE_PREMIUM, 'disabled_sources' => ['google_places']]);
        $this->assertSame('source_disabled', $dec['status']);
        $this->assertFalse($dec['billable']);
    }

    public function test_key_gated_sources_excluded_until_enabled(): void
    {
        $ctrl = $this->controller();
        $this->assertNotContains('pagespeed', $ctrl->modeSources(CostController::MODE_PREMIUM));
    }

    // ------------------------------------------------------------------
    // Gate: needs_key / unknown / mode_excluded
    // ------------------------------------------------------------------

    public function test_disabled_key_gated_source_returns_needs_key_never_data(): void
    {
        $ctrl = $this->controller();
        $dec = $ctrl->authorize('pagespeed', 'run-1', ['url' => 'https://example.com'], ['mode' => CostController::MODE_PREMIUM]);
        $this->assertSame('needs_key', $dec['status']);
        $this->assertFalse($dec['billable']);
        $this->assertArrayNotHasKey('cached_data', $dec);
    }

    public function test_unknown_source_id(): void
    {
        $ctrl = $this->controller();
        $this->assertSame('unknown_source', $ctrl->authorize('nope', 'run-1', [])['status']);
    }

    public function test_source_in_wrong_mode_is_mode_excluded(): void
    {
        $ctrl = $this->controller();
        $dec = $ctrl->authorize('google_places', 'run-1', ['q' => 'x'], ['mode' => CostController::MODE_FREE_FIRST]);
        $this->assertSame('mode_excluded', $dec['status']);
        $this->assertFalse($dec['billable']);
    }

    // ------------------------------------------------------------------
    // Quotas
    // ------------------------------------------------------------------

    public function test_daily_quota_enforced(): void
    {
        // Shrink google_places to a daily quota of 2 for this test.
        $registry = json_decode((string) file_get_contents($this->registryPath), true);
        foreach ($registry['sources'] as &$entry) {
            if ($entry['source_id'] === 'google_places') {
                $entry['daily_quota'] = 2;
            }
        }
        file_put_contents($this->registryPath, (string) json_encode($registry));

        $ctrl = $this->controller();
        $this->billable($ctrl, 'google_places', 'run-1', ['q' => 'a'], ['mode' => CostController::MODE_BALANCED]);
        $this->billable($ctrl, 'google_places', 'run-1', ['q' => 'b'], ['mode' => CostController::MODE_BALANCED]);
        $this->now += 1;
        $dec = $ctrl->authorize('google_places', 'run-1', ['q' => 'c'], ['mode' => CostController::MODE_BALANCED]);
        $this->assertSame('quota_exceeded', $dec['status']);
        $this->assertFalse($dec['billable']);
        $this->assertSame(0, $dec['quota_remaining']['daily']);
    }

    public function test_quota_remaining_math(): void
    {
        $ctrl = $this->controller();
        $rem = $ctrl->quotaRemaining('google_places');
        $this->assertSame(100, $rem['daily_quota']);
        $this->assertSame(3000, $rem['monthly_quota']);
        $this->assertSame(100, $rem['daily']); // nothing used yet
        $this->assertSame(3000, $rem['monthly']);
    }

    // ------------------------------------------------------------------
    // Rate limiting
    // ------------------------------------------------------------------

    public function test_min_interval_parsed_from_registry_rate_limit(): void
    {
        $ctrl = $this->controller();
        $this->assertSame(0.1, $ctrl->minIntervalSeconds('google_places'));
        $this->assertSame(3.456, $ctrl->minIntervalSeconds('pagespeed'));
        $this->assertSame(0.6, $ctrl->minIntervalSeconds('dataforseo'));
        $this->assertSame(0.0, $ctrl->minIntervalSeconds('website_crawler')); // concurrency limit, not an interval
    }

    public function test_too_soon_call_is_rate_limited_with_retry_after(): void
    {
        $ctrl = $this->controller();
        $this->billable($ctrl, 'google_places', 'run-1', ['q' => 'a'], ['mode' => CostController::MODE_BALANCED]);
        // No clock advance: 0s elapsed < 0.1s interval.
        $dec = $ctrl->authorize('google_places', 'run-1', ['q' => 'b'], ['mode' => CostController::MODE_BALANCED]);
        $this->assertSame('rate_limited', $dec['status']);
        $this->assertGreaterThan(0, $dec['retry_after']);
        $this->assertFalse($dec['billable']);
        $this->now += 1;
        $this->assertSame('ok', $ctrl->authorize('google_places', 'run-1', ['q' => 'b'], ['mode' => CostController::MODE_BALANCED])['status']);
    }

    // ------------------------------------------------------------------
    // Budget cap + alerts
    // ------------------------------------------------------------------

    public function test_budget_cap_disables_paid_sources_but_not_free_ones(): void
    {
        $ctrl = $this->controller(0.05, ['google_places' => 0.02]);
        $this->billable($ctrl, 'google_places', 'run-1', ['q' => 'a'], ['mode' => CostController::MODE_BALANCED, 'business_key' => 'biz-1']);
        $this->billable($ctrl, 'google_places', 'run-1', ['q' => 'b'], ['mode' => CostController::MODE_BALANCED, 'business_key' => 'biz-1']);
        $this->billable($ctrl, 'google_places', 'run-1', ['q' => 'c'], ['mode' => CostController::MODE_BALANCED, 'business_key' => 'biz-1']);
        $this->assertSame(0.06, $ctrl->monthlySpend());
        $this->now += 1;
        $paid = $ctrl->authorize('google_places', 'run-1', ['q' => 'd'], ['mode' => CostController::MODE_BALANCED]);
        $this->assertSame('budget_exceeded', $paid['status']);
        $this->assertFalse($paid['billable']);
        $free = $ctrl->authorize('website_crawler', 'run-1', ['url' => 'https://example.com'], ['mode' => CostController::MODE_BALANCED]);
        $this->assertSame('ok', $free['status']);
    }

    public function test_cost_alerts_fire_at_50_80_100_percent_once_each(): void
    {
        $ctrl = $this->controller(0.05, ['google_places' => 0.02]);
        $this->billable($ctrl, 'google_places', 'run-1', ['q' => 'a'], ['mode' => CostController::MODE_BALANCED]);
        $this->billable($ctrl, 'google_places', 'run-1', ['q' => 'b'], ['mode' => CostController::MODE_BALANCED]);
        $fired = $ctrl->checkAlerts();
        $this->assertSame([0.5, 0.8], array_column($fired, 'threshold'));
        $this->assertSame([], $ctrl->checkAlerts()); // not fired twice
        $this->assertFalse($ctrl->budgetStatus()['paid_enabled'] === false); // 0.04 < 0.05 cap
    }

    // ------------------------------------------------------------------
    // Cache + domain dedup
    // ------------------------------------------------------------------

    public function test_cache_hit_returns_cached_data_and_is_not_billable(): void
    {
        $ctrl = $this->controller();
        $req = ['q' => 'Acme Studio'];
        $this->billable($ctrl, 'google_places', 'run-1', $req, ['mode' => CostController::MODE_BALANCED]);
        $this->now += 1;
        $dec = $ctrl->authorize('google_places', 'run-1', $req, ['mode' => CostController::MODE_BALANCED]);
        $this->assertSame('hit', $dec['status']);
        $this->assertSame('hit', $dec['cache_status']);
        $this->assertFalse($dec['billable']);
        $this->assertSame(['echoed' => $req], $dec['cached_data']);
        $ctrl->recordCall('google_places', 'run-1', $dec, ['success' => true]);
        $report = $ctrl->costReport();
        $this->assertSame(1, $report['billable_requests']);
        $this->assertSame(1, $report['cache_hits']);
        $this->assertSame(0.5, $report['cache_hit_rate']);
    }

    public function test_same_domain_twice_in_one_run_is_one_billable_call(): void
    {
        $ctrl = $this->controller();
        $this->billable($ctrl, 'website_crawler', 'run-1', ['url' => 'https://example.com/'], ['mode' => CostController::MODE_FREE_FIRST, 'domain' => 'https://www.example.com/']);
        $this->now += 1;
        $dec = $ctrl->authorize('website_crawler', 'run-1', ['url' => 'https://example.com/about'], ['mode' => CostController::MODE_FREE_FIRST, 'domain' => 'example.com']);
        $this->assertSame('dedup', $dec['status']);
        $this->assertFalse($dec['billable']);
        $this->assertSame(1, $ctrl->costReport()['billable_requests']);
    }

    public function test_same_domain_in_a_different_run_is_billable_again(): void
    {
        $ctrl = $this->controller();
        $this->billable($ctrl, 'website_crawler', 'run-1', ['url' => 'https://example.com/'], ['mode' => CostController::MODE_FREE_FIRST, 'domain' => 'example.com']);
        $this->now += 1;
        $dec = $ctrl->authorize('website_crawler', 'run-2', ['url' => 'https://example.com/about'], ['mode' => CostController::MODE_FREE_FIRST, 'domain' => 'example.com']);
        $this->assertSame('ok', $dec['status']);
    }

    // ------------------------------------------------------------------
    // Freshness per type (Section 19)
    // ------------------------------------------------------------------

    public function test_website_content_is_always_stale_on_a_new_analysis(): void
    {
        $fresh = $this->freshness();
        $this->assertFalse($fresh->isFresh('website_content', self::NOW));
        $this->assertSame('stale', $fresh->staleness('website_content', self::NOW)['status']);
    }

    public function test_technical_seo_is_always_measured_live(): void
    {
        $this->assertFalse($this->freshness()->isFresh('technical_seo', self::NOW));
    }

    public function test_dns_is_fresh_within_its_ttl(): void
    {
        $fresh = $this->freshness();
        $this->assertTrue($fresh->isFresh('dns', self::NOW - 1800, ['ttl_seconds' => 3600]));
        $this->assertFalse($fresh->isFresh('dns', self::NOW - 3601, ['ttl_seconds' => 3600]));
        $this->assertTrue($fresh->isFresh('dns', self::NOW - 1800)); // default TTL 3600s
    }

    public function test_company_registration_defaults_to_90_days(): void
    {
        $fresh = $this->freshness();
        $this->assertTrue($fresh->isFresh('company_registration', self::NOW - 89 * self::DAY));
        $this->assertFalse($fresh->isFresh('company_registration', self::NOW - 91 * self::DAY));
    }

    public function test_serp_uses_a_7_day_observation_window(): void
    {
        $fresh = $this->freshness();
        $this->assertTrue($fresh->isFresh('serp', self::NOW - 7 * self::DAY));
        $this->assertFalse($fresh->isFresh('serp', self::NOW - 7 * self::DAY - 1));
        $this->assertSame(3.0, $fresh->staleness('serp', self::NOW - 3 * self::DAY)['age_days']);
    }

    public function test_search_console_is_only_as_fresh_as_its_range_end(): void
    {
        $fresh = $this->freshness();
        $this->assertFalse($fresh->isFresh('search_console', self::NOW, ['range_end' => self::NOW - 10 * self::DAY]));
        $this->assertTrue($fresh->isFresh('search_console', self::NOW, ['range_end' => self::NOW - self::DAY]));
    }

    public function test_historical_data_is_never_fresh_as_current(): void
    {
        $fresh = $this->freshness();
        $s = $fresh->staleness('historical', self::NOW, ['captured_at' => self::NOW - 365 * self::DAY]);
        $this->assertSame('historical', $s['status']);
        $this->assertFalse($fresh->isFresh('historical', self::NOW));
    }

    public function test_review_aggregates_default_to_30_days(): void
    {
        $fresh = $this->freshness();
        $this->assertTrue($fresh->isFresh('review_aggregates', self::NOW - 29 * self::DAY));
        $this->assertFalse($fresh->isFresh('review_aggregates', self::NOW - 31 * self::DAY));
    }

    public function test_unknown_type_or_missing_timestamp_is_unknown_never_fresh(): void
    {
        $fresh = $this->freshness();
        $this->assertSame('unknown', $fresh->staleness('mystery_type', self::NOW)['status']);
        $this->assertFalse($fresh->isFresh('mystery_type', self::NOW));
        $this->assertSame('unknown', $fresh->staleness('serp', null)['status']);
        $this->assertFalse($fresh->isFresh('serp', null));
    }

    public function test_conditional_refresh_skips_fetch_when_data_is_fresh(): void
    {
        $ctrl = $this->controller();
        $dec = $ctrl->authorize('common_crawl', 'run-1', ['url' => 'example.com/*'], [
            'mode' => CostController::MODE_FREE_FIRST,
            'data_type' => 'serp',
            'retrieved_at' => self::NOW - 2 * self::DAY,
        ]);
        $this->assertSame('fresh_skip', $dec['status']);
        $this->assertFalse($dec['billable']);
    }

    public function test_mark_stale_marks_stale_facts_clearly(): void
    {
        $marked = $this->freshness()->markStale([
            ['id' => 'f1', 'data_type' => 'serp', 'retrieved_at' => self::NOW - 30 * self::DAY, 'value' => 'old'],
            ['id' => 'f2', 'data_type' => 'serp', 'retrieved_at' => self::NOW - self::DAY, 'value' => 'new'],
            ['id' => 'f3', 'data_type' => 'historical', 'retrieved_at' => self::NOW - 365 * self::DAY, 'value' => 'snap'],
            ['id' => 'f4', 'data_type' => 'mystery', 'retrieved_at' => self::NOW, 'value' => '?'],
            ['id' => 'f5', 'value' => 'no type at all'],
        ]);
        $this->assertTrue($marked[0]['stale']);
        $this->assertSame('stale', $marked[0]['freshness']['status']);
        $this->assertSame('old', $marked[0]['value']); // original fields preserved
        $this->assertFalse($marked[1]['stale']);
        $this->assertSame('fresh', $marked[1]['freshness']['status']);
        $this->assertFalse($marked[2]['stale']); // historical: not stale, explicitly not-current
        $this->assertSame('historical', $marked[2]['freshness']['status']);
        $this->assertNull($marked[3]['stale']); // unknown: never assumed fresh
        $this->assertArrayNotHasKey('stale', $marked[4]); // no data_type: untouched
    }

    // ------------------------------------------------------------------
    // Measured cost reporting (never guessed)
    // ------------------------------------------------------------------

    public function test_unknown_cost_paid_calls_are_counted_never_priced(): void
    {
        $ctrl = $this->controller(); // no costPerRequest set
        $this->billable($ctrl, 'google_places', 'run-1', ['q' => 'a'], ['mode' => CostController::MODE_BALANCED, 'business_key' => 'biz-1']);
        $report = $ctrl->costReport();
        $this->assertSame(0.0, $report['measured_cost_total']);
        $this->assertSame(1, $report['unknown_cost_requests']);
        $this->assertNull($report['providers']['google_places']['cost_per_request']);
        $this->assertNull($report['cost_per_business']); // nothing measured yet
        $this->assertSame(1, $report['businesses_analysed']);
    }

    public function test_cost_per_business_is_measured_from_recorded_usage(): void
    {
        $ctrl = $this->controller(0.0, ['google_places' => 0.02]);
        $this->billable($ctrl, 'google_places', 'run-1', ['q' => 'a'], ['mode' => CostController::MODE_BALANCED, 'business_key' => 'biz-1']);
        $this->billable($ctrl, 'website_crawler', 'run-1', ['url' => 'https://example.com'], ['mode' => CostController::MODE_BALANCED, 'business_key' => 'biz-1']);
        $report = $ctrl->costReport();
        $this->assertSame(0.02, $report['measured_cost_total']);
        $this->assertSame(0.02, $report['cost_per_business']); // 1 business analysed
        $this->assertSame(0.0, $report['providers']['website_crawler']['measured_cost']);
        $this->assertSame(0.0, $report['providers']['website_crawler']['cost_per_request']);
        $this->assertSame(2999, $report['providers']['google_places']['quota_remaining']['monthly']);
    }

    public function test_field_masks_are_recorded_per_source(): void
    {
        $ctrl = $this->controller();
        $this->now += 1;
        $dec = $ctrl->authorize('google_places', 'run-1', ['q' => 'x'], [
            'mode' => CostController::MODE_BALANCED,
            'field_mask' => ['displayName', 'formattedAddress'],
        ]);
        $this->assertSame('ok', $dec['status']);
        $usage = json_decode((string) file_get_contents($this->usagePath), true);
        $this->assertSame(['displayName', 'formattedAddress'], $usage['field_masks']['google_places']);
    }

    public function test_incremental_retrieval_records_last_retrieved_at(): void
    {
        $ctrl = $this->controller();
        $this->assertNull($ctrl->lastRetrievedAt('google_places', 'biz-9'));
        $this->billable($ctrl, 'google_places', 'run-1', ['q' => 'a'], ['mode' => CostController::MODE_BALANCED, 'business_key' => 'biz-9']);
        $this->assertSame(self::NOW + 1, $ctrl->lastRetrievedAt('google_places', 'biz-9'));
        $this->assertFalse($ctrl->shouldRefresh('serp', self::NOW - 2 * self::DAY));
        $this->assertTrue($ctrl->shouldRefresh('website_content', self::NOW));
    }
}
