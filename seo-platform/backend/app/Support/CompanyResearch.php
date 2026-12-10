<?php

namespace App\Support;

/**
 * Company / brand research from the internet — the chatbot's research step.
 *
 * Sources, in priority order (all server-side; keys in backend/.env only):
 *   1. Wikipedia API (free, NO key): description, founded, headquarters,
 *      industry, image, official page URL.
 *   2. Google Knowledge Graph Search API (free tier, Google key):
 *      entity description, detailed description, URL, image, types.
 *   3. Google Places API New (Google key): address, phone, rating,
 *      reviews count, website, opening hours.
 *   4. The company's OWN official website (public homepage + /about):
 *      official description, products/services wording, social links.
 *
 * It NEVER scrapes Google search result pages (official Google APIs
 * only) and NEVER invents facts: every field comes from one of the
 * sources above or is left empty, and every fact records its source
 * (wikipedia / knowledge_graph / places / official_website / user).
 * Conflicting values across sources are flagged in 'conflicts', not
 * silently picked. An ambiguous name returns status 'ambiguous' with
 * the options found, so the chat can ask the user which one.
 *
 * Pure PHP (stream-context HTTP by default) so it is unit-testable with
 * an injected $fetcher: fn(string $method, string $url, array $headers, ?string $body): array
 *   => ['status' => int, 'json' => mixed, 'text' => string]
 */
final class CompanyResearch
{
    private ?string $googleKey;

    private ?string $kgKey;

    /** @var callable(string,string,array,?string):array|null */
    private $fetcher;

    public function __construct(?string $googleKey = null, ?string $kgKey = null, ?callable $fetcher = null)
    {
        $this->googleKey = $googleKey ?? (getenv('GOOGLE_API_KEY') ?: null);
        $this->kgKey = $kgKey ?? (getenv('KG_API_KEY') ?: $this->googleKey);
        $this->fetcher = $fetcher;
    }

    /**
     * @return array{status: string, profile: array|null, facts: array, conflicts: array, alternatives: array, sources_used: array, message: string}
     */
    public function research(string $name, ?string $city = null, ?string $placeId = null): array
    {
        $name = trim($name);
        $wiki = $this->wikipedia($name);
        $kg = $this->kgKey ? $this->knowledgeGraph($name, $city) : null;
        $places = $this->googleKey ? $this->places($name, $city, $placeId) : null;

        $sourcesUsed = [];
        if ($wiki['found']) $sourcesUsed[] = 'wikipedia';
        if ($kg && ($kg['entity'] ?? null)) $sourcesUsed[] = 'knowledge_graph';
        if ($places && ($places['place'] ?? null)) $sourcesUsed[] = 'google_places';

        // Ambiguity: Wikipedia disambiguation, or several distinct entities.
        $alternatives = [];
        if ($wiki['disambiguation']) {
            foreach ($wiki['candidates'] as $c) $alternatives[] = ['name' => $c, 'source' => 'wikipedia'];
        }
        if ($kg && count($kg['alternatives'] ?? []) > 0) {
            foreach ($kg['alternatives'] as $a) $alternatives[] = ['name' => $a, 'source' => 'knowledge_graph'];
        }
        if ($places && count($places['alternatives'] ?? []) > 0) {
            foreach ($places['alternatives'] as $a) $alternatives[] = $a + ['source' => 'google_places'];
        }
        $exactHit = $wiki['found'] || ($kg && ($kg['entity'] ?? null)) || ($places && ($places['place'] ?? null));
        if (! $exactHit && $alternatives !== []) {
            return [
                'status' => 'ambiguous', 'profile' => null, 'facts' => [], 'conflicts' => [],
                'alternatives' => array_slice($alternatives, 0, 5), 'sources_used' => $sourcesUsed,
                'message' => "“{$name}” se kai companies milti hain — kaun si wali? Neeche options mein se chunein.",
            ];
        }
        if (! $exactHit) {
            $noKey = ! $this->googleKey && ! $this->kgKey;
            return [
                'status' => 'not_found', 'profile' => null, 'facts' => [], 'conflicts' => [],
                'alternatives' => [], 'sources_used' => $sourcesUsed,
                'message' => "“{$name}” ke baare mein internet par kuch nahi mila."
                    .($noKey ? ' Wikipedia par bhi nahi mila, aur Google key set nahi hai — backend .env mein GOOGLE_API_KEY dalne se Knowledge Graph aur Places bhi check honge.' : ' Aap ke diye hue details se hi bana raha hoon.'),
            ];
        }

        // Official website (public pages only).
        $website = $places['place']['website'] ?? $kg['entity']['url'] ?? null;
        $official = $website ? $this->officialWebsite($website) : ['description' => null, 'about' => null, 'social' => []];
        if ($official['description'] !== null || $official['social'] !== []) $sourcesUsed[] = 'official_website';

        $merged = $this->merge($name, $wiki, $kg['entity'] ?? null, $places['place'] ?? null, $official);
        return [
            'status' => 'found', 'profile' => $merged['profile'], 'facts' => $merged['facts'],
            'conflicts' => $merged['conflicts'],
            'alternatives' => array_slice($alternatives, 0, 5), 'sources_used' => array_values(array_unique($sourcesUsed)),
            'message' => 'Company/brand profile mil gaya hai — confirm karein to main ye details PDF mein use kar lunga.',
        ];
    }

