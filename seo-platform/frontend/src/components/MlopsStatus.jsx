import { useState } from 'react';
import { fetchMlopsStatus } from '../lib/api.js';
import { Group } from './ui.jsx';

// MLOps status panel — small, read-only, round-3 minimal UI (white,
// system sans, near-black button; no new colours, no serif). Shows the
// registry version + models, dataset verification, latest eval scores
// vs baseline, drift status and run-log counts from GET /api/mlops/status.
// Nothing here trains, deploys or promotes anything.
export default function MlopsStatus() {
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function load() {
    setBusy(true); setError('');
    try { setStatus(await fetchMlopsStatus()); }
    catch (e) { setError(e.message || 'MLOps status could not be loaded.'); }
    finally { setBusy(false); }
  }

  return (
    <Group title="MLOps status">
      <p className="muted-note">Models, datasets, eval scores and drift — read-only. No model is trained here; fine-tuning is pipeline-ready only and any promotion needs a human approval (see backend/MLOPS.md).</p>
      <button className="btn primary sm" onClick={load} disabled={busy}>{busy ? 'Loading…' : 'Load MLOps status'}</button>
      {error && <p className="muted-note">{error}</p>}
      {status && (
        <div style={{ marginTop: 8 }}>
          <p className="muted-note">Registry: <b>{status.registry_version}</b> · Datasets: <b>{status.datasets_ok ? 'all match' : 'MISMATCH — run mlops:verify-data'}</b></p>
          {(status.models || []).map((m) => (
            <p key={m.id} className="muted-note" style={{ margin: '4px 0' }}>{m.id} — {m.name} ({m.status})</p>
          ))}
          {status.eval && (
            <p className="muted-note">Latest eval: <b>{status.eval.pass ? 'PASS' : 'FAIL'}</b> — {Object.entries(status.eval.scores || {}).map(([k, v]) => `${k} ${v}`).join(', ')} (baselines: {Object.entries(status.eval_baselines || {}).map(([k, v]) => `${k} ${v}`).join(', ')})</p>
          )}
          {!status.eval && <p className="muted-note">Latest eval: none yet — run <code>node test-mlops-eval.mjs</code> or <code>php artisan mlops:eval</code>.</p>}
          {status.drift && (
            <p className="muted-note">Drift: <b>{status.drift.status}</b> ({(status.drift.alerts || []).length} alerts){(status.drift.alerts || []).map((a) => ` — ${a}`).join('')}</p>
          )}
          {!status.drift && <p className="muted-note">Drift: not run yet — run <code>node mlops-drift.mjs</code> or <code>php artisan mlops:drift</code>.</p>}
          <p className="muted-note">Run log: {status.runs?.total ?? 0} records{status.runs?.by_kind ? ` (${Object.entries(status.runs.by_kind).map(([k, v]) => `${k} ${v}`).join(', ')})` : ''} — local JSONL only, input hashes, no raw data, no keys.</p>
          <p className="muted-note">{status.fine_tuning}</p>
        </div>
      )}
    </Group>
  );
}
