'use client';
import { useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { API, api } from '../../lib/api';
import { Grid, Status, ThemeToggle, downloadCsv, downloadFrom, plural, shortUrl, typing } from '../ui';
import { buildTabs, derive } from './tabs';

const PAGE_SIZE = 100; // matches the spider /pages + /images + /external + /sitemaps default limit (api/spider.py)

export default function SpiderView({ id }) {
  const router = useRouter();
  const path = usePathname();
  const sp = useSearchParams();
  const tabKey = sp.get('tab') || 'internal';
  const filterName = sp.get('f') || 'All';
  const cursor = sp.get('u');
  // Paginated like the Urls view (P2-07): one page of spider rows at a
  // time. Tab filters and search run over the loaded page; the totals
  // come from the API envelope.
  const [page, setPage] = useState(0);
  const [pageLoading, setPageLoading] = useState(false);
  const [ready, setReady] = useState(false);
  const go = (o) => {
    // Changing tab or filter re-scopes the rows, so go back to the first
    // page; cursor-only moves (inspector open/close) keep the page.
    if (o.tab !== undefined || o.f !== undefined) setPage(0);
    const q = new URLSearchParams(window.location.search);
    Object.entries(o).forEach(([k, v]) => (v == null || v === '' ? q.delete(k) : q.set(k, v)));
    router.replace(`${path}?${q}`, { scroll: false });
  };

  const [status, setStatus] = useState(null);
  const [lines, setLines] = useState([]);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [search, setSearch] = useState('');
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState('');
  const next = useRef(0);

  useEffect(() => {
    // Same guards as CrawlView's poller: nothing lands after unmount, and
    // a failed poll is cleared by the next good one.
    let stop = false;
    let timer = null;
    let pollFailed = false;
    next.current = 0;
    async function tick() {
      try {
        const p = await api(`/api/crawls/${id}/progress?since=${next.current}`);
        if (stop) return;
        next.current = p.next;
        if (pollFailed) { pollFailed = false; setError(''); }
        if (p.lines.length) setLines((l) => [...l, ...p.lines]);
        setStatus(p.status);
        if (p.status === 'done' || p.status === 'failed') {
          if (p.error) setError(p.error);
          if (p.status === 'done') {
            // The four spider row endpoints are paginated (P2-05) and
            // load one page at a time in the effect below, so only the
            // summary and issues are fetched here.
            const [summary, issues] = await Promise.all(['', '/issues'].map((x) => api(`/api/crawls/${id}${x}`)));
            if (stop) return;
            setData({ summary, pages: [], pagesTotal: 0, external: [], externalTotal: 0, images: [], imagesTotal: 0, sitemaps: [], sitemapsTotal: 0, issues });
            setReady(true);
          }
          return;
        }
      } catch (e) {
        if (stop) return;
        pollFailed = true;
        setError(e.message);
      }
      if (!stop) timer = setTimeout(tick, 1500);
    }
    tick();
    return () => { stop = true; clearTimeout(timer); };
  }, [id]);

  // Spider /pages, /images, /external and /sitemaps, one page at a time
  // (P2-05, same pattern as the Urls view). All four sources are fetched
  // for the current page offset; the grid shows whichever source the
  // active tab uses. The old code fetched /external and /sitemaps with no
  // limit, so a crawl with a huge external-link or sitemap set returned
  // every row in one payload.
  // The first load (and every return to page 1) fetches all four sources,
  // because the overview panel shows every tab's total. Turning pages
  // after that only fetches the source the active tab shows: the old code
  // made four requests per page turn and threw three of them away.
  const activeSource = (() => {
    const t = tabKey === 'custom' ? null : tabKey;
    if (t === 'images' || t === 'external' || t === 'sitemaps') return t;
    return 'pages';
  })();
  useEffect(() => {
    if (!ready) return;
    let stop = false;
    setPageLoading(true);
    const q = `limit=${PAGE_SIZE}&offset=${page * PAGE_SIZE}`;
    const names = page === 0 ? ['pages', 'images', 'external', 'sitemaps'] : [activeSource];
    Promise.all(names.map((n) => api(`/api/crawls/${id}/spider/${n}?${q}`))).then((res) => {
      if (stop) return;
      const got = Object.fromEntries(names.map((n, i) => [n, res[i]]));
      // The page fell past the end of the active source: fall back to the
      // first page instead of showing an empty grid for a source with rows.
      const active = got[activeSource] || got.pages;
      if (active && !(active.rows || []).length && (active.total || 0) > 0 && page > 0) { setPage(0); return; }
      setData((d) => {
        if (!d) return d;
        const nd = { ...d };
        for (const n of names) { nd[n] = got[n].rows ?? []; nd[`${n}Total`] = got[n].total ?? 0; }
        return nd;
      });
      setPageLoading(false);
    }).catch((e) => { if (!stop) { setError(e.message); setPageLoading(false); } });
    return () => { stop = true; };
  }, [id, ready, page, page === 0 ? '' : activeSource]);

  // derive() runs over the loaded page only (P2-05): duplicate, orphan and
  // canonical-target checks are page-scoped on crawls over 100 pages.
  const d = useMemo(() => (data ? derive(data.pages, data.issues) : null), [data]);
  const tabs = useMemo(() => (d ? buildTabs(d) : []), [d]);
  const src = (t) => (!data ? [] : t.source === 'external' ? data.external : t.source === 'images' ? data.images : t.source === 'sitemaps' ? data.sitemaps : data.pages.filter(t.base || (() => true)));
  const tab = tabs.find((t) => t.key === tabKey) || tabs[0];
  const isCustom = tabKey === 'custom';

  // Pager state for the active tab (P2-05): all four spider sources are
  // paginated now, so every tab shows one page with a pager.
  const paged = tab?.source === 'pages' || tab?.source === 'images' || tab?.source === 'external' || tab?.source === 'sitemaps';
  const sourceTotal = !data ? 0 : tab?.source === 'images' ? (data.imagesTotal ?? data.images.length) : tab?.source === 'pages' ? (data.pagesTotal ?? data.pages.length) : tab?.source === 'external' ? (data.externalTotal ?? data.external.length) : tab?.source === 'sitemaps' ? (data.sitemapsTotal ?? data.sitemaps.length) : src(tab).length;
  const pageCount = Math.max(1, Math.ceil(sourceTotal / PAGE_SIZE));

  const rows = useMemo(() => {
    if (!tab || isCustom) return [];
    const f = (tab.filters.find((x) => x[0] === filterName) || tab.filters[0])[1];
    const q = search.toLowerCase();
    return src(tab).filter((r) => f(r) && (!q || JSON.stringify(r).toLowerCase().includes(q)));
  }, [tab, filterName, search, data, isCustom]);

  // Full report download: the whole Spider report (all 21 tabs plus
  // summary and issues) as one xlsx workbook with a tab per report,
  // built by the API from the stored crawl data. Same fetch base as
  // every other SpiderView call (dashboard/lib/api.js): the
  // same-origin proxy adds the API token server-side, so the browser
  // never sees it. A failure shows a plain error above the tabs
  // instead of navigating away or staying silent.
  async function downloadFullReport() {
    setExporting(true);
    setExportError('');
    try {
      await downloadFrom(`${API}/api/crawls/${id}/spider/export-full.xlsx`, `spider-export-crawl-${id}.xlsx`, 'Full report export');
    } catch (e) {
      setExportError(e.message);
    }
    setExporting(false);
  }

  // [ and ] switch tabs, / focuses search, e exports, Esc closes the lower pane
  useEffect(() => {
    const h = (e) => {
      if (typing(e) || e.ctrlKey || e.metaKey || e.altKey) return;
      const keys = [...tabs.map((t) => t.key), 'custom'];
      const i = keys.indexOf(tabKey);
      if (e.key === ']') go({ tab: keys[(i + 1) % keys.length], f: null, u: null });
      if (e.key === '[') go({ tab: keys[(i - 1 + keys.length) % keys.length], f: null, u: null });
      if (e.key === '/') { e.preventDefault(); document.getElementById('spider-q')?.focus(); }
      if (e.key === 'e' && tab && !isCustom) downloadCsv(`${tab.key}-${filterName}.csv`.replace(/\s+/g, '_'), tab.cols, rows);
      if (e.key === 'Escape' && cursor) go({ u: null });
    };
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  });

  const site = data?.summary?.site?.domain;
  const urlCount = data?.pagesTotal ?? 0;
  const avgMs = data ? Math.round(data.pages.filter((p) => p.response_ms).reduce((a, p) => a + p.response_ms, 0) / Math.max(1, data.pages.filter((p) => p.response_ms).length)) : 0;
  const mode = data?.summary?.stats?.probes?.list_mode ? 'List mode' : 'Spider mode';

  return (
    <div className="spider">
      <header className="appbar">
        <Link href="/spider" className="brand">SEO Spider</Link>
        <div className="crumb"><b>{site || '...'}</b><span>crawl #{id}</span></div>
        <span style={{ marginLeft: 'auto' }} />
        <Link className="btn" href={`/crawls/${id}`}>Open in audit workbench</Link>
        <ThemeToggle />
        {tab && !isCustom && <button className="btn solid" title="Exports the rows on this page" onClick={() => downloadCsv(`${tab.key}-${filterName}.csv`.replace(/\s+/g, '_'), tab.cols, rows)}>Export tab</button>}
        {tab && !isCustom && <button className="btn" title="Downloads the whole Spider report: all 21 tabs plus summary and issues as one xlsx workbook with a tab per report" disabled={exporting} onClick={downloadFullReport}>{exporting ? 'Exporting…' : 'Download full report'}</button>}
      </header>

      {!data ? (
        <div className="page"><div className="page-inner">
          <h1>{status === 'failed' ? 'Crawl stopped' : 'Crawling'}</h1>
          {error && <p className="err">{error}</p>}
          <div className="logbox" style={{ padding: 0 }}>{lines.slice(-20).map((l) => l.msg).join('\n')}</div>
        </div></div>
      ) : (
        <>
          {exportError && <p className="err" style={{ padding: '8px 12px 0' }}>{exportError}</p>}
          <nav className="sp-tabs">
            {tabs.map((t) => <button key={t.key} className={t.key === tabKey ? 'on' : ''} onClick={() => go({ tab: t.key, f: null, u: null })}>{t.label}</button>)}
            <button className={isCustom ? 'on' : ''} onClick={() => go({ tab: 'custom', f: null, u: null })}>Custom Search / Extraction</button>
          </nav>
          <div className="sp-body">
            <section className="sp-main">
              {isCustom ? <Custom id={id} onPick={(u) => go({ u })} cursor={cursor} /> : <>
                <div className="toolbar">
                  <label className="count-label" htmlFor="sp-filter">Filter</label>
                  <select id="sp-filter" value={filterName} onChange={(e) => go({ f: e.target.value, u: null })} style={{ width: 'auto', height: 26 }}>
                    {tab.filters.map(([n, f]) => <option key={n} value={n}>{n} ({src(tab).filter(f).length})</option>)}
                  </select>
                  <div className="query grow"><span>search</span><input id="spider-q" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search any column in this tab" spellCheck={false} /></div>
                  <span className="count-label">{paged ? `${rows.length} rows on this page` : `${rows.length} rows`}</span>
                </div>
                {pageLoading && paged && !rows.length ? <p className="muted" style={{ padding: 12 }}>Loading rows…</p>
                  : <Grid rows={rows} cols={tab.cols} rowKey={(r) => r.url || r.src} cursor={cursor} onCursor={(k) => go({ u: k })} onOpen={(r) => go({ u: r.url || r.first_page })} empty="No URLs match this filter." indexOffset={paged ? page * PAGE_SIZE : 0} />}
                {paged && (
                  <div className="toolbar">
                    <span className="count-label">{sourceTotal ? `Showing ${page * PAGE_SIZE + 1} to ${Math.min(sourceTotal, (page + 1) * PAGE_SIZE)} of ${sourceTotal}` : 'No rows.'}</span>
                    <span style={{ marginLeft: 'auto' }} />
                    <button className="btn" disabled={page === 0 || pageLoading} onClick={() => setPage(page - 1)}>Previous</button>
                    <span className="count-label">Page {page + 1} of {pageCount}</span>
                    <button className="btn" disabled={page + 1 >= pageCount || pageLoading} onClick={() => setPage(page + 1)}>Next</button>
                  </div>
                )}
              </>}
              {cursor && tab?.source !== 'images' && tab?.source !== 'external' && <Detail id={id} url={cursor} close={() => go({ u: null })} />}
              {cursor && tab?.source === 'images' && <ImagePane img={data.images.find((i) => i.src === cursor)} pages={data.pages} close={() => go({ u: null })} />}
            </section>
            <aside className="sp-overview">
              <div className="rail-head" style={{ padding: '8px 10px 4px' }}>Overview</div>
              {tabs.map((t) => {
                const base = src(t);
                // Tab totals are the API totals for paginated sources, not
                // the loaded page (P2-05); the filter counts below stay
                // page-scoped, like the grid.
                const tabTotal = t.source === 'pages' ? (data.pagesTotal ?? base.length) : t.source === 'images' ? (data.imagesTotal ?? base.length) : t.source === 'external' ? (data.externalTotal ?? base.length) : t.source === 'sitemaps' ? (data.sitemapsTotal ?? base.length) : base.length;
                return (
                  <div key={t.key} className="ov-group">
                    <div className={`ov-tab ${t.key === tabKey ? 'on' : ''}`} onClick={() => go({ tab: t.key, f: null, u: null })}><span>{t.label}</span><span className="num">{tabTotal}</span></div>
                    {t.key === tabKey && t.filters.slice(1).map(([n, f]) => {
                      const c = base.filter(f).length;
                      return <div key={n} className={`ov-f ${n === filterName ? 'on' : ''} ${c ? '' : 'zero'}`} onClick={() => go({ f: n, u: null })}>
                        <span>{n}</span><span className="num">{c} <span className="faint">{base.length ? Math.round((100 * c) / base.length) : 0}%</span></span></div>;
                    })}
                  </div>);
              })}
            </aside>
          </div>
        </>
      )}
      <footer className="statusbar">
        <span>{mode}</span><span><i className={`dot ${status || ''}`} />{status === 'done' ? 'Completed' : status || 'loading'}</span>
        {data && <><span>{plural(urlCount, 'URL')}</span><span title="Mean response time of the URLs loaded on this page of results">Average response {avgMs} ms (this page)</span><span>{plural(data.externalTotal ?? data.external.length, 'external link')}</span><span>{plural(data.imagesTotal ?? data.images.length, 'image')}</span></>}
        <span className="right"><kbd>[</kbd> <kbd>]</kbd> tabs <kbd>j</kbd>/<kbd>k</kbd> rows <kbd>/</kbd> search <kbd>e</kbd> export</span>
      </footer>
    </div>
  );
}

/* ---------- Lower pane: URL details like a desktop crawler ---------- */
function Detail({ id, url, close }) {
  const [d, setD] = useState(null);
  const [tab, setTab] = useState('details');
  useEffect(() => {
    // Only the newest request may land (j / k through rows fires one per row).
    let stop = false;
    setD(null);
    api(`/api/crawls/${id}/url?u=${encodeURIComponent(url)}`).then((x) => { if (!stop) setD(x); }).catch((e) => { if (!stop) setD({ error: e.message }); });
    return () => { stop = true; };
  }, [id, url]);
  const p = d?.page;
  const kv = (rows) => <div className="kv">{rows.filter(Boolean).map(([k, v]) => [<div key={k + 'k'}>{k}</div>, <div key={k + 'v'}>{v ?? <span className="faint">-</span>}</div>])}</div>;
  const tabs = p ? [['details', 'URL Details'], ['inlinks', `Inlinks ${d.inlinks.length}`], ['outlinks', `Outlinks ${d.outlinks.length}`], ['images', `Images ${(p.image_list || []).length}`],
    ['resources', 'Resources'], ['headers', 'HTTP Headers'], ['serp', 'SERP Snippet'], ['render', 'Rendered vs Raw'], ['issues', `Problems ${d.issues.length}`]] : [];
  const title = p?.title || '', meta = p?.meta_description || '';
  return (
    <div className="inspector" style={{ height: '44%' }}>
      <div className="tabs">{tabs.map(([k, l]) => <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}</button>)}<button className="x" onClick={close}>Close</button></div>
      <div className="scroll">
        {!d && <p className="muted" style={{ padding: 10 }}>Loading {shortUrl(url)}</p>}
        {d?.error && <p className="err" style={{ padding: 10 }}>{d.error}</p>}
        {p && tab === 'details' && kv([
          ['Address', <span className="u" key="u">{p.url}</span>], ['Status code', <Status code={p.status} key="s" />], ['Indexability', p.indexable ? 'Indexable' : p.index_reason],
          ['Title 1', title && `${title} (${title.length} characters)`], ['Meta description 1', meta && `${meta} (${meta.length} characters)`],
          ['H1', (p.h1 || []).join(' | ')], ['Headings outline', (p.heads || []).slice(0, 12).map((h) => `H${h.l}${h.z !== 'main' ? ` [${h.z}]` : ''} ${h.t}`).join('  /  ')],
          ['Canonical', p.canonical_url || 'none'], ['Meta robots', p.meta_robots || 'none'], ['X-Robots-Tag', p.x_robots], ['Language', p.lang],
          ['Crawl depth', p.depth], ['First found on', p.found_from], ['Word count', p.word_count], ['Response time', p.response_ms != null && `${p.response_ms} ms`],
          ['Size', p.bytes && `${(p.bytes / 1024).toFixed(1)} KB`], ['Template', p.template], ['Schema types', (p.schema || '')],
          ['og:site_name / og:type', [p.og?.['og:site_name'], p.og?.['og:type']].filter(Boolean).join(' / ')], ['Phones / hours', [(p.nap?.phones || []).join(', '), (p.nap?.hours || []).join(', ')].filter(Boolean).join('  /  ')],
          ['Leaked code', (p.flags || []).filter((f) => f.kind !== 'Content block').map((f) => f.match).join(', ')],
        ])}
        {d && p && tab === 'inlinks' && <Grid active={false} rows={d.inlinks} rowKey={(r, i) => i} cols={[{ key: 'from', label: 'From', cls: 'u', cell: (r) => shortUrl(r.from) }, { key: 'anchor', label: 'Anchor text' }, { key: 'zone', label: 'Link position' }, { key: 'nofollow', label: 'Follow', cell: (r) => (r.nofollow ? 'nofollow' : 'follow') }]} />}
        {d && p && tab === 'outlinks' && <Grid active={false} rows={d.outlinks} rowKey={(r, i) => i} cols={[{ key: 'to', label: 'To', cls: 'u', cell: (r) => (r.internal ? shortUrl(r.to) : r.to) }, { key: 'status', label: 'Status', cell: (r) => (r.status !== undefined ? <Status code={r.status} /> : '') }, { key: 'anchor', label: 'Anchor text' }, { key: 'zone', label: 'Link position' }, { key: 'internal', label: 'Type', cell: (r) => (r.internal ? 'internal' : 'external') }]} />}
        {p && tab === 'images' && <Grid active={false} rows={p.image_list || []} rowKey={(r, i) => i} cols={[{ key: 'src', label: 'Image', cls: 'u', cell: (r) => shortUrl(r.src) }, { key: 'alt', label: 'Alt', cell: (r) => (r.alt == null ? <span className="faint">missing</span> : r.alt || <span className="faint">empty</span>) }, { key: 'w', label: 'Width' }, { key: 'h', label: 'Height' }, { key: 'loading', label: 'Loading' }]} />}
        {p && tab === 'resources' && kv([['Scripts', p.resources?.scripts], ['Stylesheets', p.resources?.styles], ['Iframes', p.resources?.iframes], ['Forms', p.resources?.forms],
          ['Third party hosts', (p.resources?.third_party || []).join(', ')], ['Heavy widgets', (p.resources?.heavy || []).join(', ')], ['Analytics', p.resources?.analytics ? 'Yes' : 'No'],
          ['Plugin versions', Object.entries(p.resources?.versions || {}).map(([k, v]) => `${k} ${v}`).join(', ')], ['Generator', (p.og?.generator || []).join(', ')]])}
        {p && tab === 'headers' && kv(Object.entries(p.http_headers || {}).map(([k, v]) => [k, v]))}
        {p && tab === 'serp' && <div style={{ padding: 14, maxWidth: 620 }}>
          <div className="muted mono" style={{ fontSize: 12 }}>{p.url.replace(/^https?:\/\//, '').replace(/\/$/, '').split('/').join(' › ')}</div>
          <div style={{ color: 'var(--s3)', fontSize: 18, margin: '3px 0' }}>{title.length > 60 ? title.slice(0, 57) + '...' : title || <span className="err">Missing title</span>}</div>
          <div style={{ fontSize: 13 }}>{meta ? (meta.length > 155 ? meta.slice(0, 152) + '...' : meta) : <span className="faint">No meta description: Google will pick text from the page</span>}</div>
          <p className="muted" style={{ fontSize: 12, marginTop: 10 }}>Title {title.length} of about 60 characters. Description {meta.length} of about 155 characters. Google truncates by pixel width, so treat these as estimates.</p>
        </div>}
        {p && tab === 'render' && kv([['Words', `HTML ${p.rendered?.raw_words ?? p.word_count ?? '-'}  /  rendered ${p.rendered?.words ?? 'not rendered'}  /  mobile ${p.mobile?.words ?? 'not sampled'}`],
          ['Title', `HTML "${p.rendered?.raw_title ?? p.title ?? ''}"  /  rendered "${p.rendered?.title ?? '-'}"`], ['Internal links', `HTML ${p.outlinks}  /  rendered ${p.rendered?.links ?? '-'}`],
          ['Crawled in a browser', p.rendered?.mode === 'js' ? 'Yes' : 'No'], ['Framework hint', p.tech?.framework], ['Empty root element', p.tech?.empty_root && `#${p.tech.empty_root}`]])}
        {d && tab === 'issues' && <table className="g" style={{ width: '100%' }}><tbody>{d.issues.length ? d.issues.map((i) => <tr key={i.id}><td>{i.title}</td><td className="muted">{i.module}</td><td className="muted">{i.category}</td></tr>) : <tr><td className="muted">No problems on this URL.</td></tr>}</tbody></table>}
      </div>
    </div>
  );
}

function ImagePane({ img, pages, close }) {
  if (!img) return null;
  return (
    <div className="inspector" style={{ height: '30%' }}>
      <div className="tabs"><button className="on">Image Details</button><button className="x" onClick={close}>Close</button></div>
      <div className="scroll"><div className="kv">
        {[['Image', <span className="u" key="s">{img.src}</span>], ['File name', img.file], ['Alt text', img.alt == null ? 'missing' : img.alt || 'empty (decorative)'], ['Alt variants', img.alt_variants],
          ['Used on pages', img.pages], ['Pages without alt', img.missing_alt], ['Pages without size attributes', img.no_size], ['Lazy loaded on', img.lazy], ['First seen on', <span className="u" key="f">{img.first_page}</span>]]
          .map(([k, v]) => [<div key={k + 'k'}>{k}</div>, <div key={k + 'v'}>{v}</div>])}
      </div></div>
    </div>
  );
}

/* ---------- Custom Search and Custom Extraction ---------- */
function Custom({ id, onPick, cursor }) {
  const [f, setF] = useState({ kind: 'search', mode: 'contains', query: '', attribute: '', scope: 'html' });
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  async function run(e) {
    e.preventDefault();
    setBusy(true); setError('');
    const t0 = performance.now();
    try {
      const r = await api(`/api/crawls/${id}/spider/custom`, { method: 'POST', body: JSON.stringify({ ...f, attribute: f.attribute || null }) });
      setRes({ ...r, ms: Math.round(performance.now() - t0) });
    } catch (err) { setError(err.message); }
    setBusy(false);
  }
  const cols = [{ key: 'url', label: 'Address', cls: 'u', w: 300, cell: (r) => shortUrl(r.url), csv: (r) => r.url }, { key: 'matches', label: f.kind === 'search' ? 'Matches' : 'Values', r: true },
    { key: 'values', label: f.kind === 'search' ? 'Sample' : 'Extracted', w: 420, cell: (r) => r.values.join(' | '), csv: (r) => r.values.join(' | ') }];
  return (
    <>
      <form className="toolbar" onSubmit={run}>
        <select value={f.kind} onChange={set('kind')} style={{ width: 'auto', height: 26 }}><option value="search">Custom Search</option><option value="extract">Custom Extraction</option></select>
        <select value={f.mode} onChange={set('mode')} style={{ width: 'auto', height: 26 }}>
          {f.kind === 'search' && <><option value="contains">Contains</option><option value="not_contains">Does not contain</option></>}
          <option value="regex">Regex</option><option value="css">CSS selector</option><option value="xpath">XPath</option>
        </select>
        {['contains', 'not_contains', 'regex'].includes(f.mode) && <select value={f.scope} onChange={set('scope')} style={{ width: 'auto', height: 26 }}><option value="html">in HTML</option><option value="text">in visible text</option></select>}
        <div className="query grow"><span>{f.mode}</span><input value={f.query} onChange={set('query')} required spellCheck={false}
          placeholder={{ contains: 'gtm.js', not_contains: 'G-XXXX', regex: '\\(\\d{3}\\) \\d{3}-\\d{4}', css: 'meta[property="og:site_name"]', xpath: '//h2/text()' }[f.mode]} /></div>
        {['css', 'xpath'].includes(f.mode) && <input type="text" value={f.attribute} onChange={set('attribute')} placeholder="attribute (optional)" style={{ width: 150, height: 26 }} />}
        <button className="btn solid" disabled={busy}>{busy ? 'Running' : 'Run'}</button>
        {res && <button type="button" className="btn" onClick={() => downloadCsv(`custom-${f.kind}.csv`, cols, res.rows)}>Export</button>}
      </form>
      {error && <div className="toolbar err" style={{ minHeight: 28 }}>{error}</div>}
      {res ? <>
        <div className="toolbar"><span className="count-label">{res.rows.length} of {res.scanned} pages matched, scanned in {res.ms} ms. Runs on the HTML saved during the crawl, no page is fetched again.</span></div>
        <Grid rows={res.rows} cols={cols} rowKey={(r) => r.url} cursor={cursor} onCursor={onPick} empty="No page matched." />
      </> : <p className="muted" style={{ padding: 12 }}>Search every crawled page for text, a regex, a CSS selector or an XPath, or extract values from them. Examples: pages that load gtm.js, pages without your GA4 ID, every og:site_name, every phone number, every H2.</p>}
    </>
  );
}
