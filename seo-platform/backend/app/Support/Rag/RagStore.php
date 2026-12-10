<?php

namespace App\Support\Rag;

use PDO;
use Throwable;

/**
 * Local SQLite vector store for RAG — zero new services.
 *
 * One file (default storage/app/rag/vectors.sqlite) holds three tables:
 *   vectors  — id, kind, text, embedding (JSON floats or NULL), metadata JSON
 *   meta     — key/value (embedding model, indexed_at, mode, counts)
 *   feedback — every Apply/approval the user makes (see RagRetriever's
 *              approval boost) and every approved chat interaction, which
 *              is the raw material for the fine-tuning export.
 *
 * Honest limit: cosine similarity is computed in PHP over all rows, which
 * is fine at the 10k-record scale of this corpus. If the corpus grows
 * much larger, move to Chroma / Qdrant / pgvector — the retriever's
 * interface (retrieve() returning ranked items) stays the same.
 *
 * No personal data leaves the machine: the file lives in storage/ and is
 * never uploaded anywhere.
 */
final class RagStore
{
    private PDO $pdo;

    public function __construct(string $path)
    {
        $dir = dirname($path);
        if (! is_dir($dir)) mkdir($dir, 0777, true);
        $this->pdo = new PDO('sqlite:'.$path, null, null, [
            PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
            PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
        ]);
        $this->init();
    }

    private function init(): void
    {
        $this->pdo->exec('CREATE TABLE IF NOT EXISTS vectors (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL,
            embedding TEXT NULL, metadata TEXT NOT NULL DEFAULT \'{}\',
            updated_at TEXT NOT NULL
        )');
        $this->pdo->exec('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)');
        $this->pdo->exec('CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
            ref TEXT NOT NULL DEFAULT \'\', meta TEXT NOT NULL DEFAULT \'{}\',
            created_at TEXT NOT NULL
        )');
        $this->pdo->exec('CREATE INDEX IF NOT EXISTS idx_vectors_kind ON vectors(kind)');
        $this->pdo->exec('CREATE INDEX IF NOT EXISTS idx_feedback_kind ON feedback(kind)');
    }

    public function put(string $id, string $kind, string $text, ?array $embedding, array $metadata = []): void
    {
        $stmt = $this->pdo->prepare('INSERT OR REPLACE INTO vectors (id, kind, text, embedding, metadata, updated_at) VALUES (?, ?, ?, ?, ?, ?)');
        $stmt->execute([$id, $kind, $text, $embedding === null ? null : json_encode($embedding), json_encode($metadata), gmdate('c')]);
    }

    /** Insert many rows in one transaction. Each row: id, kind, text, embedding (?array|null), metadata. */
    public function putMany(array $rows): void
    {
        $this->pdo->beginTransaction();
        try {
            foreach ($rows as $r) {
                $this->put($r['id'], $r['kind'], $r['text'], $r['embedding'] ?? null, $r['metadata'] ?? []);
            }
            $this->pdo->commit();
        } catch (Throwable $e) {
            $this->pdo->rollBack();
            throw $e;
        }
    }

    /** All rows, embeddings decoded to float arrays (or null when not embedded). */
    public function all(?string $kind = null): array
    {
        $sql = 'SELECT id, kind, text, embedding, metadata FROM vectors';
        $params = [];
        if ($kind !== null) { $sql .= ' WHERE kind = ?'; $params[] = $kind; }
        $stmt = $this->pdo->prepare($sql);
        $stmt->execute($params);
        $out = [];
        foreach ($stmt->fetchAll() as $row) {
            $row['embedding'] = $row['embedding'] === null ? null : array_map('floatval', (array) json_decode($row['embedding'], true));
            $row['metadata'] = json_decode($row['metadata'] ?: '{}', true) ?: [];
            $out[] = $row;
        }
        return $out;
    }

    public function count(?string $kind = null): int
    {
        if ($kind === null) return (int) $this->pdo->query('SELECT COUNT(*) FROM vectors')->fetchColumn();
        $stmt = $this->pdo->prepare('SELECT COUNT(*) FROM vectors WHERE kind = ?');
        $stmt->execute([$kind]);
        return (int) $stmt->fetchColumn();
    }

    public function embeddedCount(): int
    {
        return (int) $this->pdo->query('SELECT COUNT(*) FROM vectors WHERE embedding IS NOT NULL')->fetchColumn();
    }

    public function clear(): void
    {
        $this->pdo->exec('DELETE FROM vectors');
    }

    public function setMeta(string $key, string $value): void
    {
        $stmt = $this->pdo->prepare('INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)');
        $stmt->execute([$key, $value]);
    }

    public function getMeta(string $key, ?string $default = null): ?string
    {
        $stmt = $this->pdo->prepare('SELECT value FROM meta WHERE key = ?');
        $stmt->execute([$key]);
        $v = $stmt->fetchColumn();
        return $v === false ? $default : (string) $v;
    }

    public function getAllMeta(): array
    {
        $out = [];
        foreach ($this->pdo->query('SELECT key, value FROM meta')->fetchAll() as $row) $out[$row['key']] = $row['value'];
        return $out;
    }

    // ---- Feedback loop (approvals / applied interactions) ----

    /** Record one approval. $kind: 'design_applied' | 'chat_apply' | 'recommendation_applied'. Returns the row id. */
    public function recordFeedback(string $kind, string $ref, array $meta = []): int
    {
        $stmt = $this->pdo->prepare('INSERT INTO feedback (kind, ref, meta, created_at) VALUES (?, ?, ?, ?)');
        $stmt->execute([$kind, $ref, json_encode($meta), gmdate('c')]);
        return (int) $this->pdo->lastInsertId();
    }

    /** Counts per feedback kind, e.g. ['design_applied' => 3, 'chat_apply' => 12]. */
    public function feedbackCounts(): array
    {
        $out = [];
        foreach ($this->pdo->query('SELECT kind, COUNT(*) c FROM feedback GROUP BY kind')->fetchAll() as $row) $out[$row['kind']] = (int) $row['c'];
        return $out;
    }

    /** Design ids the user has applied before (for the retrieval boost). */
    public function approvedDesignIds(): array
    {
        $stmt = $this->pdo->query("SELECT DISTINCT ref FROM feedback WHERE kind = 'design_applied' AND ref <> ''");
        return array_values(array_map(fn ($r) => $r['ref'], $stmt->fetchAll()));
    }

    /** Approved chat interactions (kind 'chat_apply'), oldest first — the fine-tuning export reads these. */
    public function feedbackRows(?string $kind = null, int $limit = 5000): array
    {
        $sql = 'SELECT id, kind, ref, meta, created_at FROM feedback';
        $params = [];
        if ($kind !== null) { $sql .= ' WHERE kind = ?'; $params[] = $kind; }
        $sql .= ' ORDER BY id ASC LIMIT ?';
        $params[] = $limit;
        $stmt = $this->pdo->prepare($sql);
        $stmt->execute($params);
        $out = [];
        foreach ($stmt->fetchAll() as $row) {
            $row['meta'] = json_decode($row['meta'] ?: '{}', true) ?: [];
            $out[] = $row;
        }
        return $out;
    }
}
