<?php

namespace App\Support\Acquisition\Adapters;

/**
 * DataForSEO Labs / SERP / Keywords — spec Section 10. KEY-GATED
 * (DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD, HTTP Basic auth).
 *
 * THREE separate evidence types are kept apart — never merged:
 *   - 'observed_serp': ranking URLs, positions, SERP features actually
 *     observed in a live SERP response.
 *   - 'provider_estimated': search volume, keyword difficulty, CPC,
 *     competition as estimated by DataForSEO. NEVER presented as actual
 *     website performance and NEVER invented — a missing estimate stays
 *     null with a note.
 *   - 'first_party_gsc': clicks/impressions from authorized Search
 *     Console. This adapter NEVER produces first-party metrics; they come
 *     only from SearchConsoleAdapter.
 * Every metric stores provider + methodology + evidence_type +
 * retrieved_at.
 *
 * No unauthorized SERP scraping: only the licensed DataForSEO API is
 * used. No login/password → status 'needs_key', no fake data.
 */
final class DataForSEOAdapter implements AdapterInterface
{
    use BuildsCommonResponse, HttpAdapter;

    public const SOURCE_ID = 'dataforseo';

    public const EVIDENCE_TYPES = ['observed_serp', 'provider_estimated', 'first_party_gsc'];

    private ?string $login;

    private ?string $password;

    public function __construct(?string $login = null, ?string $password = null, ?callable $fetcher = null)
    {
        $this->login = $login ?? (getenv('DATAFORSEO_LOGIN') ?: null);
        $this->password = $password ?? (getenv('DATAFORSEO_PASSWORD') ?: null);
        $this->fetcher = $fetcher;
    }

    public function sourceId(): string
    {
        return self::SOURCE_ID;
    }

    public static function envVars(): array
    {
        return ['DATAFORSEO_LOGIN', 'DATAFORSEO_PASSWORD'];
    }

