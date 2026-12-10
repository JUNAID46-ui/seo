<?php

namespace App\Support\Acquisition\Adapters;

/**
 * Google Search Console API — spec Section 8. KEY-GATED
 * (GSC_SERVICE_ACCOUNT) and AUTHORIZATION-GATED: only properties the
 * business authorized may be queried.
 *
 *   - No GSC_SERVICE_ACCOUNT → status 'needs_key'.
 *   - $authorized false (or property not supplied) → status 'failed',
 *     error 'not authorized', and data['availability'] = 'NOT_AVAILABLE'.
 *     Clicks/impressions are NEVER estimated — unavailable means
 *     unavailable; the run continues with public research and the report
 *     must explain the limitation.
 *   - Authorized but no OAuth access token available → 'failed' (the
 *     service-account JSON alone is not a token; token exchange via the
 *     Google OAuth2 flow is a deployment step, see README.md).
 *
 * Collects (all labelled first-party, metric_type 'first_party_gsc'):
 * clicks, impressions, CTR, average position, queries, landing pages,
 * country, device, date; sitemaps + URL inspection where available.
 * Configurable date ranges. Raw responses are stored under data['raw']
 * alongside normalized metrics — never one without the other.
 */
final class SearchConsoleAdapter implements AdapterInterface
{
    use BuildsCommonResponse, HttpAdapter;

    public const SOURCE_ID = 'search_console';

    private ?string $serviceAccount;

    private ?string $accessToken;

    public function __construct(?string $serviceAccount = null, ?string $accessToken = null, ?callable $fetcher = null)
    {
        $this->serviceAccount = $serviceAccount ?? (getenv('GSC_SERVICE_ACCOUNT') ?: null);
        $this->accessToken = $accessToken ?? (getenv('GSC_ACCESS_TOKEN') ?: null);
        $this->fetcher = $fetcher;
    }

    public function sourceId(): string
    {
        return self::SOURCE_ID;
    }

    public static function envVars(): array
    {
        return ['GSC_SERVICE_ACCOUNT', 'GSC_ACCESS_TOKEN'];
    }

    /**
     * fetch(['site_url' => string (e.g. 'sc-domain:example.com' or full URL),
     *        'authorized' => bool (REQUIRED — explicit business authorization),
     *        'start_date' => 'YYYY-MM-DD', 'end_date' => 'YYYY-MM-DD',
     *        'dimensions' => ['query','page','country','device'],
     *        'include_sitemaps' => bool, 'inspect_url' => ?string]).
     */
    public function fetch(array $input): array
    {
        if ($this->serviceAccount === null) {
            return self::needsKey(self::SOURCE_ID, 'GSC_SERVICE_ACCOUNT');
        }
        $siteUrl = trim((string) ($input['site_url'] ?? ''));
        if (! ($input['authorized'] ?? false) || $siteUrl === '') {
            return self::response(self::SOURCE_ID, 'failed', [
                'availability' => 'NOT_AVAILABLE',
                'property' => $siteUrl !== '' ? $siteUrl : null,
                'first_party' => true,
                'note' => 'Search Console data is first-party property data. No authorization was given for this property, so no clicks/impressions are reported or estimated.',
            ], [], ['not authorized'], 0);
        }
        if ($this->accessToken === null) {
            return self::response(self::SOURCE_ID, 'failed', [
                'availability' => 'NOT_AVAILABLE', 'property' => $siteUrl, 'first_party' => true,
            ], [], ['Authorized for this property, but no OAuth access token is available — complete the Google OAuth2 token exchange (GSC_ACCESS_TOKEN) first. No data was estimated.'], 0);
        }
        $start = (string) ($input['start_date'] ?? gmdate('Y-m-d', strtotime('-28 days')));
        $end = (string) ($input['end_date'] ?? gmdate('Y-m-d', strtotime('-1 day')));
        $dimensions = $input['dimensions'] ?? ['query', 'page'];
        $headers = ['Authorization: Bearer '.$this->accessToken];
        $calls = 0;
        $analytics = $this->httpJson('POST',
            'https://www.googleapis.com/webmasters/v3/sites/'.urlencode($siteUrl).'/searchAnalytics/query',
            $headers,
            json_encode(['startDate' => $start, 'endDate' => $end, 'dimensions' => array_values($dimensions), 'rowLimit' => 1000]));
        $calls++;
        if (! is_array($analytics)) {
            return self::response(self::SOURCE_ID, 'failed', [
                'availability' => 'NOT_AVAILABLE', 'property' => $siteUrl, 'first_party' => true,
            ], [], ['Search Console Search Analytics query failed. No data was estimated.'], $calls);
        }
        $rows = [];
        $totals = ['clicks' => 0, 'impressions' => 0];
        $positions = [];
        foreach ($analytics['rows'] ?? [] as $r) {
            $keys = $r['keys'] ?? [];
            $row = ['clicks' => (int) ($r['clicks'] ?? 0), 'impressions' => (int) ($r['impressions'] ?? 0),
                'ctr' => (float) ($r['ctr'] ?? 0), 'position' => (float) ($r['position'] ?? 0),
                'metric_type' => 'first_party_gsc', 'engine' => 'google', 'first_party' => true];
            foreach (array_values($dimensions) as $i => $dim) {
                $row[$dim] = $keys[$i] ?? null;
            }
            $rows[] = $row;
            $totals['clicks'] += $row['clicks'];
            $totals['impressions'] += $row['impressions'];
            $positions[] = $row['position'];
        }
        $totals['ctr'] = $totals['impressions'] > 0 ? round($totals['clicks'] / $totals['impressions'], 4) : 0.0;
        $totals['avg_position'] = $positions !== [] ? round(array_sum($positions) / count($positions), 2) : null;
        $totals['metric_type'] = 'first_party_gsc';
        $totals['engine'] = 'google';
        $totals['first_party'] = true;

        $raw = ['search_analytics' => $analytics];
        $sitemaps = null;
        if ($input['include_sitemaps'] ?? false) {
            $sitemaps = $this->httpJson('GET',
                'https://www.googleapis.com/webmasters/v3/sites/'.urlencode($siteUrl).'/sitemaps', $headers);
            $calls++;
            $raw['sitemaps'] = $sitemaps;
        }
        $inspection = null;
        if (! empty($input['inspect_url'])) {
            $inspection = $this->httpJson('POST',
                'https://searchconsole.googleapis.com/v1/urlInspection/index:inspect', $headers,
                json_encode(['inspectionUrl' => $input['inspect_url'], 'siteUrl' => $siteUrl]));
            $calls++;
            $raw['url_inspection'] = $inspection;
        }
        $data = [
            'availability' => 'AVAILABLE',
            'property' => $siteUrl,
            'first_party' => true,
            'date_range' => ['start' => $start, 'end' => $end],
            'dimensions' => array_values($dimensions),
            'totals' => $totals,
            'rows' => $rows,
            'row_count' => count($rows),
            'note' => 'Search Analytics may not return every row (API row limits apply).',
            'sitemaps' => $sitemaps,
            'url_inspection' => $inspection,
            'raw' => $raw,
        ];
        $evidence = [self::evidence('search_console_clicks', (string) $totals['clicks'], 0.95),
            self::evidence('search_console_impressions', (string) $totals['impressions'], 0.95)];
        return self::response(self::SOURCE_ID, 'ok', $data, $evidence, [], $calls);
    }
}
