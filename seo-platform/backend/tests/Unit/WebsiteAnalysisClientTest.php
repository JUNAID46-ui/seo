<?php

namespace Tests\Unit;

use App\Support\WebsiteAnalysisClient;
use PHPUnit\Framework\TestCase;

/**
 * Unit tests for the Website Analysis Tool client.
 *
 * WRITTEN ONLY — NOT RUN HERE: this VM has no PHP/Composer and no apt-get
 * installs are allowed, so `vendor/bin/phpunit` could not be executed.
 * Run with:  cd backend && vendor/bin/phpunit --filter WebsiteAnalysisClientTest
 *
 * All HTTP is injected via a $fetcher callable, so no test touches the
 * network or a live Website Analysis Tool service.
 */
class WebsiteAnalysisClientTest extends TestCase
{
    private function failingFetcher(): callable
    {
        return function (string $method, string $url, ?array $body): array {
            throw new \RuntimeException('connect ECONNREFUSED 127.0.0.1:8000');
        };
    }

    private function okFetcher(array $body, int $status = 200): callable
    {
        return function (string $method, string $url, ?array $bodyArg) use ($body, $status): array {
            return ['status' => $status, 'body' => $body, 'raw' => json_encode($body)];
        };
    }

    public function test_default_base_url_and_env_override(): void
    {
        $this->assertSame('http://localhost:8000', (new WebsiteAnalysisClient(null, $this->failingFetcher()))->baseUrl());
        $this->assertSame('http://wat:9000', (new WebsiteAnalysisClient('http://wat:9000/', $this->failingFetcher()))->baseUrl());
    }

    public function test_start_crawl_always_sends_confirm_permission_true(): void
    {
        $sent = null;
        $fetcher = function (string $method, string $url, ?array $body) use (&$sent): array {
            $sent = $body;
            return ['status' => 201, 'body' => ['id' => 7, 'status' => 'queued'], 'raw' => '{}'];
        };
        $client = new WebsiteAnalysisClient('http://localhost:8000', $fetcher);
        // Even an explicit false in options must not override the requirement.
        $r = $client->startCrawl('https://example.com', ['confirm_permission' => false, 'max_pages' => 50]);
        $this->assertSame('live', $r['source']);
        $this->assertTrue($sent['confirm_permission']);
        $this->assertSame(50, $sent['max_pages']);
        $this->assertSame('https://example.com', $sent['url']);
    }

    public function test_fallback_flag_when_service_unreachable(): void
    {
        $client = new WebsiteAnalysisClient('http://localhost:8000', $this->failingFetcher());
        $started = $client->startCrawl('https://example.com');
        $this->assertSame('fallback', $started['source']);
        $this->assertStringContainsString('unreachable', $started['fallback_reason']);
        $this->assertSame('fallback', $started['crawl']['source']);

        $summary = $client->getSummary(42);
        $this->assertSame('fallback', $summary['source']);
        $this->assertSame(12, $summary['summary']['totals']['crawled']);

        $issues = $client->getIssues(42);
        $this->assertSame('fallback', $issues['source']);
        $this->assertSame(WebsiteAnalysisClient::sampleIssues(), $issues['issues']);

        $pages = $client->getPages(42);
        $this->assertSame('fallback', $pages['source']);
        $this->assertNotEmpty($pages['pages']);

        $causes = $client->getRootCauses(42);
        $this->assertSame('fallback', $causes['source']);
        $this->assertSame(WebsiteAnalysisClient::sampleRootCauses(), $causes['root_causes']);

        $pdf = $client->getReportPdf(42);
        $this->assertSame('fallback', $pdf['source']);
        $this->assertNull($pdf['pdf']);

        $csv = $client->getTasksCsv(42);
        $this->assertSame('fallback', $csv['source']);
        $this->assertStringContainsString('Fallback task', $csv['csv']);

        $this->assertFalse($client->isReachable());
    }

    public function test_live_path_returns_source_live(): void
    {
        $client = new WebsiteAnalysisClient('http://localhost:8000', $this->okFetcher(['id' => 42, 'status' => 'done']));
        $summary = $client->getSummary(42);
        $this->assertSame('live', $summary['source']);
        $this->assertSame('done', $summary['summary']['status']);
        $this->assertTrue($client->isReachable());
    }

    public function test_http_error_is_a_flagged_fallback_not_live(): void
    {
        $client = new WebsiteAnalysisClient('http://localhost:8000', $this->okFetcher(['detail' => 'not found'], 404));
        $summary = $client->getSummary(999);
        $this->assertSame('fallback', $summary['source']);
        $this->assertStringContainsString('404', $summary['fallback_reason']);
    }

    public function test_sample_issues_carry_wat_priority_and_category_labels(): void
    {
        $issues = WebsiteAnalysisClient::sampleIssues();
        $this->assertSame(12.0, $issues[0]['priority']);
        $this->assertSame('Quick win', $issues[0]['category']);
        $this->assertSame('Confirmed', $issues[0]['confidence']);
    }
}
