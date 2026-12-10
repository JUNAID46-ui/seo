<?php

namespace App\Support\Acquisition;

use App\Support\EvidenceGraph;
use App\Support\KnowledgeGraph;

/**
 * Acquisition pipeline: N017 normalization -> N018 entity resolution ->
 * N019 dedup -> N020 quality validation -> N021 evidence generation ->
 * N022 source verification -> N023 persistence -> N024 completeness.
 *
 * Contracts (shared with the sibling adapter/identity agent; do not
 * change without saying so):
 * - Common adapter response: {status, source_id, fetched_at, data,
 *   evidence[{fact, value, confidence}], errors[], quota_used}.
 * - Normalized fact: {field, value, source_id, fetched_at, confidence}.
 * - Normalized entity: {type, fields, facts[]} with type in
 *   business | website | service | product | review | keyword |
 *   competitor | social_profile.
 * - Evidence record: {evidence_id, fact, source_id, fetched_at,
 *   confidence} where fact is the normalized fact array.
 * - Completeness report: {complete, missing_mandatory[],
 *   missing_optional[], coverage}.
 *
 * Section 15 schema: toSchemaRecords() maps the normalized entities
 * onto the 17 section-15 record types (Business, BusinessLocation,
 * BusinessDomain, Website, WebsitePage, BusinessService, BusinessProduct,
 * SocialProfile, Competitor, Keyword, SearchMetric, ReviewAggregate,
 * ResearchSource, RawSourceRecord, BusinessFact, Evidence,
 * AcquisitionJob). EVERY record carries tenant_id, business_id,
 * source_id, source_record_id, retrieved_at, source_timestamp,
 * data_version, verification_status and provenance.
 *
 * Dedup rule (section 15): "Company A" / "Company A LLC" /
 * "Company A Services" must NOT merge on name similarity alone.
 * Entities merge only on deterministic signals (shared domain, shared
 * phone, shared address, shared registry id). Deduplication keeps the
 * merged record PLUS the source originals (in 'originals'), so nothing
 * is silently lost.
 *
 * N023 persistence hands records to the EXISTING KnowledgeGraph and
 * EvidenceGraph (reuse, no parallel graph). The 13 section-20
 * relationships are added via KnowledgeGraph::addRelationship. Workflow
 * edges (execution control) and knowledge edges (facts) are separate
 * systems: this file only ever adds knowledge (fact) edges.
 *
 * The JS mirror is frontend/src/lib/acquisitionEngine.js.
 */
final class AcquisitionPipeline
{
    /** Normalized entity types (adapter contract). */
    public const ENTITY_TYPES = [
        'business', 'website', 'service', 'product', 'review', 'keyword', 'competitor', 'social_profile',
    ];

    /** Section-15 record types. */
    public const SCHEMA_ENTITIES = [
        'Business', 'BusinessLocation', 'BusinessDomain', 'Website', 'WebsitePage', 'BusinessService',
        'BusinessProduct', 'SocialProfile', 'Competitor', 'Keyword', 'SearchMetric', 'ReviewAggregate',
        'ResearchSource', 'RawSourceRecord', 'BusinessFact', 'Evidence', 'AcquisitionJob',
    ];

    /** Common fields every section-15 record carries. */
    public const COMMON_FIELDS = [
        'tenant_id', 'business_id', 'source_id', 'source_record_id', 'retrieved_at',
        'source_timestamp', 'data_version', 'verification_status', 'provenance',
    ];

    /** Contract entity type -> section-15 record type. */
    public const ENTITY_TYPE_MAP = [
        'business' => 'Business',
        'website' => 'Website',
        'service' => 'BusinessService',
        'product' => 'BusinessProduct',
        'review' => 'ReviewAggregate',
        'keyword' => 'Keyword',
        'competitor' => 'Competitor',
        'social_profile' => 'SocialProfile',
    ];

    /** Mandatory fields: missing any of these makes the run partial at N024. */
    public const REQUIRED_FIELDS = ['business.name', 'business.website'];

    /** Optional fields: listed in missing_optional when absent, but they never force partial on their own. */
    public const OPTIONAL_FIELDS = [
        'business.phone', 'business.email', 'business.address', 'business.industry', 'business.description',
    ];

    /** Evidence types for search metrics (spec section 17 meaning guard). */
    public const EVIDENCE_TYPES = ['observed', 'estimated', 'first-party'];

    /**
     * Adapter data keys -> normalized business field names.
     * Only these keys are read; unknown keys are kept verbatim in the
     * entity's fields under their original name (never dropped, never invented).
     */
    public const FIELD_ALIASES = [
        'business_name' => 'name', 'name' => 'name', 'display_name' => 'name', 'legal_name' => 'legal_name',
        'website' => 'website', 'website_uri' => 'website', 'official_domain' => 'website',
        'domain' => 'website', 'url' => 'website',
        'phone' => 'phone', 'formatted_phone_number' => 'phone',
        'email' => 'email', 'official_email' => 'email',
        'address' => 'address', 'formatted_address' => 'address', 'registered_address' => 'registered_address',
        'location' => 'location', 'industry' => 'industry', 'business_category' => 'industry',
        'primary_type' => 'industry', 'category' => 'industry',
        'description' => 'description', 'about' => 'description', 'tagline' => 'tagline',
        'founded' => 'founded', 'incorporation_date' => 'founded',
        'rating' => 'rating', 'user_rating_count' => 'review_count', 'review_count' => 'review_count',
        'aggregate_rating' => 'rating', 'business_status' => 'status',
        'registration_number' => 'registration_number', 'jurisdiction' => 'jurisdiction',
        'place_id' => 'place_id', 'logo' => 'logo',
    ];

    /** Fields that must be strings when present. */
    private const STRING_FIELDS = ['name', 'website', 'phone', 'email', 'address', 'location', 'industry', 'description', 'domain', 'url', 'platform'];

    // ------------------------------------------------------------------
    // Adapter response validation
    // ------------------------------------------------------------------

