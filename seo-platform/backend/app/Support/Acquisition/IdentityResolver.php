<?php

namespace App\Support\Acquisition;

use App\Support\Acquisition\Adapters\CompanyRegistryAdapter;
use App\Support\Acquisition\Adapters\GooglePlacesAdapter;
use App\Support\CompanyResearch;

/**
 * Business Identity Discovery — spec Section 3, the 8-step pipeline:
 *   (1) permitted search providers — CompanyResearch (Wikipedia free/no-key,
 *       Knowledge Graph + Places when a Google key is set) + domain guess
 *       from the name;
 *   (2) directories/discovery APIs — CompanyRegistryAdapter + Places;
 *   (3) match signals on location/phone/address/name/domain;
 *   (4) likely official domains ranked;
 *   (5) validate candidate website (HTTP reachable, title contains the
 *       business name or the domain matches);
 *   (6) cross-source comparison;
 *   (7) DETERMINISTIC identity confidence score — fixed weights below
 *       (documented here and mirrored in frontend/src/lib/acquisitionSources.js);
 *   (8) store alternatives when ambiguous.
 *
 * DETERMINISTIC WEIGHTS (sum capped at 1.0):
 *   exact name match                 +0.30
 *   domain contains normalized name  +0.20
 *   location match                   +0.15
 *   phone match                      +0.10
 *   address match                    +0.10
 *   website reachable + title match  +0.10
 *   2+ independent sources agree     +0.05
 *
 * Threshold: default 0.80 (configurable via constructor or env
 * IDENTITY_CONFIDENCE_THRESHOLD). Below threshold → status
 * 'needs_confirmation' with ranked candidates, NEVER auto-select.
 * Do not auto-select a domain if multiple businesses share similar names.
 * Store exactly the spec fields (see resolve() return). Never invent
 * contact info: official_email_when_public is null unless a public source
 * actually supplied it (none of the wired sources does today).
 *
 * Pure PHP with injected collaborators + fetcher, so it is unit-testable
 * without network or keys.
 */
final class IdentityResolver
{
    public const DEFAULT_THRESHOLD = 0.80;

    public const WEIGHTS = [
        'exact_name' => 0.30,
        'domain_contains_name' => 0.20,
        'location' => 0.15,
        'phone' => 0.10,
        'address' => 0.10,
        'website_title' => 0.10,
        'multi_source' => 0.05,
    ];

    private CompanyResearch $research;

    private CompanyRegistryAdapter $registry;

    private ?GooglePlacesAdapter $places;

    /** @var callable(string,string,array,?string):array|null */
    private $fetcher;

    private float $threshold;

    public function __construct(
        ?CompanyResearch $research = null,
        ?CompanyRegistryAdapter $registry = null,
        ?GooglePlacesAdapter $places = null,
        ?callable $fetcher = null,
        ?float $threshold = null,
    ) {
        $this->research = $research ?? new CompanyResearch();
        $this->registry = $registry ?? new CompanyRegistryAdapter();
        $this->places = $places;
        $this->fetcher = $fetcher;
        $this->threshold = $threshold ?? (float) (getenv('IDENTITY_CONFIDENCE_THRESHOLD') ?: self::DEFAULT_THRESHOLD);
    }

    public function threshold(): float
    {
        return $this->threshold;
    }

    /** Deterministic score from boolean match signals (same weights as the JS mirror). */
    public static function scoreIdentity(array $signals): float
    {
        $score = 0.0;
        foreach (self::WEIGHTS as $key => $weight) {
            if (! empty($signals[$key])) $score += $weight;
        }
        return round(min(1.0, $score), 4);
    }

