<?php

namespace App\Support\Acquisition\Adapters;

use App\Support\Pipeline\WatManifestMapper;
use App\Support\WebsiteAnalysisClient;

/**
 * Website Crawler — spec Section 4. REAL via WebsiteAnalysisClient (the
 * existing Website Analysis Tool FastAPI service). This adapter NEVER
 * re-implements the crawler: it starts a crawl, then maps the summary,
 * issues and root causes into the common response (mapping per
 * WatManifestMapper).
 *
 * startCrawl() always sends confirm_permission: true — a crawl runs only
 * for a site the business owns or has the owner's permission to audit.
 * Unreachable WAT service → the client's flagged fallback is passed
 * through as status 'partial' with source 'fallback' clearly marked in
 * the data — never presented as live data.
 */
final class WebsiteCrawlerAdapter implements AdapterInterface
{
    use BuildsCommonResponse;

    public const SOURCE_ID = 'website_crawler';

    private WebsiteAnalysisClient $client;

    public function __construct(?WebsiteAnalysisClient $client = null)
    {
        $this->client = $client ?? new WebsiteAnalysisClient();
    }

    public function sourceId(): string
    {
        return self::SOURCE_ID;
    }

    public static function envVars(): array
    {
        return ['WAT_API_URL'];
    }

    /** fetch(['url' => string, 'crawl_options' => array]). */
    public function fetch(array $input): array
    {
        $url = trim((string) ($input['url'] ?? ''));
        if ($url === '' || ! preg_match('/^https?:\/\//i', $url)) {
            return self::response(self::SOURCE_ID, 'failed', [], [], ['WebsiteCrawlerAdapter needs a full "url" (https://…).'], 0);
        }
        $calls = 0;
        $started = $this->client->startCrawl($url, $input['crawl_options'] ?? []);
        $calls++;
        if (($started['source'] ?? '') === 'fallback') {
            return self::response(self::SOURCE_ID, 'partial', [
                'url' => $url,
                'domain' => parse_url($url, PHP_URL_HOST) ?: $url,
                'source' => 'fallback',
                'fallback_reason' => $started['fallback_reason'] ?? 'Website Analysis Tool service unreachable.',
                'note' => 'No live crawl ran. This fallback sample is NOT live crawl data.',
                'crawl' => $started['crawl'] ?? null,
            ], [], ['Website Analysis Tool unreachable — fallback sample returned, not live data.'], $calls);
        }
        $crawlId = (int) ($started['crawl']['id'] ?? 0);
        $summary = $this->client->getSummary($crawlId);
        $calls++;
        $issues = $this->client->getIssues($crawlId);
        $calls++;
        $causes = $this->client->getRootCauses($crawlId);
        $calls++;
        $mapped = WatManifestMapper::mapToManifestFields([
            'summary' => $summary['summary'] ?? [],
            'issues' => $issues['issues'] ?? [],
            'root_causes' => $causes['root_causes'] ?? [],
            'pages' => [],
            'source' => $summary['source'] ?? 'live',
        ], ['website' => $url]);
        $data = [
            'url' => $url,
            'domain' => parse_url($url, PHP_URL_HOST) ?: $url,
            'source' => 'live',
            'crawl_id' => $crawlId,
            'health' => $mapped['business']['website'] !== '' ? ($summary['summary']['stats']['health'] ?? null) : null,
            'totals' => $summary['summary']['totals'] ?? [],
            'findings' => $mapped['findings'],
            'root_causes' => $mapped['root_causes'],
            'chart_datasets' => $mapped['chart_datasets'],
            'sections' => $mapped['sections'],
        ];
        $evidence = [self::evidence('website_crawled', $data['domain'], 0.90)];
        foreach (array_slice($mapped['findings'], 0, 5) as $f) {
            $evidence[] = self::evidence('finding:'.$f['key'], $f['title'], (float) $f['evidence_confidence']);
        }
        return self::response(self::SOURCE_ID, 'ok', $data, $evidence, [], $calls);
    }
}
