<?php

namespace App\Support\Mlops;

/**
 * Data versioning — the dataset manifest lives in models.json
 * (registry key "datasets": id, file, version, records, sha256,
 * provenance, lineage). This class re-hashes the files on disk and
 * reports match / mismatch, so a changed dataset can never ship
 * silently. Run: `php artisan mlops:verify-data` or the Node mirror
 * frontend/mlops-verify-data.mjs (same hashes, same manifest).
 */
final class DataVersioning
{
    /** @return array<int, array{id: string, file: string, expected_records: int, actual_records: int|null, expected_sha256: string, actual_sha256: string|null, status: string}> */
    public static function verify(?string $dataDir = null): array
    {
        $dataDir ??= \App\Support\Paths::base('resources/data');
        $out = [];
        foreach (ModelRegistry::datasets() as $d) {
            $file = $dataDir.'/'.($d['file'] ?? '');
            $actualSha = is_file($file) ? hash_file('sha256', $file) : null;
            $actualRecords = null;
            if (is_file($file)) {
                $actualRecords = 0;
                foreach (file($file, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) ?: [] as $line) {
                    if (trim($line) !== '') $actualRecords++;
                }
            }
            $ok = $actualSha !== null
                && hash_equals((string) ($d['sha256'] ?? ''), $actualSha)
                && (int) ($d['records'] ?? -1) === (int) $actualRecords;
            $out[] = [
                'id' => (string) ($d['id'] ?? $d['file'] ?? ''),
                'file' => (string) ($d['file'] ?? ''),
                'expected_records' => (int) ($d['records'] ?? 0),
                'actual_records' => $actualRecords,
                'expected_sha256' => (string) ($d['sha256'] ?? ''),
                'actual_sha256' => $actualSha,
                'status' => $ok ? 'match' : ($actualSha === null ? 'missing' : 'mismatch'),
            ];
        }
        return $out;
    }

    public static function allMatch(array $results): bool
    {
        foreach ($results as $r) {
            if (($r['status'] ?? '') !== 'match') return false;
        }
        return $results !== [];
    }
}
