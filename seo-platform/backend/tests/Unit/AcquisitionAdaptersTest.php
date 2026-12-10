<?php

namespace Tests\Unit;

use App\Support\Acquisition\Adapters\BingWebmasterAdapter;
use App\Support\Acquisition\Adapters\CommonCrawlAdapter;
use App\Support\Acquisition\Adapters\DataForSEOAdapter;
use App\Support\Acquisition\Adapters\DomainDnsAdapter;
use App\Support\Acquisition\Adapters\PageSpeedAdapter;
use App\Support\Acquisition\Adapters\ReviewSourceAdapter;
use App\Support\Acquisition\Adapters\SearchConsoleAdapter;
use App\Support\Acquisition\Adapters\SocialDiscoveryAdapter;
use App\Support\Acquisition\Adapters\WebsiteCrawlerAdapter;
use App\Support\Acquisition\CompetitorDiscovery;
use App\Support\WebsiteAnalysisClient;
use PHPUnit\Framework\TestCase;

/**
 * Unit tests for the connector adapters (Sections 5–14) + CompetitorDiscovery.
 *
 * WRITTEN ONLY — NOT RUN HERE: this VM has no PHP/Composer, so
 * `vendor/bin/phpunit` could not be executed.
 * Run with:  cd backend && vendor/bin/phpunit --filter AcquisitionAdaptersTest
 *
 * All HTTP is injected via fetcher callables; no keys, no network.
 */
class AcquisitionAdaptersTest extends TestCase
{
    private function fetcher(array $stubs): callable
    {
        return function (string $method, string $url, array $headers = [], ?string $body = null) use ($stubs): array {
            foreach ($stubs as $needle => $response) {
                if (str_contains($url, $needle)) return $response;
            }
            return ['status' => 404, 'json' => null, 'text' => ''];
        };
    }

    private function ok(mixed $json, string $text = ''): array
    {
        return ['status' => 200, 'json' => $json, 'text' => $text];
    }

    // ---- PageSpeed (Section 23.6) ----

    public function test_pagespeed_needs_key_without_key(): void
    {
        $res = (new PageSpeedAdapter(null, $this->fetcher([])))->fetch(['url' => 'https://acme.com/']);
        $this->assertSame('needs_key', $res['status']);
        $this->assertSame(0, $res['quota_used']);
    }

    public function test_pagespeed_lab_only_is_partial_and_field_data_is_ok(): void
    {
        $labOnly = ['lighthouseResult' => ['categories' => ['performance' => ['score' => 0.82]], 'audits' => []]];
        $res = (new PageSpeedAdapter('k', $this->fetcher(['runPagespeed' => $this->ok($labOnly)])))->fetch(['url' => 'https://acme.com/']);
        $this->assertSame('partial', $res['status']);
        $this->assertFalse($res['data']['has_field_data']);
        $withField = $labOnly + ['loadingExperience' => ['metrics' => ['largestContentfulPaint' => ['percentile' => 1200]]]];
        $res = (new PageSpeedAdapter('k', $this->fetcher(['runPagespeed' => $this->ok($withField)])))->fetch(['url' => 'https://acme.com/']);
        $this->assertSame('ok', $res['status']);
        $this->assertTrue($res['data']['has_field_data']);
        $this->assertSame(0.82, $res['data']['lighthouse_score']);
    }

    // ---- Search Console (Section 8) ----

    public function test_search_console_unauthorized_is_failed_not_available_never_estimated(): void
    {
        $res = (new SearchConsoleAdapter('service-account', 'token', $this->fetcher([])))
            ->fetch(['site_url' => 'sc-domain:acme.com', 'authorized' => false]);
        $this->assertSame('failed', $res['status']);
        $this->assertContains('not authorized', $res['errors']);
        $this->assertSame('NOT_AVAILABLE', $res['data']['availability']);
        $this->assertArrayNotHasKey('totals', $res['data']);
    }

