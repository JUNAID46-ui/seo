<?php

namespace App\Support\Rag;

use App\Support\Mlops\ModelRegistry;
use App\Support\Mlops\MlopsLogger;

/**
 * Retrieval for the chatbot: embed the user's message, rank the corpus
 * by cosine similarity, return the top-k above a threshold.
 *
 * Modes (always reported honestly, never upgraded in the reply):
 *   'ml'      — Gemini embeddings (gemini-embedding-2) + cosine similarity
 *   'keyword' — no embeddings available (no key, or index built without
 *               one): token-overlap / TF-IDF-style scoring. This is
 *               keyword search, NOT ML embeddings, and the reply labels it.
 *   'none'    — the index is empty (run `php artisan rag:index`) or
 *               nothing scored above the threshold.
 *
 * Feedback loop: designs the user previously applied get a small boost
 * (+0.1, documented, capped at 1.0) so retrieval prefers his taste over
 * time. The boost is visible on the item ('boosted' => true).
 *
 * The same math lives in frontend/src/lib/rag.js (cosineSimilarity,
 * keywordScore, rankCandidates) so the ranking is unit-tested in Node.
 * Keep the two in sync.
 */
final class RagRetriever
{
    public const TOP_K = 5;

    public const COSINE_THRESHOLD = 0.35;

    public const KEYWORD_THRESHOLD = 0.25;

    /** Approval boost for previously-applied designs (documented, small). */
    public const APPROVAL_BOOST = 0.1;

    private const STOPWORDS = [
        'a', 'an', 'the', 'and', 'or', 'of', 'to', 'for', 'in', 'on', 'with', 'by', 'is', 'are',
        'banao', 'banaye', 'karo', 'kar', 'do', 'please', 'mujhe', 'meri', 'mera', 'ye', 'yeh',
        'pdf', 'document', 'report', 'bhi', 'se', 'ka', 'ki', 'ke', 'ko', 'mein', 'me', 'aur',
    ];

    public static function cosine(array $a, array $b): float
    {
        $dot = 0.0; $na = 0.0; $nb = 0.0;
        $n = min(count($a), count($b));
        for ($i = 0; $i < $n; $i++) {
            $dot += $a[$i] * $b[$i];
            $na += $a[$i] * $a[$i];
            $nb += $b[$i] * $b[$i];
        }
        if ($na <= 0.0 || $nb <= 0.0) return 0.0;
        return $dot / (sqrt($na) * sqrt($nb));
    }

    /** Lowercase word tokens, stopwords removed, minimum length 2. */
    public static function tokenize(string $text): array
    {
        $text = mb_strtolower($text);
        $tokens = preg_split('/[^a-z0-9]+/u', $text, -1, PREG_SPLIT_NO_EMPTY) ?: [];
        $out = [];
        foreach ($tokens as $t) {
            if (strlen($t) < 2 || in_array($t, self::STOPWORDS, true)) continue;
            $out[$t] = true;
        }
        return array_keys($out);
    }

    /**
     * Keyword score: fraction of distinct query tokens found in the text,
     * +0.2 when the whole query appears as a phrase. 0..1.
     */
    public static function keywordScore(string $query, string $text): float
    {
        $q = self::tokenize($query);
        if ($q === []) return 0.0;
        $hay = ' '.mb_strtolower($text).' ';
        $hit = 0;
        foreach ($q as $t) {
            if (str_contains($hay, $t)) $hit++;
        }
        $score = $hit / count($q);
        if (str_contains($hay, mb_strtolower(trim($query)))) $score += 0.2;
        return min(1.0, $score);
    }

    /**
     * Keyword-only ranking over [{id, text}] candidates, for the MLOps
     * eval harness (MlopsEvaluator) — the offline RAG golden set. Uses
     * the same keywordScore + threshold as retrieve().
     */
    public static function rankCandidatesForEval(string $query, array $candidates, int $k = 5): array
    {
        $threshold = (float) ModelRegistry::threshold('rag_embeddings', 'keyword_threshold', self::KEYWORD_THRESHOLD);
        $scored = [];
        foreach ($candidates as $c) {
            $scored[] = ['id' => $c['id'], 'text' => $c['text'], 'score' => self::keywordScore($query, (string) $c['text'])];
        }
        usort($scored, fn ($a, $b) => $b['score'] <=> $a['score']);
        $items = [];
        foreach ($scored as $s) {
            if ($s['score'] < $threshold) break;
            $items[] = ['id' => $s['id'], 'score' => round($s['score'], 3), 'boosted' => false, 'text' => $s['text']];
            if (count($items) >= $k) break;
        }
        return ['mode' => 'keyword', 'items' => $items, 'threshold' => $threshold];
    }

