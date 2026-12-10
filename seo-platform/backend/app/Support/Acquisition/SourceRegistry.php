<?php

namespace App\Support\Acquisition;

/**
 * Centralized Source Registry (spec Section 2) — loads
 * backend/resources/data/sources.json and owns quota tracking. No
 * provider-specific logic lives here: adapters read their entry, the
 * intelligence agents never hardcode provider behaviour.
 *
 * Quota honesty (see sources.json meta notes): where a provider publishes a
 * free limit it is recorded in the registry (PageSpeed 25,000/day, Search
 * Console 1,200 queries/min/project, SEC 10 req/s fair-access). Where a
 * provider bills per request with no published free daily cap (Places,
 * DataForSEO) the daily/monthly quotas are OUR OWN deployment caps sized to
 * the 300 businesses/month workload (3,000/month scale target) — they are
 * not provider promises. Cost modes (spec Section 18): FREE-FIRST /
 * BALANCED / PREMIUM are recorded in the registry meta; this class tracks
 * consumption, it does not decide the mode.
 *
 * Quota state persists to backend/storage/app/acquisition/quotas.json:
 *   {"google_places": {"daily": {"2026-11-29": 3}, "monthly": {"2026-11": 12}}}
 * Pure PHP (no Laravel facades) so it is unit-testable; pass explicit paths
 * in tests.
 */
final class SourceRegistry
{
    /** The 18 fields every registry entry must carry (spec Section 2). */
    public const FIELDS = [
        'source_id', 'source_name', 'source_type', 'provider', 'base_url',
        'authentication_type', 'supported_data_types', 'supported_regions',
        'cost_model', 'rate_limit', 'daily_quota', 'monthly_quota',
        'attribution_requirements', 'retention_policy', 'licensing_constraints',
        'reliability_score', 'enabled_status', 'priority', 'fallback_sources',
    ];

    private array $entries;

    private string $quotaPath;

    public function __construct(?string $registryPath = null, ?string $quotaPath = null)
    {
        $registryPath ??= dirname(__DIR__, 3).'/resources/data/sources.json';
        $this->quotaPath = $quotaPath ?? dirname(__DIR__, 3).'/storage/app/acquisition/quotas.json';
        $raw = @file_get_contents($registryPath);
        if ($raw === false) {
            throw new \RuntimeException("Source registry not found: {$registryPath}");
        }
        $decoded = json_decode($raw, true);
        if (! is_array($decoded) || ! isset($decoded['sources']) || ! is_array($decoded['sources'])) {
            throw new \RuntimeException("Source registry is not valid JSON with a 'sources' list: {$registryPath}");
        }
        $this->entries = $decoded['sources'];
        $this->meta = is_array($decoded['meta'] ?? null) ? $decoded['meta'] : [];
    }

    private array $meta;

    /** Registry meta (notes, fallback chains, cost modes, review registry, quality statuses, evidence types). */
    public function meta(): array
    {
        return $this->meta;
    }

    /** @return array<int, array> all entries, in priority order. */
    public function all(): array
    {
        $entries = $this->entries;
        usort($entries, fn ($a, $b) => ((int) ($a['priority'] ?? 99)) <=> ((int) ($b['priority'] ?? 99)));
        return $entries;
    }

    public function get(string $sourceId): ?array
    {
        foreach ($this->entries as $e) {
            if (($e['source_id'] ?? null) === $sourceId) return $e;
        }
        return null;
    }

    /** @return array<int, array> entries with enabled_status true, in priority order. */
    public function enabledSources(): array
    {
        return array_values(array_filter($this->all(), fn ($e) => ($e['enabled_status'] ?? false) === true));
    }

