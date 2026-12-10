<?php

namespace App\Support\Acquisition\Adapters;

/**
 * Contract every acquisition connector adapter must honour (spec Sections 2,
 * 15, 23). The graph executor (sibling agent) consumes exactly this shape —
 * do not change it.
 *
 * Common adapter response:
 *   {status: 'ok'|'partial'|'failed'|'needs_key'|'skipped',
 *    source_id: string, fetched_at: ISO8601, data: object,
 *    evidence: [{fact, value, confidence}],
 *    errors: [string], quota_used: int}
 *
 * 'skipped' is an EXTENSION of the original four-status contract, required
 * by spec Section 14 (CommonCrawlAdapter returns 'skipped' when historical
 * data is not needed for the analysis). See README.md / final report.
 *
 * Normalized fact:
 *   {field, value, source_id, fetched_at, confidence 0..1}
 * Normalized entity:
 *   {type (business|website|service|product|review|keyword|competitor|
 *     social_profile), fields, facts: [fact]}
 */
interface AdapterInterface
{
    public function sourceId(): string;

    /** Run the adapter. Returns ONLY the common response shape above. */
    public function fetch(array $input): array;

    /** Env vars this adapter needs; [] when none (free / no-key sources). */
    public static function envVars(): array;
}
