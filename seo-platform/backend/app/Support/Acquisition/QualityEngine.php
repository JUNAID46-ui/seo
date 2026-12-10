<?php

namespace App\Support\Acquisition;

/**
 * Data Quality Engine (spec section 16).
 *
 * Evaluates: source authority, directness, recency, consistency,
 * identity match, verification method, data completeness.
 *
 * Three measurements are kept SEPARATE and are never collapsed into
 * one number:
 *   - source_reliability: how trustworthy the source is (0..1)
 *   - claim_confidence:  how strongly this claim is supported (0..1)
 *   - data_completeness: how much of the expected data is present (0..1)
 *
 * An LLM's self-reported confidence is NOT verification: a claim that
 * carries only an llm_confidence value and no independent evidence is
 * UNVERIFIED, however high the LLM number is.
 *
 * Quality statuses: VERIFIED / PARTIALLY_VERIFIED / UNVERIFIED /
 * CONFLICTING / STALE / REJECTED / NOT_AVAILABLE.
 *
 * Conflict procedure (implemented in resolveConflict(), not just
 * documented):
 *   1. preserve both records,
 *   2. record timestamps,
 *   3. compare source authority,
 *   4. check direct evidence,
 *   5. apply the resolution policy (higher-authority direct source wins;
 *      equal authority -> escalate),
 *   6. escalate unresolved conflicts to human review.
 * Conflicts are never silently overwritten.
 *
 * Freshness (spec section 19): no universal cache duration. Per-record
 * TTLs live in FRESHNESS_TTL_SECONDS; null means the record is an
 * immutable snapshot (historical data) or is refreshed on every new
 * analysis (website content), so it is never judged stale by age alone.
 * The JS mirror is frontend/src/lib/acquisitionEngine.js.
 */
final class QualityEngine
{
    public const STATUS_VERIFIED = 'VERIFIED';
    public const STATUS_PARTIALLY_VERIFIED = 'PARTIALLY_VERIFIED';
    public const STATUS_UNVERIFIED = 'UNVERIFIED';
    public const STATUS_CONFLICTING = 'CONFLICTING';
    public const STATUS_STALE = 'STALE';
    public const STATUS_REJECTED = 'REJECTED';
    public const STATUS_NOT_AVAILABLE = 'NOT_AVAILABLE';

    public const STATUSES = [
        self::STATUS_VERIFIED,
        self::STATUS_PARTIALLY_VERIFIED,
        self::STATUS_UNVERIFIED,
        self::STATUS_CONFLICTING,
        self::STATUS_STALE,
        self::STATUS_REJECTED,
        self::STATUS_NOT_AVAILABLE,
    ];

    /** A claim needs >= 1 independent SUPPORTS at this confidence to verify (same rule as EvidenceGraph). */
    public const MIN_SUPPORT_CONFIDENCE = 0.8;

    /**
     * Default per-source authority (0..1). Configurable: the Source
     * Registry's reliability_score overrides this table whenever the
     * caller passes it in $source['reliability_score'].
     */
    public const DEFAULT_AUTHORITY = [
        'official_website' => 0.95,
        'website_crawler' => 0.9,
        'company_registry' => 0.95,
        'google_places' => 0.85,
        'search_console' => 0.95,
        'bing_webmaster' => 0.9,
        'pagespeed' => 0.9,
        'serp_research' => 0.7,
        'keyword_research' => 0.7,
        'social_discovery' => 0.7,
        'review_source' => 0.75,
        'historical_web' => 0.6,
        'identity' => 0.9,
        'unknown' => 0.5,
    ];

    /**
     * Freshness TTL in seconds per record/entity type (spec section 19).
     * null = not judged stale by age (immutable snapshot, or refreshed on
     * every new analysis).
     */
    public const FRESHNESS_TTL_SECONDS = [
        'Business' => null,          // refreshed on new analysis
        'Website' => null,           // refreshed on new analysis
        'WebsitePage' => null,       // refreshed on new analysis
        'BusinessService' => null,
        'BusinessProduct' => null,
        'BusinessDomain' => 86400,   // DNS: cache for appropriate TTL (1 day default)
        'BusinessLocation' => null,
        'SocialProfile' => 604800,   // 7 days
        'Competitor' => 2592000,     // 30 days
        'Keyword' => 604800,         // SERP observation window: 7 days
        'SearchMetric' => 2592000,   // Search Console selected date range: 30 days
        'ReviewAggregate' => 2592000,// 30 days, per source availability
        'ResearchSource' => null,
        'RawSourceRecord' => null,   // immutable snapshot with capture date
        'BusinessFact' => null,
        'Evidence' => null,
        'AcquisitionJob' => null,
    ];

