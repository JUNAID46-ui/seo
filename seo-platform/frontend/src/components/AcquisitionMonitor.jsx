import { useEffect, useRef, useState } from 'react';
import { NODES } from '../lib/acquisitionEngine.js';
import {
  fetchAcquisitionRun, fetchBusinessFacts, fetchProviders, fetchProvidersUsage,
  confirmAcquisitionIdentity, dashboardAggregates, sourceRows,
  provenanceForFact, identityNeedsConfirmation, shapeIdentityConfirmation,
  IDENTITY_THRESHOLD,
} from '../lib/acquisition.js';
import { Field, Group } from './ui.jsx';

// Data Acquisition Monitor (spec Section 22): source nodes with status,
// active connectors, completed/failed requests, records collected /
// verified / conflicting, missing fields, API consumption, estimated
// costs, cache hits, fallback usage, acquisition completeness. Click a
// fact to inspect its provenance (source_id, retrieved_at, confidence,
// verification status).
//
// STRICT TENANT ISOLATION: the component only ever requests its own
// tenantId prop. With no tenantId it fetches nothing and says so.
// The server enforces the same rule (cross-tenant reads 404).
const STATUS_COLORS = {
  COMPLETED: '#16866A',
  RUNNING: '#2563EB',
  READY: '#2563EB',
  WAITING_FOR_APPROVAL: '#B45309',
  FAILED: '#DC2626',
  BLOCKED: '#DC2626',
  SKIPPED: '#6B7280',
  PENDING: '#9AA3B2',
  PENDING_IDENTITY: '#B45309',
  PARTIAL: '#B45309',
  INTERRUPTED: '#B45309',
  CANCELLED: '#6B7280',
};

const TERMINAL = ['COMPLETED', 'PARTIAL', 'FAILED', 'CANCELLED'];