    /**
     * @return array{mode: string, items: array<int, array{id: string, kind: string, source: string|null, license: string|null, score: float, boosted: bool, text: string}>, threshold: float, total_indexed: int}
     */
    public function retrieve(RagStore $store, RagEmbedder $embedder, string $message, int $k = self::TOP_K): array
    {
        $start = microtime(true);
        // Thresholds come from the MLOps registry (models.json); the
        // class constants stay as fallbacks when the registry is absent.
        $topK = $k;
        $cosineThreshold = (float) ModelRegistry::threshold('rag_embeddings', 'cosine_threshold', self::COSINE_THRESHOLD);
        $keywordThreshold = (float) ModelRegistry::threshold('rag_embeddings', 'keyword_threshold', self::KEYWORD_THRESHOLD);
        $approvalBoost = (float) ModelRegistry::threshold('rag_embeddings', 'approval_boost', self::APPROVAL_BOOST);
        $result = $this->retrieveInner($store, $embedder, $message, $topK, $cosineThreshold, $keywordThreshold, $approvalBoost);
        MlopsLogger::log([
            'kind' => 'rag_retrieval',
            'model' => ModelRegistry::embeddingModel(),
            'model_version' => ModelRegistry::model('rag_embeddings')['version'] ?? ModelRegistry::embeddingModel(),
            'input_hash' => MlopsLogger::inputHash($message),
            'latency_ms' => (int) round((microtime(true) - $start) * 1000),
            'retrieval_scores' => array_column($result['items'], 'score'),
            'outcome' => ($result['mode'] ?? 'none') === 'none' ? 'none' : 'ok',
        ]);
        return $result;
    }

    private function retrieveInner(RagStore $store, RagEmbedder $embedder, string $message, int $k, float $cosineThreshold, float $keywordThreshold, float $approvalBoost): array
    {
        $total = $store->count();
        if ($total === 0 || trim($message) === '') {
            return ['mode' => 'none', 'items' => [], 'threshold' => $cosineThreshold, 'total_indexed' => $total];
        }
        $rows = $store->all();
        $approved = $store->approvedDesignIds();
        $approvedSet = array_fill_keys($approved, true);

        $queryEmbedding = null;
        $hasEmbeddings = false;
        foreach ($rows as $r) {
            if ($r['embedding'] !== null) { $hasEmbeddings = true; break; }
        }
        if ($hasEmbeddings && $embedder->isConfigured()) {
            $queryEmbedding = $embedder->embedOne($message);
        }

        $scored = [];
        if ($queryEmbedding !== null) {
            foreach ($rows as $r) {
                if ($r['embedding'] === null) continue;
                $scored[] = ['row' => $r, 'score' => self::cosine($queryEmbedding, $r['embedding'])];
            }
            $mode = 'ml';
            $threshold = $cosineThreshold;
        } else {
            foreach ($rows as $r) {
                $scored[] = ['row' => $r, 'score' => self::keywordScore($message, $r['text'])];
            }
            $mode = 'keyword';
            $threshold = $keywordThreshold;
        }

        usort($scored, fn ($a, $b) => $b['score'] <=> $a['score']);
        $items = [];
        foreach ($scored as $s) {
            if ($s['score'] < $threshold) break;
            $meta = $s['row']['metadata'];
            $boosted = isset($approvedSet[$s['row']['id']]);
            $score = $boosted ? min(1.0, $s['score'] + $approvalBoost) : $s['score'];
            $items[] = [
                'id' => $s['row']['id'],
                'kind' => $s['row']['kind'],
                'source' => $meta['source'] ?? null,
                'license' => $meta['license'] ?? null,
                'score' => round($score, 3),
                'boosted' => $boosted,
                'text' => mb_substr($s['row']['text'], 0, 300),
            ];
            if (count($items) >= $k) break;
        }
        // The boost can reorder items; sort again by the final score.
        usort($items, fn ($a, $b) => $b['score'] <=> $a['score']);
        return ['mode' => $mode, 'items' => $items, 'threshold' => $threshold, 'total_indexed' => $total];
    }
}
