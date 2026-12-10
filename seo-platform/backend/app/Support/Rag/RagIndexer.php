<?php

namespace App\Support\Rag;

/**
 * Builds (or rebuilds) the RAG index from the datasets + catalog.
 *
 *   php artisan rag:index            embed when a Gemini key is set,
 *                                    otherwise store text-only (keyword mode)
 *   php artisan rag:index --force    rebuild even if an index already exists
 *
 * Re-index is required whenever the datasets change — the index is a
 * snapshot, not a live view of the files.
 */
final class RagIndexer
{
    /**
     * @return array{records: int, embedded: int, mode: string, model: string|null, indexed_at: string, kinds: array<string,int>}
     */
    public static function index(RagStore $store, RagEmbedder $embedder, string $dataDir, array $extraFiles = []): array
    {
        $chunks = RagChunkBuilder::build($dataDir, $extraFiles);
        $texts = array_map(fn ($c) => $c['text'], $chunks);
        $vectors = $embedder->embedAll($texts);
        $rows = [];
        $embedded = 0;
        $kinds = [];
        foreach ($chunks as $i => $c) {
            $rows[] = [
                'id' => $c['id'], 'kind' => $c['kind'], 'text' => $c['text'],
                'embedding' => $vectors[$i] ?? null, 'metadata' => $c['metadata'],
            ];
            if ($vectors[$i] !== null) $embedded++;
            $kinds[$c['kind']] = ($kinds[$c['kind']] ?? 0) + 1;
        }
        $store->clear();
        $store->putMany($rows);
        $mode = $embedded > 0 ? 'ml' : 'keyword';
        $indexedAt = gmdate('c');
        $store->setMeta('embedding_model', $mode === 'ml' ? $embedder->embeddingModel() : 'none');
        $store->setMeta('indexed_at', $indexedAt);
        $store->setMeta('mode', $mode);
        $store->setMeta('records', (string) count($rows));
        $store->setMeta('embedded', (string) $embedded);
        return [
            'records' => count($rows), 'embedded' => $embedded, 'mode' => $mode,
            'model' => $mode === 'ml' ? $embedder->embeddingModel() : null,
            'indexed_at' => $indexedAt, 'kinds' => $kinds,
        ];
    }

    /** Status summary for `rag:status` and GET /api/ai-chat/status. */
    public static function status(RagStore $store, string $dataDir): array
    {
        $meta = $store->getAllMeta();
        $records = $store->count();
        $expected = 0;
        foreach ([RagChunkBuilder::generatedPath($dataDir), RagChunkBuilder::sourcePath($dataDir)] as $file) {
            if (is_file($file)) $expected += count(file($file, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES));
        }
        $expected += count(RagChunkBuilder::catalogChunks());
        return [
            'indexed' => $records > 0,
            'records' => $records,
            'expected_records' => $expected,
            'coverage' => $expected > 0 ? round($records / $expected, 3) : 0,
            'embedded' => $store->embeddedCount(),
            'mode' => $meta['mode'] ?? ($records > 0 ? 'keyword' : 'none'),
            'embedding_model' => $meta['embedding_model'] ?? null,
            'indexed_at' => $meta['indexed_at'] ?? null,
            'feedback' => $store->feedbackCounts(),
        ];
    }
}
