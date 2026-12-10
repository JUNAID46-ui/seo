// Statistical anomaly detection — the frontend mirror of
// backend/app/Support/AnomalyDetector.php. Z-score (|z| >= 2.5) and IQR
// (outside Q1 − 1.5·IQR … Q3 + 1.5·IQR) flag spikes/dips in a numeric
// time series. An IQR flag additionally needs a material deviation
// (>= 0.25 of |median|) so a near-constant series stops flagging
// ordinary values when its IQR collapses (audit F2, 2026-11-30).
// Statistics, not a trained detector. Keep the two in sync.
// Thresholds come from the MLOps registry (frontend/src/data/registry.js,
// synced copy of backend/resources/data/models.json); the constants below
// are the fallbacks — test-mlops.mjs fails if they drift from the registry.
import { registryThreshold, logMlopsRunSync } from './mlops.js';

export const ANOMALY_MIN_POINTS = 7;
export const ANOMALY_Z_THRESHOLD = 2.5;
export const ANOMALY_IQR_MULTIPLIER = 1.5;
export const ANOMALY_IQR_MIN_REL_DEV = 0.25;
export const ANOMALY_MAX_FINDINGS = 10;

function median(sorted) {
  const n = sorted.length;
  if (n % 2 === 1) return sorted[Math.floor(n / 2)];
  return (sorted[n / 2 - 1] + sorted[n / 2]) / 2;
}

function quantile(sorted, q) {
  const n = sorted.length;
  if (n === 1) return sorted[0];
  const pos = (n - 1) * q;
  const base = Math.floor(pos);
  const frac = pos - base;
  if (base + 1 >= n) return sorted[n - 1];
  return sorted[base] + frac * (sorted[base + 1] - sorted[base]);
}

