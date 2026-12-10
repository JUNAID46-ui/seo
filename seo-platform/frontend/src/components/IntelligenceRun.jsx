import { useEffect, useRef, useState } from 'react';
import { NODES } from '../lib/workflowEngine.js';
import {
  startIntelligenceRun, fetchIntelligenceRun, fetchIntelligenceReport,
  approveIntelligenceRun,
} from '../lib/api.js';
import AcquisitionMonitor from './AcquisitionMonitor.jsx';
import MlopsStatus from './MlopsStatus.jsx';
import { Field, Group } from './ui.jsx';

// Intelligence run view: start a full-platform analysis (N001–N024),
// watch the workflow nodes, read the run log and the evidence /
// verification state, approve a paused run, and fetch the published
// report. Functional, not flashy: a node list/grid with status colours,
// no canvas. The run executes synchronously server-side; this view polls
// the run record until it is terminal or paused at N027.
const STATUS_COLORS = {
  COMPLETED: '#16866A',
  RUNNING: '#2563EB',
  READY: '#2563EB',
  WAITING_FOR_APPROVAL: '#B45309',
  FAILED: '#DC2626',
  BLOCKED: '#DC2626',
  SKIPPED: '#6B7280',
  PENDING: '#9AA3B2',
  RETRYING: '#B45309',
  CANCELLED: '#6B7280',
};

const TERMINAL = ['COMPLETED', 'FAILED', 'CANCELLED', 'BLOCKED'];

