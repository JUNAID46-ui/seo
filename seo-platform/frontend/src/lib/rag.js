// RAG retrieval math — the frontend mirror of backend/app/Support/Rag/RagRetriever.php.
// Cosine similarity, keyword scoring and the approval boost live here so
// the ranking is unit-tested in Node (frontend/test-aichat.mjs).
// Keep the two in sync: same thresholds, same stopwords, same +0.1 boost.
// Thresholds come from the MLOps registry (frontend/src/data/registry.js,
// synced copy of backend/resources/data/models.json); the constants below
// are the fallbacks when the registry is absent — test-mlops.mjs fails if
// they drift from the registry.
import { registryThreshold, logMlopsRunSync, registryModelName } from './mlops.js';

export const RAG_TOP_K = 5;
export const RAG_COSINE_THRESHOLD = 0.35;
export const RAG_KEYWORD_THRESHOLD = 0.25;
export const RAG_APPROVAL_BOOST = 0.1;

const STOPWORDS = new Set([
  'a', 'an', 'the', 'and', 'or', 'of', 'to', 'for', 'in', 'on', 'with', 'by', 'is', 'are',
  'banao', 'banaye', 'karo', 'kar', 'do', 'please', 'mujhe', 'meri', 'mera', 'ye', 'yeh',
  'pdf', 'document', 'report', 'bhi', 'se', 'ka', 'ki', 'ke', 'ko', 'mein', 'me', 'aur',
]);

export function cosineSimilarity(a, b) {
  let dot = 0, na = 0, nb = 0;
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i++) {
    dot += a[i] * b[i];
    na += a[i] * a[i];
    nb += b[i] * b[i];
  }
  if (na <= 0 || nb <= 0) return 0;
  return dot / (Math.sqrt(na) * Math.sqrt(nb));
}

export function tokenize(text) {
  const tokens = String(text || '').toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
  return [...new Set(tokens.filter((t) => t.length >= 2 && !STOPWORDS.has(t)))];
}

/** Keyword score: fraction of distinct query tokens found in the text, +0.2 for a phrase hit. 0..1. */
export function keywordScore(query, text) {
  const q = tokenize(query);
  if (!q.length) return 0;
  const hay = ` ${String(text || '').toLowerCase()} `;
  let hit = 0;
  for (const t of q) if (hay.includes(t)) hit++;
  let score = hit / q.length;
  if (hay.includes(String(query || '').toLowerCase().trim())) score += 0.2;
  return Math.min(1, score);
}

/**
 * Rank candidates for a query. Each candidate: {id, text, embedding?}.
 * With a query embedding + embedded candidates → cosine ('ml');
 * otherwise keyword scoring ('keyword'). Items below the threshold are
 * dropped; previously-approved ids get +0.1 (capped at 1, flagged).
 */
export function rankCandidates(query, candidates, { queryEmbedding = null, approvedIds = [], k = RAG_TOP_K } = {}) {
  const start = (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
  const approved = new Set(approvedIds);
  const useMl = Array.isArray(queryEmbedding) && candidates.some((c) => Array.isArray(c.embedding));
  const threshold = useMl
    ? registryThreshold('rag_embeddings', 'cosine_threshold', RAG_COSINE_THRESHOLD)
    : registryThreshold('rag_embeddings', 'keyword_threshold', RAG_KEYWORD_THRESHOLD);
  const approvalBoost = registryThreshold('rag_embeddings', 'approval_boost', RAG_APPROVAL_BOOST);
  const scored = candidates.map((c) => ({
    ...c,
    score: useMl && Array.isArray(c.embedding) ? cosineSimilarity(queryEmbedding, c.embedding) : keywordScore(query, c.text),
  }));
  scored.sort((a, b) => b.score - a.score);
  const items = [];
  for (const s of scored) {
    if (s.score < threshold) break;
    const boosted = approved.has(s.id);
    const score = boosted ? Math.min(1, s.score + approvalBoost) : s.score;
    items.push({ ...s, score: Math.round(score * 1000) / 1000, boosted });
    if (items.length >= k) break;
  }
  items.sort((a, b) => b.score - a.score);
  const result = { mode: useMl ? 'ml' : 'keyword', items, threshold };
  // MLOps telemetry: one record per retrieval (input hash only, no query text).
  logMlopsRunSync({
    kind: 'rag_retrieval', input: query,
    model: registryModelName('rag_embeddings', 'gemini-embedding-2'),
    model_version: 'gemini-embedding-2 (Gemini)',
    latency_ms: Math.round(((typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now()) - start),
    retrieval_scores: items.map((i) => i.score), outcome: items.length ? 'ok' : 'none',
  });
  return result;
}

/** Plain-language label for a retrieval mode — keyword search is never called ML. */
export function retrievalLabel(mode) {
  if (mode === 'ml') return 'ML embeddings';
  if (mode === 'keyword') return 'keyword search, not ML embeddings';
  return 'no retrieval';
}

/** One-line citation for a retrieved item (id + score + provenance). */
export function formatCitation(item) {
  const prov = [item.source, item.license ? `license ${item.license}` : null].filter(Boolean).join(', ');
  return `${item.id} (score ${item.score}${item.boosted ? ', approved before' : ''}${prov ? ` — ${prov}` : ''})`;
}
