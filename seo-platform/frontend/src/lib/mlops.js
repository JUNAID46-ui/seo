// MLOps shared logger + registry access for the frontend (and Node).
// The registry's single source of truth is
// backend/resources/data/models.json; frontend/src/data/registry.js is a
// GENERATED SYNCED COPY (test-mlops.mjs fails if the two differ — update
// the backend file, regenerate this copy, never edit the copy alone).
import { REGISTRY } from '../data/registry.js';

export { REGISTRY };

export function modelEntry(id) {
  return (REGISTRY.models || []).find((m) => m.id === id) || null;
}

export function registryThreshold(modelId, key, fallback) {
  const t = modelEntry(modelId)?.thresholds || {};
  return t[key] ?? fallback;
}

export function registryModelName(id, fallback) {
  return modelEntry(id)?.name || fallback;
}

/** SHA-256 hex of a string. Uses crypto.subtle in the browser, node:crypto in Node. */
export async function sha256Hex(text) {
  if (typeof globalThis.crypto?.subtle?.digest === 'function') {
    const buf = await globalThis.crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
    return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('');
  }
  const { createHash } = await import('node:crypto');
  return createHash('sha256').update(text, 'utf8').digest('hex');
}

// ---------------------------------------------------------------------------
// Run / telemetry logging — one structured JSONL record per LLM call, RAG
// retrieval, anomaly run and fine-tune export. Same shape as the PHP
// MlopsLogger (backend/app/Support/Mlops/MlopsLogger.php).
// Privacy: only a SHA-256 hash of the input is stored — never raw user
// data, prompts, or keys. In the browser records are buffered in memory
// and persisted to localStorage (key 'paperform.mlops.runs', capped at
// 500 records); the backend is the durable store — see flushMlopsRuns,
// which POSTs the buffer to the API run log when available. In Node the
// eval/drift scripts write backend/storage/mlops/runs.jsonl directly.
// Logging never throws and never changes the caller's behaviour.
// ---------------------------------------------------------------------------
const BUFFER_KEY = 'paperform.mlops.runs';
const BUFFER_MAX = 500;
let buffer = [];

export function mlopsBuffer() {
  return [...buffer];
}

export function clearMlopsBuffer() {
  buffer = [];
  try { globalThis.localStorage?.removeItem(BUFFER_KEY); } catch { /* storage unavailable */ }
}

export function logMlopsRun(record) {
  try {
    const row = {
      ts: new Date().toISOString(),
      kind: 'unknown',
      model: null,
      model_version: null,
      input_hash: null,
      latency_ms: null,
      tokens: null,
      retrieval_scores: null,
      outcome: 'unknown',
      error: null,
      ...record,
    };
    // Defence in depth: strip anything that looks like a secret or raw data.
    delete row.api_key; delete row.key; delete row.prompt; delete row.message;
    delete row.raw_input; delete row.user_data;
    buffer.push(row);
    if (buffer.length > BUFFER_MAX) buffer = buffer.slice(-BUFFER_MAX);
    try {
      const stored = JSON.parse(globalThis.localStorage?.getItem(BUFFER_KEY) || '[]');
      stored.push(row);
      globalThis.localStorage?.setItem(BUFFER_KEY, JSON.stringify(stored.slice(-BUFFER_MAX)));
    } catch { /* storage unavailable (Node / private mode) */ }
    return row;
  } catch {
    return null;
  }
}

/** Input hash for a run record — async (subtle crypto); use the sync fallback below in hot paths. */
export async function logMlopsRunHashed({ kind, model, modelVersion, input, latencyMs, outcome, error = null, retrievalScores = null, tokens = null, ...extra }) {
  const inputHash = await sha256Hex(String(input ?? ''));
  return logMlopsRun({ kind, model, model_version: modelVersion, input_hash: inputHash, latency_ms: latencyMs, outcome, error, retrieval_scores: retrievalScores, tokens, ...extra });
}

/** Sync, non-cryptographic hash used only when async hashing is impractical (Node tests use sha256Hex instead). */
export function inputHashSync(input) {
  let h1 = 0xdeadbeef, h2 = 0x41c6ce57;
  const s = String(input ?? '');
  for (let i = 0; i < s.length; i++) {
    const ch = s.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return `fnv-${(h2 >>> 0).toString(16)}${(h1 >>> 0).toString(16)}`;
}

/** Log a run with the sync hash (safe in hot paths; the PHP logger and the eval scripts use SHA-256). */
export function logMlopsRunSync(record) {
  const { input, ...rest } = record;
  return logMlopsRun({ ...rest, input_hash: input !== undefined ? inputHashSync(input) : null });
}

// ---------------------------------------------------------------------------
// Drift analysis — same math as PHP DriftMonitor::analyze, over the run
// records. Pure function, unit-tested in test-mlops.mjs.
// ---------------------------------------------------------------------------
export function percentile(values, p) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const pos = (p / 100) * (sorted.length - 1);
  const base = Math.floor(pos);
  const frac = pos - base;
  if (base + 1 >= sorted.length) return sorted[sorted.length - 1];
  return sorted[base] + frac * (sorted[base + 1] - sorted[base]);
}