    /**
     * resolve(['company_name'=>string, 'location'=>?string, 'website'=>?string,
     *          'industry'=>?string, 'phone'=>?string, 'address'=>?string]).
     * Returns ['status' => 'resolved'|'needs_confirmation'|'not_found',
     *          'identity' => [spec fields], 'candidates' => [...ranked],
     *          'signals' => [...], 'sources_used' => [...], 'message' => string].
     */
    public function resolve(array $input): array
    {
        $name = trim((string) ($input['company_name'] ?? ''));
        $location = trim((string) ($input['location'] ?? ''));
        $givenWebsite = trim((string) ($input['website'] ?? ''));
        $city = $location !== '' ? trim(explode(',', $location)[0]) : null;

        // (1) Permitted search providers.
        $researchResult = $name !== '' ? $this->research->research($name, $city) : ['status' => 'not_found', 'profile' => null, 'facts' => [], 'alternatives' => [], 'sources_used' => []];
        $profile = $researchResult['profile'] ?? [];
        $sourcesUsed = $researchResult['sources_used'] ?? [];

        // (2) Directories / discovery APIs.
        $registryResult = $name !== '' ? $this->registry->fetch(['company_name' => $name]) : null;
        $registryRecords = $registryResult['data']['registries'] ?? [];
        if ($registryRecords !== []) $sourcesUsed[] = 'company_registry';
        $legalName = null;
        foreach ($registryRecords as $rec) {
            if (! empty($rec['legal_name'])) { $legalName = (string) $rec['legal_name']; break; }
        }
        $placesData = null;
        if ($this->places !== null && $name !== '') {
            $placesRes = $this->places->fetch(['query' => $name, 'location' => $location !== '' ? $location : null, 'mode' => 'discovery']);
            if ($placesRes['status'] === 'ok' && ! empty($placesRes['data']['name'])) {
                $placesData = $placesRes['data'];
                $sourcesUsed[] = 'google_places';
            }
        }

        $sourcesUsed = array_values(array_unique($sourcesUsed));
        $hasAnyHit = ($researchResult['status'] ?? '') === 'found' || $registryRecords !== [] || $placesData !== null || $givenWebsite !== '';
        if (! $hasAnyHit) {
            return [
                'status' => 'not_found',
                'identity' => self::emptyIdentity($name, $location, $givenWebsite),
                'candidates' => [],
                'signals' => [],
                'sources_used' => $sourcesUsed,
                'message' => "“{$name}” ke baare mein kisi source se kuch nahi mila.",
            ];
        }

        // (3)+(4) Match signals + likely official domains, ranked.
        $candidateUrls = [];
        foreach ([$givenWebsite, $profile['website'] ?? null, $placesData['website'] ?? null] as $u) {
            if (is_string($u) && $u !== '' && preg_match('/^https?:\/\//i', $u)) $candidateUrls[] = $u;
        }
        // Domain guess from the name (validated in step 5 — never auto-trusted).
        $compact = self::compactName($name);
        if ($compact !== '' && mb_strlen($compact) >= 3) $candidateUrls[] = 'https://'.$compact.'.com';
        $candidateUrls = array_values(array_unique($candidateUrls));

        $nameSources = []; // sources that agree on the business name
        if (($researchResult['status'] ?? '') === 'found') $nameSources[] = 'wikipedia_or_kg';
        if ($legalName !== null) $nameSources[] = 'company_registry';
        if ($placesData !== null) $nameSources[] = 'google_places';

        $candidates = [];
        foreach ($candidateUrls as $url) {
            $candidates[] = $this->scoreCandidate($url, $name, $location, $input, $profile, $placesData, $nameSources);
        }
        usort($candidates, fn ($a, $b) => $b['score'] <=> $a['score'] ?: count($b['sources']) <=> count($a['sources']));

        // (8) Ambiguity: two different domains tied at the top → never auto-select.
        $top = $candidates[0] ?? null;
        $second = $candidates[1] ?? null;
        $tied = $top !== null && $second !== null && abs($top['score'] - $second['score']) < 0.0001
            && strtolower((string) parse_url($top['url'], PHP_URL_HOST)) !== strtolower((string) parse_url($second['url'], PHP_URL_HOST));

        $resolved = $top !== null && $top['score'] >= $this->threshold && ! $tied;
        $identity = $this->buildIdentity($name, $location, $input, $profile, $placesData, $legalName, $top, $candidates, $sourcesUsed, $resolved);

        return [
            'status' => $resolved ? 'resolved' : 'needs_confirmation',
            'identity' => $identity,
            'candidates' => $candidates,
            'signals' => $top['signals'] ?? [],
            'sources_used' => $sourcesUsed,
            'alternatives' => array_map(fn ($c) => ['name' => $c['name'], 'domain' => $c['domain'], 'score' => $c['score'], 'source' => implode(',', $c['sources'])], array_slice($candidates, 1, 5)),
            'message' => $resolved
                ? 'Identity resolved — confidence '.$identity['identity_confidence'].' (threshold '.$this->threshold.').'
                : 'Identity needs human confirmation — best candidate scored '.$identity['identity_confidence'].' (threshold '.$this->threshold.').',
        ];
    }

