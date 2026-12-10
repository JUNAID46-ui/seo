<?php

namespace App\Support\Acquisition;

/**
 * Data Freshness Engine — acquisition spec Section 19.
 *
 * Per-data-type freshness policy. There is NO universal cache duration:
 * what "fresh" means depends on the data type, and the policy table below
 * is the single source of truth for it (configurable via constructor
 * overrides — pass ['serp' => ['window_days' => 14]] to change one type
 * without touching the others).
 *
 * Policies (defaults):
 *  - website_content:      refresh on EVERY new analysis (window 0).
 *  - technical_seo:        measure live during the current audit (window 0).
 *  - dns:                  cache for the record's TTL (context ttl_seconds,
 *                          default 3600s).
 *  - company_registration: refresh per jurisdiction/use case (default 90 days).
 *  - serp:                 defined observation window (default 7 days).
 *  - search_console:       selected date range — data is only as fresh as
 *                          the range end (context range_end, unix ts);
 *                          fresh while the range end is within the window
 *                          (default 7 days).
 *  - historical:           immutable snapshot with capture date — NEVER
 *                          refreshed and NEVER presented as current.
 *  - review_aggregates:    refresh per source availability/permitted use
 *                          (default 30 days).
 *
 * Stale data is MARKED clearly (markStale adds stale:true + the policy),
 * never silently served as fresh. Unknown data types and missing
 * retrieved_at timestamps report status 'unknown' — also never fresh.
 */
final class FreshnessEngine
{
    /**
     * kind: always   = always stale on a new analysis (window_days 0)
     *       ttl      = fresh while age <= context ttl_seconds (default 3600)
     *       window   = fresh while age <= window_days
     *       range    = fresh while (now - range_end) <= window_days
     *       immutable = historical snapshot; never fresh-as-current
     */
    public const POLICIES = [
        'website_content' => [
            'kind' => 'always',
            'window_days' => 0,
            'policy' => 'Refresh on every new analysis — website content is never served from cache.',
        ],
        'technical_seo' => [
            'kind' => 'always',
            'window_days' => 0,
            'policy' => 'Measure live during the current audit — technical SEO is never served from cache.',
        ],
        'dns' => [
            'kind' => 'ttl',
            'window_days' => null,
            'policy' => 'Cache for the DNS record TTL (context ttl_seconds, default 3600s).',
        ],
        'company_registration' => [
            'kind' => 'window',
            'window_days' => 90,
            'policy' => 'Refresh per jurisdiction/use case; default 90 days.',
        ],
        'serp' => [
            'kind' => 'window',
            'window_days' => 7,
            'policy' => 'Defined observation window; default 7 days.',
        ],
        'search_console' => [
            'kind' => 'range',
            'window_days' => 7,
            'policy' => 'Selected date range — data is only as fresh as the range end (context range_end); default 7 days from range end.',
        ],
        'historical' => [
            'kind' => 'immutable',
            'window_days' => null,
            'policy' => 'Immutable snapshot with capture date — never refreshed, never presented as current.',
        ],
        'review_aggregates' => [
            'kind' => 'window',
            'window_days' => 30,
            'policy' => 'Refresh per source availability/permitted use; default 30 days.',
        ],
    ];

    public const DEFAULT_DNS_TTL_SECONDS = 3600;

    /** @var array<string,array> data_type => policy (defaults + overrides) */
    private array $policies;
    /** @var callable():int */
    private $nowFn;

    /** @param array $policyOverrides e.g. ['serp' => ['window_days' => 14]] */
    public function __construct(array $policyOverrides = [], ?callable $now = null)
    {
        $this->policies = self::POLICIES;
        foreach ($policyOverrides as $type => $override) {
            if (isset($this->policies[$type]) && is_array($override)) {
                $this->policies[$type] = array_merge($this->policies[$type], $override);
            } elseif (is_array($override)) {
                $this->policies[$type] = $override;
            }
        }
        $this->nowFn = $now ?? function (): int { return time(); };
    }

    public function now(): int
    {
        return ($this->nowFn)();
    }

    /** @return array<string,array> the effective policy table */
    public function policies(): array
    {
        return $this->policies;
    }

    public function policyFor(string $dataType): ?array
    {
        return $this->policies[$dataType] ?? null;
    }

    /**
     * Is data of this type, retrieved at $retrievedAt (unix ts), still fresh?
     * $context: ttl_seconds (dns), range_end (search_console, unix ts),
     *   captured_at (historical, unix ts), window_days (override per call).
     * Unknown type or missing timestamp => false (never assumed fresh).
     */
    public function isFresh(string $dataType, ?int $retrievedAt, array $context = []): bool
    {
        return $this->staleness($dataType, $retrievedAt, $context)['status'] === 'fresh';
    }

