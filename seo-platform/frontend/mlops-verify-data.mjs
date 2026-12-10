// MLOps data verification — runnable with node, no PHP.
// Run:  node mlops-verify-data.mjs        (from frontend/)
// Re-hashes every dataset in backend/resources/data/models.json and
// reports match / mismatch (SHA-256 + record count). Exits NON-ZERO on
// any mismatch or missing file. The PHP mirror is `php artisan mlops:verify-data`.
import { readFileSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const dataDir = join(here, '..', 'backend', 'resources', 'data');
const registry = JSON.parse(readFileSync(join(dataDir, 'models.json'), 'utf8'));

let ok = true;
for (const d of registry.datasets || []) {
  const path = join(dataDir, d.file);
  if (!existsSync(path)) {
    console.log(`${d.id}: MISSING (${d.file})`);
    ok = false;
    continue;
  }
  const buf = readFileSync(path);
  const sha = createHash('sha256').update(buf).digest('hex');
  const records = buf.toString('utf8').split('\n').filter((l) => l.trim() !== '').length;
  const match = sha === d.sha256 && records === d.records;
  console.log(`${d.id}: ${match ? 'match' : 'MISMATCH'} (${records}/${d.records} records, sha256 ${match ? 'ok' : `expected ${d.sha256.slice(0, 12)}… got ${sha.slice(0, 12)}…`})`);
  if (!match) ok = false;
}
console.log(ok ? 'All datasets match the registry (SHA-256 + record count).' : 'Dataset mismatch — do not ship until models.json is updated and the eval harness passes.');
process.exit(ok ? 0 : 1);