    /**
     * Validate a common adapter response. Returns a list of errors; []
     * means the response is well-formed. A 'needs_key' response is
     * well-formed (it is never faked data) and is handled by the runner.
     */
    public static function validateAdapterResponse(mixed $response): array
    {
        $errors = [];
        if (!is_array($response)) {
            return ['Adapter response is not an array.'];
        }
        $status = $response['status'] ?? null;
        if (!in_array($status, ['ok', 'partial', 'failed', 'needs_key', 'skipped'], true)) {
            $errors[] = "Adapter response status must be ok|partial|failed|needs_key|skipped; got '" . (string) $status . "'.";
        }
        if (empty($response['source_id']) || !is_string($response['source_id'])) {
            $errors[] = 'Adapter response is missing source_id.';
        }
        if (empty($response['fetched_at']) || strtotime((string) ($response['fetched_at'] ?? '')) === false) {
            $errors[] = 'Adapter response is missing a valid fetched_at (ISO8601).';
        }
        if (!isset($response['data']) || !is_array($response['data'])) {
            $errors[] = 'Adapter response data must be an object.';
        }
        if (isset($response['evidence']) && !is_array($response['evidence'])) {
            $errors[] = 'Adapter response evidence must be an array.';
        }
        if (isset($response['quota_used']) && !is_int($response['quota_used'])) {
            $errors[] = 'Adapter response quota_used must be an int.';
        }
        return $errors;
    }

    // ------------------------------------------------------------------
    // N017 — normalization
    // ------------------------------------------------------------------

    /**
     * Normalize adapter outputs into entities.
     * $branchResults: [nodeId => adapterResponse]. Only 'ok'/'partial'
     * responses contribute entities; 'failed'/'needs_key' contribute
     * none (never fake data), and 'skipped' contributes nothing either:
     * a skipped adapter cleanly declined (e.g. historical data not
     * needed for the run) and is not a failure.
     * Returns ['entities' => [...], 'errors' => [...]].
     */
    public static function normalizeEntities(array $branchResults): array
    {
        $entities = [];
        $errors = [];
        foreach ($branchResults as $nodeId => $response) {
            $validationErrors = self::validateAdapterResponse($response);
            if ($validationErrors !== []) {
                $errors[] = "{$nodeId}: " . implode('; ', $validationErrors);
                continue;
            }
            if (!in_array($response['status'], ['ok', 'partial'], true)) {
                continue;
            }
            $sourceId = (string) $response['source_id'];
            $fetchedAt = (string) $response['fetched_at'];
            $data = $response['data'];
            $entities = array_merge($entities, self::entitiesFromData($data, $sourceId, $fetchedAt, $nodeId));
            foreach ($response['evidence'] ?? [] as $ev) {
                if (!is_array($ev) || !isset($ev['fact'])) {
                    continue;
                }
                $fact = self::makeFact((string) $ev['fact'], $ev['value'] ?? null, $sourceId, $fetchedAt, (float) ($ev['confidence'] ?? 0.5));
                if ($fact !== null) {
                    $entities[] = self::entityWithFact('business', $fact);
                }
            }
        }
        return ['entities' => $entities, 'errors' => $errors];
    }

    /** One adapter data object -> zero or more normalized entities. */
    private static function entitiesFromData(array $data, string $sourceId, string $fetchedAt, string $nodeId): array
    {
        $entities = [];
        $businessFields = [];
        foreach ($data as $key => $value) {
            if (in_array($key, ['services', 'products', 'keywords', 'competitors', 'social_profiles', 'social_links', 'reviews', 'pages', 'metrics', 'queries', 'landing_pages'], true)) {
                continue;
            }
            if (!is_scalar($value) && $value !== null) {
                continue;
            }
            $field = self::FIELD_ALIASES[$key] ?? $key;
            if ($value !== null && $value !== '') {
                $businessFields[$field] = $value;
            }
        }
        if ($businessFields !== []) {
            $entities[] = self::entityFromFields('business', $businessFields, $sourceId, $fetchedAt, $nodeId);
        }
        foreach (self::listItems($data, 'services') as $item) {
            $entities[] = self::entityFromFields('service', self::pickFields($item, ['name', 'description', 'url', 'category', 'service_area']), $sourceId, $fetchedAt, $nodeId);
        }
        foreach (self::listItems($data, 'products') as $item) {
            $entities[] = self::entityFromFields('product', self::pickFields($item, ['name', 'description', 'url', 'price', 'category']), $sourceId, $fetchedAt, $nodeId);
        }
        foreach (self::listItems($data, 'keywords') as $item) {
            $fields = self::pickFields($item, ['keyword', 'search_volume', 'difficulty', 'cpc', 'competition', 'search_engine', 'country', 'device', 'intent']);
            $fields['evidence_type'] = $item['evidence_type'] ?? 'estimated';
            $entities[] = self::entityFromFields('keyword', $fields, $sourceId, $fetchedAt, $nodeId);
        }
        foreach (self::listItems($data, 'competitors') as $item) {
            $fields = self::pickFields($item, ['name', 'domain', 'industry', 'service_overlap', 'location_overlap', 'confidence', 'discovery_source']);
            $fields['evidence_type'] = $item['evidence_type'] ?? 'observed';
            $entities[] = self::entityFromFields('competitor', $fields, $sourceId, $fetchedAt, $nodeId);
        }
        $socials = self::listItems($data, 'social_profiles');
        if ($socials === [] && isset($data['social_links']) && is_array($data['social_links'])) {
            foreach ($data['social_links'] as $platform => $url) {
                $socials[] = ['platform' => $platform, 'url' => $url];
            }
        }
        foreach ($socials as $item) {
            $entities[] = self::entityFromFields('social_profile', self::pickFields($item, ['platform', 'url', 'name', 'description', 'category', 'followers']), $sourceId, $fetchedAt, $nodeId);
        }
        foreach (self::listItems($data, 'reviews') as $item) {
            $entities[] = self::entityFromFields('review', self::pickFields($item, ['rating', 'text', 'date', 'url', 'author', 'source']), $sourceId, $fetchedAt, $nodeId);
        }
        if (isset($data['pages']) && is_array($data['pages'])) {
            $websiteFields = ['domain' => self::normalizeDomain((string) ($businessFields['website'] ?? $data['domain'] ?? ''))];
            $websiteFields['pages'] = array_values(array_map(static fn ($p): string => (string) (is_array($p) ? ($p['url'] ?? '') : $p), $data['pages']));
            $websiteFields['pages'] = array_values(array_filter($websiteFields['pages']));
            if ($websiteFields['domain'] !== '' || $websiteFields['pages'] !== []) {
                $entities[] = self::entityFromFields('website', $websiteFields, $sourceId, $fetchedAt, $nodeId);
            }
        } elseif (($businessFields['website'] ?? null) !== null) {
            $entities[] = self::entityFromFields('website', ['domain' => self::normalizeDomain((string) $businessFields['website'])], $sourceId, $fetchedAt, $nodeId);
        }
        return array_values(array_filter($entities, static fn (?array $e): bool => $e !== null));
    }