    /**
     * fetch(['keyword' => string (required), 'search_engine' => 'google',
     *        'country' => 'US', 'location_name' => ?string,
     *        'language' => 'en', 'device' => 'desktop'|'mobile',
     *        'include_keyword_data' => bool]).
     */
    public function fetch(array $input): array
    {
        if ($this->login === null || $this->password === null) {
            return self::needsKey(self::SOURCE_ID, 'DATAFORSEO_LOGIN/DATAFORSEO_PASSWORD');
        }
        $keyword = trim((string) ($input['keyword'] ?? ''));
        if ($keyword === '') {
            return self::response(self::SOURCE_ID, 'failed', [], [], ['DataForSEOAdapter needs a "keyword".'], 0);
        }
        $engine = (string) ($input['search_engine'] ?? 'google');
        $country = (string) ($input['country'] ?? 'US');
        $language = (string) ($input['language'] ?? 'en');
        $device = (string) ($input['device'] ?? 'desktop');
        $locationName = $input['location_name'] ?? null;
        $headers = ['Authorization: Basic '.base64_encode($this->login.':'.$this->password)];
        $calls = 0;

        // 1. Observed SERP — live/advanced task.
        $serpBody = [[
            'keyword' => $keyword, 'language_code' => $language, 'device' => $device,
            'location_code' => self::countryToLocationCode($country),
        ]];
        if ($locationName !== null) $serpBody[0]['location_name'] = $locationName;
        $serp = $this->httpJson('POST', 'https://api.dataforseo.com/v3/serp/'.$engine.'/organic/live/advanced', $headers, json_encode($serpBody));
        $calls++;
        if (! is_array($serp) || ($serp['status_code'] ?? 0) !== 20000) {
            return self::response(self::SOURCE_ID, 'failed', [], [],
                ['DataForSEO SERP request failed'.(isset($serp['status_message']) ? ': '.$serp['status_message'] : ' (HTTP error).')], $calls);
        }
        $result = $serp['tasks'][0]['result'][0] ?? [];
        $observed = [];
        $competitorDomains = [];
        foreach ($result['items'] ?? [] as $item) {
            if (($item['type'] ?? '') !== 'organic') continue;
            $domain = parse_url((string) ($item['url'] ?? ''), PHP_URL_HOST) ?: null;
            if ($domain !== null && ! in_array($domain, $competitorDomains, true)) $competitorDomains[] = $domain;
            $observed[] = [
                'position' => $item['rank_absolute'] ?? $item['rank_group'] ?? null,
                'title' => $item['title'] ?? null,
                'url' => $item['url'] ?? null,
                'domain' => $domain,
                'description' => $item['description'] ?? null,
                'evidence_type' => 'observed_serp',
                'provider' => 'dataforseo',
                'methodology' => 'live SERP response, serp/google/organic/live/advanced',
                'retrieved_at' => self::nowIso(),
            ];
        }
        $serpFeatures = [];
        foreach ($result['items'] ?? [] as $item) {
            $t = (string) ($item['type'] ?? '');
            if ($t !== '' && $t !== 'organic' && ! in_array($t, $serpFeatures, true)) $serpFeatures[] = $t;
        }

        // 2. Provider-estimated keyword metrics (optional second call).
        $estimated = null;
        if ($input['include_keyword_data'] ?? false) {
            $vol = $this->httpJson('POST', 'https://api.dataforseo.com/v3/keywords_data/google_ads/search_volume/live', $headers,
                json_encode([['keywords' => [$keyword], 'location_code' => self::countryToLocationCode($country), 'language_code' => $language]]));
            $calls++;
            $vResult = $vol['tasks'][0]['result'][0] ?? null;
            if (is_array($vResult)) {
                // Keyed by metric name, same shape as the no-data branch below.
                $estimated = [
                    'search_volume' => self::metric('search_volume', $vResult['search_volume'] ?? null, 'DataForSEO Google Ads search volume (monthly average, provider estimate)'),
                    'keyword_difficulty' => self::metric('keyword_difficulty', $vResult['keyword_difficulty'] ?? null, 'DataForSEO keyword difficulty index (provider estimate)'),
                    'cpc' => self::metric('cpc', $vResult['cpc'] ?? null, 'DataForSEO Google Ads average CPC (provider estimate)'),
                    'competition' => self::metric('competition', $vResult['competition'] ?? null, 'DataForSEO Google Ads competition index 0..1 (provider estimate)'),
                ];
            } else {
                $estimated = [
                    'search_volume' => self::metric('search_volume', null, 'DataForSEO Google Ads search volume (provider estimate)'),
                    'keyword_difficulty' => self::metric('keyword_difficulty', null, 'DataForSEO keyword difficulty index (provider estimate)'),
                    'cpc' => self::metric('cpc', null, 'DataForSEO Google Ads average CPC (provider estimate)'),
                    'competition' => self::metric('competition', null, 'DataForSEO Google Ads competition index (provider estimate)'),
                    'note' => 'Keyword metrics endpoint returned no data for this keyword — estimates are null, never invented.',
                ];
            }
        }

        $data = [
            'keyword' => $keyword,
            'search_engine' => $engine,
            'country' => $country,
            'location' => $locationName,
            'language' => $language,
            'device' => $device,
            'search_intent' => $result['search_intent'] ?? null,
            'observed_serp_results' => $observed,
            'serp_features' => $serpFeatures,
            'competitor_domains' => $competitorDomains,
            'provider_estimated_metrics' => $estimated,
            'first_party_gsc_metrics' => null, // NEVER produced here — see SearchConsoleAdapter.
            'retrieved_at' => self::nowIso(),
        ];
        $evidence = [self::evidence('serp_results_observed', (string) count($observed), 0.90)];
        if ($estimated !== null) $evidence[] = self::evidence('keyword_metrics_estimated', $keyword, 0.60);
        return self::response(self::SOURCE_ID, 'ok', $data, $evidence, [], $calls);
    }

    /** One provider-estimated metric, always carrying provider + methodology + evidence type. */
    private static function metric(string $name, mixed $value, string $methodology): array
    {
        return [
            'name' => $name,
            'value' => $value,
            'provider' => 'dataforseo',
            'methodology' => $methodology,
            'evidence_type' => 'provider_estimated',
            'retrieved_at' => self::nowIso(),
        ];
    }

    /** Small country → DataForSEO location_code map (extend as needed). */
    private static function countryToLocationCode(string $country): int
    {
        return ['US' => 2840, 'GB' => 2826, 'PK' => 2586, 'IN' => 2356, 'CA' => 2124, 'AU' => 2036, 'DE' => 2276, 'AE' => 2036][$country] ?? 2840;
    }
}
