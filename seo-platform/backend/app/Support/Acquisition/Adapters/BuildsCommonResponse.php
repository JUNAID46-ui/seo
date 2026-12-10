<?php

namespace App\Support\Acquisition\Adapters;

/**
 * Shared builders for the common adapter response (see AdapterInterface).
 * No provider-specific logic lives here.
 */
trait BuildsCommonResponse
{
    protected static function nowIso(): string
    {
        return gmdate('c');
    }

    /** @return array{status:string,source_id:string,fetched_at:string,data:array,evidence:array,errors:array,quota_used:int} */
    protected static function response(string $sourceId, string $status, array $data = [], array $evidence = [], array $errors = [], int $quotaUsed = 0): array
    {
        return [
            'status' => $status,
            'source_id' => $sourceId,
            'fetched_at' => self::nowIso(),
            'data' => $data,
            'evidence' => $evidence,
            'errors' => $errors,
            'quota_used' => $quotaUsed,
        ];
    }

    /** Standard 'needs_key' response: no key, no call, no fabricated data. */
    protected static function needsKey(string $sourceId, string $envVar, string $note = ''): array
    {
        return self::response($sourceId, 'needs_key', [], [], [
            "No API key configured: set {$envVar} in backend/.env. No data was fetched and nothing was fabricated."
            .($note !== '' ? ' '.$note : ''),
        ], 0);
    }

    /** Adapter evidence entry: {fact, value, confidence}. */
    protected static function evidence(string $fact, $value, float $confidence): array
    {
        return [
            'fact' => $fact,
            'value' => is_array($value) ? json_encode($value) : (string) $value,
            'confidence' => max(0.0, min(1.0, $confidence)),
        ];
    }

    /** Normalized fact (spec Section 15): {field, value, source_id, fetched_at, confidence}. */
    protected static function fact(string $field, $value, string $sourceId, float $confidence): array
    {
        return [
            'field' => $field,
            'value' => is_array($value) ? json_encode($value) : (string) $value,
            'source_id' => $sourceId,
            'fetched_at' => self::nowIso(),
            'confidence' => max(0.0, min(1.0, $confidence)),
        ];
    }

    /** Normalized entity (spec Section 15). $type is one of the 8 entity types in AdapterInterface. */
    protected static function entity(string $type, array $fields, array $facts): array
    {
        return ['type' => $type, 'fields' => $fields, 'facts' => $facts];
    }

    /** Quality statuses (spec Section 16) — source reliability, claim confidence and data completeness stay separate measurements. */
    public const QUALITY_STATUSES = ['VERIFIED', 'PARTIALLY_VERIFIED', 'UNVERIFIED', 'CONFLICTING', 'STALE', 'REJECTED', 'NOT_AVAILABLE'];
}