    /**
     * Validate the registry. Returns a list of error strings (empty = valid):
     * every entry has all 18 fields, source_ids are unique, fallback_sources
     * point at registered ids, quotas are non-negative ints, reliability is
     * 0..1, priority is an int.
     */
    public function validate(): array
    {
        $errors = [];
        $ids = [];
        foreach ($this->entries as $i => $e) {
            $label = $e['source_id'] ?? "entry #{$i}";
            foreach (self::FIELDS as $f) {
                if (! array_key_exists($f, $e)) $errors[] = "{$label}: missing field '{$f}'";
            }
            if (isset($e['source_id'])) {
                if (in_array($e['source_id'], $ids, true)) $errors[] = "{$label}: duplicate source_id";
                $ids[] = $e['source_id'];
            }
            foreach (['daily_quota', 'monthly_quota'] as $q) {
                if (isset($e[$q]) && (! is_int($e[$q]) || $e[$q] < 0)) $errors[] = "{$label}: '{$q}' must be a non-negative integer";
            }
            if (isset($e['reliability_score']) && (! is_numeric($e['reliability_score']) || $e['reliability_score'] < 0 || $e['reliability_score'] > 1)) {
                $errors[] = "{$label}: 'reliability_score' must be 0..1";
            }
            if (isset($e['priority']) && ! is_int($e['priority'])) $errors[] = "{$label}: 'priority' must be an integer";
            if (isset($e['supported_data_types']) && ! is_array($e['supported_data_types'])) $errors[] = "{$label}: 'supported_data_types' must be a list";
            if (isset($e['fallback_sources']) && ! is_array($e['fallback_sources'])) $errors[] = "{$label}: 'fallback_sources' must be a list";
        }
        foreach ($this->entries as $e) {
            foreach ($e['fallback_sources'] ?? [] as $fb) {
                if (! in_array($fb, $ids, true)) $errors[] = ($e['source_id'] ?? '?').": fallback_sources entry '{$fb}' is not a registered source_id";
            }
        }
        return $errors;
    }

    // ---- Quota tracking (spec Section 18: per-provider daily/monthly usage) ----

    /** Record $count consumed calls for a source (today + this month). */
    public function recordUse(string $sourceId, int $count = 1): void
    {
        if ($this->get($sourceId) === null) {
            throw new \InvalidArgumentException("Unknown source_id '{$sourceId}'");
        }
        $state = $this->readQuotaState();
        $day = gmdate('Y-m-d');
        $month = gmdate('Y-m');
        $state[$sourceId]['daily'][$day] = ($state[$sourceId]['daily'][$day] ?? 0) + $count;
        $state[$sourceId]['monthly'][$month] = ($state[$sourceId]['monthly'][$month] ?? 0) + $count;
        $this->writeQuotaState($state);
    }

    public function usedToday(string $sourceId): int
    {
        $state = $this->readQuotaState();
        return (int) ($state[$sourceId]['daily'][gmdate('Y-m-d')] ?? 0);
    }

    public function usedThisMonth(string $sourceId): int
    {
        $state = $this->readQuotaState();
        return (int) ($state[$sourceId]['monthly'][gmdate('Y-m')] ?? 0);
    }

    /**
     * @return array{daily:int,monthly:int,daily_used:int,monthly_used:int}
     * Remaining quota for a source (daily + monthly), never below 0.
     */
    public function quotaRemaining(string $sourceId): array
    {
        $entry = $this->get($sourceId);
        if ($entry === null) {
            throw new \InvalidArgumentException("Unknown source_id '{$sourceId}'");
        }
        $dailyUsed = $this->usedToday($sourceId);
        $monthlyUsed = $this->usedThisMonth($sourceId);
        return [
            'daily' => max(0, (int) $entry['daily_quota'] - $dailyUsed),
            'monthly' => max(0, (int) $entry['monthly_quota'] - $monthlyUsed),
            'daily_used' => $dailyUsed,
            'monthly_used' => $monthlyUsed,
        ];
    }

    public function isOverQuota(string $sourceId): bool
    {
        $r = $this->quotaRemaining($sourceId);
        return $r['daily'] <= 0 || $r['monthly'] <= 0;
    }

    private function readQuotaState(): array
    {
        $raw = @file_get_contents($this->quotaPath);
        if ($raw === false || $raw === '') return [];
        $decoded = json_decode($raw, true);
        return is_array($decoded) ? $decoded : [];
    }

    private function writeQuotaState(array $state): void
    {
        $dir = dirname($this->quotaPath);
        if (! is_dir($dir)) mkdir($dir, 0777, true);
        file_put_contents($this->quotaPath, json_encode($state, JSON_PRETTY_PRINT), LOCK_EX);
    }
}
