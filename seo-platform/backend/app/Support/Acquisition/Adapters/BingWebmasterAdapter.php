<?php

namespace App\Support\Acquisition\Adapters;

/**
 * Bing Webmaster API — spec Section 9. KEY-GATED (BING_API_KEY).
 *
 * Current REST API ONLY (https://ssl.bing.com/webmaster/api.svc/json/…).
 * NO legacy SOAP/POX is used anywhere in this adapter.
 *
 * Collects where available: search performance (RankAndTrafficStats),
 * keyword data (QueryStats), crawl info (CrawlStats), links (GetLinks),
 * indexing info, sitemaps (GetSitemaps).
 *
 * EVERY metric is labelled Bing-specific (engine 'bing',
 * metric_type 'bing_webmaster'). Bing and Google metrics are NEVER merged
 * without identifying the engine — they live in separate evidence types
 * and separate data sections.
 * No key → status 'needs_key', no fake data.
 */
final class BingWebmasterAdapter implements AdapterInterface
{
    use BuildsCommonResponse, HttpAdapter;

    public const SOURCE_ID = 'bing_webmaster';

    private ?string $apiKey;

    public function __construct(?string $apiKey = null, ?callable $fetcher = null)
    {
        $this->apiKey = $apiKey ?? (getenv('BING_API_KEY') ?: null);
        $this->fetcher = $fetcher;
    }

    public function sourceId(): string
    {
        return self::SOURCE_ID;
    }

    public static function envVars(): array
    {
        return ['BING_API_KEY'];
    }

    /**
     * fetch(['site_url' => string, 'authorized' => bool,
     *        'include' => ['performance','keywords','crawl','links','sitemaps']]).
     * 'authorized' means the business verified this site in Bing Webmaster
     * Tools; without it the adapter refuses (first-party data, same rule as
     * Search Console). Defaults to all sections.
     */
    public function fetch(array $input): array
    {
        if ($this->apiKey === null) {
            return self::needsKey(self::SOURCE_ID, 'BING_API_KEY');
        }
        $siteUrl = trim((string) ($input['site_url'] ?? ''));
        if ($siteUrl === '') {
            return self::response(self::SOURCE_ID, 'failed', [], [], ['BingWebmasterAdapter needs a "site_url".'], 0);
        }
        if (! ($input['authorized'] ?? false)) {
            return self::response(self::SOURCE_ID, 'failed', [
                'availability' => 'NOT_AVAILABLE', 'property' => $siteUrl, 'engine' => 'bing',
                'note' => 'Bing Webmaster data is first-party data for sites the business verified. No authorization was given, so nothing is reported or estimated.',
            ], [], ['not authorized'], 0);
        }
        $include = $input['include'] ?? ['performance', 'keywords', 'crawl', 'links', 'sitemaps'];
        $base = 'https://ssl.bing.com/webmaster/api.svc/json';
        $q = http_build_query(['siteUrl' => $siteUrl, 'apikey' => $this->apiKey]);
        $calls = 0;
        $data = ['property' => $siteUrl, 'engine' => 'bing', 'metric_type' => 'bing_webmaster', 'availability' => 'AVAILABLE'];
        $errors = [];
        $get = function (string $endpoint) use ($base, $q, &$calls): mixed {
            $calls++;
            return $this->httpJson('GET', $base.$endpoint.'?'.$q);
        };
        if (in_array('performance', $include, true)) {
            $perf = $get('/GetRankAndTrafficStats');
            $data['performance'] = self::tagBing($perf);
            if ($perf === null) $errors[] = 'GetRankAndTrafficStats returned no data.';
        }
        if (in_array('keywords', $include, true)) {
            $kw = $get('/GetQueryStats');
            $data['keywords'] = self::tagBing($kw);
            if ($kw === null) $errors[] = 'GetQueryStats returned no data.';
        }
        if (in_array('crawl', $include, true)) {
            $crawl = $get('/GetCrawlStats');
            $data['crawl'] = self::tagBing($crawl);
            if ($crawl === null) $errors[] = 'GetCrawlStats returned no data.';
        }
        if (in_array('links', $include, true)) {
            $links = $get('/GetLinks');
            $data['links'] = self::tagBing($links);
            if ($links === null) $errors[] = 'GetLinks returned no data.';
        }
        if (in_array('sitemaps', $include, true)) {
            $maps = $get('/GetSitemaps');
            $data['sitemaps'] = self::tagBing($maps);
            if ($maps === null) $errors[] = 'GetSitemaps returned no data.';
        }
        $evidence = [self::evidence('bing_property', $siteUrl, 0.90)];
        $status = $errors === [] ? 'ok' : 'partial';
        return self::response(self::SOURCE_ID, $status, $data, $evidence, $errors, $calls);
    }

    /**
     * Tag a Bing payload as Bing-specific. Bing wraps JSON in {"d": …};
     * unwrap it and stamp engine + metric_type so Bing numbers can never
     * be mistaken for Google numbers downstream.
     */
    private static function tagBing(mixed $payload): mixed
    {
        if ($payload === null) return null;
        $unwrapped = (is_array($payload) && array_key_exists('d', $payload)) ? $payload['d'] : $payload;
        if (! is_array($unwrapped)) return $unwrapped;
        $unwrapped['_engine'] = 'bing';
        $unwrapped['_metric_type'] = 'bing_webmaster';
        return $unwrapped;
    }
}
