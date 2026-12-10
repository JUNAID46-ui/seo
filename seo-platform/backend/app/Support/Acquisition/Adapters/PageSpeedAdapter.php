<?php

namespace App\Support\Acquisition\Adapters;

/**
 * PageSpeed Insights API v5 — spec Section 23(6): validated performance
 * data. KEY-GATED (PSI_API_KEY). Returns CrUX field data + Lighthouse lab
 * data for the official domain.
 *
 * Confidence rule (matches WatManifestMapper): CrUX field data counts as
 * Confirmed (0.90); Lighthouse lab-only data counts as Likely (0.65).
 * No field data at all → status 'partial' with an explicit note.
 * No key → status 'needs_key', no fake data.
 */
final class PageSpeedAdapter implements AdapterInterface
{
    use BuildsCommonResponse, HttpAdapter;

    public const SOURCE_ID = 'pagespeed';

    private ?string $apiKey;

    public function __construct(?string $apiKey = null, ?callable $fetcher = null)
    {
        $this->apiKey = $apiKey ?? (getenv('PSI_API_KEY') ?: null);
        $this->fetcher = $fetcher;
    }

    public function sourceId(): string
    {
        return self::SOURCE_ID;
    }

    public static function envVars(): array
    {
        return ['PSI_API_KEY'];
    }

    /** fetch(['url' => string, 'strategy' => 'desktop'|'mobile']). */
    public function fetch(array $input): array
    {
        if ($this->apiKey === null) {
            return self::needsKey(self::SOURCE_ID, 'PSI_API_KEY');
        }
        $url = trim((string) ($input['url'] ?? ''));
        if ($url === '' || ! preg_match('/^https?:\/\//i', $url)) {
            return self::response(self::SOURCE_ID, 'failed', [], [], ['PageSpeedAdapter needs a full "url" (https://…).'], 0);
        }
        $strategy = ($input['strategy'] ?? 'desktop') === 'mobile' ? 'mobile' : 'desktop';
        $res = $this->http('GET', 'https://www.googleapis.com/pagespeedonline/v5/runPagespeed?'.http_build_query([
            'url' => $url, 'strategy' => $strategy, 'key' => $this->apiKey,
        ]));
        if ($res['status'] < 200 || $res['status'] >= 300 || ! is_array($res['json'])) {
            return self::response(self::SOURCE_ID, 'failed', [], [], ["PageSpeed Insights request failed (HTTP {$res['status']})."], 1);
        }
        $json = $res['json'];
        $lab = $json['lighthouseResult']['categories']['performance']['score'] ?? null;
        $field = $json['loadingExperience']['metrics'] ?? null;
        $originField = $json['originLoadingExperience']['metrics'] ?? null;
        $data = [
            'url' => $url,
            'strategy' => $strategy,
            'lighthouse_score' => $lab !== null ? (float) $lab : null,
            'crux_field' => $field,
            'crux_origin_field' => $originField,
            'has_field_data' => $field !== null,
            'metrics' => $this->pickMetrics($json),
        ];
        $evidence = [];
        if ($field !== null) $evidence[] = self::evidence('crux_field_data', 'CrUX field data present', 0.90);
        if ($lab !== null) $evidence[] = self::evidence('lighthouse_lab_score', (string) $lab, 0.65);
        if ($field === null) {
            return self::response(self::SOURCE_ID, 'partial', $data, $evidence,
                ['No CrUX field data for this URL — Lighthouse lab data only (Likely confidence, not Confirmed).'], 1);
        }
        return self::response(self::SOURCE_ID, 'ok', $data, $evidence, [], 1);
    }

    private function pickMetrics(array $json): array
    {
        $out = [];
        foreach (['largestContentfulPaint', 'cumulativeLayoutShift', 'interactionToNextPaint', 'firstContentfulPaint'] as $m) {
            $v = $json['lighthouseResult']['audits'][$m]['displayValue'] ?? null;
            if ($v !== null) $out[$m] = $v;
        }
        return $out;
    }
}
