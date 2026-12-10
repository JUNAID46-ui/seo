<?php

namespace Tests\Unit;

use App\Support\Acquisition\SourceRegistry;
use App\Support\Acquisition\Adapters\CompanyRegistryAdapter;
use App\Support\Acquisition\Adapters\GooglePlacesAdapter;
use PHPUnit\Framework\TestCase;

/**
 * Unit tests for the Source Registry + quota tracking + common response shape.
 *
 * WRITTEN ONLY — NOT RUN HERE: this VM has no PHP/Composer, so
 * `vendor/bin/phpunit` could not be executed.
 * Run with:  cd backend && vendor/bin/phpunit --filter AcquisitionSourcesTest
 *
 * All HTTP is injected via fetcher callables; quota state goes to a temp dir.
 */
class AcquisitionSourcesTest extends TestCase
{
    private string $tmpDir;

    protected function setUp(): void
    {
        $this->tmpDir = sys_get_temp_dir().'/acquisition-test-'.uniqid();
        mkdir($this->tmpDir, 0777, true);
    }

    protected function tearDown(): void
    {
        array_map('unlink', glob($this->tmpDir.'/*') ?: []);
        rmdir($this->tmpDir);
    }

    private function registry(): SourceRegistry
    {
        return new SourceRegistry(
            dirname(__DIR__, 2).'/resources/data/sources.json',
            $this->tmpDir.'/quotas.json',
        );
    }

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

    public function test_registry_validates_with_all_11_sources_and_18_fields(): void
    {
        $reg = $this->registry();
        $this->assertSame([], $reg->validate());
        $this->assertCount(11, $reg->all());
        foreach ($reg->all() as $entry) {
            foreach (SourceRegistry::FIELDS as $field) {
                $this->assertArrayHasKey($field, $entry, $entry['source_id'].' missing '.$field);
            }
        }
        $this->assertSame('domain_dns', $reg->get('domain_dns')['source_id']);
    }

    public function test_registry_fallback_sources_resolve_and_enabled_sources_are_free_only(): void
    {
        $reg = $this->registry();
        $ids = array_column($reg->all(), 'source_id');
        foreach ($reg->all() as $entry) {
            foreach ($entry['fallback_sources'] as $fb) {
                $this->assertContains($fb, $ids, $entry['source_id'].' fallback '.$fb.' is not registered');
            }
        }
        $this->assertSame(
            ['company_registry', 'domain_dns', 'website_crawler', 'common_crawl', 'social_discovery'],
            array_column($reg->enabledSources(), 'source_id'),
        );
        $this->assertFalse($reg->get('google_places')['enabled_status']);
        $this->assertFalse($reg->get('dataforseo')['enabled_status']);
    }

    public function test_quota_tracking_daily_and_monthly(): void
    {
        $reg = $this->registry();
        $this->assertSame(['daily' => 100, 'monthly' => 3000, 'daily_used' => 0, 'monthly_used' => 0], $reg->quotaRemaining('google_places'));
        $this->assertFalse($reg->isOverQuota('google_places'));
        $reg->recordUse('google_places', 2);
        $reg->recordUse('google_places', 1);
        $this->assertSame(3, $reg->usedToday('google_places'));
        $this->assertSame(3, $reg->usedThisMonth('google_places'));
        $this->assertSame(97, $reg->quotaRemaining('google_places')['daily']);
        // Quota state survives across instances (persisted file).
        $this->assertSame(3, $this->registry()->usedToday('google_places'));
        // review_sources has a 0 quota: over quota immediately.
        $this->assertTrue($reg->isOverQuota('review_sources'));
        $this->expectException(\InvalidArgumentException::class);
        $reg->recordUse('no_such_source', 1);
    }