    public function test_search_console_authorized_returns_first_party_metrics_with_raw(): void
    {
        $analytics = ['rows' => [
            ['keys' => ['seo audit', 'https://acme.com/services'], 'clicks' => 12, 'impressions' => 300, 'ctr' => 0.04, 'position' => 3.2],
            ['keys' => ['technical seo', 'https://acme.com/'], 'clicks' => 8, 'impressions' => 200, 'ctr' => 0.04, 'position' => 5.1],
        ]];
        $res = (new SearchConsoleAdapter('service-account', 'token', $this->fetcher(['searchAnalytics' => $this->ok($analytics)])))
            ->fetch(['site_url' => 'sc-domain:acme.com', 'authorized' => true, 'start_date' => '2026-10-01', 'end_date' => '2026-10-28']);
        $this->assertSame('ok', $res['status']);
        $this->assertSame('AVAILABLE', $res['data']['availability']);
        $this->assertSame(20, $res['data']['totals']['clicks']);
        $this->assertSame(500, $res['data']['totals']['impressions']);
        $this->assertSame('first_party_gsc', $res['data']['totals']['metric_type']);
        $this->assertSame('first_party_gsc', $res['data']['rows'][0]['metric_type']);
        $this->assertTrue($res['data']['first_party']);
        $this->assertSame($analytics, $res['data']['raw']['search_analytics']);
    }

    // ---- Bing Webmaster (Section 9) ----

    public function test_bing_requires_key_and_authorization_and_labels_everything_bing(): void
    {
        $this->assertSame('needs_key', (new BingWebmasterAdapter(null, $this->fetcher([])))->fetch(['site_url' => 'https://acme.com/'])['status']);
        $unauth = (new BingWebmasterAdapter('k', $this->fetcher([])))->fetch(['site_url' => 'https://acme.com/', 'authorized' => false]);
        $this->assertSame('failed', $unauth['status']);
        $this->assertSame('NOT_AVAILABLE', $unauth['data']['availability']);
        $stubs = [
            'GetRankAndTrafficStats' => $this->ok(['d' => ['Clicks' => 42]]),
            'GetQueryStats' => $this->ok(['d' => ['Queries' => [['Query' => 'seo audit', 'Clicks' => 12]]]]),
            'GetCrawlStats' => $this->ok(['d' => ['Crawled' => 120]]),
            'GetLinks' => $this->ok(['d' => ['Links' => []]]),
            'GetSitemaps' => $this->ok(['d' => ['Sitemaps' => []]]),
        ];
        $res = (new BingWebmasterAdapter('k', $this->fetcher($stubs)))->fetch(['site_url' => 'https://acme.com/', 'authorized' => true]);
        $this->assertSame('ok', $res['status']);
        $this->assertSame('bing', $res['data']['engine']);
        $this->assertSame('bing_webmaster', $res['data']['metric_type']);
        $this->assertSame('bing', $res['data']['performance']['_engine']);
        $this->assertSame(5, $res['quota_used']); // one REST call per section, no SOAP
    }

    // ---- DataForSEO (Section 10) ----

