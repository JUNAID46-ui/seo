<?php

namespace App\Support\Acquisition;

/**
 * Competitor Discovery — spec Section 11.
 *
 * Signals: industry, service overlap, geographic overlap, shared keywords,
 * public search results, related pages, public categories.
 *
 * Output: Competitor Candidate records — name, domain, industry, service
 * overlap, location overlap, discovery source, evidence, competitor
 * confidence. Candidates are split into direct / indirect / informational:
 *   - direct: strong service overlap AND geographic overlap (or very high
 *     confidence >= 0.60 with service overlap).
 *   - indirect: same industry/category or shared keywords, but no direct
 *     service + geography overlap.
 *   - informational: a search result with no real competitor signal
 *     (directories, news, how-to pages, unrelated businesses). NOT every
 *     search result is auto-classified as a competitor.
 *
 * After verification, competitor public sites may be crawled ONLY within
 * permissions / site terms / robots (via WebsiteCrawlerAdapter — the
 * crawl itself is out of scope here; this class only records
 * crawl_allowed as null/unknown until that check runs).
 *
 * NEVER infer competitor traffic, revenue, or conversions without valid
 * data: those fields exist on the record and stay null, not estimated.
 *
 * Pure PHP, no network: the caller supplies candidate records (from SERP
 * results, Places, directories); this class scores and classifies them.
 */
final class CompetitorDiscovery
{
    /** Signal weights for competitor confidence (documented, deterministic). */
    public const WEIGHTS = [
        'industry' => 0.25,
        'service_overlap' => 0.30,
        'location_overlap' => 0.20,
        'shared_keywords' => 0.15,
        'category' => 0.10,
    ];

    public const DIRECT_THRESHOLD = 0.60;

    public const INDIRECT_THRESHOLD = 0.35;

    /**
     * Score one candidate against the subject business.
     * $business: ['industry'=>?string, 'services'=>[string], 'location'=>?string, 'keywords'=>[string], 'categories'=>[string]]
     * $candidate: ['name'=>string, 'domain'=>?string, 'industry'=>?string, 'services'=>[string],
     *              'location'=>?string, 'keywords'=>[string], 'categories'=>[string],
     *              'discovery_source'=>string, 'evidence'=>[string]]
     * Returns the full Competitor Candidate record.
     */
    public function scoreCandidate(array $business, array $candidate): array
    {
        $signals = [
            'industry' => self::textMatch((string) ($business['industry'] ?? ''), (string) ($candidate['industry'] ?? '')),
            'service_overlap' => self::overlapRatio($business['services'] ?? [], $candidate['services'] ?? []),
            'location_overlap' => self::locationOverlap((string) ($business['location'] ?? ''), (string) ($candidate['location'] ?? '')),
            'shared_keywords' => self::overlapRatio($business['keywords'] ?? [], $candidate['keywords'] ?? []),
            'category' => self::overlapRatio($business['categories'] ?? [], $candidate['categories'] ?? []),
        ];
        $confidence = 0.0;
        foreach (self::WEIGHTS as $key => $weight) {
            $confidence += $weight * $signals[$key];
        }
        $confidence = round(min(1.0, $confidence), 4);
        $classification = $this->classify($signals, $confidence);
        return [
            'name' => $candidate['name'] ?? null,
            'domain' => $candidate['domain'] ?? null,
            'industry' => $candidate['industry'] ?? null,
            'service_overlap' => round($signals['service_overlap'], 4),
            'location_overlap' => round($signals['location_overlap'], 4),
            'shared_keywords' => array_values(array_intersect(
                array_map('mb_strtolower', array_map('strval', $business['keywords'] ?? [])),
                array_map('mb_strtolower', array_map('strval', $candidate['keywords'] ?? [])))),
            'discovery_source' => $candidate['discovery_source'] ?? 'unknown',
            'evidence' => $candidate['evidence'] ?? [],
            'signals' => array_map(fn ($v) => round($v, 4), $signals),
            'competitor_confidence' => $confidence,
            'classification' => $classification,
            // NEVER inferred without valid data — these stay null.
            'traffic' => null,
            'revenue' => null,
            'conversions' => null,
            'crawl_allowed' => null, // unknown until a permissions/terms/robots check runs.
        ];
    }