    private static function listItems(array $data, string $key): array
    {
        if (!isset($data[$key]) || !is_array($data[$key])) {
            return [];
        }
        $out = [];
        foreach ($data[$key] as $item) {
            if (is_array($item)) {
                $out[] = $item;
            } elseif (is_string($item)) {
                $out[] = ['name' => $item];
            }
        }
        return $out;
    }

    private static function pickFields(array $item, array $keys): array
    {
        $out = [];
        foreach ($keys as $k) {
            if (isset($item[$k]) && $item[$k] !== '' && $item[$k] !== null) {
                $out[$k] = $item[$k];
            }
        }
        return $out;
    }

    private static function entityFromFields(string $type, array $fields, string $sourceId, string $fetchedAt, string $nodeId): ?array
    {
        if ($fields === []) {
            return null;
        }
        $facts = [];
        foreach ($fields as $field => $value) {
            if (is_array($value)) {
                continue; // Lists (e.g. pages) stay in fields; they are not scalar facts.
            }
            $fact = self::makeFact($field, $value, $sourceId, $fetchedAt, 0.5);
            if ($fact !== null) {
                $facts[] = $fact;
            }
        }
        return [
            'type' => $type,
            'fields' => $fields,
            'facts' => $facts,
            'source_id' => $sourceId,
            'node_id' => $nodeId,
        ];
    }

    private static function entityWithFact(string $type, array $fact): array
    {
        return [
            'type' => $type,
            'fields' => [$fact['field'] => $fact['value']],
            'facts' => [$fact],
            'source_id' => $fact['source_id'],
            'node_id' => null,
        ];
    }

    /** Build one normalized fact; null when the value is empty (no invented values). */
    public static function makeFact(string $field, mixed $value, string $sourceId, string $fetchedAt, float $confidence): ?array
    {
        if ($value === null || $value === '') {
            return null;
        }
        if (is_array($value)) {
            return null;
        }
        return [
            'field' => $field,
            'value' => $value,
            'source_id' => $sourceId,
            'fetched_at' => $fetchedAt,
            'confidence' => max(0.0, min(1.0, $confidence)),
        ];
    }

    // ------------------------------------------------------------------
    // N018 — entity resolution (deterministic signals only)
    // ------------------------------------------------------------------

    /**
     * Merge entities of the same type that refer to the same real-world
     * thing. Business entities merge ONLY on a deterministic signal:
     * shared normalized domain, shared phone digits, shared normalized
     * address, or shared registration number. Name similarity alone
     * NEVER merges ("Company A" vs "Company A LLC" stay separate).
     * Merged entities keep their originals in 'originals'.
     *
     * @return array{entities: array, merges: int}
     */
    public static function resolveEntities(array $entities): array
    {
        $merged = [];
        $merges = 0;
        foreach ($entities as $entity) {
            $placed = false;
            foreach ($merged as $i => $existing) {
                if ($existing['type'] !== $entity['type']) {
                    continue;
                }
                if (self::entitiesMatch($existing, $entity)) {
                    $merged[$i] = self::mergeEntityPair($existing, $entity);
                    $merges++;
                    $placed = true;
                    break;
                }
            }
            if (!$placed) {
                $merged[] = $entity;
            }
        }
        return ['entities' => array_values($merged), 'merges' => $merges];
    }

    /** Deterministic match test for two entities of the same type. */
    public static function entitiesMatch(array $a, array $b): bool
    {
        $fa = $a['fields'] ?? [];
        $fb = $b['fields'] ?? [];
        $type = $a['type'];
        if ($type === 'business') {
            $da = self::normalizeDomain((string) ($fa['website'] ?? $fa['domain'] ?? ''));
            $db = self::normalizeDomain((string) ($fb['website'] ?? $fb['domain'] ?? ''));
            if ($da !== '' && $da === $db) {
                return true;
            }
            $pa = self::normalizePhone((string) ($fa['phone'] ?? ''));
            $pb = self::normalizePhone((string) ($fb['phone'] ?? ''));
            if ($pa !== '' && $pa === $pb) {
                return true;
            }
            $aa = self::normalizeAddress((string) ($fa['address'] ?? ''));
            $ab = self::normalizeAddress((string) ($fb['address'] ?? ''));
            if ($aa !== '' && $aa === $ab) {
                return true;
            }
            $ra = (string) ($fa['registration_number'] ?? '');
            $rb = (string) ($fb['registration_number'] ?? '');
            if ($ra !== '' && $ra === $rb) {
                return true;
            }
            return false; // Name similarity alone never merges.
        }
        if ($type === 'website') {
            $da = self::normalizeDomain((string) ($fa['domain'] ?? ''));
            $db = self::normalizeDomain((string) ($fb['domain'] ?? ''));
            return $da !== '' && $da === $db;
        }
        if ($type === 'keyword') {
            $ka = self::normalizeName((string) ($fa['keyword'] ?? ''));
            $kb = self::normalizeName((string) ($fb['keyword'] ?? ''));
            return $ka !== '' && $ka === $kb;
        }
        if ($type === 'competitor') {
            $da = self::normalizeDomain((string) ($fb['domain'] ?? $fa['domain'] ?? ''));
            $db = self::normalizeDomain((string) ($fb['domain'] ?? ''));
            if ($da !== '' && $da === $db) {
                return true;
            }
            return false; // No domain: do not merge competitors on name alone.
        }
        if ($type === 'social_profile') {
            $ua = strtolower(trim((string) ($fa['url'] ?? '')));
            $ub = strtolower(trim((string) ($fb['url'] ?? '')));
            return $ua !== '' && $ua === $ub;
        }
        if (in_array($type, ['service', 'product'], true)) {
            $na = self::normalizeName((string) ($fa['name'] ?? ''));
            $nb = self::normalizeName((string) ($fb['name'] ?? ''));
            $ua = strtolower(trim((string) ($fa['url'] ?? '')));
            $ub = strtolower(trim((string) ($fb['url'] ?? '')));
            if ($na !== '' && $na === $nb && $ua !== '' && $ua === $ub) {
                return true;
            }
            return false;
        }
        if ($type === 'review') {
            $ua = strtolower(trim((string) ($fa['url'] ?? '')));
            $ub = strtolower(trim((string) ($fb['url'] ?? '')));
            return $ua !== '' && $ua === $ub;
        }
        return false;
    }