export default function IntelligenceRun({ notify }) {
  const [businessName, setBusinessName] = useState('Acme Studio');
  const [website, setWebsite] = useState('https://acme-studio.example');
  const [location, setLocation] = useState('Lahore');
  const [businessId, setBusinessId] = useState('');
  const [tenantId, setTenantId] = useState('');
  const [includeCompetitors, setIncludeCompetitors] = useState(false);
  const [includeCompanyResearch, setIncludeCompanyResearch] = useState(false);
  const [run, setRun] = useState(null);
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const timer = useRef(null);

  const stopPolling = () => { if (timer.current) { clearInterval(timer.current); timer.current = null; } };
  useEffect(() => stopPolling, []);

  // Poll while the run is active or waiting for approval.
  useEffect(() => {
    stopPolling();
    if (!run || TERMINAL.includes(run.status)) return undefined;
    timer.current = setInterval(async () => {
      try {
        const next = await fetchIntelligenceRun(run.run_id);
        setRun(next);
        if (TERMINAL.includes(next.status)) { stopPolling(); notify(`Intelligence run ${next.status.toLowerCase()}.`); }
      } catch { stopPolling(); }
    }, 2000);
    return stopPolling;
  }, [run?.run_id, run?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  async function start() {
    if (!businessName.trim() && !website.trim()) { setError('Enter a business name or a website URL.'); return; }
    setError(''); setReport(null); setBusy('starting');
    try {
      const started = await startIntelligenceRun({
        business_name: businessName.trim(),
        business_id: businessId.trim() || undefined,
        website: website.trim() || undefined,
        location: location.trim() || undefined,
        include_company_research: includeCompanyResearch,
        include_competitors: includeCompetitors,
      });
      setRun(started);
      notify(started.status === 'WAITING_FOR_APPROVAL' ? 'Run paused at N027 — human approval needed.' : 'Intelligence run started.');
    } catch (err) {
      setError(err.message === 'Failed to fetch' ? 'Cannot reach the PDF API.' : err.message);
    } finally { setBusy(''); }
  }

  async function refresh() {
    if (!run) return;
    setBusy('refreshing');
    try { setRun(await fetchIntelligenceRun(run.run_id)); } catch (err) { setError(err.message); } finally { setBusy(''); }
  }

  async function approve(approved) {
    if (!run) return;
    setBusy('approving');
    try {
      const next = await approveIntelligenceRun(run.run_id, approved);
      setRun(next);
      notify(approved ? 'Run approved — publishing.' : 'Run cancelled.');
    } catch (err) { setError(err.message); } finally { setBusy(''); }
  }

  async function loadReport() {
    if (!run) return;
    setBusy('report');
    try { setReport(await fetchIntelligenceReport(run.run_id)); } catch (err) { setError(err.message); } finally { setBusy(''); }
  }

  const claims = run?.claims ?? [];
  const verified = claims.filter((c) => c.verification_status === 'verified');
  const unverified = claims.filter((c) => c.verification_status !== 'verified');
  const logRef = useRef(null);
  useEffect(() => { if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight; }, [run?.log?.length]);

  return (
    <div>
      <Group title="Start an intelligence run">
        <Field label="Business name"><input className="input" value={businessName} maxLength={200} onChange={(e) => setBusinessName(e.target.value)} placeholder="Acme Studio" /></Field>
        <Field label="Website URL"><input className="input" value={website} maxLength={2000} onChange={(e) => setWebsite(e.target.value)} placeholder="https://example.com" /></Field>
        <div className="grid-2">
          <Field label="Location"><input className="input" value={location} maxLength={200} onChange={(e) => setLocation(e.target.value)} placeholder="Lahore" /></Field>
          <Field label="Business ID (tenant scope)"><input className="input" value={businessId} maxLength={200} onChange={(e) => setBusinessId(e.target.value)} placeholder="optional — e.g. biz-acme" /></Field>
        </div>
        <Field label="Tenant ID (data acquisition monitor)"><input className="input" value={tenantId} maxLength={100} onChange={(e) => setTenantId(e.target.value)} placeholder="e.g. tenant-acme — required by the acquisition API" /></Field>
        <label className="muted-note" style={{ display: 'block', marginTop: 8 }}>
          <input type="checkbox" checked={includeCompanyResearch} onChange={(e) => setIncludeCompanyResearch(e.target.checked)} /> Include company research (N005, optional)
        </label>
        <label className="muted-note" style={{ display: 'block' }}>
          <input type="checkbox" checked={includeCompetitors} onChange={(e) => setIncludeCompetitors(e.target.checked)} /> Include competitor research (N010–N011, optional)
        </label>
        <p className="muted-note">Runs N001–N024: crawl via the Website Analysis Tool (v3: spider/list mode, site_quality checks, SEO Spider raw rows; falls back to the flagged sample when the service is unreachable), evidence verification, root causes, ranked recommendations, manifest, design, render, QA, publish. N022 also fetches the WAT designed PDF (rendered via the platform Paperform) when the crawl was live. No live crawl or LLM is claimed without the service/key.</p>
        <button className="btn primary" onClick={start} disabled={!!busy}>{busy === 'starting' ? 'Starting…' : 'Start run'}</button>
        {error && <p className="muted-note" style={{ color: '#DC2626' }}>{error}</p>}
      </Group>

      {run && (
        <>
          <Group title={`Run ${run.run_id}`} action={<button className="link-btn" onClick={refresh} disabled={!!busy}>Refresh</button>}>
            <p className="muted-note">
              Status: <b style={{ color: STATUS_COLORS[run.status] || '#111827' }}>{run.status}</b>
              {run.paused_node ? ` — paused at ${run.paused_node}` : ''}
              {run.error ? ` — ${run.error}` : ''}
              {' · '}Verified claims: <b>{verified.length} / {claims.length}</b>
              {run.qa ? ` · QA min_confidence ${run.qa.min_confidence} (${run.qa.pass ? 'pass' : 'fail'})` : ''}
            </p>
            {run.status === 'WAITING_FOR_APPROVAL' && (
              <div className="row-gap" style={{ marginBottom: 8 }}>
                <button className="btn primary sm" onClick={() => approve(true)} disabled={!!busy}>Approve &amp; publish</button>
                <button className="btn ghost sm" onClick={() => approve(false)} disabled={!!busy}>Reject &amp; cancel</button>
                <span className="muted-note">QA passed but flagged/unverified claims remain — a human decides.</span>
              </div>
            )}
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

          <Group title={`Evidence & verification (${verified.length} verified, ${unverified.length} unverified)`}>
            {claims.length === 0 && <p className="muted-note">No claims yet — they appear after N013/N014.</p>}
            {claims.map((c) => (
              <p key={c.id} className="muted-note" style={{ margin: '4px 0' }}>
                <b style={{ color: c.verification_status === 'verified' ? '#16866A' : '#B45309' }}>{c.verification_status === 'verified' ? 'Verified' : 'Unverified'}</b>
                {' — '}{c.text || c.claim || c.id}
                {c.reason ? <span> ({c.reason})</span> : null}
              </p>
            ))}
            <p className="muted-note">Rule (N014): verified only with ≥ 1 independent SUPPORTS at confidence ≥ 0.8 and no unresolved CONTRADICTS. Only verified claims are labelled verified in the published report.</p>
          </Group>

          <Group title="Run log">
            <pre ref={logRef} style={{ maxHeight: 220, overflow: 'auto', fontSize: 11, whiteSpace: 'pre-wrap', margin: 0 }}>
              {(run.log ?? []).join('\n')}
            </pre>
            <p className="muted-note">Outbox events: {(run.outbox ?? []).length} recorded (node_state_changed + feedback/retry events).</p>
          </Group>

          {run.status === 'COMPLETED' && (
            <Group title="Published report">
              <p className="muted-note">Artifact: <b>{run.artifact_id || `art-${run.run_id}`}</b>{run.pdf_path ? ` — ${run.pdf_path}` : ' — PDF rendered server-side; see the run record for the path.'}</p>
              {run.designed_pdf_path && <p className="muted-note">Designed PDF (WAT v3, rendered via the platform Paperform): <b>{run.designed_pdf_path}</b></p>}
              <button className="btn primary sm" onClick={loadReport} disabled={!!busy}>{busy === 'report' ? 'Loading…' : 'Load published manifest'}</button>
              {report?.manifest && (
                <div style={{ marginTop: 8 }}>
                  <p className="muted-note"><b>{report.manifest.document?.title}</b> — {report.manifest.sections?.length} sections, {(report.manifest.chart_datasets ?? []).length} chart datasets, {(report.manifest.ranked_recommendations ?? []).length} ranked recommendations.</p>
                  {(report.manifest.ranked_recommendations ?? []).slice(0, 5).map((r) => (
                    <p key={r.id} className="muted-note" style={{ margin: '4px 0' }}>#{r.rank} · {r.title} — score {Number(r.score ?? 0).toFixed(4)}</p>
                  ))}
                </div>
              )}
            </Group>
          )}
        </>
      )}

      {/* Data Acquisition Monitor (spec Section 22) — same tenant id as
          above; it fetches nothing until a tenant id is set. The run id
          is an acquisition run id (acq-…), typed in the monitor itself —
          intelligence run ids (run-…) are a different system. */}
      <AcquisitionMonitor tenantId={tenantId.trim()} notify={notify} />
      <MlopsStatus />
    </div>
  );
}