/** Detect anomalies in one series: points [{date?, value}]. */
export function detectAnomalies(points, field = 'value') {
  const start = (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
  const zThreshold = registryThreshold('anomaly_detector', 'z_threshold', ANOMALY_Z_THRESHOLD);
  const iqrMultiplier = registryThreshold('anomaly_detector', 'iqr_multiplier', ANOMALY_IQR_MULTIPLIER);
  const minRelDev = registryThreshold('anomaly_detector', 'iqr_min_relative_deviation', ANOMALY_IQR_MIN_REL_DEV);
  const maxFindings = registryThreshold('anomaly_detector', 'max_findings', ANOMALY_MAX_FINDINGS);
  const minPoints = registryThreshold('anomaly_detector', 'min_points', ANOMALY_MIN_POINTS);
  const clean = [];
  for (const p of points || []) {
    const v = Number(p?.value);
    if (Number.isFinite(v)) clean.push({ date: p?.date ?? null, value: v });
  }
  const values = clean.map((p) => p.value).sort((a, b) => a - b);
  const n = values.length;
  if (n < minPoints) return [];
  const mean = values.reduce((s, v) => s + v, 0) / n;
  const std = Math.sqrt(values.reduce((s, v) => s + (v - mean) ** 2, 0) / n);
  const med = median(values);
  const q1 = quantile(values, 0.25);
  const q3 = quantile(values, 0.75);
  const iqr = q3 - q1;
  const lo = q1 - iqrMultiplier * iqr;
  const hi = q3 + iqrMultiplier * iqr;
  const findings = [];
  for (const p of clean) {
    const z = std > 0 ? (p.value - mean) / std : 0;
    const byZ = Math.abs(z) >= zThreshold;
    // IQR fence breach counts only when the value also deviates materially
    // from the typical level; on a near-constant series the fence collapses
    // and would otherwise flag ordinary values (audit F2). Median 0 means
    // no relative floor is computable — fall back to the plain fence.
    const byIqr = (p.value < lo || p.value > hi)
      && (med === 0 || Math.abs(p.value - med) >= minRelDev * Math.abs(med));
    if (!byZ && !byIqr) continue;
    findings.push({
      date: p.date, field, value: p.value,
      median: Math.round(med * 100) / 100, mean: Math.round(mean * 100) / 100,
      z: Math.round(z * 100) / 100,
      method: byZ && byIqr ? 'z-score + IQR' : (byZ ? 'z-score' : 'IQR'),
      direction: p.value > med ? 'spike' : 'dip',
    });
  }
  findings.sort((a, b) => Math.abs(b.z) - Math.abs(a.z));
  const out = findings.slice(0, maxFindings);
  // MLOps telemetry: one record per anomaly run (input hash only, no values).
  logMlopsRunSync({
    kind: 'anomaly', input: `${field}|${n}`,
    model: 'statistical-anomaly-detector', model_version: '1.0.0',
    latency_ms: Math.round(((typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now()) - start),
    outcome: 'ok', findings: out.length,
  });
  return out;
}

/** Detect across several series: [{field, points}]. */
export function detectAnomaliesInSeries(series) {
  const out = [];
  for (const s of series || []) {
    if (!s?.field || !Array.isArray(s.points)) continue;
    out.push(...detectAnomalies(s.points, s.field));
  }
  out.sort((a, b) => Math.abs(b.z) - Math.abs(a.z));
  return out.slice(0, ANOMALY_MAX_FINDINGS);
}

/**
 * Pull numeric time series out of pasted text: JSON (array of objects, or
 * {daily_sales|monthly|rows|data|items} arrays — the Nova Traders shape)
 * or tabular text (a date column + numeric columns).
 */
export function extractSeriesFromText(text) {
  const raw = String(text || '').trim();
  if (!raw) return [];
  let decoded = null;
  try { decoded = JSON.parse(raw); } catch { /* not JSON — try tabular */ }
  if (decoded && typeof decoded === 'object') {
    const series = seriesFromDecoded(decoded);
    if (series.length) return series;
  }
  return seriesFromTabular(raw);
}

function seriesFromDecoded(decoded) {
  const out = [];
  const candidates = [];
  if (Array.isArray(decoded) && decoded[0] && typeof decoded[0] === 'object') candidates.push(decoded);
  for (const key of ['daily_sales', 'monthly', 'rows', 'data', 'items']) {
    const arr = decoded[key];
    if (Array.isArray(arr) && arr[0] && typeof arr[0] === 'object') candidates.push(arr);
  }
  for (const rows of candidates) {
    const first = rows[0];
    const dateKey = ['date', 'day', 'month', 'period', 'week'].find((k) => k in first);
    if (!dateKey) continue;
    for (const col of Object.keys(first)) {
      if (col === dateKey || !Number.isFinite(Number(first[col]))) continue;
      const points = [];
      for (const r of rows) {
        if (r[col] === undefined || !Number.isFinite(Number(r[col]))) continue;
        points.push({ date: r[dateKey] != null ? String(r[dateKey]) : null, value: Number(r[col]) });
      }
      if (points.length >= ANOMALY_MIN_POINTS) out.push({ field: col, points });
    }
  }
  return out;
}

function splitRow(line, delim) {
  if (delim === ',') {
    // Minimal CSV split (quoted commas).
    const out = [];
    let cur = '', quoted = false;
    for (const ch of line) {
      if (ch === '"') quoted = !quoted;
      else if (ch === ',' && !quoted) { out.push(cur.trim()); cur = ''; }
      else cur += ch;
    }
    out.push(cur.trim());
    return out;
  }
  return line.split(delim).map((c) => c.trim());
}

function seriesFromTabular(text) {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (lines.length < ANOMALY_MIN_POINTS + 1) return [];
  let delim = null;
  for (const d of [',', '\t', '|', ';']) {
    const counts = lines.map((l) => splitRow(l, d).length);
    const freq = {};
    for (const c of counts) freq[c] = (freq[c] || 0) + 1;
    const cols = Number(Object.entries(freq).sort((a, b) => b[1] - a[1])[0][0]);
    if (cols >= 2 && freq[cols] >= lines.length - 1) { delim = d; break; }
  }
  if (!delim) return [];
  const rows = lines.map((l) => splitRow(l, delim));
  const header = rows[0];
  let dateCol = header.findIndex((h) => /date|day|month|period|week/i.test(h));
  if (dateCol === -1) {
    if (/^\d{4}-\d{2}-\d{2}$/.test(rows[1]?.[0] || '')) dateCol = 0;
    else return [];
  }
  const out = [];
  header.forEach((h, i) => {
    if (i === dateCol) return;
    const points = [];
    for (const r of rows.slice(1)) {
      const v = Number(String(r[i] ?? '').replace(/[,\s]/g, ''));
      if (r[i] === undefined || !Number.isFinite(v)) continue;
      points.push({ date: String(r[dateCol] ?? ''), value: v });
    }
    if (points.length >= ANOMALY_MIN_POINTS) {
      out.push({ field: h.trim() || `column ${i + 1}`, points });
    }
  });
  return out;
}

/** One report section for the findings (values + dates, no invented causes). */
export function findingsToSection(findings) {
  const lines = findings.map((f) => {
    const when = f.date ? `${f.date}: ` : '';
    return `- ${when}${f.field} was ${Number(f.value).toLocaleString('en-US')} — ${f.direction === 'spike' ? 'unusually high' : 'unusually low'} vs a typical ${Number(f.median).toLocaleString('en-US')} (z = ${f.z}, ${f.method}).`;
  });
  return { heading: 'Findings — Unusual Values', body: lines.join('\n') };
}

/** Plain-language line for one finding, grounded only in its numbers. */
export function templatedExplanation(f) {
  const when = f.date ? `On ${f.date}, ` : '';
  return `${when}${f.field} was ${Number(f.value).toLocaleString('en-US')} — ${f.direction === 'spike' ? 'well above' : 'well below'} the typical ${Number(f.median).toLocaleString('en-US')} (z = ${f.z}).`;
}
