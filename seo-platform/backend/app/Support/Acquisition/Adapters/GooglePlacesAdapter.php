<?php

namespace App\Support\Acquisition\Adapters;

/**
 * Google Places API (New) — spec Section 5. KEY-GATED (GOOGLE_API_KEY).
 *
 * Discovery vs enrichment are SEPARATE calls, exactly as the spec requires:
 *   - discovery: Text Search (places:searchText) with DISCOVERY_FIELD_MASK.
 *   - enrichment: Place Details (places/{id}) with ENRICHMENT_FIELD_MASK,
 *     ONLY when more fields are needed (phone, website, rating, hours).
 * Every request carries an explicit FieldMask — NO wildcard fields.
 *
 * Per-call usage is reported in data['usage'] (spec Section 5): request
 * count, SKU category, cost estimate, quota consumption, response status,
 * cache status. Cost estimates use Google's published per-1,000-request
 * list prices at the time of writing (Text Search $32.00, Place Details
 * $17.00) — verify against current Google Maps Platform pricing before
 * billing anyone; the estimate is an estimate, not an invoice.
 *
 * RETENTION (Places policies): Places data must NOT be retained more than
 * 30 days and must NOT be treated as an unrestricted permanent database.
 * This adapter keeps a per-instance (per-run) cache only — it never writes
 * Places data to disk or any persistent store. See README.md.
 *
 * No key → status 'needs_key', no fake data. No Google search-result
 * scraping — official API only.
 */
final class GooglePlacesAdapter implements AdapterInterface
{
    use BuildsCommonResponse, HttpAdapter;

    public const SOURCE_ID = 'google_places';

    /** Discovery (Text Search) — identity + location only. No phone/website/rating here. */
    public const DISCOVERY_FIELD_MASK = 'places.id,places.displayName,places.formattedAddress,places.primaryType,places.businessStatus,places.location';

    /** Enrichment (Place Details) — the fuller set, only when needed. */
    public const ENRICHMENT_FIELD_MASK = 'id,displayName,formattedAddress,internationalPhoneNumber,websiteUri,rating,userRatingCount,regularOpeningHours,primaryType,businessStatus,location,googleMapsUri';

    /** Published list prices per 1,000 requests (verify against current Google pricing). */
    public const SKU_PRICES_PER_1000 = ['text_search' => 32.00, 'place_details' => 17.00];

    private ?string $apiKey;

    /** Per-run cache only (never persisted — see retention note above). */
    private array $cache = [];