    /**
     * Source reliability (0..1) from authority, directness and recency.
     * $source: ['source_id' => string, 'reliability_score' => ?float,
     * 'direct' => bool, 'retrieved_at' => ISO8601, 'source_timestamp' => ?ISO8601].
     * Directness: a first-party / official source counts fully; a
     * second-hand / aggregated source is discounted. Recency: older than
     * the record-type TTL discounts reliability (never below 0.1).
     *
     * @return array{source_reliability: float, authority: float, directness: float, recency: float}
     */
    public static function evaluateSource(array $source, ?string $recordType = null): array
    {
        $sourceId = $source['source_id'] ?? 'unknown';
        $authority = isset($source['reliability_score'])
            ? (float) $source['reliability_score']
            : (float) (self::DEFAULT_AUTHORITY[$sourceId] ?? self::DEFAULT_AUTHORITY['unknown']);
        $authority = max(0.0, min(1.0, $authority));
        $direct = !empty($source['direct']) || in_array($sourceId, ['official_website', 'website_crawler', 'search_console', 'company_registry'], true);
        $directness = $direct ? 1.0 : 0.7;
        $recency = 1.0;
        $ts = $source['source_timestamp'] ?? $source['retrieved_at'] ?? null;
        if ($ts !== null && $recordType !== null) {
            $ttl = self::FRESHNESS_TTL_SECONDS[$recordType] ?? null;
            if ($ttl !== null) {
                $age = time() - strtotime((string) $ts);
                if ($age > $ttl) {
                    $recency = max(0.1, 1.0 - (($age - $ttl) / $ttl));
                }
            }
        }
        $reliability = round(0.6 * $authority + 0.2 * $directness + 0.2 * $recency, 4);
        return [
            'source_reliability' => $reliability,
            'authority' => $authority,
            'directness' => $directness,
            'recency' => $recency,
        ];
    }