    public function test_dataforseo_keeps_three_evidence_types_separate(): void
    {
        $serp = ['status_code' => 20000, 'tasks' => [['result' => [[
            'items' => [
                ['type' => 'organic', 'rank_absolute' => 1, 'title' => 'Acme', 'url' => 'https://acme.com/', 'description' => 'Tools'],
                ['type' => 'organic', 'rank_absolute' => 2, 'title' => 'Rival', 'url' => 'https://rival.example/', 'description' => 'Tools'],
                ['type' => 'people_also_ask', 'title' => 'What is SEO?'],
            ],
        ]]]]];
        $vol = ['status_code' => 20000, 'tasks' => [['result' => [[
            'search_volume' => 12000, 'keyword_difficulty' => 45, 'cpc' => 2.5, 'competition' => 0.6,
        ]]]]];
        $res = (new DataForSEOAdapter('login', 'pass', $this->fetcher([
            'serp/google/organic' => $this->ok($serp),
            'search_volume' => $this->ok($vol),
        ])))->fetch(['keyword' => 'seo audit', 'include_keyword_data' => true]);
        $this->assertSame('ok', $res['status']);
        $this->assertCount(2, $res['data']['observed_serp_results']);
        $this->assertSame('observed_serp', $res['data']['observed_serp_results'][0]['evidence_type']);
        $this->assertContains('people_also_ask', $res['data']['serp_features']);
        $this->assertContains('rival.example', $res['data']['competitor_domains']);
        $this->assertSame('provider_estimated', $res['data']['provider_estimated_metrics']['search_volume']['evidence_type']);
        $this->assertSame(12000, $res['data']['provider_estimated_metrics']['search_volume']['value']);
        $this->assertSame('dataforseo', $res['data']['provider_estimated_metrics']['cpc']['provider']);
        $this->assertNull($res['data']['first_party_gsc_metrics']); // never produced here
        $this->assertSame(2, $res['quota_used']);
    }

    public function test_dataforseo_needs_credentials(): void
    {
        $res = (new DataForSEOAdapter(null, null, $this->fetcher([])))->fetch(['keyword' => 'seo audit']);
        $this->assertSame('needs_key', $res['status']);
        $this->assertStringContainsString('DATAFORSEO_LOGIN', $res['errors'][0]);
    }

    // ---- Domain + DNS (Section 7) ----

    public function test_domain_dns_uses_rdap_not_whois_and_states_ownership_note(): void
    {
        $rdap = ['entities' => [['roles' => ['registrar'], 'vcardArray' => ['vcard', [['fn', [], 'text', 'Example Registrar']]]]],
            'events' => [
                ['eventAction' => 'registration', 'eventDate' => '2010-01-01T00:00:00Z'],
                ['eventAction' => 'expiration', 'eventDate' => '2030-01-01T00:00:00Z'],
            ]];
        $dns = fn (string $host, int $type) => $type === DNS_A ? [['ip' => '93.184.216.34']] : ($type === DNS_NS ? [['target' => 'ns1.example.com']] : []);
        $tls = fn (string $host) => ['valid_from' => '2026-01-01T00:00:00Z', 'valid_to' => '2027-01-01T00:00:00Z', 'issuer' => 'Example CA', 'valid' => true, 'days_remaining' => 100];
        $http = fn (string $url) => ['status' => 200, 'final_url' => 'https://acme.com/', 'redirect_chain' => [], 'headers' => []];
        $res = (new DomainDnsAdapter($this->fetcher(['rdap.org' => $this->ok($rdap)]), $dns, $tls, $http))
            ->fetch(['domain' => 'https://www.acme.com/']);
        $this->assertSame('ok', $res['status']);
        $this->assertSame('acme.com', $res['data']['domain']);
        $this->assertSame('Example Registrar', $res['data']['registrar']);
        $this->assertSame('2010-01-01T00:00:00Z', $res['data']['registration_date']);
        $this->assertSame(['ns1.example.com'], $res['data']['nameservers']);
        $this->assertTrue($res['data']['tls']['valid']);
        $this->assertSame('acme.com', $res['data']['canonical_host']);
        $this->assertSame(DomainDnsAdapter::OWNERSHIP_NOTE, $res['data']['ownership_note']);
    }

    // ---- Common Crawl (Section 14) ----