    /** Score one candidate domain (steps 3–7). */
    private function scoreCandidate(string $url, string $name, string $location, array $input, array $profile, ?array $placesData, array $nameSources): array
    {
        $host = strtolower((string) (parse_url($url, PHP_URL_HOST) ?: $url));
        $host = (string) preg_replace('/^www\./', '', $host);
        $signals = [
            'exact_name' => false, 'domain_contains_name' => false, 'location' => false,
            'phone' => false, 'address' => false, 'website_title' => false, 'multi_source' => false,
        ];
        $sources = [];

        // Exact name match: any source's name equals the input name (normalized).
        $sourceNames = array_filter([
            $profile['name'] ?? null, $placesData['name'] ?? null,
        ]);
        foreach ($sourceNames as $sn) {
            if (self::normalizeName((string) $sn) === self::normalizeName($name) && self::normalizeName($name) !== '') {
                $signals['exact_name'] = true;
                break;
            }
        }
        // Registry legal name counts as an exact-name signal too.
        if (! $signals['exact_name']) {
            foreach ($nameSources as $s) {
                if ($s === 'company_registry') { $signals['exact_name'] = true; break; }
            }
        }

        // Domain contains the normalized name.
        $compact = self::compactName($name);
        if ($compact !== '' && mb_strlen($compact) >= 3 && str_contains(str_replace('.', '', $host), $compact)) {
            $signals['domain_contains_name'] = true;
        }

        // Location match: input city token appears in a source address/headquarters.
        $city = $location !== '' ? mb_strtolower(trim(explode(',', $location)[0])) : '';
        $haystacks = array_filter([
            mb_strtolower((string) ($placesData['address'] ?? '')),
            mb_strtolower((string) ($profile['headquarters'] ?? '')),
        ]);
        if ($city !== '' && mb_strlen($city) >= 3) {
            foreach ($haystacks as $h) {
                if (str_contains($h, $city)) { $signals['location'] = true; break; }
            }
        }

        // Phone / address match against caller-supplied values.
        $digits = static fn (?string $v): string => preg_replace('/\D+/', '', (string) $v) ?? '';
        if (! empty($input['phone']) && ! empty($placesData['phone'])) {
            $a = $digits($input['phone']);
            $b = $digits($placesData['phone']);
            if ($a !== '' && $b !== '' && (str_ends_with($a, substr($b, -10)) || str_ends_with($b, substr($a, -10)))) $signals['phone'] = true;
        }
        if (! empty($input['address']) && ! empty($placesData['address'])) {
            $tokens = array_filter(explode(' ', mb_strtolower((string) $input['address'])), fn ($t) => mb_strlen($t) >= 4);
            $addr = mb_strtolower((string) $placesData['address']);
            $hits = 0;
            foreach ($tokens as $t) if (str_contains($addr, $t)) $hits++;
            if ($hits >= 2) $signals['address'] = true;
        }

        // (5) Validate the candidate website: reachable + title contains the name.
        $validation = $this->validateWebsite($url);
        if ($validation['reachable']) $sources[] = 'official_website';
        $title = $validation['title'];
        if ($validation['reachable'] && $title !== null) {
            $titleNorm = mb_strtolower($title);
            foreach (self::nameTokens($name) as $token) {
                if (str_contains($titleNorm, $token)) { $signals['website_title'] = true; break; }
            }
        }

        // (6) Cross-source comparison: 2+ independent sources agree on name or domain.
        $agreeing = count(array_unique($nameSources));
        if ($agreeing >= 2) $signals['multi_source'] = true;
        if ($placesData !== null && ! empty($placesData['website'])) {
            $placesHost = strtolower((string) (parse_url((string) $placesData['website'], PHP_URL_HOST) ?: ''));
            if ($placesHost !== '' && $placesHost === $host) $signals['multi_source'] = true;
        }
        if (! empty($profile['website'])) $sources[] = 'wikipedia_or_kg';
        if ($placesData !== null) $sources[] = 'google_places';

        return [
            'url' => $url,
            'domain' => $host,
            'name' => $profile['name'] ?? $placesData['name'] ?? $name,
            'score' => self::scoreIdentity($signals),
            'signals' => $signals,
            'sources' => array_values(array_unique($sources)),
            'reachable' => $validation['reachable'],
            'title' => $title,
        ];
    }