    /**
     * Claim confidence (0..1) for one fact, from its supporting evidence.
     * $links: [{relation: SUPPORTS|CONTRADICTS, confidence: float,
     * source_id: string, evidence_id: string, superseded?: bool,
     * duplicate_of?: ?string}].
     *
     * Only independent SUPPORTS at >= 0.8 count (EvidenceGraph rule).
     * An 'llm_confidence' value passed in $fact is IGNORED here: LLM
     * self-reported confidence is not verification.
     *
     * @return array{claim_confidence: float, independent_supports: int, unresolved_contradicts: array, status: string, reasons: array}
     */
    public static function evaluateClaim(array $fact, array $links): array
    {
        $superseded = [];
        $duplicates = [];
        foreach ($links as $link) {
            if (($link['relation'] ?? '') === 'SUPERSEDES' && isset($link['target_evidence_id'])) {
                $superseded[] = $link['target_evidence_id'];
            }
            if (($link['relation'] ?? '') === 'DUPLICATES' && isset($link['evidence_id'])) {
                $duplicates[] = $link['evidence_id'];
            }
        }
        $supportSources = [];
        $unresolved = [];
        $reasons = [];
        $bestSupport = 0.0;
        foreach ($links as $link) {
            $evidenceId = $link['evidence_id'] ?? null;
            if ($evidenceId !== null && in_array($evidenceId, $superseded, true)) {
                $reasons[] = "Evidence {$evidenceId} is superseded and does not count.";
                continue;
            }
            if (($link['relation'] ?? '') === 'SUPPORTS') {
                $confidence = (float) ($link['confidence'] ?? 0);
                if ($confidence >= self::MIN_SUPPORT_CONFIDENCE) {
                    if ($evidenceId !== null && in_array($evidenceId, $duplicates, true)) {
                        $reasons[] = "Evidence {$evidenceId} duplicates another support and is counted once.";
                        continue;
                    }
                    $supportSources[$link['source_id'] ?? $evidenceId] = true;
                    $bestSupport = max($bestSupport, $confidence);
                } else {
                    $reasons[] = "Evidence {$evidenceId} supports at confidence {$confidence}, below 0.8.";
                }
            } elseif (($link['relation'] ?? '') === 'CONTRADICTS') {
                $unresolved[] = $evidenceId;
            }
        }
        $independentSupports = count($supportSources);
        if (count($unresolved) > 0) {
            $status = self::STATUS_CONFLICTING;
            $reasons[] = 'Unresolved CONTRADICTS: ' . implode(', ', $unresolved) . '.';
        } elseif ($independentSupports >= 2) {
            $status = self::STATUS_VERIFIED;
        } elseif ($independentSupports === 1) {
            // One independent support at >= 0.8 verifies the claim per the
            // EvidenceGraph rule; a single support is still VERIFIED, not
            // partial -- partial is reserved for support below threshold.
            $status = self::STATUS_VERIFIED;
        } elseif ($links !== []) {
            $status = self::STATUS_PARTIALLY_VERIFIED;
            $reasons[] = 'Support exists but no independent SUPPORTS at confidence >= 0.8.';
        } else {
            $status = self::STATUS_UNVERIFIED;
            $reasons[] = 'No supporting evidence.';
        }
        if (isset($fact['llm_confidence'])) {
            $reasons[] = 'llm_confidence present in the fact was ignored: LLM self-reported confidence is not verification.';
        }
        return [
            'claim_confidence' => round($bestSupport, 4),
            'independent_supports' => $independentSupports,
            'unresolved_contradicts' => array_values($unresolved),
            'status' => $status,
            'reasons' => $reasons,
        ];
    }

    /**
     * Data completeness (0..1): fraction of expected fields present.
     * $present / $expected are field-name lists.
     *
     * @return array{data_completeness: float, present: int, expected: int, missing: array}
     */
    public static function evaluateCompleteness(array $present, array $expected): array
    {
        $missing = array_values(array_diff($expected, $present));
        $total = count($expected);
        $coverage = $total === 0 ? 1.0 : round(count($present) / $total, 4);
        return [
            'data_completeness' => $coverage,
            'present' => count($present),
            'expected' => $total,
            'missing' => $missing,
        ];
    }

    /**
     * Is a record stale? True when its age exceeds the per-type TTL
     * (spec section 19). Types with a null TTL are never stale by age.
     * $now is a unix timestamp (defaults to time()); pass it in tests.
     */
    public static function isStale(array $record, ?int $now = null): bool
    {
        $type = $record['entity_type'] ?? $record['type'] ?? null;
        $ttl = $type !== null ? (self::FRESHNESS_TTL_SECONDS[$type] ?? null) : null;
        if ($ttl === null) {
            return false;
        }
        $ts = $record['source_timestamp'] ?? $record['retrieved_at'] ?? null;
        if ($ts === null) {
            return false;
        }
        $now = $now ?? time();
        return ($now - strtotime((string) $ts)) > $ttl;
    }

    /**
     * Full quality assessment of one fact: the three separate
     * measurements plus a status. Never collapses them into one number.
     *
     * @return array{source_reliability: float, claim_confidence: float, data_completeness: float, status: string, reasons: array}
     */
    public static function assessFact(array $fact, array $links, array $source, array $presentFields, array $expectedFields, ?string $recordType = null): array
    {
        $sourceEval = self::evaluateSource($source, $recordType);
        $claimEval = self::evaluateClaim($fact, $links);
        $completeEval = self::evaluateCompleteness($presentFields, $expectedFields);
        $status = $claimEval['status'];
        // A fact with no source at all is REJECTED, whatever the numbers say.
        if (empty($fact['source_id'])) {
            $status = self::STATUS_REJECTED;
        }
        return [
            'source_reliability' => $sourceEval['source_reliability'],
            'claim_confidence' => $claimEval['claim_confidence'],
            'data_completeness' => $completeEval['data_completeness'],
            'status' => $status,
            'reasons' => array_merge($claimEval['reasons'], $completeEval['missing'] === [] ? [] : ['Missing fields: ' . implode(', ', $completeEval['missing']) . '.']),
            'components' => [
                'source' => $sourceEval,
                'claim' => $claimEval,
                'completeness' => $completeEval,
            ],
        ];
    }

