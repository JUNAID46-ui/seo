'use client';
import { useEffect, useState } from 'react';
import { API, api } from '../lib/api';

// Internal links, on demand only. Nothing runs when the crawl
// finishes and nothing runs on page load: the analysis starts only
// when the user presses the button below (or asks in Ask AI). The
// workbook is one xlsx with 5 tabs (classifications, recommendations,
// redirects, cannibalization, clusters), never 5 separate CSVs.
// The analysis runs in-process inside wat-api, so there is no port
// and no token in the browser: every call goes through the existing
// /api/wat proxy, exactly like the spider download.
const ANALYZE_TIMEOUT_MS = 600000; // a big crawl can take a while; the button shows Analyzing… meanwhile

function shortUrl(u) {
  try {
    const p = new URL(u);
    return (p.pathname || '/') + (p.search || '');
  } catch { return u; }
}

export default function LinkingView({ id, done }) {
  const [status, setStatus] = useState(null); // {analyzed, summary} once loaded
  const [recs, setRecs] = useState([]);
  const [recsTotal, setRecsTotal] = useState(0);
  const [running, setRunning] = useState(false);
  const [preparing, setPreparing] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!done) return;
    let stop = false;
    (async () => {
      try {
        const st = await api(`/api/crawls/${id}/linking`);
        if (stop) return;
        setStatus(st);
        if (st.analyzed) {
          const r = await api(`/api/crawls/${id}/linking/recommendations?limit=100`);
          if (stop) return;
          setRecs(r.items);
          setRecsTotal(r.total);
        }
      } catch (e) { if (!stop) setError(e.message); }
    })();
    return () => { stop = true; };
  }, [id, done]);

  async function run() {
    setRunning(true);
    setError('');
    try {
      const r = await api(`/api/crawls/${id}/linking/analyze`, { method: 'POST', timeout: ANALYZE_TIMEOUT_MS });
      setStatus({ analyzed: true, summary: r.summary });
      const rec = await api(`/api/crawls/${id}/linking/recommendations?limit=100`);
      setRecs(rec.items);
      setRecsTotal(rec.total);
    } catch (e) { setError(e.message); }
    setRunning(false);
  }

  async function download() {
    setPreparing(true);
    setError('');
    try {
      const r = await fetch(`${API}/api/crawls/${id}/linking/export.xlsx`, { cache: 'no-store' });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        throw new Error(d.detail || `Linking export failed (${r.status})`);
      }
      const a = document.createElement('a');
      a.href = URL.createObjectURL(await r.blob());
      a.download = `linking-crawl-${id}.xlsx`;
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (e) { setError(e.message); }
    setPreparing(false);
  }

  if (!done) {
    return (
      <div className="page"><div className="page-inner">
        <h1>Internal links</h1>
        <p className="muted">This crawl is still running. The linking analysis runs on a finished crawl.</p>
      </div></div>
    );
  }

  const s = status?.summary;
  const cls = s?.classifications || {};
  return (
    <div className="page"><div className="page-inner">
      <h1>Internal links</h1>
      <p className="muted">Which page should link to which, plus URL classifications, redirect recommendations and cannibalization warnings. Local analysis only, no AI key. It runs only when you ask, never automatically.</p>
      {error && <p className="err">{error}</p>}
      {!status && !error && <p className="muted">Loading…</p>}
      {status && !status.analyzed && (
        <p><button className="btn solid" disabled={running} onClick={run}>{running ? 'Analyzing…' : 'Run internal linking analysis'}</button></p>
      )}
      {status?.analyzed && s && (
        <>
          <table className="g">
            <thead><tr><th>Pages checked</th><th>Valid</th><th>Invalid</th><th>Spam</th><th>Recommendations</th><th>Redirects</th><th>Cannibalization groups</th><th>Clusters</th></tr></thead>
            <tbody><tr>
              <td>{s.total_pages}</td><td>{cls.valid ?? 0}</td><td>{cls.invalid ?? 0}</td><td>{cls.spam ?? 0}</td>
              <td>{s.total_recommendations}</td><td>{s.redirects_total} ({s.redirects_301} x 301, {s.redirects_302} x 302)</td>
              <td>{s.cannibalization_groups}</td><td>{s.clusters ?? 'in workbook'}</td>
            </tr></tbody>
          </table>
          {s.cannibalization_groups > 0 && (
            <div className="notice warn">
              <b className="ink">{s.cannibalization_groups} cannibalization group(s) need a decision.</b>{' '}
              {(s.cannibalization_top || []).map((g) => (
                <span key={g.group_id}>Winner <b className="ink">{shortUrl(g.winner_url)}</b> vs pages sharing “{g.shared_keyword}” ({g.source}, {g.confidence}). </span>
              ))}
              Pick one winner; the others should link to it, not compete.
            </div>
          )}
          <div className="toolbar">
            <button className="btn solid" disabled={running} onClick={run}>{running ? 'Analyzing…' : 'Re-run analysis'}</button>
            <button className="btn" disabled={preparing} onClick={download}>{preparing ? 'Preparing…' : 'Download linking xlsx'}</button>
            <span className="muted">One workbook, 5 tabs: classifications, recommendations, redirects, cannibalization, clusters.</span>
          </div>
          <section>
            <div className="sec-h"><h2>Top recommendations</h2><span className="muted">{recsTotal} total, first {recs.length} shown</span></div>
            {recs.length ? (
              <table className="g">
                <thead><tr><th>From</th><th>To</th><th>Score</th><th>Suggested anchor</th><th>Why</th></tr></thead>
                <tbody>
                  {recs.map((r) => (
                    <tr key={r.id}>
                      <td>{shortUrl(r.source_url)}</td><td>{shortUrl(r.target_url)}</td>
                      <td>{Number(r.score).toFixed(2)}</td><td>{r.suggested_anchor || '—'}</td><td>{r.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="muted">No recommendations for this crawl.</p>
            )}
          </section>
        </>
      )}
    </div></div>
  );
}