    private static function mergeEntityPair(array $a, array $b): array
    {
        $fields = $a['fields'] ?? [];
        foreach ($b['fields'] ?? [] as $k => $v) {
            if (!isset($fields[$k]) || $fields[$k] === '' || $fields[$k] === null) {
                $fields[$k] = $v;
            }
        }
        $facts = array_merge($a['facts'] ?? [], $b['facts'] ?? []);
        $originals = array_merge($a['originals'] ?? [], [$a, $b]);
        // Strip nested originals so the preserved copies stay flat.
        $originals = array_map(static function (array $o): array {
            unset($o['originals']);
            return $o;
        }, $originals);
        $merged = $a;
        $merged['fields'] = $fields;
        $merged['facts'] = $facts;
        $merged['originals'] = $originals;
        $merged['merged_from'] = array_values(array_unique(array_merge(
            $a['merged_from'] ?? [$a['source_id'] ?? null],
            [$b['source_id'] ?? null]
        )));
        return $merged;
    }

    // ------------------------------------------------------------------
    // N019 — dedup (same fact from 2+ sources -> one fact, counted once)
    // ------------------------------------------------------------------

    /**
     * @return array{entities: array, duplicates_removed: int}
     * The merged fact carries source_ids (all contributing sources),
     * the max confidence and the latest fetched_at. Originals are
     * preserved on the entity in 'originals' (see resolveEntities).
     */
    public static function dedupFacts(array $entities): array
    {
        $removed = 0;
        $out = [];
        foreach ($entities as $entity) {
            $seen = [];
            $facts = [];
            foreach ($entity['facts'] ?? [] as $fact) {
                $key = self::factKey($entity, $fact);
                if (!isset($seen[$key])) {
                    $fact['source_ids'] = [$fact['source_id']];
                    $seen[$key] = count($facts);
                    $facts[] = $fact;
                    continue;
                }
                $idx = $seen[$key];
                $existing = $facts[$idx];
                $existing['source_ids'] = array_values(array_unique(array_merge(
                    $existing['source_ids'] ?? [$existing['source_id']],
                    [$fact['source_id']]
                )));
                $existing['confidence'] = max((float) $existing['confidence'], (float) $fact['confidence']);
                if (strcmp((string) $fact['fetched_at'], (string) $existing['fetched_at']) > 0) {
                    $existing['fetched_at'] = $fact['fetched_at'];
                }
                $facts[$idx] = $existing;
                $removed++;
            }
            $entity['facts'] = $facts;
            // Rebuild scalar fields from the deduped facts (first value wins per field).
            $fields = [];
            foreach ($facts as $fact) {
                if (!isset($fields[$fact['field']])) {
                    $fields[$fact['field']] = $fact['value'];
                }
            }
            foreach ($entity['fields'] ?? [] as $k => $v) {
                if (is_array($v) && !isset($fields[$k])) {
                    $fields[$k] = $v;
                }
            }
            $entity['fields'] = $fields;
            $out[] = $entity;
        }
        return ['entities' => $out, 'duplicates_removed' => $removed];
    }

    /** Dedup key: entity identity + field + normalized value. Different values stay separate facts. */
    public static function factKey(array $entity, array $fact): string
    {
        return self::entityKey($entity) . '|' . $fact['field'] . '|' . self::normalizeValue($fact['value']);
    }

    public static function entityKey(array $entity): string
    {
        $fields = $entity['fields'] ?? [];
        $type = $entity['type'];
        if ($type === 'business') {
            $domain = self::normalizeDomain((string) ($fields['website'] ?? $fields['domain'] ?? ''));
            if ($domain !== '') {
                return 'business:domain:' . $domain;
            }
            $phone = self::normalizePhone((string) ($fields['phone'] ?? ''));
            if ($phone !== '') {
                return 'business:phone:' . $phone;
            }
            return 'business:name:' . self::normalizeName((string) ($fields['name'] ?? ''));
        }
        if ($type === 'website') {
            return 'website:' . self::normalizeDomain((string) ($fields['domain'] ?? ''));
        }
        if ($type === 'keyword') {
            return 'keyword:' . self::normalizeName((string) ($fields['keyword'] ?? ''));
        }
        if ($type === 'competitor') {
            $domain = self::normalizeDomain((string) ($fields['domain'] ?? ''));
            return 'competitor:' . ($domain !== '' ? $domain : self::normalizeName((string) ($fields['name'] ?? '')));
        }
        return $type . ':' . self::normalizeName((string) ($fields['name'] ?? $fields['url'] ?? $fields['keyword'] ?? ''));
    }

    // ------------------------------------------------------------------
    // N020 — quality validation
    // ------------------------------------------------------------------

    /**
     * Structural quality validation. A fact without a source is
     * rejected; so is a fact with an empty value, a confidence outside
     * 0..1, or a wrongly typed value (e.g. a non-string website).
     * Rejected facts are removed from the entities and listed with a
     * reason -- never silently dropped. Returns
     * ['entities' => [...], 'valid' => bool, 'issues' => [...], 'rejected' => [...]].
     */
    public static function validateQuality(array $entities): array
    {
        $issues = [];
        $rejected = [];
        $out = [];
        foreach ($entities as $entity) {
            $kept = [];
            foreach ($entity['facts'] ?? [] as $fact) {
                $problem = self::factProblem($fact);
                if ($problem !== null) {
                    $rejected[] = ['fact' => $fact, 'reason' => $problem, 'entity_type' => $entity['type']];
                    $issues[] = "{$entity['type']}.{$fact['field']}: {$problem}";
                    continue;
                }
                $kept[] = $fact;
            }
            $entity['facts'] = $kept;
            $out[] = $entity;
        }
        return ['entities' => $out, 'valid' => $rejected === [], 'issues' => $issues, 'rejected' => $rejected];
    }

