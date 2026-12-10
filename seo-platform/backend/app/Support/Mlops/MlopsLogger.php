<?php

namespace App\Support\Mlops;

/**
 * MLOps run / telemetry logging — one structured JSONL record per
 * LLM call, RAG retrieval, anomaly run and fine-tune export.
 *
 * Each record: timestamp, kind, model + version (from the registry),
 * input_hash (SHA-256 of the input — NEVER the raw input), retrieval
 * scores, latency_ms, tokens when known, outcome, error when any.
 *
 * Privacy: NO API keys, NO raw user data, NO full prompts, NO pasted
 * data rows are ever written here. Only hashes, counts and scores.
 * The file is local only: backend/storage/mlops/runs.jsonl.
 *
 * Log rotation: rename runs.jsonl to runs-YYYY-MM.jsonl when it passes
 * ~10 MB (or monthly) and let the logger start a fresh file. See
 * backend/MLOPS.md. Logging never throws and never breaks the caller —
 * every write is best-effort.
 */
final class MlopsLogger
{
    private static ?string $overridePath = null;

    public static function setPath(?string $path): void
    {
        self::$overridePath = $path;
    }

    public static function path(): string
    {
        if (self::$overridePath !== null) return self::$overridePath;
        return \App\Support\Paths::storage('mlops/runs.jsonl');
    }

    /** SHA-256 of the input, truncated display-safe. Raw input is never stored. */
    public static function inputHash(string $input): string
    {
        return hash('sha256', $input);
    }

    /**
     * Append one run record. $record keys: kind, model, model_version,
     * input_hash, latency_ms, outcome, error, retrieval_scores, tokens,
     * plus any extra scalar fields. Returns the record, or null on failure.
     */
    public static function log(array $record): ?array
    {
        try {
            $row = array_merge([
                'ts' => gmdate('Y-m-d\TH:i:s\Z'),
                'kind' => 'unknown',
                'model' => null,
                'model_version' => null,
                'input_hash' => null,
                'latency_ms' => null,
                'tokens' => null,
                'retrieval_scores' => null,
                'outcome' => 'unknown',
                'error' => null,
            ], $record);
            // Defence in depth: strip anything that looks like a secret or raw data.
            unset($row['api_key'], $row['key'], $row['prompt'], $row['message'], $row['raw_input'], $row['user_data']);
            $path = self::path();
            $dir = dirname($path);
            if (! is_dir($dir)) mkdir($dir, 0777, true);
            $line = json_encode($row, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
            if ($line === false) return null;
            file_put_contents($path, $line."\n", FILE_APPEND | LOCK_EX);
            return $row;
        } catch (\Throwable) {
            return null;
        }
    }

    /** Convenience: time a callable and log the result. */
    public static function timed(string $kind, string $input, callable $fn, array $extra = []): mixed
    {
        $start = microtime(true);
        $error = null;
        $result = null;
        try {
            $result = $fn();
        } catch (\Throwable $e) {
            $error = $e->getMessage();
        }
        self::log(array_merge($extra, [
            'kind' => $kind,
            'input_hash' => self::inputHash($input),
            'latency_ms' => (int) round((microtime(true) - $start) * 1000),
            'outcome' => $error !== null ? 'error' : ($result === null ? 'null' : 'ok'),
            'error' => $error,
        ]));
        if ($error !== null) throw new \RuntimeException($error);
        return $result;
    }

    /** Read all run records (for drift monitoring / status). Never throws. */
    public static function readAll(?string $path = null): array
    {
        $path ??= self::path();
        if (! is_file($path)) return [];
        $out = [];
        foreach (file($path, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) ?: [] as $line) {
            $row = json_decode($line, true);
            if (is_array($row)) $out[] = $row;
        }
        return $out;
    }
}