export default function AcquisitionMonitor({ tenantId, runId, notify }) {
  const [run, setRun] = useState(null);
  const [runIdInput, setRunIdInput] = useState(runId ?? '');
  const [usage, setUsage] = useState(null);
  const [providers, setProviders] = useState([]);
  const [facts, setFacts] = useState([]);
  const [selectedFact, setSelectedFact] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const timer = useRef(null);

  const stopPolling = () => { if (timer.current) { clearInterval(timer.current); timer.current = null; } };
  useEffect(() => stopPolling, []);
  useEffect(() => { setRunIdInput(runId ?? ''); }, [runId]);

  // Poll while a run is actively executing (server runs are synchronous,
  // so this mostly matters for a run resumed by another operator).
  useEffect(() => {
    stopPolling();
    if (!run || run.status !== 'RUNNING' || !tenantId) return undefined;
    timer.current = setInterval(async () => {
      try {
        const next = await fetchAcquisitionRun(run.run_id, tenantId);
        setRun(next);
        if (TERMINAL.includes(next.status)) { stopPolling(); notify?.(`Acquisition run ${next.status.toLowerCase()}.`); }
      } catch { stopPolling(); }
    }, 3000);
    return stopPolling;
  }, [run?.run_id, run?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  async function load() {
    if (!tenantId) { setError('Enter a tenant ID first — the monitor never fetches without one.'); return; }
    const id = runIdInput.trim();
    if (!id) { setError('Enter an acquisition run ID (e.g. acq-20261129-…).'); return; }
    setError(''); setSelectedFact(null); setBusy('loading');
    try {
      const [next, usageRes, providersRes] = await Promise.all([
        fetchAcquisitionRun(id, tenantId),
        fetchProvidersUsage(tenantId).catch(() => null),
        fetchProviders(tenantId).catch(() => null),
      ]);
      setRun(next);
      if (usageRes) setUsage(usageRes);
      if (providersRes) setProviders(providersRes.sources ?? []);
      if (next.business_id) {
        const factsRes = await fetchBusinessFacts(next.business_id, tenantId).catch(() => null);
        if (factsRes) setFacts(factsRes.facts ?? []);
      }
    } catch (err) {
      setError(err.message === 'Failed to fetch' ? 'Cannot reach the PDF API.' : err.message);
    } finally { setBusy(''); }
  }

  async function confirmIdentity(candidate) {
    if (!run || !tenantId) return;
    setBusy('confirming');
    try {
      const next = await confirmAcquisitionIdentity(run.run_id, tenantId, candidate);
      setRun(next);
      notify?.('Identity confirmed — acquisition resumed from N002.');
    } catch (err) { setError(err.message); } finally { setBusy(''); }
  }

  const agg = run ? dashboardAggregates(run, usage) : null;
  const rows = run ? sourceRows(run, providers) : [];
  const candidates = run?.outputs?.N002?.candidates ?? [];
  const needsConfirmation = run?.status === 'PENDING_IDENTITY' || (run && identityNeedsConfirmation({ identity: run.identity, needs_confirmation: run.status === 'PENDING_IDENTITY' }));

  return (
    <div>
      <Group title="Data Acquisition Monitor">
        {!tenantId && (
          <p className="muted-note" style={{ color: '#B45309' }}>
            No tenant ID set — the monitor fetches nothing until one is given. Every request carries only this tenant&apos;s ID; another tenant&apos;s runs, facts and costs are never requested.
          </p>
        )}
        <Field label="Acquisition run ID"><input className="input" value={runIdInput} maxLength={200} onChange={(e) => setRunIdInput(e.target.value)} placeholder="acq-20261129-…" /></Field>
        <button className="btn primary sm" onClick={load} disabled={!!busy || !tenantId}>{busy === 'loading' ? 'Loading…' : 'Load run'}</button>
        {error && <p className="muted-note" style={{ color: '#DC2626' }}>{error}</p>}
        <p className="muted-note">Tenant: <b>{tenantId || '—'}</b> · Endpoints: GET /api/data-acquisition/{'{id}'}, /api/providers, /api/providers/usage, /api/businesses/{'{id}'}/facts. No API keys are held by this page — provider calls happen server-side.</p>
      </Group>

      {agg && (
        <>
          <Group title={`Run ${agg.run_id} — ${agg.status}`}>
            <p className="muted-note">
              Status: <b style={{ color: STATUS_COLORS[agg.status] || '#111827' }}>{agg.status}</b>
              {agg.completeness_label ? ` · Dataset: ${agg.completeness_label.toUpperCase()}` : ''}
              {agg.completeness_percent != null ? ` · Completeness ${agg.completeness_percent}%` : ''}
              {run?.paused_node ? ` · paused at ${run.paused_node}` : ''}
              {run?.error ? ` — ${run.error}` : ''}
            </p>
            {agg.completeness_label === 'partial' && (
              <p className="muted-note" style={{ color: '#B45309' }}>PARTIAL — this dataset must never be published as complete. Missing mandatory: {agg.missing_mandatory.join(', ') || 'none listed'}.</p>
            )}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: 6 }}>
              {[
                ['Nodes completed', `${agg.nodes_completed} / ${agg.nodes_total}`],
                ['Completed requests', agg.completed_requests],
                ['Failed requests', agg.failed_requests],
                ['Active connectors', agg.active_connectors],
                ['Records collected', agg.records_collected],
                ['Evidence records', agg.evidence_records],
                ['Verified records', agg.verified_records],
                ['Conflicting records', agg.conflicting_records],
                ['Fallback usage', agg.fallback_used],
                ['Cleanly skipped', agg.clean_skipped.length],
                ['Cache hits', agg.api_consumption.cache_hits],
                ['Cache hit rate', agg.api_consumption.cache_hit_rate != null ? `${(agg.api_consumption.cache_hit_rate * 100).toFixed(1)}%` : '—'],
                ['Measured cost', agg.estimated_cost.measured_cost_total != null ? `$${agg.estimated_cost.measured_cost_total}` : 'unknown'],
                ['Cost per business', agg.estimated_cost.cost_per_business != null ? `$${agg.estimated_cost.cost_per_business}` : '—'],
              ].map(([label, value]) => (
                <div key={label} style={{ border: '1px solid #D1D5DB', borderRadius: 6, padding: '6px 8px', background: '#fff' }}>
                  <div style={{ fontSize: 11, color: '#6B7280' }}>{label}</div>
                  <b style={{ fontSize: 13 }}>{value}</b>
                </div>
              ))}
            </div>
            <p className="muted-note">Source response times: {agg.response_times_note}</p>
            {agg.missing_optional.length > 0 && <p className="muted-note">Missing optional fields: {agg.missing_optional.join(', ')}.</p>}
            {agg.estimated_cost.tenant_scope === 'global' && (
              <p className="muted-note">Cost figures are global across tenants (usage is not yet partitioned per tenant) — do not treat them as this tenant&apos;s spend.</p>
            )}
          </Group>

          {needsConfirmation && candidates.length > 0 && (
            <Group title={`Identity needs confirmation (threshold ${IDENTITY_THRESHOLD})`}>
              <p className="muted-note">Best candidate scored below {IDENTITY_THRESHOLD} — the run paused at N002. Pick the correct business; nothing is auto-selected.</p>
              {candidates.map((c, i) => (
                <p key={`${c.domain ?? c.name ?? i}`} className="muted-note" style={{ margin: '4px 0' }}>
                  <b>{c.name ?? c.business_name}</b> — {c.domain ?? c.url ?? 'no domain'} — score {c.score ?? c.identity_confidence ?? '—'}
                  {' '}<button className="btn primary sm" onClick={() => confirmIdentity(c)} disabled={!!busy}>Confirm this identity</button>
                </p>
              ))}
            </Group>
          )}

          <Group title={`Source nodes (${rows.length})`}>
            {rows.length === 0 && <p className="muted-note">No source branches produced output yet.</p>}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: 6 }}>
              {rows.map((r) => (
                <div key={r.node_id} style={{ border: `1px solid ${STATUS_COLORS[r.node_state] || '#D1D5DB'}`, borderLeftWidth: 4, borderRadius: 6, padding: '6px 8px', background: '#fff' }}>
                  <b style={{ fontSize: 12 }}>{r.node_id} · {r.source_name}</b>
                  <div style={{ fontSize: 11, color: STATUS_COLORS[r.node_state] || '#111827' }}>{r.node_state} — adapter {r.status}</div>
                  <div style={{ fontSize: 11, color: '#6B7280' }}>quota used {r.quota_used}{r.fallback_from ? ` · fallback from ${r.fallback_from}` : ''}</div>
                  {r.errors.length > 0 && <div style={{ fontSize: 11, color: '#DC2626' }}>{r.errors[0]}</div>}
                </div>
              ))}
            </div>
            <p className="muted-note">Nodes with no output (not planned, or cleanly skipped) are shown in the full graph below.</p>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: 6 }}>
              {NODES.map((n) => {
                const state = run.states?.[n.id] ?? 'PENDING';
                return (
                  <div key={n.id} title={`${n.name} — ${n.description}`} style={{ border: `1px solid ${STATUS_COLORS[state] || '#D1D5DB'}`, borderLeftWidth: 4, borderRadius: 6, padding: '6px 8px', background: '#fff' }}>
                    <b style={{ fontSize: 12 }}>{n.id} · {n.name}</b>
                    <div style={{ fontSize: 11, color: STATUS_COLORS[state] || '#111827' }}>{state}</div>
                  </div>
                );
              })}
            </div>
          </Group>

          <Group title={`Facts with provenance (${facts.length}) — click a fact to inspect it`}>
            {facts.length === 0 && <p className="muted-note">No facts yet — they appear after N017–N021.</p>}
            {facts.slice(0, 30).map((f, i) => {
              const prov = provenanceForFact(f);
              return (
                <p key={`${f.field}-${i}`} className="muted-note" style={{ margin: '4px 0' }}>
                  <button className="link-btn" onClick={() => setSelectedFact(prov)}>{f.field}</button>
                  {' — '}{String(f.value ?? '').slice(0, 80)}
                  {prov ? <span> ({prov.source_id}, confidence {prov.confidence})</span> : <span> (no source — not verified)</span>}
                </p>
              );
            })}
            {facts.length > 30 && <p className="muted-note">Showing 30 of {facts.length} facts.</p>}
            {selectedFact && (
              <div style={{ border: '1px solid #2563EB', borderRadius: 6, padding: '8px 10px', background: '#EFF6FF', marginTop: 8 }}>
                <b style={{ fontSize: 12 }}>Provenance — {selectedFact.field}</b>
                <p className="muted-note" style={{ margin: '4px 0' }}>Value: {String(selectedFact.value ?? '')}</p>
                <p className="muted-note" style={{ margin: '4px 0' }}>source_id: <b>{selectedFact.source_id}</b> · retrieved_at: {selectedFact.retrieved_at ?? '—'} · confidence: {selectedFact.confidence ?? '—'} · verification status: <b>{selectedFact.verification_status}</b></p>
                <button className="link-btn" onClick={() => setSelectedFact(null)}>Close</button>
              </div>
            )}
          </Group>

          <Group title="Run log">
            <pre style={{ maxHeight: 220, overflow: 'auto', fontSize: 11, whiteSpace: 'pre-wrap', margin: 0 }}>
              {(run.log ?? []).join('\n')}
            </pre>
            <p className="muted-note">Outbox events: {(run.outbox ?? []).length} recorded.</p>
          </Group>
        </>
      )}
    </div>
  );
}

// Re-exported for the identity-confirmation flow: build the request
// body for a chosen candidate (same shape the server expects).
export { shapeIdentityConfirmation };