    private static function factProblem(array $fact): ?string
    {
        if (empty($fact['source_id'])) {
            return 'fact has no source_id (a fact without a source is rejected; no invented values).';
        }
        if (!isset($fact['value']) || $fact['value'] === '' || $fact['value'] === null) {
            return 'fact has an empty value.';
        }
        $confidence = $fact['confidence'] ?? null;
        if (!is_numeric($confidence) || (float) $confidence < 0 || (float) $confidence > 1) {
            return 'fact confidence is outside 0..1.';
        }
        if (in_array($fact['field'], self::STRING_FIELDS, true) && !is_string($fact['value']) && !is_numeric($fact['value'])) {
            return "fact field '{$fact['field']}' must be a string.";
        }
        if ($fact['field'] === 'website' && !self::looksLikeDomainOrUrl((string) $fact['value'])) {
            return "fact field 'website' does not look like a domain or URL.";
        }
        if ($fact['field'] === 'rating' && (!is_numeric($fact['value']) || (float) $fact['value'] < 0 || (float) $fact['value'] > 5)) {
            return 'rating must be numeric between 0 and 5.';
        }
        return null;
    }

    // ------------------------------------------------------------------
    // N021 — evidence generation
    // ------------------------------------------------------------------

    /**
     * One evidence record per fact:
     * {evidence_id, fact, source_id, fetched_at, confidence}.
     * The fact is the normalized fact array (field + value preserved).
     *
     * @return array<int, array>
     */
    public static function generateEvidence(array $entities): array
    {
        $evidence = [];
        $n = 0;
        foreach ($entities as $entity) {
            foreach ($entity['facts'] ?? [] as $fact) {
                $n++;
                $evidence[] = [
                    'evidence_id' => 'EV-' . str_pad((string) $n, 4, '0', STR_PAD_LEFT),
                    'fact' => $fact,
                    'source_id' => $fact['source_id'],
                    'fetched_at' => $fact['fetched_at'],
                    'confidence' => (float) $fact['confidence'],
                    'entity_type' => $entity['type'],
                ];
            }
        }
        return $evidence;
    }

    // ------------------------------------------------------------------
    // N022 — source verification
    // ------------------------------------------------------------------

    /**
     * Verify every fact with EvidenceGraph semantics: verified only with
     * >= 1 independent SUPPORTS at confidence >= 0.8 and no unresolved
     * CONTRADICTS. A different value for the same entity+field from
     * another source is a CONTRADICTS link (and a QualityEngine conflict
     * record). Each fact also gets its three separate quality
     * measurements via QualityEngine (never collapsed into one number).
     *
     * @return array{results: array, verified: array, unverified: array, conflicts: array}
     */
    public static function verifySources(array $entities, array $evidence): array
    {
        // Group facts by entity+field to find conflicting values.
        $groups = [];
        foreach ($entities as $entity) {
            foreach ($entity['facts'] ?? [] as $fact) {
                $groups[self::entityKey($entity) . '|' . $fact['field']][] = [
                    'entity' => $entity, 'fact' => $fact,
                ];
            }
        }
        $results = [];
        $verified = [];
        $unverified = [];
        $conflicts = [];
        $claimNo = 0;
        foreach ($groups as $members) {
            foreach ($members as $member) {
                $fact = $member['fact'];
                $claimNo++;
                $claimId = 'CLM-' . str_pad((string) $claimNo, 4, '0', STR_PAD_LEFT);
                $links = [];
                foreach ($fact['source_ids'] ?? [$fact['source_id']] as $sourceId) {
                    $links[] = [
                        'evidence_id' => 'EV-' . $claimId,
                        'relation' => 'SUPPORTS',
                        'confidence' => (float) $fact['confidence'],
                        'source_id' => $sourceId,
                    ];
                }
                foreach ($members as $other) {
                    if ($other['fact'] === $fact) {
                        continue;
                    }
                    if (self::normalizeValue($other['fact']['value']) === self::normalizeValue($fact['value'])) {
                        continue;
                    }
                    $links[] = [
                        'evidence_id' => 'EV-OTHER-' . $claimId,
                        'relation' => 'CONTRADICTS',
                        'confidence' => (float) $other['fact']['confidence'],
                        'source_id' => $other['fact']['source_id'],
                    ];
                }
                $check = EvidenceGraph::verifyClaim($claimId, $links);
                $quality = QualityEngine::evaluateClaim($fact, $links);
                $conflict = null;
                if ($check['unresolved_contradicts'] !== []) {
                    $conflictRecords = [];
                    foreach ($members as $m) {
                        $conflictRecords[] = [
                            'record_id' => $claimId,
                            'value' => $m['fact']['value'],
                            'source_id' => $m['fact']['source_id'],
                            'source_timestamp' => $m['fact']['fetched_at'],
                            'retrieved_at' => $m['fact']['fetched_at'],
                            'direct' => in_array($m['fact']['source_id'], ['website_crawler', 'company_registry', 'search_console'], true),
                        ];
                    }
                    $conflict = QualityEngine::resolveConflict($conflictRecords);
                    $conflicts[] = [
                        'claim_id' => $claimId,
                        'field' => $fact['field'],
                        'entity_type' => $member['entity']['type'],
                        'resolution' => $conflict,
                    ];
                }
                $row = [
                    'claim_id' => $claimId,
                    'entity_type' => $member['entity']['type'],
                    'field' => $fact['field'],
                    'value' => $fact['value'],
                    'fact' => $fact,
                    'verified' => $check['verified'],
                    'verification_status' => $check['status'],
                    'quality_status' => $quality['status'],
                    'claim_confidence' => $quality['claim_confidence'],
                    'independent_supports' => $check['independent_supports'],
                    'unresolved_contradicts' => $check['unresolved_contradicts'],
                    'reasons' => $check['reasons'],
                    'conflict' => $conflict,
                ];
                $results[] = $row;
                if ($check['verified']) {
                    $verified[] = $row;
                } else {
                    $unverified[] = $row;
                }
            }
        }
        return ['results' => $results, 'verified' => $verified, 'unverified' => $unverified, 'conflicts' => $conflicts];
    }