    public function test_common_crawl_skipped_when_not_needed_and_historical_when_used(): void
    {
        $adapter = new CommonCrawlAdapter($this->fetcher([]));
        $skipped = $adapter->fetch(['domain' => 'acme.com', 'needed' => false]);
        $this->assertSame('skipped', $skipped['status']);
        $this->assertSame(0, $skipped['quota_used']);
        $lines = implode("\n", [
            json_encode(['url' => 'https://acme.com/', 'timestamp' => '20240115000000', 'status' => '200', 'mime' => 'text/html', 'digest' => 'ABC', 'filename' => 'crawl-data/CC-MAIN-2024-10/segments/x.warc.gz', 'offset' => 123, 'length' => 456]),
        ]);
        $res = (new CommonCrawlAdapter($this->fetcher([
            'collinfo.json' => $this->ok([['id' => 'CC-MAIN-2024-10']]),
            '-index?' => ['status' => 200, 'json' => null, 'text' => $lines],
        ])))->fetch(['domain' => 'acme.com', 'needed' => true]);
        $this->assertSame('ok', $res['status']);
        $this->assertSame('CC-MAIN-2024-10', $res['data']['collection_id']);
        $cap = $res['data']['captures'][0];
        $this->assertTrue($cap['historical']);
        $this->assertFalse($cap['is_current']);
        $this->assertSame('20240115000000', $cap['timestamp']);
        $this->assertSame('CC-MAIN-2024-10', $cap['collection_id']);
    }

    // ---- Social (Section 12) ----

    public function test_social_discovery_finds_all_six_platforms_from_homepage_links(): void
    {
        $html = '<a href="https://www.linkedin.com/company/acme">LI</a>'
            .'<a href="https://tiktok.com/@acme">TT</a>'
            .'<a href="https://x.com/acme">X</a>'
            .'<a href="https://www.facebook.com/acme">FB</a>'
            .'<a href="https://instagram.com/acme">IG</a>'
            .'<a href="https://youtube.com/@acme">YT</a>'
            .'<a href="https://evil.example/social">not social</a>';
        $res = (new SocialDiscoveryAdapter($this->fetcher(['acme.com' => $this->ok(null, $html)])))
            ->fetch(['url' => 'https://acme.com/']);
        $this->assertSame('ok', $res['status']);
        $this->assertSame(6, $res['data']['count']);
        $this->assertContains('tiktok', $res['data']['platforms']);
        $this->assertContains('x', $res['data']['platforms']);
        $this->assertSame('official_website', $res['data']['profiles'][0]['source']);
        // Follower counts are null unless officially supplied.
        $this->assertNull($res['data']['profiles'][0]['follower_count']);
    }

    // ---- Reviews (Section 13) ----

    public function test_review_source_needs_a_provider_and_defaults_to_aggregates_only(): void
    {
        $this->assertSame('needs_key', (new ReviewSourceAdapter())->fetch([])['status']);
        $export = ['source' => 'user_provided_export', 'aggregate_rating' => 4.6, 'review_count' => 120,
            'reviews' => [['url' => 'https://example.test/r/1', 'rating' => 5, 'date' => '2026-11-01', 'text' => 'Great service!', 'business_response' => 'Thanks!']]];
        $agg = (new ReviewSourceAdapter())->fetch(['export' => $export]);
        $this->assertSame('ok', $agg['status']);
        $this->assertSame(4.6, $agg['data']['aggregate_rating']);
        $this->assertSame(120, $agg['data']['review_count']);
        $this->assertSame('aggregates_only', $agg['data']['retention_rule']);
        $this->assertNull($agg['data']['reviews'][0]['text']); // text NOT retained by default
        $kept = (new ReviewSourceAdapter())->fetch(['export' => $export, 'retain_full_text' => true, 'terms_allow_full_text' => true]);
        $this->assertSame('Great service!', $kept['data']['reviews'][0]['text']);
        $this->assertSame('full_text_retained_terms_allow', $kept['data']['retention_rule']);
    }

    // ---- Website crawler (Section 4) ----

    public function test_website_crawler_passes_through_flagged_fallback(): void
    {
        $failing = function (string $method, string $url, ?array $body): array {
            throw new \RuntimeException('connect ECONNREFUSED 127.0.0.1:8000');
        };
        $client = new WebsiteAnalysisClient('http://localhost:8000', $failing);
        $res = (new WebsiteCrawlerAdapter($client))->fetch(['url' => 'https://acme.com/']);
        $this->assertSame('partial', $res['status']);
        $this->assertSame('fallback', $res['data']['source']);
        $this->assertNotEmpty($res['data']['fallback_reason']);
    }

