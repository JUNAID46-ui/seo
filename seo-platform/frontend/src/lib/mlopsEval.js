// MLOps evaluation harness — golden sets + scoring (OFFLINE, no API key).
// Used by the runnable harness (frontend/test-mlops-eval.mjs) and by
// test-mlops.mjs. The PHP mirror is backend/app/Support/Mlops/MlopsEvaluator.php
// (same golden sets — keep the two in sync).
//   (a) chatbot patch accuracy — rule parser (parseAiChat) on fixed prompts
//   (b) RAG precision@5 / recall — keyword retrieval on a fixed synthetic
//       corpus with labelled relevant ids
//   (c) anomaly precision/recall — statistical detection on synthetic
//       labelled series (spikes/dips planted at known positions)
// The LLM parts are SKIPPED and labelled when no key is set — never faked.
import { parseAiChat } from './aiChat.js';
import { rankCandidates } from './rag.js';
import { detectAnomalies } from './anomaly.js';
import { REGISTRY } from './mlops.js';

/** [message, expected category, expected name/title fragment or null] */
export const CHAT_GOLDEN = [
  ['Make an invoice for Acme, bill to Sara, items: Design 2 x $500', 'invoice', null],
  ['Make a company profile for Acme Studio', 'company', 'Acme Studio'],
  ['Make a website technical audit for Acme Studio', 'seo', 'Acme Studio'],
  ['Make a social media report for Acme Studio', 'social_media', 'Acme Studio'],
  ['Make a business proposal for Acme Studio', 'proposal', 'Acme Studio'],
];

/** [id, text, query tokens] — the expected id is the only relevant one per query. */
export const RAG_GOLDEN = [
  ['des-modern-minimal', 'modern minimal cover crisp typography annual report', ['modern', 'minimal']],
  ['des-bold-poster', 'bold poster cover bright colours marketing campaign', ['bold', 'poster']],
  ['des-audit-grid', 'technical audit grid layout security performance report', ['audit', 'technical']],
  ['des-social-bright', 'social media report bright gradient instagram engagement', ['social', 'media']],
  ['des-invoice-clean', 'invoice clean table payment due date billing', ['invoice', 'clean']],
  ['des-proposal-navy', 'business proposal navy serif executive summary pricing', ['proposal', 'navy']],
];

/** [values, expected anomaly indices] */
export const ANOMALY_GOLDEN = [
  [[100, 102, 98, 101, 99, 103, 100, 101, 99, 500], [9]],
  [[200, 198, 202, 199, 201, 200, 198, 202, 199, 20], [9]],
  [[50, 51, 49, 50, 52, 48, 51, 50, 49, 50], []],
  [[10, 11, 9, 10, 12, 8, 11, 10, 9, 10, 11, 90, 10], [11]],
];

export function evalChatbot() {
  let correct = 0;
  const details = [];
  for (const [message, category, frag] of CHAT_GOLDEN) {
    const patch = parseAiChat({ message, doc: {} }).patch || {};
    const hay = `${patch.title || ''} ${patch.company_name || ''} ${patch.client_name || ''}`;
    const ok = patch.category === category && (frag === null || hay.includes(frag));
    if (ok) correct++;
    details.push({ prompt: message, expected_category: category, got_category: patch.category || null, pass: ok });
  }
  return { accuracy: Math.round((correct / CHAT_GOLDEN.length) * 1000) / 1000, correct, total: CHAT_GOLDEN.length, details };
}

export function evalRag() {
  const candidates = RAG_GOLDEN.map(([id, text]) => ({ id, text }));
  const precisions = [];
  const recalls = [];
  const details = [];
  for (const [id, , tokens] of RAG_GOLDEN) {
    const query = tokens.join(' ');
    const ranked = rankCandidates(query, candidates);
    const topIds = ranked.items.slice(0, 5).map((i) => i.id);
    const hits = topIds.includes(id) ? 1 : 0;
    precisions.push(topIds.length ? hits / topIds.length : 0);
    recalls.push(hits);
    details.push({ query, expected: id, top5: topIds, pass: hits === 1 });
  }
  const avg = (a) => Math.round((a.reduce((s, v) => s + v, 0) / Math.max(1, a.length)) * 1000) / 1000;
  return { precision_at_5: avg(precisions), recall_at_5: avg(recalls), details };
}

export function evalAnomaly() {
  let tp = 0, fp = 0, fn = 0;
  const details = [];
  for (const [values, expectedIdx] of ANOMALY_GOLDEN) {
    const points = values.map((v, i) => ({ date: `2026-01-${String(i + 1).padStart(2, '0')}`, value: v }));
    const found = detectAnomalies(points, 'sales');
    const foundIdx = found.map((f) => values.indexOf(f.value)).filter((i) => i >= 0);
    tp += foundIdx.filter((i) => expectedIdx.includes(i)).length;
    fp += foundIdx.filter((i) => !expectedIdx.includes(i)).length;
    fn += expectedIdx.filter((i) => !foundIdx.includes(i)).length;
    details.push({ expected: expectedIdx, found: foundIdx });
  }
  const precision = tp + fp > 0 ? tp / (tp + fp) : 1;
  const recall = tp + fn > 0 ? tp / (tp + fn) : 1;
  return { precision: Math.round(precision * 1000) / 1000, recall: Math.round(recall * 1000) / 1000, tp, fp, fn, details };
}

/** Full run: scores + baseline comparison. LLM parts skipped offline (labelled). */
export function runEval() {
  const chat = evalChatbot();
  const rag = evalRag();
  const anomaly = evalAnomaly();
  const scores = {
    chatbot_patch_accuracy: chat.accuracy,
    rag_precision_at_5: rag.precision_at_5,
    rag_recall_at_5: rag.recall_at_5,
    anomaly_precision: anomaly.precision,
    anomaly_recall: anomaly.recall,
  };
  const baselines = REGISTRY.eval_baselines || {};
  const failures = [];
  for (const [key, score] of Object.entries(scores)) {
    const base = baselines[key];
    if (base !== undefined && score < base - 0.0001) failures.push(`${key} = ${score} is below baseline ${base}.`);
  }
  return {
    generated_at: new Date().toISOString(),
    mode: 'offline — LLM parts skipped (no API key in eval); rule/keyword/statistical paths only',
    scores,
    baselines,
    failures,
    pass: failures.length === 0,
    detail: { chatbot: chat, rag, anomaly },
  };
}