    // ------------------------------------------------------------------
    // N023 — persistence (existing KnowledgeGraph + EvidenceGraph)
    // ------------------------------------------------------------------

    /**
     * Persist normalized entities + evidence into the run record and
     * hand them to the existing KnowledgeGraph / EvidenceGraph.
     *
     * Adds the 13 section-20 relationships via
     * KnowledgeGraph::addRelationship. NOTE on endpoint types: the
     * existing KnowledgeGraph registry has 20 entity types and no
     * CompanyRegistryRecord, GooglePlacesRecord or RawSourceRecord type,
     * so those three endpoints are stored under the closest registered
     * types (ResearchSource for the two record types, Evidence for
     * RawSourceRecord) with the section-20 endpoint name preserved in
     * the relationship name and in provenance.record_kind.
     *
     * $context: ['run_id', 'tenant_id', 'business_id', 'identity',
     * 'branch_results' => [nodeId => adapterResponse]].
     *
     * @return array{relationships: array, relationship_errors: array, evidence_records: array, claims: array, schema_records: array}
     */
    public static function persist(array $entities, array $evidence, array $verification, array $context): array
    {
        $runId = $context['run_id'] ?? 'unknown';
        $tenantId = $context['tenant_id'] ?? 'default';
        $businessId = $context['business_id'] ?? ($context['identity']['business_id'] ?? 'unknown');
        $kg = new KnowledgeGraph();
        $eg = new EvidenceGraph();
        $relationships = [];
        $errors = [];
        $add = static function (string $sourceType, string $targetType, string $relationship, array $provenance) use ($kg, &$relationships, &$errors): void {
            $record = $kg->addRelationship($sourceType, $targetType, $relationship, $provenance);
            if (!empty($record['ok'])) {
                $relationships[] = $record;
            } else {
                $errors[] = $record['error'] ?? "Failed to add {$relationship}.";
            }
        };
        $base = ['created_by_node' => 'N023', 'analysis_id' => $runId];
        $branchResults = $context['branch_results'] ?? [];
        $successfulSources = [];
        foreach ($branchResults as $nodeId => $response) {
            if (is_array($response) && in_array($response['status'] ?? '', ['ok', 'partial'], true)) {
                $successfulSources[] = (string) ($response['source_id'] ?? $nodeId);
            }
        }
        $hasDomain = false;
        $domain = '';
        foreach ($entities as $entity) {
            if ($entity['type'] === 'business') {
                $domain = self::normalizeDomain((string) ($entity['fields']['website'] ?? ''));
                $hasDomain = $domain !== '';
                break;
            }
        }
        if (in_array('company_registry', $successfulSources, true)) {
            $add('Business', 'ResearchSource', 'IDENTIFIED_BY', array_merge($base, [
                'source_id' => 'company_registry', 'record_kind' => 'company_registry_record',
            ]));
        }
        if (in_array('google_places', $successfulSources, true)) {
            $add('Business', 'ResearchSource', 'DISCOVERED_THROUGH', array_merge($base, [
                'source_id' => 'google_places', 'record_kind' => 'google_places_record',
            ]));
        }
        if ($hasDomain) {
            $add('Business', 'Domain', 'OWNS_DOMAIN', array_merge($base, ['source_id' => 'website_crawler']));
            $add('Domain', 'Website', 'RESOLVES_TO', array_merge($base, ['source_id' => 'website_crawler']));
        }
        $pageCount = 0;
        foreach ($entities as $entity) {
            if ($entity['type'] === 'website') {
                $pageCount += count($entity['fields']['pages'] ?? []);
            }
        }
        for ($i = 0; $i < $pageCount; $i++) {
            $add('Website', 'WebsitePage', 'CONTAINS', array_merge($base, ['source_id' => 'website_crawler']));
        }
        foreach ($entities as $entity) {
            if ($entity['type'] === 'service') {
                $add('WebsitePage', 'Service', 'DESCRIBES', array_merge($base, ['source_id' => $entity['source_id'] ?? 'website_crawler']));
            }
            if ($entity['type'] === 'keyword') {
                $add('WebsitePage', 'Keyword', 'TARGETS', array_merge($base, ['source_id' => $entity['source_id'] ?? 'keyword_research']));
            }
            if ($entity['type'] === 'social_profile') {
                $add('Business', 'SocialProfile', 'HAS_PROFILE', array_merge($base, ['source_id' => $entity['source_id'] ?? 'social_discovery']));
            }
            if ($entity['type'] === 'competitor') {
                $add('Business', 'Competitor', 'HAS_COMPETITOR', array_merge($base, ['source_id' => $entity['source_id'] ?? 'serp_research']));
            }
        }
        foreach ($verification['results'] ?? [] as $row) {
            $sourceId = $row['fact']['source_id'] ?? 'unknown';
            $claimId = $row['claim_id'];
            $eg->addClaim($claimId, ['verification_status' => $row['verification_status']]);
            $eg->addEvidence($claimId . '-EV', [
                'source_id' => $sourceId, 'claim_id' => $claimId,
                'extracted_value' => $row['value'], 'confidence' => $row['claim_confidence'],
            ]);
            $eg->link($claimId, $claimId . '-EV', 'SUPPORTS');
            $add('ResearchSource', 'BusinessFact', 'SUPPORTS', array_merge($base, [
                'source_id' => $sourceId, 'evidence_id' => $claimId . '-EV',
            ]));
            $add('ResearchSource', 'Evidence', 'PRODUCED', array_merge($base, [
                'source_id' => $sourceId, 'record_kind' => 'raw_source_record',
            ]));
            $add('Evidence', 'BusinessFact', 'NORMALIZED_TO', array_merge($base, [
                'source_id' => $sourceId, 'evidence_id' => $claimId . '-EV',
            ]));
            if ($row['verified']) {
                $add('BusinessFact', 'Evidence', 'VERIFIED_BY', array_merge($base, [
                    'source_id' => $sourceId, 'evidence_id' => $claimId . '-EV',
                ]));
            }
        }
        $schemaRecords = self::toSchemaRecords($entities, $branchResults, $context, $verification);
        return [
            'relationships' => $relationships,
            'relationship_errors' => $errors,
            'evidence_records' => $evidence,
            'claims' => $verification['results'] ?? [],
            'schema_records' => $schemaRecords,
        ];
    }

