<?php

namespace App\Support\Acquisition\Adapters;

/**
 * Review Sources — spec Section 13 + the Review Source Registry
 * (sources.json meta.review_source_registry). KEY-GATED in the sense that
 * no review provider is wired: without a configured source it returns
 * status 'needs_key' and never fabricates reviews.
 *
 * Integrations, in order:
 *   1. Authorized Google Business Profile access — via an injected
 *      GooglePlacesAdapter when GOOGLE_API_KEY is set. GBP does NOT give
 *      unrestricted access to arbitrary businesses' reviews: only the
 *      aggregate rating + review count the Places API returns are used.
 *   2. Approved review platform APIs — reviews supplied by the caller in
 *      $input['provider_reviews'] (already fetched through an approved API).
 *   3. Permitted directory APIs — same mechanism, source labelled.
 *   4. User-provided review exports ($input['export']).
 *   5. Licensed providers — none wired yet.
 *
 * RETENTION RULE (spec Section 13): do NOT permanently store third-party
 * review text unless the source terms allow it. Default is AGGREGATES
 * ONLY (aggregate rating + review count + rating source + retrieval
 * date); full text is kept only when BOTH retain_full_text=true AND
 * terms_allow_full_text=true. The rule applied is recorded on every
 * record. Every record keeps rating source + retrieval date.
 */
final class ReviewSourceAdapter implements AdapterInterface
{
    use BuildsCommonResponse;

    public const SOURCE_ID = 'review_sources';

    private ?GooglePlacesAdapter $places;

    public function __construct(?GooglePlacesAdapter $places = null)
    {
        $this->places = $places;
    }

    public function sourceId(): string
    {
        return self::SOURCE_ID;
    }

    public static function envVars(): array
    {
        return ['GOOGLE_API_KEY'];
    }

    /**
     * fetch(['place_id' => ?string, 'query' => ?string,
     *        'provider_reviews' => [[source, url, rating, date, text, business_response]],
     *        'export' => ['source' => string, 'reviews' => [...], 'aggregate_rating' => ?float, 'review_count' => ?int],
     *        'retain_full_text' => bool (default false),
     *        'terms_allow_full_text' => bool (default false)]).
     */
    public function fetch(array $input): array
    {
        $retainText = ($input['retain_full_text'] ?? false) === true && ($input['terms_allow_full_text'] ?? false) === true;
        $retentionRule = $retainText ? 'full_text_retained_terms_allow' : 'aggregates_only';
        $records = [];
        $errors = [];
        $calls = 0;
        $add = function (array $review, string $source) use (&$records, $retainText, $retentionRule) {
            $records[] = [
                'source' => $source,
                'url' => $review['url'] ?? $review['review_url'] ?? null,
                'identifier' => $review['id'] ?? $review['identifier'] ?? null,
                'rating' => isset($review['rating']) ? (float) $review['rating'] : null,
                'date' => $review['date'] ?? $review['review_date'] ?? null,
                // Full text only when the retention rule allows it — otherwise null.
                'text' => $retainText ? ($review['text'] ?? null) : null,
                'business_response' => $retainText ? ($review['business_response'] ?? null) : null,
                'retrieved_at' => self::nowIso(),
                'retention_rule' => $retentionRule,
            ];
        };

        // 1. Authorized GBP access via Places (aggregates only — Places API
        //    returns rating + count, not review text, for arbitrary businesses).
        $aggregate = ['rating' => null, 'review_count' => null, 'source' => null];
        if ($this->places !== null && (! empty($input['place_id']) || ! empty($input['query']))) {
            $placesRes = $this->places->fetch([
                'place_id' => $input['place_id'] ?? null,
                'query' => $input['query'] ?? '',
                'mode' => 'enrichment',
            ]);
            $calls += (int) ($placesRes['quota_used'] ?? 0);
            if ($placesRes['status'] === 'ok') {
                $aggregate = [
                    'rating' => $placesRes['data']['rating'] ?? null,
                    'review_count' => $placesRes['data']['user_rating_count'] ?? null,
                    'source' => 'google_places (GBP aggregate)',
                ];
            } else {
                $errors[] = 'Google Business Profile aggregate unavailable: '.implode(' ', $placesRes['errors']);
            }
        }

        // 2–3. Approved platform / directory API reviews supplied by the caller.
        foreach ($input['provider_reviews'] ?? [] as $review) {
            if (! is_array($review)) continue;
            $add($review, (string) ($review['source'] ?? 'approved_review_platform'));
        }

        // 4. User-provided export.
        if (is_array($input['export'] ?? null)) {
            $export = $input['export'];
            foreach ($export['reviews'] ?? [] as $review) {
                if (! is_array($review)) continue;
                $add($review, (string) ($export['source'] ?? 'user_provided_export'));
            }
            if ($aggregate['rating'] === null && isset($export['aggregate_rating'])) {
                $aggregate = ['rating' => (float) $export['aggregate_rating'], 'review_count' => $export['review_count'] ?? null, 'source' => (string) ($export['source'] ?? 'user_provided_export')];
            }
        }

        $hasSource = $this->places !== null || ! empty($input['provider_reviews']) || ! empty($input['export']);
        if (! $hasSource) {
            return self::response(self::SOURCE_ID, 'needs_key', [], [], [
                'No review provider is wired and no export was supplied. Google reviews come via GooglePlacesAdapter when GOOGLE_API_KEY is set. Never fabricate reviews.',
            ], 0);
        }
        if ($records === [] && $aggregate['rating'] === null) {
            return self::response(self::SOURCE_ID, 'partial', [
                'aggregate_rating' => null, 'review_count' => null,
                'reviews' => [], 'retention_rule' => $retentionRule,
                'note' => 'No reviews were available from the configured sources. GBP does not give unrestricted access to arbitrary businesses\' reviews.',
            ], [], array_merge($errors, ['No review data available from the configured sources.']), $calls);
        }
        $data = [
            'aggregate_rating' => $aggregate['rating'],
            'review_count' => $aggregate['review_count'],
            'aggregate_source' => $aggregate['source'],
            'reviews' => $records,
            'retention_rule' => $retentionRule,
            'retrieved_at' => self::nowIso(),
        ];
        $evidence = [];
        if ($aggregate['rating'] !== null) {
            $evidence[] = self::evidence('aggregate_rating', (string) $aggregate['rating'], 0.85);
        }
        if ($aggregate['review_count'] !== null) {
            $evidence[] = self::evidence('review_count', (string) $aggregate['review_count'], 0.85);
        }
        return self::response(self::SOURCE_ID, 'ok', $data, $evidence, $errors, $calls);
    }
}