export function analyzeDrift(runs, evalScores = {}, bands = REGISTRY.drift_bands || {}) {
  const byKind = {};
  for (const r of runs) (byKind[r.kind || 'unknown'] ??= []).push(r);
  const lat = (kind) => (byKind[kind] || []).map((r) => r.latency_ms).filter((v) => typeof v === 'number');
  const errors = (kind) => (byKind[kind] || []).filter((r) => r.outcome === 'error').length;
  const retrievalScores = [];
  for (const r of byKind.rag_retrieval || []) {
    for (const s of Array.isArray(r.retrieval_scores) ? r.retrieval_scores : []) {
      if (typeof s === 'number') retrievalScores.push(s);
    }
  }
  const anomalyRuns = byKind.anomaly || [];
  const anomalyAlerts = anomalyRuns.reduce((s, r) => s + (typeof r.findings === 'number' ? r.findings : 0), 0);
  const metrics = {
    total_runs: runs.length,
    runs_by_kind: Object.fromEntries(Object.entries(byKind).map(([k, v]) => [k, v.length])),
    llm_latency_p50_ms: percentile(lat('llm_chat'), 50),
    llm_latency_p95_ms: percentile(lat('llm_chat'), 95),
    rag_latency_p95_ms: percentile(lat('rag_retrieval'), 95),
    llm_error_count: errors('llm_chat'),
    rag_error_count: errors('rag_retrieval'),
    mean_retrieval_score: retrievalScores.length ? Math.round((retrievalScores.reduce((a, b) => a + b, 0) / retrievalScores.length) * 1000) / 1000 : null,
    retrieval_score_count: retrievalScores.length,
    anomaly_runs: anomalyRuns.length,
    anomaly_alerts_total: anomalyAlerts,
    anomaly_alert_rate_per_run: anomalyRuns.length ? Math.round((anomalyAlerts / anomalyRuns.length) * 100) / 100 : null,
    eval_scores: evalScores,
  };
  const alerts = [];
  if (metrics.llm_latency_p95_ms !== null && bands.llm_latency_p95_ms?.max !== undefined && metrics.llm_latency_p95_ms > bands.llm_latency_p95_ms.max) {
    alerts.push(`LLM p95 latency ${metrics.llm_latency_p95_ms} ms exceeds band max ${bands.llm_latency_p95_ms.max} ms.`);
  }
  if (metrics.rag_latency_p95_ms !== null && bands.rag_latency_p95_ms?.max !== undefined && metrics.rag_latency_p95_ms > bands.rag_latency_p95_ms.max) {
    alerts.push(`RAG p95 latency ${metrics.rag_latency_p95_ms} ms exceeds band max ${bands.rag_latency_p95_ms.max} ms.`);
  }
  if (metrics.mean_retrieval_score !== null && bands.mean_retrieval_score?.min !== undefined && metrics.mean_retrieval_score < bands.mean_retrieval_score.min) {
    alerts.push(`Mean retrieval score ${metrics.mean_retrieval_score} is below band min ${bands.mean_retrieval_score.min} — retrieval quality may have drifted.`);
  }
  if (metrics.anomaly_alert_rate_per_run !== null && bands.anomaly_alert_rate_per_run?.max !== undefined && metrics.anomaly_alert_rate_per_run > bands.anomaly_alert_rate_per_run.max) {
    alerts.push(`Anomaly alert rate ${metrics.anomaly_alert_rate_per_run} per run exceeds band max ${bands.anomaly_alert_rate_per_run.max} — check for a data shift or a threshold problem.`);
  }
  const baselines = REGISTRY.eval_baselines || {};
  for (const [key, score] of Object.entries(evalScores)) {
    const base = baselines[key];
    if (base !== undefined && typeof score === 'number' && score < base - 0.0001) {
      alerts.push(`Eval score ${key} = ${score} is below baseline ${base}.`);
    }
  }
  return {
    generated_at: new Date().toISOString(),
    status: alerts.length ? 'alert' : 'ok',
    metrics,
    alerts,
    note: 'Alerts are reports only. No auto-retraining, no auto-promotion — a human reviews the eval harness before any model/threshold/dataset change ships.',
  };
}