    // ---- Sources ----

    private function wikipedia(string $name): array
    {
        $out = ['found' => false, 'extract' => null, 'url' => null, 'image' => null, 'disambiguation' => false, 'candidates' => []];
        // Candidate titles first (opensearch), so a disambiguation page is caught.
        $search = $this->fetchJson('https://en.wikipedia.org/w/api.php?action=opensearch&format=json&limit=5&search='.urlencode($name));
        if (is_array($search) && isset($search[1]) && is_array($search[1])) {
            $out['candidates'] = array_values(array_filter(array_map('strval', $search[1]), fn ($t) => mb_stripos($t, $name) !== false || mb_stripos($name, $t) !== false));
        }
        $page = $this->fetchJson('https://en.wikipedia.org/w/api.php?action=query&format=json&prop=extracts%7Cpageimages%7Cinfo&exintro=1&explaintext=1&inprop=url&pithumbsize=500&redirects=1&titles='.urlencode($name));
        $pages = is_array($page) ? ($page['query']['pages'] ?? []) : [];
        if ($pages === []) return $out;
        $first = reset($pages);
        if (! is_array($first) || isset($first['missing'])) return $out;
        $extract = trim((string) ($first['extract'] ?? ''));
        if ($extract === '') return $out;
        if (preg_match('/may refer to:/i', $extract)) {
            $out['disambiguation'] = true;
            return $out;
        }
        $out['found'] = true;
        $out['extract'] = mb_substr($extract, 0, 1500);
        $out['url'] = $first['fullurl'] ?? null;
        $out['image'] = $first['thumbnail']['source'] ?? null;
        return $out;
    }

    private function knowledgeGraph(string $name, ?string $city): ?array
    {
        $query = trim($name.($city ? ' '.$city : ''));
        $res = $this->fetchJson('https://kgsearch.googleapis.com/v1/entities:search?'.http_build_query([
            'query' => $query, 'key' => $this->kgKey, 'types' => 'Organization', 'limit' => 5,
        ]));
        $items = is_array($res) ? ($res['itemListElement'] ?? []) : [];
        if ($items === []) return null;
        $entity = $items[0]['result'] ?? [];
        $alternatives = [];
        foreach (array_slice($items, 1) as $it) {
            $n = $it['result']['name'] ?? null;
            if ($n && mb_strtolower($n) !== mb_strtolower($entity['name'] ?? '')) $alternatives[] = $n;
        }
        return ['entity' => $entity, 'alternatives' => $alternatives];
    }

    private function places(string $name, ?string $city, ?string $placeId): ?array
    {
        $fields = 'id,displayName,formattedAddress,internationalPhoneNumber,websiteUri,rating,userRatingCount,regularOpeningHours,types,googleMapsUri';
        $headers = ['X-Goog-Api-Key: '.$this->googleKey, 'X-Goog-FieldMask: '.$fields];
        if ($placeId) {
            $res = $this->fetchJson('https://places.googleapis.com/v1/places/'.urlencode($placeId), $headers);
            if (! is_array($res) || empty($res['displayName']['text'])) return null;
            return ['place' => $res, 'alternatives' => []];
        }
        $query = trim($name.($city ? ', '.$city : ''));
        $res = $this->fetchJson('https://places.googleapis.com/v1/places:searchText', $headers, json_encode([
            'textQuery' => $query, 'maxResultCount' => 5, 'languageCode' => 'en',
        ]));
        $places = is_array($res) ? ($res['places'] ?? []) : [];
        if ($places === []) return null;
        $alternatives = [];
        foreach (array_slice($places, 1) as $p) {
            $alternatives[] = [
                'name' => $p['displayName']['text'] ?? null,
                'address' => $p['formattedAddress'] ?? null,
                'place_id' => $p['id'] ?? null,
            ];
        }
        return ['place' => $places[0], 'alternatives' => $alternatives];
    }

