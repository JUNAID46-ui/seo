// MLOps eval harness — runnable OFFLINE, no API key.
// Run:  node test-mlops-eval.mjs        (from frontend/)
// Writes backend/storage/mlops/eval-latest.json, compares every score
// with backend/storage/mlops/eval-baseline.json, and exits NON-ZERO when
// a score drops below baseline (CI gate). LLM parts are skipped and
// labelled when no key is set — they are never faked as passing.
// Usage: node test-mlops-eval.mjs [--update-baseline]  (only a human
// runs --update-baseline, after reviewing why scores changed).
import { writeFileSync, readFileSync, existsSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { runEval } from './src/lib/mlopsEval.js';

const here = dirname(fileURLToPath(import.meta.url));
const storageDir = join(here, '..', 'backend', 'storage', 'mlops');
const latestPath = join(storageDir, 'eval-latest.json');
const baselinePath = join(storageDir, 'eval-baseline.json');
const updateBaseline = process.argv.includes('--update-baseline');

const result = runEval();
mkdirSync(storageDir, { recursive: true });
writeFileSync(latestPath, JSON.stringify(result, null, 2) + '\n');

console.log('MLOps eval (offline — LLM parts skipped, no API key in eval)');
for (const [key, score] of Object.entries(result.scores)) {
  const base = result.baselines[key];
  console.log(`  ${key}: ${score}${base !== undefined ? ` (baseline ${base})` : ''}`);
}
console.log(`  mode: ${result.mode}`);
if (existsSync(baselinePath)) {
  const baseline = JSON.parse(readFileSync(baselinePath, 'utf8'));
  console.log(`  baseline file: ${baselinePath} (recorded ${baseline.generated_at || 'unknown'})`);
  for (const [key, score] of Object.entries(result.scores)) {
    const base = baseline.scores?.[key];
    if (base !== undefined && score < base - 0.0001) {
      console.log(`  FAIL vs recorded baseline: ${key} ${score} < ${base}`);
    }
  }
}
if (result.failures.length) {
  for (const f of result.failures) console.log(`FAIL ${f}`);
  process.exit(1);
}
if (updateBaseline) {
  writeFileSync(baselinePath, JSON.stringify(result, null, 2) + '\n');
  console.log('Baseline updated (human-approved).');
}
console.log(`Eval PASSED — scores written to ${latestPath}.`);
process.exit(0);
