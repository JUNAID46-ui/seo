<?php

namespace App\Support\Mlops;

/**
 * MLOps model registry — reads backend/resources/data/models.json, the
 * single source of truth for every model, threshold and dataset.
 *
 * Code that used to hardcode a model name or threshold should call here
 * first and fall back to its old constant when the registry file is
 * missing or unreadable, so behaviour never changes silently. The
 * registry is data, not code: changing a threshold here is a config
 * change and must pass the eval harness + CI gates (see backend/MLOPS.md).
 *
 * No model is trained here. Fine-tuning is pipeline-ready only — the
 * registry says so explicitly (model id fine_tuning_pipeline).
 */
final class ModelRegistry
{
    private static ?array $cache = null;

    private static ?string $overridePath = null;

    /** Tests / scripts may point the registry at another file. */
    public static function setPath(?string $path): void
    {
        self::$overridePath = $path;
        self::$cache = null;
    }

    public static function path(): string
    {
        if (self::$overridePath !== null) return self::$overridePath;
        return \App\Support\Paths::base('resources/data/models.json');
    }

    /** Whole registry as an array, or [] when the file is missing/invalid. Never throws. */
    public static function all(): array
    {
        if (self::$cache !== null) return self::$cache;
        $raw = @file_get_contents(self::path());
        if (! is_string($raw) || $raw === '') { self::$cache = []; return self::$cache; }
        $decoded = json_decode($raw, true);
        self::$cache = is_array($decoded) ? $decoded : [];
        return self::$cache;
    }

    public static function model(string $id): ?array
    {
        foreach (self::all()['models'] ?? [] as $m) {
            if (($m['id'] ?? null) === $id) return $m;
        }
        return null;
    }

    public static function modelName(string $id, string $fallback): string
    {
        return (string) (self::model($id)['name'] ?? $fallback);
    }

    public static function status(string $id): ?string
    {
        return self::model($id)['status'] ?? null;
    }

    /** A threshold from a model's thresholds map, or $fallback. */
    public static function threshold(string $modelId, string $key, $default)
    {
        $t = self::model($modelId)['thresholds'] ?? [];
        return $t[$key] ?? $default;
    }

    public static function chatModel(string $fallback = 'gemini-3.6-flash'): string
    {
        $env = getenv('AI_API_MODEL');
        if (is_string($env) && trim($env) !== '') return trim($env);
        return self::modelName('chat_llm', $fallback);
    }

    public static function embeddingModel(string $fallback = 'gemini-embedding-2'): string
    {
        $env = getenv('RAG_EMBEDDING_MODEL');
        if (is_string($env) && trim($env) !== '') return trim($env);
        return self::modelName('rag_embeddings', $fallback);
    }

    public static function datasets(): array
    {
        return self::all()['datasets'] ?? [];
    }

    public static function dataset(string $id): ?array
    {
        foreach (self::datasets() as $d) {
            if (($d['id'] ?? null) === $id) return $d;
        }
        return null;
    }

    public static function evalBaselines(): array
    {
        return self::all()['eval_baselines'] ?? [];
    }

    public static function driftBands(): array
    {
        return self::all()['drift_bands'] ?? [];
    }

    /** Registry version (for the status endpoint / drift report). */
    public static function version(): string
    {
        return (string) (self::all()['version'] ?? 'unknown');
    }
}
