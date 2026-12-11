// Node tests for MLOps: registry, telemetry logging, drift analysis,
// eval golden sets, data versioning.
// Run:  node test-mlops.mjs        (from frontend/)
// Not part of the Vite bundle. Exit code 0 = all pass.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import {
  REGISTRY, modelEntry, registryThreshold, sha256Hex,
  logMlopsRun, logMlopsRunSync, mlopsBuffer, clearMlopsBuffer,
  analyzeDrift, percentile,
} from './src/lib/mlops.js';
import { runEval } from './src/lib/mlopsEval.js';
import { RAG_COSINE_THRESHOLD, RAG_KEYWORD_THRESHOLD, RAG_APPROVAL_BOOST } from './src/lib/rag.js';
import { ANOMALY_Z_THRESHOLD, ANOMALY_IQR_MULTIPLIER, ANOMALY_IQR_MIN_REL_DEV, detectAnomalies } from './src/lib/anomaly.js';

const here = dirname(fileURLToPath(import.meta.url));
const backendData = join(here, '..', 'backend', 'resources', 'data');

let pass = 0, fail = 0;
const results = [];
function check(name, fn) {
  try { fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}
async function checkAsync(name, fn) {
  try { await fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}

// ---------- 1. Registry: frontend copy == backend source of truth ----------
check('registry: frontend copy is identical to backend/resources/data/models.json', () => {
  const backend = JSON.parse(readFileSync(join(backendData, 'models.json'), 'utf8'));
  assert.deepEqual(REGISTRY, backend);
});

check('registry: every model in use is listed with id, version, status', () => {
  const ids = REGISTRY.models.map((m) => m.id);
  for (const id of ['chat_llm', 'rag_embeddings', 'anomaly_detector', 'recommendation_scoring', 'root_cause_confirmation', 'evidence_verification', 'fine_tuning_pipeline']) {
    assert.ok(ids.includes(id), `missing model ${id}`);
  }
  for (const m of REGISTRY.models) {
    assert.ok(m.id && m.version && m.status && m.purpose, `model ${m.id} is missing id/version/status/purpose`);
  }
});

check('registry: chat model is gemini-3.6-flash, embeddings gemini-embedding-2', () => {
  assert.equal(modelEntry('chat_llm').name, 'gemini-3.6-flash');
  assert.equal(modelEntry('rag_embeddings').name, 'gemini-embedding-2');
  assert.equal(modelEntry('chat_llm').status, 'active');
  assert.equal(modelEntry('rag_embeddings').status, 'active');
});

check('registry: fine-tuning is honestly pipeline-ready only, never claimed as trained', () => {
  const ft = modelEntry('fine_tuning_pipeline');
  assert.match(ft.status, /pipeline-ready only/i);
  assert.match(ft.purpose, /NO model is trained here/i);
});

check('registry: JS threshold constants match the registry (no drift)', () => {
  assert.equal(registryThreshold('rag_embeddings', 'cosine_threshold', null), RAG_COSINE_THRESHOLD);
  assert.equal(registryThreshold('rag_embeddings', 'keyword_threshold', null), RAG_KEYWORD_THRESHOLD);
  assert.equal(registryThreshold('rag_embeddings', 'approval_boost', null), RAG_APPROVAL_BOOST);
  assert.equal(registryThreshold('anomaly_detector', 'z_threshold', null), ANOMALY_Z_THRESHOLD);
  assert.equal(registryThreshold('anomaly_detector', 'iqr_multiplier', null), ANOMALY_IQR_MULTIPLIER);
  assert.equal(registryThreshold('anomaly_detector', 'iqr_min_relative_deviation', null), ANOMALY_IQR_MIN_REL_DEV);
  assert.equal(registryThreshold('anomaly_detector', 'min_points', null), 7);
  assert.equal(registryThreshold('recommendation_scoring', 'x', 'fallback'), 'fallback');
});

check('registry: scoring formula weights sum to 1 and match the documented formula', () => {
  const w = modelEntry('recommendation_scoring').weights;
  assert.equal(w.impact, 0.35); assert.equal(w.urgency, 0.25);
  assert.equal(w.confidence, 0.25); assert.equal(w.effort, 0.15);
  assert.equal(w.impact + w.urgency + w.confidence + w.effort, 1);
  assert.equal(modelEntry('root_cause_confirmation').thresholds.confirmed_threshold, 0.85);
  assert.equal(modelEntry('evidence_verification').thresholds.min_support_confidence, 0.8);
});

// ---------- 2. Telemetry logging: hash-only, no raw data, no secrets ----------
await checkAsync('logger: sha256Hex matches the known SHA-256 vector', async () => {
  assert.equal(await sha256Hex('abc'), 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
});

check('logger: a run record stores an input hash, never the raw input or a key', () => {
  clearMlopsBuffer();
  const row = logMlopsRunSync({
    kind: 'llm_chat', input: 'SECRET MESSAGE — Acme revenue 1,234,567',
    model: 'gemini-3.6-flash', model_version: 'gemini-3.6-flash',
    latency_ms: 120, outcome: 'ok', api_key: 'sk-should-never-appear', prompt: 'full prompt text',
  });
  assert.ok(row.input_hash && !row.input_hash.includes('Acme'));
  assert.equal(row.api_key, undefined);
  assert.equal(row.prompt, undefined);
  assert.equal(row.message, undefined);
  const stored = JSON.stringify(mlopsBuffer());
  assert.ok(!stored.includes('Acme revenue'), 'raw user data leaked into the log buffer');
  assert.ok(!stored.includes('sk-should-never-appear'), 'a key leaked into the log buffer');
});

check('logger: logMlopsRun never throws on bad input', () => {
  assert.doesNotThrow(() => logMlopsRun(null));
  assert.doesNotThrow(() => logMlopsRun({ kind: 'rag_retrieval' }));
});

// ---------- 3. Drift analysis ----------
check('drift: clean runs report ok with no alerts', () => {
  const runs = [
    { kind: 'llm_chat', latency_ms: 800, outcome: 'ok' },
    { kind: 'rag_retrieval', latency_ms: 40, outcome: 'ok', retrieval_scores: [0.81, 0.76] },
    { kind: 'anomaly', latency_ms: 5, outcome: 'ok', findings: 1 },
  ];
  const report = analyzeDrift(runs, { chatbot_patch_accuracy: 1 });
  assert.equal(report.status, 'ok');
  assert.deepEqual(report.alerts, []);
  assert.equal(report.metrics.mean_retrieval_score, 0.785);
  assert.equal(report.metrics.anomaly_alert_rate_per_run, 1);
});

check('drift: low mean retrieval score fires an alert', () => {
  const runs = [{ kind: 'rag_retrieval', latency_ms: 40, outcome: 'ok', retrieval_scores: [0.2, 0.1] }];
  const report = analyzeDrift(runs, {});
  assert.equal(report.status, 'alert');
  assert.ok(report.alerts.some((a) => a.includes('retrieval score')));
});

check('drift: LLM p95 latency beyond the band fires an alert', () => {
  const runs = Array.from({ length: 10 }, () => ({ kind: 'llm_chat', latency_ms: 30000, outcome: 'ok' }));
  const report = analyzeDrift(runs, {});
  assert.equal(report.status, 'alert');
  assert.ok(report.alerts.some((a) => a.includes('LLM p95 latency')));
});

check('drift: an eval score below baseline fires an alert', () => {
  const report = analyzeDrift([], { chatbot_patch_accuracy: 0.5 });
  assert.equal(report.status, 'alert');
  assert.ok(report.alerts.some((a) => a.includes('chatbot_patch_accuracy')));
});

check('drift: percentile math (p50/p95) is correct', () => {
  assert.equal(percentile([1, 2, 3, 4, 5], 50), 3);
  assert.equal(percentile([10, 20], 95), 19.5);
  assert.equal(percentile([], 95), null);
});

// ---------- 4. Eval golden sets (offline paths) ----------
check('eval: chatbot patch accuracy is reported as skipped (scored by the backend evaluator)', () => {
  const result = runEval();
  assert.equal(result.detail.chatbot.skipped, true);
  assert.match(result.detail.chatbot.reason, /MlopsEvaluator\.php/);
  assert.equal(result.scores.chatbot_patch_accuracy, undefined, 'no fake score is invented');
});

check('eval: RAG precision@5 and recall meet baseline on fixed queries', () => {
  const result = runEval();
  assert.ok(result.scores.rag_precision_at_5 >= REGISTRY.eval_baselines.rag_precision_at_5);
  assert.ok(result.scores.rag_recall_at_5 >= REGISTRY.eval_baselines.rag_recall_at_5);
  assert.equal(result.scores.rag_precision_at_5, 1);
  assert.equal(result.scores.rag_recall_at_5, 1);
});

check('eval: anomaly precision and recall meet baseline on synthetic labelled series', () => {
  const result = runEval();
  assert.ok(result.scores.anomaly_precision >= REGISTRY.eval_baselines.anomaly_precision);
  assert.ok(result.scores.anomaly_recall >= REGISTRY.eval_baselines.anomaly_recall);
  assert.equal(result.scores.anomaly_precision, 1);
  assert.equal(result.scores.anomaly_recall, 1);
  assert.equal(result.detail.anomaly.tp, 3);
  assert.equal(result.detail.anomaly.fp, 0);
  assert.equal(result.detail.anomaly.fn, 0);
});

// Audit F2 regression: on a near-constant series the IQR fence collapses
// (Q1=10, Q3=11, lower fence 8.5) and an ordinary 8 must NOT be flagged —
// the minimum-relative-deviation floor (0.25 of |median|) stops it — while
// a real spike (90) in the same series still is.
check('anomaly: IQR floor — ordinary value in near-constant series is not flagged, real spike is', () => {
  const pts = (vals) => vals.map((v, i) => ({ date: `2026-01-${String(i + 1).padStart(2, '0')}`, value: v }));
  const flat = detectAnomalies(pts([10, 11, 9, 10, 12, 8, 11, 10, 9, 10, 11, 10]), 'sales');
  assert.equal(flat.length, 0);
  const spiked = detectAnomalies(pts([10, 11, 9, 10, 12, 8, 11, 10, 9, 10, 11, 90, 10]), 'sales');
  assert.equal(spiked.length, 1);
  assert.equal(spiked[0].value, 90);
});

check('eval: runEval labels itself offline and skips the LLM parts', () => {
  const result = runEval();
  assert.match(result.mode, /offline/i);
  assert.match(result.mode, /LLM parts skipped/i);
  assert.equal(result.pass, true);
  assert.deepEqual(result.failures, []);
});

// ---------- 5. Data versioning: files on disk match the registry manifest ----------
check('data: every dataset file on disk matches its registry SHA-256 + record count', () => {
  for (const d of REGISTRY.datasets) {
    const buf = readFileSync(join(backendData, d.file));
    const sha = createHash('sha256').update(buf).digest('hex');
    const records = buf.toString('utf8').split('\n').filter((l) => l.trim() !== '').length;
    assert.equal(sha, d.sha256, `${d.id}: sha256 mismatch`);
    assert.equal(records, d.records, `${d.id}: record count mismatch`);
  }
});

check('data: templates-modern-5800 is labelled combinations, not designs', () => {
  const d = REGISTRY.datasets.find((x) => x.id === 'templates_modern_5800');
  assert.match(d.provenance, /COMBINATIONS, not designs/i);
  assert.equal(d.records, 6320);
  // W3 (audit): the label is also on every record, not only in the registry.
  const file = join(backendData, 'templates-modern-5800.jsonl');
  const lines = readFileSync(file, 'utf8').trim().split('\n');
  assert.equal(lines.length, 6320);
  for (const line of lines) {
    assert.equal(JSON.parse(line).kind, 'combination');
  }
});

clearMlopsBuffer();
for (const r of results) console.log(r);
console.log(`\nmlops: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