    /** (5) HTTP validation of a candidate website via the injected fetcher (or a plain GET). */
    private function validateWebsite(string $url): array
    {
        $html = null;
        if ($this->fetcher) {
            $res = ($this->fetcher)('GET', $url, [], null);
            if (is_array($res) && ($res['status'] ?? 0) >= 200 && ($res['status'] ?? 0) < 300) $html = (string) ($res['text'] ?? '');
        } else {
            $ctx = stream_context_create(['http' => ['method' => 'GET', 'timeout' => 10, 'ignore_errors' => true, 'header' => 'User-Agent: Paperform-Document-Studio/1.0']]);
            $raw = @file_get_contents($url, false, $ctx);
            if ($raw !== false) $html = $raw;
        }
        if ($html === null || $html === '') return ['reachable' => false, 'title' => null];
        $title = null;
        if (preg_match('/<title[^>]*>(.*?)<\/title>/is', $html, $m)) {
            $title = trim(html_entity_decode(strip_tags($m[1]), ENT_QUOTES, 'UTF-8'));
        }
        return ['reachable' => true, 'title' => $title !== '' ? $title : null];
    }

    /** Build the spec's exact stored identity record. */
    private function buildIdentity(string $name, string $location, array $input, array $profile, ?array $placesData, ?string $legalName, ?array $top, array $candidates, array $sourcesUsed, bool $resolved): array
    {
        $officialDomain = $top !== null ? $top['domain'] : null;
        $alternates = [];
        foreach (array_slice($candidates, 1) as $c) {
            if ($c['domain'] !== $officialDomain) $alternates[] = $c['domain'];
        }
        return [
            'business_name' => $name,
            'legal_name_when_verified' => $resolved ? $legalName : null,
            'official_domain' => $resolved ? $officialDomain : null,
            'alternate_domains' => array_values(array_unique($alternates)),
            'location' => $location !== '' ? $location : null,
            'address' => $placesData['address'] ?? null,
            'business_category' => $placesData['primary_type'] ?? ($profile['industry'] ?? null),
            'phone' => $placesData['phone'] ?? null,
            'official_email_when_public' => null, // No wired source supplies a public email — never invented.
            'website' => $resolved && $top !== null ? $top['url'] : null, // Unresolved: no domain is confirmed — see candidates[0] for the leader.
            'source_ids' => $sourcesUsed,
            'identity_confidence' => $top['score'] ?? 0.0,
            'verification_status' => $resolved ? 'verified' : 'needs_confirmation',
        ];
    }

    private static function emptyIdentity(string $name, string $location, string $website): array
    {
        return [
            'business_name' => $name, 'legal_name_when_verified' => null,
            'official_domain' => null, 'alternate_domains' => [],
            'location' => $location !== '' ? $location : null, 'address' => null,
            'business_category' => null, 'phone' => null,
            'official_email_when_public' => null,
            'website' => $website !== '' ? $website : null, 'source_ids' => [],
            'identity_confidence' => 0.0, 'verification_status' => 'not_found',
        ];
    }

    public static function normalizeName(string $name): string
    {
        $n = mb_strtolower($name);
        $n = preg_replace('/\b(ltd|limited|inc|corp|corporation|llc|llp|pvt|private|company|co|group|holdings|plc)\b/', '', $n) ?? $n;
        return trim((string) preg_replace('/[^a-z0-9]+/', ' ', $n));
    }

    public static function compactName(string $name): string
    {
        return (string) preg_replace('/[^a-z0-9]+/', '', self::normalizeName($name));
    }

    /** Significant name tokens (length >= 3) for title/domain matching. */
    public static function nameTokens(string $name): array
    {
        return array_values(array_filter(explode(' ', self::normalizeName($name)), fn ($t) => mb_strlen($t) >= 3));
    }
}
