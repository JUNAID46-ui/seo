'use client';
import { useEffect, useState } from 'react';
import { API, api } from '../lib/api';

// Content export, on demand only. Nothing runs when the crawl
// finishes and nothing runs on page load: the export starts only
// when the user presses the button below (or asks in Ask AI). One zip
// holds one .md file per page plus index.csv, never 174 separate
// downloads. The export runs in-process inside wat-api, so there is
// no port and no token in the browser: every call goes through the
// existing /api/wat proxy, exactly like the spider download and the
// linking workbook.
const EXPORT_TIMEOUT_MS = 600000; // a big crawl can take a while; the button shows Extracting… meanwhile

function shortUrl(u) {
  try {
    const p = new URL(u);
    return (p.pathname || '/') + (p.search || '');
  } catch { return u; }
}

export default function ContentView({ id, done }) {
  const [status, setStatus] = useState(null); // {exported, summary} once loaded
  const [pages, setPages] = useState([]);
  const [pagesTotal, setPagesTotal] = useState(0);
  const [running, setRunning] = useState(false);
  const [preparing, setPreparing] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!done) return;
    let stop = false;
    (async () => {
      try {
        const st = await api(`/api/crawls/${id}/content-export`);
        if (stop) return;
        setStatus(st);
        if (st.exported) {
          const r = await api(`/api/crawls/${id}/content-export/pages?limit=100`);
          if (stop) return;
          setPages(r.items);
          setPagesTotal(r.total);
        }
      } catch (e) { if (!stop) setError(e.message); }
    })();
    return () => { stop = true; };
  }, [id, done]);

  async function run() {
    setRunning(true);
    setError('');
    try {
      const r = await api(`/api/crawls/${id}/content-export/run`, { method: 'POST', timeout: EXPORT_TIMEOUT_MS });
      setStatus({ exported: true, summary: { exported: r.exported, skipped: r.skipped, total: r.total } });
      const p = await api(`/api/crawls/${id}/content-export/pages?limit=100`);
      setPages(p.items);
      setPagesTotal(p.total);
    } catch (e) { setError(e.message); }
    setRunning(false);
  }

  async function download() {
    setPreparing(true);
    setError('');
    try {
      const r = await fetch(`${API}/api/crawls/${id}/content-export/download`, { cache: 'no-store' });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        throw new Error(d.detail || `Content export failed (${r.status})`);
      }
      const a = document.createElement('a');
      a.href = URL.createObjectURL(await r.blob());
      a.download = `content-export-crawl-${id}.zip`;
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (e) { setError(e.message); }
    setPreparing(false);
  }

  if (!done) {
    return (
      <div className="page"><div className="page-inner">
        <h1>Content export</h1>
        <p className="muted">This crawl is still running. The content export runs on a finished crawl.</p>
      </div></div>
    );
  }

  const s = status?.summary;
  return (
    <div className="page"><div className="page-inner">
      <h1>Content export</h1>
      <p className="muted">One .md file per page for moving the site off WordPress to custom pages. Each file has the page metadata (URL, title, description, H1, canonical) plus the page content, with nav, footer, sidebar and ads removed. Local extraction only, no AI key. It runs only when you ask, never automatically.</p>
      {error && <p className="err">{error}</p>}
      {!status && !error && <p className="muted">Loading…</p>}
      {status && !status.exported && (
        <p><button className="btn solid" disabled={running} onClick={run}>{running ? 'Extracting…' : 'Run content extraction'}</button></p>
      )}
      {status?.exported && s && (
        <>
          <table className="g">
            <thead><tr><th>Pages total</th><th>Exported</th><th>Skipped</th></tr></thead>
            <tbody><tr>
              <td>{s.total}</td><td>{s.exported}</td><td>{s.skipped}</td>
            </tr></tbody>
          </table>
          <div className="toolbar">
            <button className="btn solid" disabled={running} onClick={run}>{running ? 'Extracting…' : 'Re-run extraction'}</button>
            <button className="btn" disabled={preparing} onClick={download}>{preparing ? 'Preparing…' : 'Download content zip'}</button>
            <span className="muted">One zip: one .md per page + index.csv.</span>
          </div>
          <section>
            <div className="sec-h"><h2>Pages</h2><span className="muted">{pagesTotal} total, first {pages.length} shown</span></div>
            {pages.length ? (
              <table className="g">
                <thead><tr><th>Page</th><th>File</th><th>Title</th><th>Words</th><th>Status</th><th>Reason</th></tr></thead>
                <tbody>
                  {pages.map((p) => (
                    <tr key={p.url}>
                      <td>{shortUrl(p.url)}</td><td>{p.file || '—'}</td><td>{p.title || '—'}</td>
                      <td>{p.word_count}</td><td>{p.status}</td><td>{p.reason || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="muted">No pages in this export.</p>
            )}
          </section>
        </>
      )}
    </div></div>
  );
}