    /** Fetch a company's public homepage (+ /about when thin). No login, no paywall. */
    private function officialWebsite(string $url): array
    {
        $out = ['description' => null, 'about' => null, 'social' => []];
        if (! preg_match('/^https?:\/\//i', $url)) return $out;
        $html = $this->fetchText($url);
        if ($html === null) return $out;
        $out['description'] = self::metaDescription($html);
        $out['about'] = self::visibleText($html, 900);
        $out['social'] = self::socialLinks($html);
        if (($out['about'] === null || mb_strlen($out['about']) < 200)) {
            $aboutHtml = $this->fetchText(rtrim($url, '/').'/about');
            if ($aboutHtml !== null) {
                $about = self::visibleText($aboutHtml, 900);
                if ($about !== null) $out['about'] = $about;
                foreach (self::socialLinks($aboutHtml) as $s) {
                    if (! in_array($s, $out['social'], true)) $out['social'][] = $s;
                }
            }
        }
        return $out;
    }

    // ---- Merge (priority per field, conflicts flagged) ----

    private function merge(string $name, array $wiki, ?array $kg, ?array $place, array $official): array
    {
        $candidates = []; // field => [[value, source], ...] in priority order
        $add = function (string $field, $value, string $source) use (&$candidates) {
            if ($value === null || $value === '' || $value === []) return;
            $candidates[$field][] = [$value, $source];
        };

        $add('name', $kg['name'] ?? null, 'knowledge_graph');
        $add('name', $place['displayName']['text'] ?? null, 'google_places');
        $add('name', $name, 'user');
        $add('description', $wiki['extract'] ?? null, 'wikipedia');
        $add('description', $kg['detailedDescription']['articleBody'] ?? $kg['description'] ?? null, 'knowledge_graph');
        $add('description', $official['description'] ?? $official['about'] ?? null, 'official_website');
        $add('founded', self::extractFounded($wiki['extract'] ?? ''), 'wikipedia');
        $add('headquarters', self::extractHeadquarters($wiki['extract'] ?? ''), 'wikipedia');
        $add('headquarters', $place['formattedAddress'] ?? null, 'google_places');
        $add('industry', self::extractIndustry($wiki['extract'] ?? ''), 'wikipedia');
        if ($kg && isset($kg['@type'])) $add('industry', implode(', ', (array) $kg['@type']), 'knowledge_graph');
        $add('products_services', self::extractProducts($official['about'] ?? $official['description'] ?? ''), 'official_website');
        $add('website', $place['websiteUri'] ?? null, 'google_places');
        $add('website', $kg['url'] ?? null, 'knowledge_graph');
        $add('address', $place['formattedAddress'] ?? null, 'google_places');
        $add('phone', $place['internationalPhoneNumber'] ?? null, 'google_places');
        $add('rating', $place['rating'] ?? null, 'google_places');
        $add('user_rating_count', $place['userRatingCount'] ?? null, 'google_places');
        $add('opening_hours', $place['regularOpeningHours']['weekdayDescriptions'] ?? null, 'google_places');
        $add('image_url', $kg['image']['url'] ?? null, 'knowledge_graph');
        $add('image_url', $wiki['image'] ?? null, 'wikipedia');
        $add('google_maps_url', $place['googleMapsUri'] ?? null, 'google_places');
        if (! empty($official['social'])) $add('social_links', $official['social'], 'official_website');

        $profile = ['name' => $name];
        $facts = [];
        $conflicts = [];
        foreach ($candidates as $field => $values) {
            $first = $values[0];
            $profile[$field] = $first[0];
            $facts[] = ['field' => $field, 'value' => is_array($first[0]) ? implode(', ', $first[0]) : (string) $first[0], 'source' => $first[1]];
            $distinct = [];
            foreach ($values as [$v, $s]) {
                $norm = mb_strtolower(trim(is_array($v) ? implode(' ', $v) : (string) $v));
                $distinct[$norm][] = $s;
            }
            if (count($distinct) > 1 && in_array($field, ['founded', 'headquarters', 'website'], true)) {
                $conflicts[] = [
                    'field' => $field,
                    'values' => array_map(fn ($v) => ['value' => is_array($v[0]) ? implode(', ', $v[0]) : (string) $v[0], 'source' => $v[1]], $values),
                ];
            }
        }
        // Fill the fields that had no candidate with nulls so the shape is stable.
        foreach (['description', 'founded', 'headquarters', 'industry', 'products_services', 'website', 'social_links', 'address', 'phone', 'rating', 'user_rating_count', 'opening_hours', 'image_url', 'google_maps_url', 'types'] as $f) {
            if (! array_key_exists($f, $profile)) $profile[$f] = null;
        }
        $profile['types'] = $place['types'] ?? ($kg['@type'] ?? []);
        return ['profile' => $profile, 'facts' => $facts, 'conflicts' => $conflicts];
    }

    // ---- Conservative extractors over Wikipedia text (null when unsure) ----