    // ------------------------------------------------------------------
    // Section 15 — normalized schema records (17 entity types)
    // ------------------------------------------------------------------

    /**
     * Map normalized entities + branch results onto the 17 section-15
     * record types. Every record carries the 9 common fields:
     * tenant_id, business_id, source_id, source_record_id, retrieved_at,
     * source_timestamp, data_version, verification_status, provenance.
     *
     * @return array<string, array<int, array>> entity type => records
     */
    public static function toSchemaRecords(array $entities, array $branchResults, array $context, array $verification = []): array
    {
        $runId = $context['run_id'] ?? 'unknown';
        $tenantId = $context['tenant_id'] ?? 'default';
        $businessId = $context['business_id'] ?? ($context['identity']['business_id'] ?? 'unknown');
        $now = gmdate('Y-m-d\TH:i:s\Z');
        $records = [];
        foreach (self::SCHEMA_ENTITIES as $type) {
            $records[$type] = [];
        }
        $verifiedByField = [];
        foreach ($verification['results'] ?? [] as $row) {
            $verifiedByField[$row['entity_type'] . '|' . $row['field']] = $row['verification_status'];
        }
        $businessEntity = null;
        foreach ($entities as $entity) {
            if ($entity['type'] === 'business') {
                $businessEntity = $entity;
                break;
            }
        }
        $businessFields = $businessEntity['fields'] ?? [];
        $domain = self::normalizeDomain((string) ($businessFields['website'] ?? ''));
        $mk = static function (string $type, string $sourceId, ?string $sourceRecordId, array $data, string $status, ?string $retrievedAt = null) use ($tenantId, $businessId, $runId, $now): array {
            return [
                'record_id' => $type . '-' . ($sourceRecordId ?? uniqid()),
                'entity_type' => $type,
                'tenant_id' => $tenantId,
                'business_id' => $businessId,
                'source_id' => $sourceId,
                'source_record_id' => $sourceRecordId,
                'retrieved_at' => $retrievedAt ?? $now,
                'source_timestamp' => $retrievedAt,
                'data_version' => '1',
                'verification_status' => $status,
                'provenance' => ['created_by_node' => 'N023', 'analysis_id' => $runId, 'run_id' => $runId],
                'data' => $data,
            ];
        };
        if ($businessEntity !== null) {
            $records['Business'][] = $mk('Business', $businessEntity['source_id'] ?? 'identity', 'business-1', $businessFields, 'unverified');
            if (!empty($businessFields['address']) || !empty($businessFields['location'])) {
                $records['BusinessLocation'][] = $mk('BusinessLocation', $businessEntity['source_id'] ?? 'identity', 'location-1', [
                    'address' => $businessFields['address'] ?? null,
                    'location' => $businessFields['location'] ?? null,
                ], 'unverified');
            }
            if ($domain !== '') {
                $records['BusinessDomain'][] = $mk('BusinessDomain', $businessEntity['source_id'] ?? 'identity', 'domain-' . $domain, [
                    'domain' => $domain,
                ], 'unverified');
            }
        }
        $pageNo = 0;
        foreach ($entities as $entity) {
            $type = self::ENTITY_TYPE_MAP[$entity['type']] ?? null;
            if ($type === null || $entity['type'] === 'business') {
                continue; // Business is built once above from the primary business entity.
            }
            if ($entity['type'] === 'website') {
                $records['Website'][] = $mk('Website', $entity['source_id'] ?? 'website_crawler', 'website-' . ($domain !== '' ? $domain : '1'), $entity['fields'], 'unverified');
                foreach ($entity['fields']['pages'] ?? [] as $pageUrl) {
                    $pageNo++;
                    $records['WebsitePage'][] = $mk('WebsitePage', $entity['source_id'] ?? 'website_crawler', 'page-' . $pageNo, [
                        'url' => $pageUrl, 'domain' => $domain,
                    ], 'unverified');
                }
                continue;
            }
            $status = 'unverified';
            foreach ($entity['facts'] ?? [] as $fact) {
                $key = $entity['type'] . '|' . $fact['field'];
                if (($verifiedByField[$key] ?? '') === 'verified') {
                    $status = 'verified';
                    break;
                }
            }
            $records[$type][] = $mk($type, $entity['source_id'] ?? 'unknown', $entity['type'] . '-' . (count($records[$type]) + 1), $entity['fields'], $status);
        }
        // SearchMetric records: first-party (GSC/Bing) vs estimated (keyword) vs observed (SERP).
        foreach ($branchResults as $nodeId => $response) {
            if (!is_array($response) || !in_array($response['status'] ?? '', ['ok', 'partial'], true)) {
                continue;
            }
            $sourceId = (string) ($response['source_id'] ?? $nodeId);
            $fetchedAt = (string) ($response['fetched_at'] ?? $now);
            foreach (self::metricsFromResponse($nodeId, $response) as $metric) {
                $records['SearchMetric'][] = $mk('SearchMetric', $sourceId, 'metric-' . (count($records['SearchMetric']) + 1), $metric, 'unverified', $fetchedAt);
            }
            $records['ResearchSource'][] = $mk('ResearchSource', $sourceId, 'source-' . $sourceId, [
                'source_id' => $sourceId, 'node_id' => $nodeId, 'adapter_status' => $response['status'],
                'quota_used' => $response['quota_used'] ?? 0,
            ], 'unverified', $fetchedAt);
            $records['RawSourceRecord'][] = $mk('RawSourceRecord', $sourceId, 'raw-' . $sourceId, [
                'source_id' => $sourceId, 'node_id' => $nodeId, 'raw_data' => $response['data'],
            ], 'unverified', $fetchedAt);
        }
        foreach ($entities as $entity) {
            foreach ($entity['facts'] ?? [] as $fact) {
                $key = $entity['type'] . '|' . $fact['field'];
                $records['BusinessFact'][] = $mk('BusinessFact', $fact['source_id'], 'fact-' . (count($records['BusinessFact']) + 1), [
                    'entity_type' => $entity['type'], 'field' => $fact['field'], 'value' => $fact['value'],
                    'confidence' => $fact['confidence'],
                ], $verifiedByField[$key] ?? 'unverified', $fact['fetched_at']);
            }
        }
        foreach (self::generateEvidence($entities) as $ev) {
            $records['Evidence'][] = $mk('Evidence', $ev['source_id'], $ev['evidence_id'], [
                'evidence_id' => $ev['evidence_id'], 'fact' => $ev['fact'], 'confidence' => $ev['confidence'],
            ], 'unverified', $ev['fetched_at']);
        }
        $records['AcquisitionJob'][] = $mk('AcquisitionJob', 'acquisition_runner', 'job-' . $runId, [
            'run_id' => $runId,
            'tenant_id' => $tenantId,
            'business_id' => $businessId,
            'branches_attempted' => array_keys($branchResults),
        ], 'unverified', $now);
        return $records;
    }