    public function test_places_adapter_needs_key_without_a_key_and_never_fabricates(): void
    {
        $res = (new GooglePlacesAdapter(null, $this->fetcher([])))->fetch(['query' => 'Acme']);
        $this->assertSame('needs_key', $res['status']);
        $this->assertSame('google_places', $res['source_id']);
        $this->assertSame([], $res['data']);
        $this->assertSame(0, $res['quota_used']);
        $this->assertStringContainsString('GOOGLE_API_KEY', $res['errors'][0]);
    }

    public function test_places_discovery_uses_explicit_field_mask_and_tracks_usage(): void
    {
        $seenMasks = [];
        $fetcher = function (string $method, string $url, array $headers = [], ?string $body = null) use (&$seenMasks): array {
            foreach ($headers as $h) {
                if (str_starts_with($h, 'X-Goog-FieldMask:')) $seenMasks[] = trim(substr($h, strlen('X-Goog-FieldMask:')));
            }
            return $this->ok(['places' => [[
                'id' => 'ChIJ123', 'displayName' => ['text' => 'Acme Corp'],
                'formattedAddress' => '1 Acme Way, Chicago, IL',
                'primaryType' => 'corporation', 'businessStatus' => 'OPERATIONAL',
                'location' => ['latitude' => 41.8, 'longitude' => -87.6],
            ]]]);
        };
        $res = (new GooglePlacesAdapter('test-key', $fetcher))->fetch(['query' => 'Acme Corp', 'location' => 'Chicago']);
        $this->assertSame('ok', $res['status']);
        $this->assertSame('Acme Corp', $res['data']['name']);
        $this->assertSame('ChIJ123', $res['data']['place_id']);
        // No wildcard anywhere; discovery mask has no phone/website/rating.
        foreach ($seenMasks as $mask) {
            $this->assertStringNotContainsString('*', $mask);
            $this->assertStringNotContainsString('internationalPhoneNumber', $mask);
        }
        $this->assertSame(1, $res['data']['usage']['requests']);
        $this->assertSame(['text_search'], $res['data']['usage']['sku_category']);
        $this->assertSame(0.032, $res['data']['usage']['cost_estimate_usd']);
        $this->assertSame(1, $res['quota_used']);
    }

    public function test_company_registry_sec_hit_keeps_registered_and_operating_addresses_separate(): void
    {
        $stubs = [
            'company_tickers.json' => $this->ok(['0' => ['cik_str' => 123456, 'ticker' => 'ACME', 'title' => 'Acme Corporation']]),
            'submissions/CIK' => $this->ok([
                'name' => 'Acme Corporation',
                'addresses' => ['mailing' => ['street1' => '1 Acme Way', 'city' => 'Chicago', 'stateOrCountry' => 'IL', 'zipCode' => '60601']],
                'filings' => ['recent' => ['form' => ['10-K'], 'filingDate' => ['2026-02-01'], 'accessionNumber' => ['0000000001-26-000001']]],
            ]),
        ];
        $res = (new CompanyRegistryAdapter(null, $this->fetcher($stubs)))->fetch(['company_name' => 'Acme Corporation']);
        $this->assertSame('ok', $res['status']);
        $rec = $res['data']['registries'][0];
        $this->assertSame('Acme Corporation', $rec['legal_name']);
        $this->assertSame('0000123456', $rec['registration_number']); // SEC CIKs are 10 digits
        $this->assertSame('1 Acme Way, Chicago, IL, 60601', $rec['registered_address']);
        $this->assertNull($rec['operating_address']);
        $this->assertNull($res['data']['operating_address']);
    }

    public function test_company_registry_miss_is_ok_with_empty_data_never_invented(): void
    {
        $stubs = ['company_tickers.json' => $this->ok(['0' => ['cik_str' => 1, 'ticker' => 'X', 'title' => 'Totally Different Inc']])];
        $res = (new CompanyRegistryAdapter(null, $this->fetcher($stubs)))->fetch(['company_name' => 'Nonexistent Bakery LLC']);
        $this->assertSame('ok', $res['status']);
        $this->assertFalse($res['data']['found_in_any_registry']);
        $this->assertSame([], $res['data']['registries']);
    }
}