    /**
     * @return array{status:string,age_days:?float,policy:string,data_type:string,effective_at:?int}
     *   status: fresh | stale | unknown | historical
     *   age_days: age of the effective timestamp in days (null when unknown)
     *   effective_at: the timestamp freshness is judged from (range_end for
     *     Search Console, captured_at for historical, else retrieved_at)
     */
    public function staleness(string $dataType, ?int $retrievedAt, array $context = []): array
    {
        $policy = $this->policyFor($dataType);
        if ($policy === null) {
            return [
                'status' => 'unknown',
                'age_days' => null,
                'policy' => "No freshness policy defined for data type '{$dataType}'.",
                'data_type' => $dataType,
                'effective_at' => $retrievedAt,
            ];
        }
        if ($retrievedAt === null && ($policy['kind'] ?? '') !== 'immutable') {
            return [
                'status' => 'unknown',
                'age_days' => null,
                'policy' => (string) $policy['policy'],
                'data_type' => $dataType,
                'effective_at' => null,
            ];
        }

        $now = $this->now();
        $kind = (string) ($policy['kind'] ?? 'window');
        $windowDays = $context['window_days'] ?? $policy['window_days'] ?? null;

        if ($kind === 'immutable') {
            // Historical data is a snapshot: it has a capture date and is
            // never "fresh as current" — and never refreshed either.
            $capturedAt = $context['captured_at'] ?? $retrievedAt;
            return [
                'status' => 'historical',
                'age_days' => $capturedAt !== null ? round(($now - (int) $capturedAt) / 86400, 4) : null,
                'policy' => (string) $policy['policy'],
                'data_type' => $dataType,
                'effective_at' => $capturedAt !== null ? (int) $capturedAt : null,
            ];
        }

        if ($kind === 'always') {
            // Website content / technical SEO: always stale on a new analysis.
            return [
                'status' => 'stale',
                'age_days' => round(($now - (int) $retrievedAt) / 86400, 4),
                'policy' => (string) $policy['policy'],
                'data_type' => $dataType,
                'effective_at' => (int) $retrievedAt,
            ];
        }

        if ($kind === 'ttl') {
            $ttl = (int) ($context['ttl_seconds'] ?? self::DEFAULT_DNS_TTL_SECONDS);
            $ageSeconds = $now - (int) $retrievedAt;
            return [
                'status' => $ageSeconds <= $ttl ? 'fresh' : 'stale',
                'age_days' => round($ageSeconds / 86400, 4),
                'policy' => (string) $policy['policy'],
                'data_type' => $dataType,
                'effective_at' => (int) $retrievedAt,
            ];
        }

        if ($kind === 'range') {
            // Search Console: freshness is judged from the range END, not
            // from when the query ran — data is only as fresh as the range.
            $effectiveAt = isset($context['range_end']) ? (int) $context['range_end'] : (int) $retrievedAt;
            $ageSeconds = $now - $effectiveAt;
            $windowSeconds = ((float) ($windowDays ?? 7)) * 86400;
            return [
                'status' => $ageSeconds <= $windowSeconds ? 'fresh' : 'stale',
                'age_days' => round($ageSeconds / 86400, 4),
                'policy' => (string) $policy['policy'],
                'data_type' => $dataType,
                'effective_at' => $effectiveAt,
            ];
        }

        // window (default kind)
        $ageSeconds = $now - (int) $retrievedAt;
        $windowSeconds = ((float) ($windowDays ?? 0)) * 86400;
        return [
            'status' => $ageSeconds <= $windowSeconds ? 'fresh' : 'stale',
            'age_days' => round($ageSeconds / 86400, 4),
            'policy' => (string) $policy['policy'],
            'data_type' => $dataType,
            'effective_at' => (int) $retrievedAt,
        ];
    }

    /**
     * Mark stale facts clearly. Every fact with a data_type gets a
     * 'freshness' block (status / age_days / policy) and a 'stale' flag:
     *   stale facts      -> stale: true
     *   fresh facts      -> stale: false
     *   historical facts -> stale: false, freshness.status 'historical'
     *                       (a snapshot is not stale — it is explicitly
     *                       not-current, and must never be read as fresh)
     *   unknown facts    -> stale: null (cannot be judged; never assumed fresh)
     * Facts without a data_type are returned untouched. The original fact
     * fields are preserved; nothing is overwritten or dropped.
     *
     * @param array<int,array> $facts each with data_type, retrieved_at, optional freshness context
     * @return array<int,array>
     */
    public function markStale(array $facts): array
    {
        $out = [];
        foreach ($facts as $fact) {
            if (!is_array($fact) || !isset($fact['data_type'])) {
                $out[] = $fact;
                continue;
            }
            $context = $fact['freshness_context'] ?? [];
            $info = $this->staleness((string) $fact['data_type'], isset($fact['retrieved_at']) ? (int) $fact['retrieved_at'] : null, $context);
            $fact['freshness'] = $info;
            $fact['stale'] = $info['status'] === 'stale' ? true : ($info['status'] === 'unknown' ? null : false);
            $out[] = $fact;
        }
        return $out;
    }
}