    /**
     * Search metrics from one adapter response, each labelled with its
     * evidence type (spec section 17 meaning guard): GSC/Bing metrics
     * are first-party, SERP ranking positions are observed, keyword
     * volumes are estimated. Estimated volume can never stand in for
     * first-party clicks.
     */
    public static function metricsFromResponse(string $nodeId, array $response): array
    {
        $data = $response['data'] ?? [];
        $metrics = [];
        if ($nodeId === 'N009' || $nodeId === 'N010') {
            foreach (self::listItems($data, 'metrics') as $m) {
                $m['evidence_type'] = 'first-party';
                $m['search_engine'] = $nodeId === 'N009' ? 'google' : 'bing';
                $metrics[] = $m;
            }
            foreach (['clicks', 'impressions', 'ctr', 'position'] as $field) {
                if (isset($data[$field])) {
                    $metrics[] = ['metric' => $field, 'value' => $data[$field], 'evidence_type' => 'first-party',
                        'search_engine' => $nodeId === 'N009' ? 'google' : 'bing'];
                }
            }
            return $metrics;
        }
        if ($nodeId === 'N011') {
            foreach (self::listItems($data, 'rankings') as $r) {
                $r['evidence_type'] = 'observed';
                $metrics[] = $r;
            }
            return $metrics;
        }
        if ($nodeId === 'N012') {
            foreach (self::listItems($data, 'keywords') as $k) {
                if (isset($k['search_volume'])) {
                    $metrics[] = ['metric' => 'search_volume', 'keyword' => $k['keyword'] ?? null,
                        'value' => $k['search_volume'], 'evidence_type' => 'estimated'];
                }
            }
            return $metrics;
        }
        return $metrics;
    }

    // ------------------------------------------------------------------
    // N024 — completeness
    // ------------------------------------------------------------------

    /**
     * Completeness report: {complete, missing_mandatory[],
     * missing_optional[], coverage}. complete=false whenever a mandatory
     * branch/field is missing. Coverage = completed branches / planned
     * branches, excluding branches that cleanly skipped ('skipped'
     * status): a skipped optional source is not incomplete and is not
     * counted as missing data. $branchStates: [nodeId => state].
     * $websiteMissing: the preferred website branch (N007) did not
     * complete and was not cleanly skipped.
     */
    public static function completeness(array $entities, array $branchStates, ?array $identity = null, bool $websiteMissing = false, array $plannedBranches = [], array $cleanSkipped = []): array
    {
        $present = [];
        foreach ($entities as $entity) {
            foreach ($entity['facts'] ?? [] as $fact) {
                $present[] = $entity['type'] . '.' . $fact['field'];
            }
        }
        $missingMandatory = [];
        foreach (self::REQUIRED_FIELDS as $field) {
            if (!in_array($field, $present, true)) {
                $missingMandatory[] = $field;
            }
        }
        if ($identity === null) {
            $missingMandatory[] = 'identity';
        }
        if ($websiteMissing) {
            $missingMandatory[] = 'website_crawl';
        }
        $missingOptional = [];
        foreach (self::OPTIONAL_FIELDS as $field) {
            if (!in_array($field, $present, true)) {
                $missingOptional[] = $field;
            }
        }
        $planned = $plannedBranches !== [] ? $plannedBranches : array_keys($branchStates);
        $counted = array_values(array_diff($planned, $cleanSkipped));
        $completed = 0;
        foreach ($counted as $nodeId) {
            if (($branchStates[$nodeId] ?? null) === 'COMPLETED') {
                $completed++;
            }
        }
        $coverage = $counted === [] ? 0.0 : round($completed / count($counted), 4);
        return [
            'complete' => $missingMandatory === [],
            'missing_mandatory' => array_values($missingMandatory),
            'missing_optional' => array_values($missingOptional),
            'coverage' => $coverage,
            'branches_completed' => $completed,
            'branches_planned' => count($counted),
            'branches_skipped' => count(array_intersect($planned, $cleanSkipped)),
        ];
    }

    // ------------------------------------------------------------------
    // Normalizers (shared, deterministic)
    // ------------------------------------------------------------------

    public static function normalizeDomain(string $value): string
    {
        $value = strtolower(trim($value));
        $value = preg_replace('#^https?://#', '', $value) ?? $value;
        $value = preg_replace('#^www\.#', '', $value) ?? $value;
        $value = explode('/', $value)[0];
        $value = explode('?', $value)[0];
        return trim($value);
    }

    public static function normalizeName(string $value): string
    {
        $value = strtolower(trim($value));
        $value = preg_replace('/[^a-z0-9]+/', ' ', $value) ?? $value;
        return trim((string) preg_replace('/\s+/', ' ', $value));
    }

    public static function normalizePhone(string $value): string
    {
        return preg_replace('/\D+/', '', $value) ?? '';
    }

    public static function normalizeAddress(string $value): string
    {
        return self::normalizeName($value);
    }

    public static function normalizeValue(mixed $value): string
    {
        if (is_bool($value)) {
            return $value ? 'true' : 'false';
        }
        if (is_numeric($value)) {
            return (string) $value;
        }
        return self::normalizeName((string) $value);
    }

    private static function looksLikeDomainOrUrl(string $value): bool
    {
        $value = trim($value);
        if ($value === '') {
            return false;
        }
        return (bool) preg_match('#^https?://#', $value)
            || (bool) preg_match('#^[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?(/.*)?$#i', $value);
    }
}