    /**
     * Classify a scored candidate. Direct needs real service overlap plus
     * geography (or very high confidence with service overlap); anything
     * with no service/geography/keyword signal is informational, not a
     * competitor.
     */
    public function classify(array $signals, float $confidence): string
    {
        $service = (float) ($signals['service_overlap'] ?? 0);
        $geo = (float) ($signals['location_overlap'] ?? 0);
        $keywords = (float) ($signals['shared_keywords'] ?? 0);
        $industry = (float) ($signals['industry'] ?? 0);
        $category = (float) ($signals['category'] ?? 0);
        if ($service <= 0.0 && $geo <= 0.0 && $keywords <= 0.0 && $industry <= 0.0 && $category <= 0.0) return 'informational';
        if ($confidence >= self::DIRECT_THRESHOLD && $service > 0.0 && ($geo > 0.0 || $confidence >= 0.75)) return 'direct';
        if ($confidence >= self::INDIRECT_THRESHOLD) return 'indirect';
        return 'informational';
    }

    /**
     * Discover competitors from a candidate list. Returns ranked candidates
     * split into direct / indirect / informational.
     */
    public function discover(array $business, array $candidates): array
    {
        $scored = [];
        foreach ($candidates as $c) {
            if (! is_array($c) || empty($c['name'])) continue;
            $scored[] = $this->scoreCandidate($business, $c);
        }
        usort($scored, fn ($a, $b) => $b['competitor_confidence'] <=> $a['competitor_confidence']);
        $split = ['direct' => [], 'indirect' => [], 'informational' => []];
        foreach ($scored as $c) $split[$c['classification']][] = $c;
        return [
            'status' => 'ok',
            'candidates' => $scored,
            'direct' => $split['direct'],
            'indirect' => $split['indirect'],
            'informational' => $split['informational'],
            'counts' => ['direct' => count($split['direct']), 'indirect' => count($split['indirect']), 'informational' => count($split['informational'])],
        ];
    }

    /**
     * Build candidate records from observed SERP results (DataForSEOAdapter
     * observed_serp output). SERP position alone is NOT a competitor signal —
     * a result with no industry/service/keyword overlap lands in
     * 'informational'.
     */
    public function fromSerpResults(array $business, array $serpResults, string $keyword = ''): array
    {
        $candidates = [];
        foreach ($serpResults as $r) {
            if (! is_array($r) || empty($r['url'])) continue;
            $domain = $r['domain'] ?? parse_url((string) $r['url'], PHP_URL_HOST);
            $candidates[] = [
                'name' => $r['title'] ?? $domain,
                'domain' => $domain,
                'industry' => null,
                'services' => [],
                'location' => null,
                'keywords' => $keyword !== '' ? [$keyword] : [],
                'categories' => [],
                'discovery_source' => 'serp',
                'evidence' => ['Observed in SERP for "'.$keyword.'" at position '.($r['position'] ?? '?').': '.$r['url']],
            ];
        }
        return $this->discover($business, $candidates);
    }

    // ---- Signal helpers (deterministic, token-based) ----

    private static function textMatch(string $a, string $b): float
    {
        $a = mb_strtolower(trim($a));
        $b = mb_strtolower(trim($b));
        if ($a === '' || $b === '') return 0.0;
        if ($a === $b) return 1.0;
        return str_contains($a, $b) || str_contains($b, $a) ? 0.7 : 0.0;
    }

    /** Jaccard-style overlap of two token lists (0..1). */
    private static function overlapRatio(array $a, array $b): float
    {
        $a = array_values(array_unique(array_filter(array_map(fn ($v) => mb_strtolower(trim((string) $v)), $a))));
        $b = array_values(array_unique(array_filter(array_map(fn ($v) => mb_strtolower(trim((string) $v)), $b))));
        if ($a === [] || $b === []) return 0.0;
        $inter = count(array_intersect($a, $b));
        $union = count(array_unique(array_merge($a, $b)));
        return $union > 0 ? $inter / $union : 0.0;
    }

    /** Geographic overlap: same city token (first comma part) = 1.0, same region token = 0.5, else 0. */
    private static function locationOverlap(string $a, string $b): float
    {
        $a = mb_strtolower(trim($a));
        $b = mb_strtolower(trim($b));
        if ($a === '' || $b === '') return 0.0;
        $cityA = trim(explode(',', $a)[0]);
        $cityB = trim(explode(',', $b)[0]);
        if ($cityA !== '' && $cityA === $cityB) return 1.0;
        $tokensA = array_filter(explode(' ', preg_replace('/[^a-z0-9 ]/', ' ', $a) ?? ''));
        $tokensB = array_filter(explode(' ', preg_replace('/[^a-z0-9 ]/', ' ', $b) ?? ''));
        return count(array_intersect($tokensA, $tokensB)) > 0 ? 0.5 : 0.0;
    }
}
