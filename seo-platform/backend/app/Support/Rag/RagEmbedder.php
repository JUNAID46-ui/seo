<?php

namespace App\Support\Rag;

use App\Support\Mlops\ModelRegistry;
use App\Support\Pipeline\LlmAdapter;

/**
 * Embeds texts with Gemini gemini-embedding-2 (free tier), in batches.
 * When no key is configured (or the provider is not Gemini), embedding
 * is unavailable and the indexer stores chunks without vectors — the
 * retriever then uses keyword search and labels it as such.
 */
final class RagEmbedder
{
    private LlmAdapter $llm;

    public function __construct(?LlmAdapter $llm = null)
    {
        $this->llm = $llm ?? new LlmAdapter();
    }

    public function isConfigured(): bool
    {
        return $this->llm->isConfigured() && $this->llm->providerLabel() === 'Gemini';
    }

    public function embeddingModel(): string
    {
        // Registry first (RAG_EMBEDDING_MODEL env wins inside the registry
        // lookup); the LlmAdapter constant is the fallback only.
        return ModelRegistry::embeddingModel(LlmAdapter::EMBEDDING_MODEL);
    }

    /**
     * Embed one text. Returns the float vector, or null when embedding is
     * unavailable or the call fails.
     */
    public function embedOne(string $text): ?array
    {
        $out = $this->embedAll([$text]);
        return $out[0] ?? null;
    }

    /**
     * Embed many texts, in batches of $batchSize. Returns a list aligned
     * with $texts; entries are float arrays, or null where that batch
     * failed (the caller stores those rows without an embedding).
     * Never throws.
     */
    public function embedAll(array $texts, int $batchSize = 100): array
    {
        $texts = array_values($texts);
        $out = array_fill(0, count($texts), null);
        if ($texts === [] || ! $this->isConfigured()) return $out;
        foreach (array_chunk($texts, $batchSize, true) as $batch) {
            $vectors = $this->llm->embedTexts(array_values($batch));
            if ($vectors === null) continue; // whole batch failed — leave nulls
            $i = 0;
            foreach ($batch as $origIndex => $t) {
                $out[$origIndex] = $vectors[$i] ?? null;
                $i++;
            }
        }
        return $out;
    }
}
