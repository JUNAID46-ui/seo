'use client';
import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { api, STUDIO } from '../lib/api';
import { Frame, Grid, Health, ThemeToggle, date, plural } from '../components/ui';

const PAGE_SIZE = 100; // matches the /api/sites/{id}/crawls default limit (api/main.py)

export default function Sites() {
  const router = useRouter();
  const [sites, setSites] = useState(null);
  const [error, setError] = useState('');
  const [cur, setCur] = useState(null);
  const [deleting, setDeleting] = useState(null);
  // Crawl history for the selected site (round 35): the sites list only
  // shows each site's latest crawl, so older crawls had no UI delete
  // path. The panel below the grid lists them newest first, with the
  // same delete flow as the grid's Delete button.
  const [hist, setHist] = useState(null);
  const [histCur, setHistCur] = useState(null);
  // Paginated like the Urls view (P2-07) and SpiderView: one page of
  // history rows at a time, newest first. The round-35 panel fetched the
  // default page of 100 with no pager, so crawls past the first 100 had
  // no UI delete path; the pager below gives every page one.
  const [histPage, setHistPage] = useState(0);
  // Loading state for the history fetch, same shape as the Urls view
  // (CrawlView `loading`): true while a fetch is in flight, false when
  // it settles — success or error — so rapid pager clicks cannot fire
  // overlapping fetches. The pager buttons below disable on it.
  const [histLoading, setHistLoading] = useState(false);
  // Only the newest history request may write state: clicking through
  // sites quickly used to let a slow response for the previous site land
  // last and show its crawls under the newly selected site.
  const histReq = useRef(0);
  const load = () => api('/api/sites').then((s) => { setSites(s); setCur((c) => c ?? s[0]?.id); }).catch((e) => setError(e.message));
  const loadHistory = (siteId, page = histPage) => {
    if (!siteId) { setHist(null); return Promise.resolve(); }
    const req = ++histReq.current;
    setHistLoading(true);
    return api(`/api/sites/${siteId}/crawls?limit=${PAGE_SIZE}&offset=${page * PAGE_SIZE}`).then((d) => {
      if (req !== histReq.current) return;
      // The page fell past the end after a delete: fall back to the first
      // page instead of showing an empty grid for a site with crawls.
      if (!(d.rows || []).length && (d.total || 0) > 0 && page > 0) { setHistPage(0); return; }
      const ids = (d.rows || []).map((r) => r.id);
      setHist(d); setHistCur((c) => (ids.includes(c) ? c : ids[0] ?? null));
    }).catch((e) => { if (req === histReq.current) setError(e.message); })
      .finally(() => { if (req === histReq.current) setHistLoading(false); });
  };
  useEffect(() => { load(); }, []);
  useEffect(() => { if (cur) loadHistory(cur, histPage); }, [cur, histPage]);
  // Changing site re-scopes the history, so go back to the first page.
  const selectSite = (id) => { if (id === cur) return; setHistPage(0); setHistCur(null); setCur(id); };
  // P3-11 follow-up: delete a crawl from the list or the history panel.
  // The API refuses a queued/running crawl with 409 ("cancel it first"),
  // which lands in the same error slot as a load failure. A 404 means
  // the crawl is already gone, so both lists are just reloaded.
  const delCrawl = async (crawlId, domain, siteId) => {
    if (!crawlId || deleting) return;
    if (!window.confirm(`Delete crawl #${crawlId} for ${domain}? This removes the crawl and all its pages, issues and stored data. It cannot be undone.`)) return;
    setDeleting(crawlId);
    setError('');
    try {
      await api(`/api/crawls/${crawlId}`, { method: 'DELETE' });
      await load();
      await loadHistory(siteId);
    } catch (e) {
      if (/not found|404/i.test(e.message)) { await load(); await loadHistory(siteId); }
      else setError(e.message);
    } finally {
      setDeleting(null);
    }
  };
  const del = (r) => r.last_crawl && delCrawl(r.last_crawl.id, r.domain, r.id);
  const open = (r) => r.last_crawl && router.push(`/crawls/${r.last_crawl.id}`);
  const openCrawl = (r) => router.push(`/crawls/${r.id}`);
  const rows = (sites || []).map((s) => {
    const k = s.last_crawl?.counts || {};
    return { ...s, health: s.last_crawl?.health ?? null, crit: k.Critical ?? null, quick: k['Quick win'] ?? null, total: s.last_crawl ? Object.values(k).reduce((a, b) => a + b, 0) : null, when: s.last_crawl?.started_at };
  });
  const curSite = (sites || []).find((s) => s.id === cur);
  const histRows = hist?.rows || [];
  const histTotal = hist?.total || 0;
  const histPageCount = Math.max(1, Math.ceil(histTotal / PAGE_SIZE));
  return (
    <Frame
      rail={<div className="rail-group"><Link href="/" className="on"><span>All sites</span><span className="c">{sites?.length ?? ''}</span></Link><Link href="/new"><span>New audit</span><span className="k">n</span></Link><Link href="/spider"><span>SEO Spider</span></Link>{STUDIO && <a href={STUDIO} target="_blank" rel="noopener noreferrer"><span>PDF Studio</span></a>}</div>}
      crumb={<b>All sites</b>}
      actions={<><ThemeToggle /><Link className="btn solid" href="/new">New audit</Link></>}
      status={<span>{sites ? plural(sites.length, 'site') : 'loading'}</span>}
    >
      <div className="toolbar"><span className="count-label">Latest crawl per site. Click a row to see its history, Enter or double click opens the crawl.</span></div>
      {error && <p className="err" style={{ padding: 12 }}>{error}</p>}
      {!sites && !error && <p className="muted" style={{ padding: 12 }}>Loading sites…</p>}
      {sites && !sites.length && (
        <div className="empty-state">
          <h2>No audits yet</h2>
          <p className="muted">Start an audit to crawl a site, trace its problems to root causes and get a prioritised fix list.</p>
          <Link className="btn solid" href="/new">Start your first audit</Link>
        </div>
      )}
      {sites?.length > 0 && <Grid className="fit" rows={rows} rowKey={(r) => r.id} cursor={cur} onCursor={selectSite} onOpen={open} empty="No sites yet. Start a new audit." cols={[
        { key: 'domain', label: 'Site', cell: (r) => <span className="ink">{r.domain}</span>, w: 220 },
        { key: 'client_name', label: 'Client' },
        { key: 'cms', label: 'Platform' },
        { key: 'when', label: 'Last crawl', cell: (r) => (r.last_crawl ? `${date(r.when)}  #${r.last_crawl.id}${r.last_crawl.status !== 'done' ? `  ${r.last_crawl.status}` : ''}` : '') },
        { key: 'health', label: 'Health', r: true, cell: (r) => <Health value={r.health} /> },
        { key: 'crit', label: 'Critical', r: true, cell: (r) => (r.crit ? <span style={{ color: 'var(--crit)' }}>{r.crit}</span> : r.crit) },
        { key: 'quick', label: 'Quick wins', r: true },
        { key: 'total', label: 'Problems', r: true },
        // Delete button per row, same flow as the detail view: one click
        // per row, stopPropagation so the row is not opened instead. No
        // crawl yet means no button.
        { key: 'del', label: '', cell: (r) => (r.last_crawl ? <button className="btn" disabled={deleting === r.last_crawl.id} onClick={(e) => { e.stopPropagation(); del(r); }} onDoubleClick={(e) => e.stopPropagation()}>{deleting === r.last_crawl.id ? 'Deleting…' : 'Delete'}</button> : '') },
      ]} />}
      {curSite && (
        <>
          <div className="toolbar section-bar"><b className="ink">Crawl history</b><span className="count-label">{curSite.domain}{hist ? `, ${plural(hist.total, 'crawl')}` : ''}. Double click or Enter opens a crawl.</span></div>
          {hist && <Grid rows={histRows} rowKey={(r) => r.id} cursor={histCur} onCursor={setHistCur} onOpen={openCrawl} active={false} empty="No crawls for this site yet." indexOffset={histPage * PAGE_SIZE} cols={[
            { key: 'id', label: 'Crawl', cell: (r) => `#${r.id}`, w: 80 },
            { key: 'status', label: 'Status', cell: (r) => <span><i className={`dot ${r.status}`} /> {r.status}</span> },
            { key: 'started_at', label: 'Started', cell: (r) => (r.started_at ? date(r.started_at) : '') },
            { key: 'finished_at', label: 'Finished', cell: (r) => (r.finished_at ? date(r.finished_at) : '') },
            { key: 'health', label: 'Health', r: true, cell: (r) => <Health value={r.health} /> },
            // Same delete flow as the sites grid: confirm, "Deleting…"
            // while in flight, both lists reload on success. Clicking
            // the row itself (not Delete) opens the crawl detail.
            { key: 'del', label: '', cell: (r) => <button className="btn" disabled={deleting === r.id} onClick={(e) => { e.stopPropagation(); delCrawl(r.id, curSite.domain, curSite.id); }} onDoubleClick={(e) => e.stopPropagation()}>{deleting === r.id ? 'Deleting…' : 'Delete'}</button> },
          ]} />}
          {hist && (
            <div className="toolbar">
              <span className="count-label">{histTotal ? `Showing ${histPage * PAGE_SIZE + 1} to ${Math.min(histTotal, (histPage + 1) * PAGE_SIZE)} of ${histTotal}` : 'No crawls for this site yet.'}</span>
              <span style={{ marginLeft: 'auto' }} />
              <button className="btn" disabled={histPage === 0 || histLoading} onClick={() => setHistPage(histPage - 1)}>Previous</button>
              <span className="count-label">Page {histPage + 1} of {histPageCount}</span>
              <button className="btn" disabled={histPage + 1 >= histPageCount || histLoading} onClick={() => setHistPage(histPage + 1)}>Next</button>
            </div>
          )}
        </>
      )}
    </Frame>
  );
}