    public function __construct(?string $apiKey = null, ?callable $fetcher = null)
    {
        $this->apiKey = $apiKey ?? (getenv('GOOGLE_API_KEY') ?: null);
        $this->fetcher = $fetcher;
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
     * fetch(['query' => string, 'location' => ?string, 'place_id' => ?string,
     *        'mode' => 'discovery'|'enrichment' (default 'discovery'),
     *        'max_results' => int]).
     * Enrichment with a place_id calls Place Details directly; enrichment
     * without one runs discovery first, then Details for the top result
     * (2 calls, both tracked in usage).
     */
    public function fetch(array $input): array
    {
        if ($this->apiKey === null) {
            return self::needsKey(self::SOURCE_ID, 'GOOGLE_API_KEY');
        }
        $mode = $input['mode'] ?? 'discovery';
        $usage = ['requests' => 0, 'sku_category' => [], 'cost_estimate_usd' => 0.0, 'quota_consumed' => 0, 'response_status' => [], 'cache_status' => []];
        $addUsage = function (string $sku, int $status, string $cache) use (&$usage) {
            $usage['requests']++;
            $usage['quota_consumed']++;
            $usage['sku_category'][] = $sku;
            $usage['cost_estimate_usd'] = round($usage['cost_estimate_usd'] + (self::SKU_PRICES_PER_1000[$sku] / 1000), 4);
            $usage['response_status'][] = $status;
            $usage['cache_status'][] = $cache;
        };

        // Enrichment by place_id: one Details call.
        if ($mode === 'enrichment' && ! empty($input['place_id'])) {
            $place = $this->details((string) $input['place_id'], $usage, $addUsage);
            if ($place === null) {
                return self::response(self::SOURCE_ID, 'failed', ['usage' => $usage], [], ['Place Details returned no place for the given place_id.'], $usage['requests']);
            }
            return $this->placeResponse($place, [], $usage);
        }

        $query = trim((string) ($input['query'] ?? ''));
        if ($query === '') {
            return self::response(self::SOURCE_ID, 'failed', ['usage' => $usage], [], ['GooglePlacesAdapter needs a "query" (business name, optionally + location) or a "place_id".'], 0);
        }
        $search = $this->textSearch($query, $input['location'] ?? null, (int) ($input['max_results'] ?? 5), $usage, $addUsage);
        if ($search === null) {
            return self::response(self::SOURCE_ID, 'failed', ['usage' => $usage], [], ['Places Text Search failed (HTTP error or empty response).'], $usage['requests']);
        }
        $places = $search['places'] ?? [];
        if ($places === []) {
            return self::response(self::SOURCE_ID, 'ok', ['query' => $query, 'places' => [], 'usage' => $usage], [], [], $usage['requests']);
        }
        if ($mode === 'enrichment') {
            $place = $this->details((string) ($places[0]['id'] ?? ''), $usage, $addUsage);
            if ($place !== null) $places[0] = $place;
        }
        return $this->placeResponse($places[0], array_slice($places, 1), $usage);
    }

    /** @return array|null decoded Text Search response (cached per run). */
    private function textSearch(string $query, ?string $location, int $maxResults, array &$usage, callable $addUsage): ?array
    {
        $q = trim($query.($location ? ', '.$location : ''));
        $cacheKey = 'search:'.md5($q.'|'.$maxResults);
        if (isset($this->cache[$cacheKey])) {
            $addUsage('text_search', 200, 'hit');
            return $this->cache[$cacheKey];
        }
        $res = $this->http('POST', 'https://places.googleapis.com/v1/places:searchText', [
            'X-Goog-Api-Key: '.$this->apiKey,
            'X-Goog-FieldMask: '.self::DISCOVERY_FIELD_MASK,
        ], json_encode(['textQuery' => $q, 'maxResultCount' => max(1, min(10, $maxResults)), 'languageCode' => 'en']));
        $addUsage('text_search', $res['status'], 'miss');
        if ($res['status'] < 200 || $res['status'] >= 300 || ! is_array($res['json'])) return null;
        $this->cache[$cacheKey] = $res['json'];
        return $res['json'];
    }

    /** @return array|null decoded Place Details response (cached per run). */
    private function details(string $placeId, array &$usage, callable $addUsage): ?array
    {
        if ($placeId === '') return null;
        $cacheKey = 'details:'.$placeId;
        if (isset($this->cache[$cacheKey])) {
            $addUsage('place_details', 200, 'hit');
            return $this->cache[$cacheKey];
        }
        $res = $this->http('GET', 'https://places.googleapis.com/v1/places/'.urlencode($placeId), [
            'X-Goog-Api-Key: '.$this->apiKey,
            'X-Goog-FieldMask: '.self::ENRICHMENT_FIELD_MASK,
        ]);
        $addUsage('place_details', $res['status'], 'miss');
        if ($res['status'] < 200 || $res['status'] >= 300 || ! is_array($res['json'])) return null;
        $this->cache[$cacheKey] = $res['json'];
        return $res['json'];
    }

    private function placeResponse(array $place, array $alternatives, array $usage): array
    {
        $data = [
            'place_id' => $place['id'] ?? null,
            'name' => $place['displayName']['text'] ?? null,
            'address' => $place['formattedAddress'] ?? null,
            'primary_type' => $place['primaryType'] ?? null,
            'business_status' => $place['businessStatus'] ?? null,
            'phone' => $place['internationalPhoneNumber'] ?? null,
            'website' => $place['websiteUri'] ?? null,
            'location' => $place['location'] ?? null,
            'rating' => $place['rating'] ?? null,
            'user_rating_count' => $place['userRatingCount'] ?? null,
            'opening_hours' => $place['regularOpeningHours']['weekdayDescriptions'] ?? null,
            'google_maps_url' => $place['googleMapsUri'] ?? null,
            'alternatives' => array_map(fn ($p) => [
                'name' => $p['displayName']['text'] ?? null,
                'address' => $p['formattedAddress'] ?? null,
                'place_id' => $p['id'] ?? null,
            ], $alternatives),
            'usage' => $usage,
        ];
        $evidence = [];
        if ($data['name'] !== null) $evidence[] = self::evidence('name', $data['name'], 0.90);
        if ($data['address'] !== null) $evidence[] = self::evidence('address', $data['address'], 0.90);
        if ($data['phone'] !== null) $evidence[] = self::evidence('phone', $data['phone'], 0.85);
        if ($data['website'] !== null) $evidence[] = self::evidence('website', $data['website'], 0.85);
        if ($data['rating'] !== null) $evidence[] = self::evidence('rating', $data['rating'], 0.90);
        return self::response(self::SOURCE_ID, 'ok', $data, $evidence, [], $usage['requests']);
    }
}