    public function test_website_crawler_maps_live_crawl_via_wat_manifest_mapper(): void
    {
        $wat = function (string $method, string $url, ?array $body): array {
            if (str_contains($url, '/api/crawls') && $method === 'POST') return ['status' => 201, 'body' => ['id' => 7], 'raw' => '{}'];
            if (str_contains($url, '/root-causes')) return ['status' => 200, 'body' => [], 'raw' => '[]'];
            if (str_contains($url, '/issues')) return ['status' => 200, 'body' => [
                ['key' => 'title-missing', 'module' => 'On-page', 'title' => '2 pages have no title', 'detail' => 'd', 'fix' => 'f', 'severity' => 'high', 'impact' => 4, 'effort' => 1, 'confidence' => 'Confirmed', 'pages' => ['https://acme.com/a'], 'templates' => ['fix' => []], 'evidence' => [], 'priority' => 12.0, 'category' => 'Quick win'],
            ], 'raw' => '[]'];
            return ['status' => 200, 'body' => [
                'site' => ['domain' => 'acme.com', 'start_url' => 'https://acme.com/'],
                'totals' => ['crawled' => 12, 'indexable' => 10, 'redirects' => 1, 'errors' => 1, 'sitemap' => 12],
                'stats' => ['health' => 82, 'counts' => ['Critical' => 0, 'Quick win' => 2, 'Strategic' => 1, 'Nice to have' => 1]],
                'psi' => [], 'gsc' => null, 'diff' => null,
            ], 'raw' => '{}'];
        };
        $res = (new WebsiteCrawlerAdapter(new WebsiteAnalysisClient('http://localhost:8000', $wat)))->fetch(['url' => 'https://acme.com/']);
        $this->assertSame('ok', $res['status']);
        $this->assertSame('live', $res['data']['source']);
        $this->assertSame(82, $res['data']['health']);
        $this->assertCount(1, $res['data']['findings']);
        $this->assertSame(0.90, $res['data']['findings'][0]['evidence_confidence']); // Confirmed -> 0.90
    }

    // ---- Competitor Discovery (Section 11) ----

    public function test_competitor_discovery_splits_and_never_infers_traffic(): void
    {
        $business = ['industry' => 'SEO services', 'services' => ['technical seo', 'content'], 'location' => 'Austin, Texas', 'keywords' => ['seo audit'], 'categories' => ['marketing']];
        $out = (new CompetitorDiscovery())->discover($business, [
            ['name' => 'Rival', 'domain' => 'rival.example', 'industry' => 'SEO services', 'services' => ['technical seo'], 'location' => 'Austin, Texas', 'keywords' => ['seo audit'], 'categories' => ['marketing'], 'discovery_source' => 'serp', 'evidence' => ['SERP position 2']],
            ['name' => 'Far SEO', 'domain' => 'far.example', 'industry' => 'SEO services', 'services' => [], 'location' => 'Berlin, Germany', 'keywords' => [], 'categories' => ['marketing'], 'discovery_source' => 'serp', 'evidence' => []],
            ['name' => 'Bread blog', 'domain' => 'bread.example', 'industry' => 'Cooking', 'services' => [], 'location' => 'Paris, France', 'keywords' => [], 'categories' => [], 'discovery_source' => 'serp', 'evidence' => []],
        ]);
        $this->assertSame(1, $out['counts']['direct']);
        $this->assertSame(1, $out['counts']['indirect']);
        $this->assertSame(1, $out['counts']['informational']);
        $this->assertSame('direct', $out['candidates'][0]['classification']);
        $this->assertNull($out['candidates'][0]['traffic']);
        $this->assertNull($out['candidates'][0]['revenue']);
        $this->assertNull($out['candidates'][0]['conversions']);
    }
}