    /**
     * Conflict procedure (spec section 16, steps 1-6).
     *
     * $records: at least two records for the same entity+field with
     * different values. Each: ['value', 'source_id', 'source_timestamp' |
     * 'retrieved_at', 'direct' => bool, 'reliability_score' => ?float,
     * 'record_id' => string].
     *
     * Returns:
     * ['resolution' => 'resolved'|'escalated', 'winning_record' => ?array,
     *  'winning_reason' => ?string, 'escalated' => bool,
     *  'status' => CONFLICTING when escalated else the winner's status,
     *  'preserved' => [both records, with timestamps],
     *  'human_review' => bool, 'steps' => [human-readable step log]]
     *
     * Policy (step 5): the higher-authority DIRECT source wins. Direct
     * beats indirect at equal authority; equal authority + equal
     * directness -> escalate. Nothing is overwritten: both records are
     * returned in 'preserved' either way.
     */
    public static function resolveConflict(array $records): array
    {
        $steps = [];
        $steps[] = 'Step 1: both conflicting records preserved; neither overwritten.';
        $preserved = [];
        foreach ($records as $r) {
            $preserved[] = array_merge($r, [
                'preserved_at' => gmdate('Y-m-d\TH:i:s\Z'),
                'conflict_timestamp' => $r['source_timestamp'] ?? $r['retrieved_at'] ?? null,
            ]);
        }
        $steps[] = 'Step 2: timestamps recorded for each record.';
        $scored = [];
        foreach ($preserved as $r) {
            $eval = self::evaluateSource($r);
            $scored[] = ['record' => $r, 'authority' => $eval['authority'], 'direct' => !empty($r['direct'])];
        }
        $steps[] = 'Step 3: source authority compared (' . implode(', ', array_map(
            static fn (array $s): string => ($s['record']['source_id'] ?? '?') . '=' . $s['authority'],
            $scored
        )) . ').';
        $directCount = count(array_filter($scored, static fn (array $s): bool => $s['direct']));
        $steps[] = "Step 4: direct evidence checked ({$directCount} of " . count($scored) . ' record(s) are direct).';
        usort($scored, static function (array $a, array $b): int {
            if ($a['authority'] !== $b['authority']) {
                return $b['authority'] <=> $a['authority'];
            }
            if ($a['direct'] !== $b['direct']) {
                return $b['direct'] <=> $a['direct'];
            }
            return 0;
        });
        $top = $scored[0];
        $second = $scored[1] ?? null;
        $tie = $second !== null && $top['authority'] === $second['authority'] && $top['direct'] === $second['direct'];
        if ($tie) {
            $steps[] = 'Step 5: equal authority and equal directness -- no winner under the resolution policy.';
            $steps[] = 'Step 6: escalated to human review; both records kept as CONFLICTING.';
            return [
                'resolution' => 'escalated',
                'winning_record' => null,
                'winning_reason' => null,
                'escalated' => true,
                'status' => self::STATUS_CONFLICTING,
                'preserved' => $preserved,
                'human_review' => true,
                'steps' => $steps,
            ];
        }
        $reason = "Higher-authority " . ($top['direct'] ? 'direct' : 'indirect') . " source wins: "
            . ($top['record']['source_id'] ?? '?') . ' (authority ' . $top['authority'] . ').';
        $steps[] = 'Step 5: resolution policy applied -- ' . $reason;
        $steps[] = 'Step 6: no escalation needed; the losing record is preserved, not deleted.';
        return [
            'resolution' => 'resolved',
            'winning_record' => $top['record'],
            'winning_reason' => $reason,
            'escalated' => false,
            'status' => self::STATUS_VERIFIED,
            'preserved' => $preserved,
            'human_review' => false,
            'steps' => $steps,
        ];
    }
}