    public static function extractFounded(string $extract): ?string
    {
        if (preg_match('/\bfounded (?:in |on )?(\d{4})\b/i', $extract, $m)) return $m[1];
        if (preg_match('/\bestablished in (\d{4})\b/i', $extract, $m)) return $m[1];
        return null;
    }

    public static function extractHeadquarters(string $extract): ?string
    {
        if (preg_match('/\bheadquarter(?:ed|s)? in ([A-Z][^,.;]{2,60})/i', $extract, $m)) return trim($m[1]);
        if (preg_match('/\bbased in ([A-Z][^,.;]{2,60})/i', $extract, $m)) return trim($m[1]);
        return null;
    }

    public static function extractIndustry(string $extract): ?string
    {
        if (preg_match('/\bis an? ([A-Z][A-Za-z &,\-]{3,60}?) company\b/i', $extract, $m)) return trim($m[1]);
        return null;
    }

    public static function extractProducts(string $text): ?string
    {
        if (preg_match('/\bproducts?(?: and services)? (?:include|are|:) ([^.]{10,200})/i', $text, $m)) return trim($m[1]);
        return null;
    }

    // ---- Tiny HTML helpers for the official website ----

    public static function metaDescription(string $html): ?string
    {
        if (preg_match('/<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']{20,500})["\']/i', $html, $m)) return trim(html_entity_decode($m[1], ENT_QUOTES, 'UTF-8'));
        if (preg_match('/<meta[^>]+content=["\']([^"\']{20,500})["\'][^>]+name=["\']description["\']/i', $html, $m)) return trim(html_entity_decode($m[1], ENT_QUOTES, 'UTF-8'));
        return null;
    }

    public static function visibleText(string $html, int $maxChars): ?string
    {
        $html = preg_replace('/<script\b[^>]*>.*?<\/script>/is', ' ', $html) ?? '';
        $html = preg_replace('/<style\b[^>]*>.*?<\/style>/is', ' ', $html) ?? '';
        $html = preg_replace('/<nav\b[^>]*>.*?<\/nav>/is', ' ', $html) ?? '';
        $html = preg_replace('/<footer\b[^>]*>.*?<\/footer>/is', ' ', $html) ?? '';
        $text = html_entity_decode(strip_tags($html), ENT_QUOTES, 'UTF-8');
        $text = trim(preg_replace('/\s+/', ' ', $text) ?? '');
        if (mb_strlen($text) < 40) return null;
        return mb_substr($text, 0, $maxChars);
    }

    public static function socialLinks(string $html): array
    {
        $out = [];
        if (preg_match_all('/href=["\'](https?:\/\/(?:www\.)?(facebook\.com|linkedin\.com|instagram\.com|twitter\.com|x\.com|youtube\.com)\/[^\s"\']+)["\']/i', $html, $m)) {
            foreach ($m[1] as $url) {
                if (! in_array($url, $out, true)) $out[] = $url;
            }
        }
        return array_slice($out, 0, 8);
    }

    // ---- HTTP (injectable for tests) ----

    /** @return array{status: int, json: mixed, text: string} */
    private function fetch(string $method, string $url, array $headers = [], ?string $body = null): array
    {
        if ($this->fetcher) {
            $res = ($this->fetcher)($method, $url, $headers, $body);
            if (is_array($res) && isset($res['status'])) return $res;
            return ['status' => 0, 'json' => null, 'text' => ''];
        }
        $allHeaders = array_merge(['User-Agent: Paperform-Document-Studio/1.0', 'Accept: application/json, text/html;q=0.9, */*;q=0.1'], $headers);
        if ($body !== null) $allHeaders[] = 'Content-Type: application/json';
        $ctx = stream_context_create(['http' => [
            'method' => $method,
            'header' => implode("\r\n", $allHeaders),
            'content' => $body,
            'timeout' => 10,
            'ignore_errors' => true,
        ]]);
        $raw = @file_get_contents($url, false, $ctx);
        if ($raw === false) return ['status' => 0, 'json' => null, 'text' => ''];
        $status = 0;
        if (isset($http_response_header[0]) && preg_match('/HTTP\/\S+\s+(\d{3})/', $http_response_header[0], $m)) $status = (int) $m[1];
        $decoded = json_decode($raw, true);
        return ['status' => $status, 'json' => $decoded, 'text' => mb_substr($raw, 0, 200000)];
    }

    private function fetchJson(string $url, array $headers = [], ?string $body = null): mixed
    {
        $res = $this->fetch($body === null ? 'GET' : 'POST', $url, $headers, $body);
        if ($res['status'] >= 200 && $res['status'] < 300) return $res['json'];
        return null;
    }

    private function fetchText(string $url): ?string
    {
        $res = $this->fetch('GET', $url);
        if ($res['status'] >= 200 && $res['status'] < 300 && $res['text'] !== '') return $res['text'];
        return null;
    }
}
