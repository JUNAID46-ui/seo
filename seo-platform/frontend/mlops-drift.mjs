// MLOps drift check — runnable with node, no API key, no PHP.
// Run:  node mlops-drift.mjs        (from frontend/)
// Reads backend/storage/mlops/runs.jsonl + eval-latest.json, checks the
// metrics against the bands in backend/resources/data/models.json, and
// writes backend/storage/mlops/drift-status.json. Exits 2 when an alert
// fires (reports only — no auto-retraining, no auto-promotion).
import { readFileSync, writeFileSync, existsSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { analyzeDrift } from './src/lib/mlops.js';

const here = dirname(fileURLToPath(import.meta.url));
const backend = join(here, '..', 'backend');
const registry = JSON.parse(readFileSync(join(backend, 'resources', 'data', 'models.json'), 'utf8'));
const storageDir = join(backend, 'storage', 'mlops');
const runsPath = join(storageDir, 'runs.jsonl');
const evalPath = join(storageDir, 'eval-latest.json');
const outPath = join(storageDir, 'drift-status.json');

const runs = [];
if (existsSync(runsPath)) {
  for (const line of readFileSync(runsPath, 'utf8').split('\n')) {
    if (!line.trim()) continue;
    try { runs.push(JSON.parse(line)); } catch { /* skip a corrupt line */ }
  }
}
let evalScores = {};
if (existsSync(evalPath)) {
  try { evalScores = JSON.parse(readFileSync(evalPath, 'utf8')).scores || {}; } catch { /* no eval yet */ }
}

const report = analyzeDrift(runs, evalScores, registry.drift_bands || {});
mkdirSync(storageDir, { recursive: true });
writeFileSync(outPath, JSON.stringify(report, null, 2) + '\n');

console.log(`Drift status: ${report.status} (total runs: ${report.metrics.total_runs})`);
for (const [key, value] of Object.entries(report.metrics)) {
  if (typeof value === 'object' && value !== null) continue;
  console.log(`  ${key}: ${value === null ? 'n/a' : value}`);
}
for (const a of report.alerts) console.log(`ALERT: ${a}`);
if (!report.alerts.length) console.log('No drift alerts. (Alerts are reports only — no auto-retraining, no auto-promotion.)');
console.log(`Drift report written to ${outPath}.`);
process.exit(report.status === 'alert' ? 2 : 0);
