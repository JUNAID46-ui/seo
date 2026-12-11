'use client';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { API, STUDIO, api } from '../lib/api';
import { compile, FIELDS } from './query';
import DesignedPdf from './DesignedPdf';
import AskChat from './AskChat';
import LinkingView from './LinkingView';
import ContentView from './ContentView';
import AiReview from './AiReview';
import { AutomationView, FixesView, ProgressView, VisibilityView, WeekView } from './FeatureViews';
import { useLang } from '../lib/i18n';
import { canEdit, useSession } from '../lib/session';
import { CATS, Conf, EFFORT_WORD, Frame, Grid, IMPACT_WORD, Pips, Status, ThemeToggle, date, downloadCsv, healthTone, plural, shortUrl, typing } from './ui';

const VIEWS = [
  ['overview', 'Overview', 'o'], ['week', 'This week', 'w'], ['progress', 'Progress', 'h'], ['ask', 'Ask AI', 'a'], ['review', 'AI review', 'r'], ['linking', 'Internal links', 'k'], ['content', 'Content export', 'e'], ['causes', 'Root causes', 'c'], ['issues', 'Problems', 'i'], ['urls', 'URLs', 'u'],
  ['templates', 'Templates', 't'], ['performance', 'Performance', 'p'], ['gsc', 'Search Console', 's'],
  ['fixes', 'AI fixes', 'f'], ['visibility', 'AI visibility', 'v'], ['automation', 'Automation', 'm'], ['log', 'Crawl log', 'l'],
];
// Views a client login does not get: they change the site or its settings.
const EDIT_VIEWS = new Set(['fixes', 'automation', 'content']);
const STEPS = [
  ['Robots.txt and sitemaps', /Reading sitemaps|Sitemap:/], ['Homepage check (protection, JavaScript)', /^Checking http|Homepage HTML|Content is built|Blocked by/], ['Crawl', /Crawled \d+|Crawl finished/],
  ['Sitemap-only and external URLs', /Checking \d+ (sitemap|external)/], ['JavaScript rendering sample', /Rendered http|Rendering with JavaScript/],
  ['Error re-check', /Verification pass/], ['PageSpeed Insights', /PageSpeed/], ['Search Console', /Search Console|GSC/], ['Root cause analysis', /Analysing|Done:/],
];
const PRESETS = [
  ['All', ''], ['2xx', 'status:2xx'], ['3xx', 'status:3xx'], ['4xx', 'status:4xx'], ['5xx', 'status:5xx'],
  ['Non-indexable', 'status:200 indexable:no'], ['Sitemap only', 'source:sitemap'], ['Deep', 'depth:>3'],
];
const COLSETS = {
  Indexability: ['url', 'status', 'indexable', 'index_reason', 'canonical', 'meta_robots', 'depth', 'inlinks', 'template'],
  Content: ['url', 'status', 'title', 'title_len', 'meta_len', 'h1_count', 'word_count', 'js_words', 'schema'],
  Links: ['url', 'status', 'depth', 'inlinks', 'outlinks', 'found_from', 'final_url'],
  Performance: ['url', 'status', 'response_ms', 'bytes', 'template'],
};
const URL_COLS = {
  url: { key: 'url', label: 'Address', cls: 'u', cell: (r) => shortUrl(r.url), csv: (r) => r.url, w: 260 },
  status: { key: 'status', label: 'Status', cell: (r) => <Status code={r.status} /> },
  indexable: { key: 'indexable', label: 'Indexable', cell: (r) => (r.status === 200 ? (r.indexable ? 'Yes' : <span style={{ color: 'var(--s4)' }}>No</span>) : <span className="faint">-</span>), sort: (r) => (r.indexable ? 1 : 0) },
  index_reason: { key: 'index_reason', label: 'Indexability reason' },
  canonical: { key: 'canonical', label: 'Canonical', cell: (r) => (r.canonical === 'other' ? <span title={r.canonical_url}>other</span> : r.canonical === 'none' ? <span className="faint">none</span> : 'self') },
  meta_robots: { key: 'meta_robots', label: 'Robots' },
  depth: { key: 'depth', label: 'Depth', r: true },
  inlinks: { key: 'inlinks', label: 'Inlinks', r: true },
  outlinks: { key: 'outlinks', label: 'Outlinks', r: true },
  template: { key: 'template', label: 'Template' },
  title: { key: 'title', label: 'Title', w: 220 },
  title_len: { key: 'title_len', label: 'Title len', r: true, cell: (r) => <span style={r.title_len > 60 || (r.status === 200 && r.title_len < 25) ? { color: 'var(--s4)' } : null}>{r.title_len}</span> },
  meta_len: { key: 'meta_len', label: 'Meta len', r: true, cell: (r) => <span style={r.status === 200 && (r.meta_len === 0 || r.meta_len > 160) ? { color: 'var(--s4)' } : null}>{r.meta_len}</span> },
  h1_count: { key: 'h1_count', label: 'H1', r: true },
  word_count: { key: 'word_count', label: 'Words (HTML)', r: true },
  js_words: { key: 'js_words', label: 'Words (JS)', r: true },
  schema: { key: 'schema', label: 'Schema' },
  found_from: { key: 'found_from', label: 'First found on', cls: 'u', cell: (r) => (r.found_from ? shortUrl(r.found_from) : '') },
  final_url: { key: 'final_url', label: 'Redirects to', cls: 'u', cell: (r) => (r.final_url ? shortUrl(r.final_url) : '') },
  response_ms: { key: 'response_ms', label: 'Response ms', r: true },
  bytes: { key: 'bytes', label: 'Size KB', r: true, cell: (r) => (r.bytes ? (r.bytes / 1024).toFixed(1) : '') },
};

export default function CrawlView({ id }) {
  const router = useRouter();
  const path = usePathname();
  const sp = useSearchParams();
  const view = sp.get('view') || 'overview';
  const go = useCallback((params) => {
    const q = new URLSearchParams(window.location.search);
    Object.entries(params).forEach(([k, v]) => (v === null || v === undefined || v === '' ? q.delete(k) : q.set(k, v)));
    router.replace(`${path}?${q}`, { scroll: false });
  }, [path, router]);

  const [status, setStatus] = useState(null);
  const [lines, setLines] = useState([]);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [deleting, setDeleting] = useState(false);
  const [palette, setPalette] = useState(false);
  const [help, setHelp] = useState(false);
  const [designed, setDesigned] = useState(false);
  const next = useRef(0);
  const session = useSession();
  const [lang, t] = useLang();
  const edit = canEdit(session);
  const views = VIEWS.filter(([k]) => edit || !EDIT_VIEWS.has(k));

  useEffect(() => {
    // Every result is checked against `stop` before it touches state: an
    // in-flight poll that lands after unmount (or after React StrictMode's
    // dev double-mount) used to append the same log lines twice. A poll
    // error is shown while it lasts and cleared by the next good poll,
    // instead of staying on screen for the rest of the crawl.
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
          // No page list here (P2-07): the old `pages?limit=5000` fetch
          // shipped the whole crawl on every view. Overview reads its
          // aggregates from the summary, Problems fetches its own issue's
          // rows, and URLs pages server-side.
          const [summary, issues, causes, napListing] = await Promise.all([api(`/api/crawls/${id}`), api(`/api/crawls/${id}/issues`), api(`/api/crawls/${id}/root-causes`),
            // Local listings (P2-08): a missing row is a normal state, not
            // an error — the panel says so instead of breaking the view.
            api(`/api/crawls/${id}/nap-listing`).catch(() => null)]);
          if (stop) return;
          setData({ summary, issues, causes, napListing });
          if (p.error) setError(p.error);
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

  // Global keyboard: Ctrl K palette, ? help, / query, g + letter to switch view, Esc to close
  const gPressed = useRef(0);
  useEffect(() => {
    const h = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setPalette((v) => !v); return; }
      if (e.key === 'Escape') { if (palette || help || designed) { setPalette(false); setHelp(false); setDesigned(false); } else if (sp.get('insp')) go({ insp: null }); return; }
      if (typing(e) || e.ctrlKey || e.metaKey || e.altKey || palette || designed) return;
      if (e.key === '?') { setHelp((v) => !v); return; }
      if (e.key === '/') { const q = document.getElementById('q'); if (q) { e.preventDefault(); q.focus(); q.select(); } return; }
      if (e.key === 'g') { gPressed.current = Date.now(); return; }
      if (Date.now() - gPressed.current < 1200) {
        const v = VIEWS.find((x) => x[2] === e.key);
        gPressed.current = 0;
        if (v) { go({ view: v[0], sel: null, insp: null, cat: null }); return; }
      }
      if (e.key === 'e') window.dispatchEvent(new Event('wb-export'));
    };
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [palette, help, designed, go, sp]);

  const s = data?.summary;
  // Delete this crawl (round 39, P3-11 follow-up): the list views had a
  // Delete button since round 30/35, the detail view had none. Same flow
  // as dashboard/app/page.js delCrawl — window.confirm, DELETE via api(),
  // "Deleting…" + disabled while in flight, 409 detail in the .err slot,
  // 404 means already gone — but here a successful delete leaves nothing
  // to show, so it navigates home (router.push('/'), the same navigation
  // the home page uses to open a crawl, in reverse) instead of reloading
  // lists. No stopPropagation: the button sits in the appbar, not in a
  // clickable row.
  const delCrawl = async () => {
    if (deleting || !s) return;
    if (!window.confirm(`Delete crawl #${id} for ${s.site.domain}? This removes the crawl and all its pages, issues and stored data. It cannot be undone.`)) return;
    setDeleting(true);
    setError('');
    try {
      await api(`/api/crawls/${id}`, { method: 'DELETE' });
      router.push('/');
    } catch (e) {
      if (/not found|404/i.test(e.message)) router.push('/');
      else setError(e.message);
    } finally {
      setDeleting(false);
    }
  };
  const counts = { causes: data?.causes.length, issues: data?.issues.length, urls: s?.totals.pages || null, templates: s?.totals.templates };
  const rail = (
    <>
      <div className="rail-group"><Link href={`/spider/${id}`}>SEO Spider view</Link></div>
      {s && <div className="rail-group">
        <div className="rail-head">Crawl #{id}</div>
        {views.map(([k, label, key]) => (
          <a key={k} href={`?view=${k}`} className={view === k ? 'on' : ''} aria-current={view === k ? 'page' : undefined} onClick={(e) => { e.preventDefault(); go({ view: k, sel: null, insp: null, cat: null }); }} title={`g then ${key}`}>
            <span>{t(label)}</span>{counts[k] != null ? <span className="c">{counts[k]}</span> : <span className="k">g{key}</span>}
          </a>))}
      </div>}
    </>
  );
  const crumb = <><Link href="/">Sites</Link><span>/</span><b>{s?.site.domain || '...'}</b><span>/</span><span>crawl #{id}</span>
    {s && <span className="faint" style={{ marginLeft: 6 }}>{date(s.started_at)}</span>}</>;
  const actions = s && <>
    {s.status === 'done' && <>
      <ThemeToggle />
      <a className="btn" href={`${API}/api/crawls/${id}/tasks.csv`}>Task list CSV</a>
      <a className="btn" href={`${API}/api/crawls/${id}/report.pdf${lang === 'ur' ? '?lang=ur' : ''}`} target="_blank" rel="noopener noreferrer" title={lang === 'ur' ? 'PDF in Roman Urdu' : 'PDF report'}>PDF</a>
      {edit && <button className="btn solid" onClick={() => setDesigned(true)}>Designed PDF</button>}
    </>}
    {edit && <button className="btn" disabled={deleting} onClick={delCrawl}>{deleting ? 'Deleting…' : 'Delete'}</button>}
  </>;
  const st = s?.stats || {};
  const statusbar = <>
    <span><i className={`dot ${status || ''}`} />{status || 'loading'}</span>
    {s && <><span>{plural(s.totals.pages ?? s.totals.crawled, 'URL')} crawled</span><span>{s.totals.indexable} indexable</span><span>{plural(data.issues.length, 'problem')}</span><span>{plural(data.causes.length, 'root cause')}</span>
      <span>Platform {s.site.cms || 'unknown'}</span>{s.diff && <span>vs #{s.diff.previous_crawl}: {s.diff.fixed.length} fixed, {s.diff.new.length} new</span>}</>}
  </>;

  let body;
  const blockedCrawl = status === 'failed' && (s?.stats?.blocked || /^Blocked|bot protection/i.test(error || ''));
  if (!data || blockedCrawl) body = <Progress status={status} lines={lines} error={error} />;
  else body = (
    <>
      {view === 'overview' && <Overview data={data} go={go} />}
      {view === 'ask' && <AskChat id={id} site={s.site.domain} origin={new URL(s.site.start_url).origin} openUrl={(u) => go({ view: 'urls', sel: u, insp: u })} />}
      {view === 'review' && <AiReview id={id} origin={new URL(s.site.start_url).origin} openUrl={(u) => go({ view: 'urls', sel: u, insp: u })} />}
      {view === 'linking' && <LinkingView id={id} done={s.status === 'done'} />}
      {view === 'content' && <ContentView id={id} done={s.status === 'done'} />}
      {view === 'causes' && <Causes data={data} sel={sp.get('sel')} go={go} />}
      {view === 'issues' && <Issues data={data} sel={sp.get('sel')} insp={sp.get('insp')} cat={sp.get('cat')} go={go} id={id} />}
      {view === 'urls' && <Urls q={sp.get('q') || ''} insp={sp.get('insp')} cursorUrl={sp.get('sel')} go={go} id={id} totalAll={s.totals.pages} />}
      {view === 'templates' && <Templates data={data} go={go} />}
      {view === 'performance' && <Performance psi={s.psi} />}
      {view === 'gsc' && <Gsc gsc={s.gsc} issues={data.issues} />}
      {view === 'week' && <WeekView siteId={s.site.id} crawlId={id} edit={edit} openIssue={(iid) => go({ view: 'issues', sel: iid })} />}
      {view === 'progress' && <ProgressView siteId={s.site.id} />}
      {view === 'fixes' && edit && <FixesView crawlId={id} done={s.status === 'done'} />}
      {view === 'visibility' && <VisibilityView siteId={s.site.id} edit={edit} />}
      {view === 'automation' && edit && <AutomationView siteId={s.site.id} crawlId={id} edit={edit} />}
      {view === 'log' && <div className="scroll"><div className="logbox">{lines.map((l) => `${new Date(l.t).toLocaleTimeString()}  ${l.msg}`).join('\n')}</div></div>}
    </>
  );

  return (
    <Frame rail={rail} crumb={crumb} actions={actions} status={statusbar} onPalette={() => setPalette(true)}>
      {error && data && !blockedCrawl && <div className="toolbar err">{error}</div>}
      {body}
      {palette && <Palette data={data} go={go} id={id} close={() => setPalette(false)} />}
      {help && <Help close={() => setHelp(false)} />}
      {designed && <DesignedPdf id={id} close={() => setDesigned(false)} />}
    </Frame>
  );
}

/* ================= Progress ================= */
function Progress({ status, lines, error }) {
  const text = lines.map((l) => l.msg);
  const started = STEPS.map(([, re]) => text.findIndex((t) => re.test(t)));
  const last = Math.max(-1, ...started.map((v, i) => (v >= 0 ? i : -1)));
  const crawled = [...text].reverse().find((t) => /(\d+) URLs/.test(t) && /Crawl/.test(t))?.match(/(\d+) URLs/)?.[1];
  const blocked = status === 'failed' && /^Blocked|bot protection/i.test(error || '');
  return (
    <div className="page"><div className="page-inner">
      <h1>{blocked ? 'Crawl stopped: the site blocked the crawler' : status === 'failed' ? 'Crawl failed' : status === 'queued' || !status ? 'Queued' : 'Crawling'}</h1>
      {blocked ? (
        <div className="notice warn">
          <p className="ink">{error}</p>
          <p>No findings were produced, because a report built on a protection page would be wrong. People in a browser can still see the site, the firewall only treats automated requests differently.</p>
          <ol>
            <li>Find the protection in use: Cloudflare (Security, Bots / WAF), Imunify360 or the hosting firewall, Wordfence, Sucuri.</li>
            <li>Allowlist the server running this tool (its public IP address), or add a rule that skips the challenge for the crawler's user agent, which contains <span className="mono">WebsiteAnalysisTool</span>.</li>
            <li>Start the crawl again.</li>
          </ol>
        </div>
      ) : error && <p className="err">{error}</p>}
      <ol className="steps">{STEPS.map(([label], i) => {
        const state = status === 'done' || i < last ? (started[i] >= 0 ? 'done' : 'skipped') : i === last ? (status === 'failed' ? 'failed' : 'now') : 'pending';
        return <li key={label} className={state === 'now' ? 'now' : state === 'pending' ? 'pending' : ''}>
          <i className={`dot ${state === 'done' ? 'done' : state === 'failed' ? 'failed' : ''}`} /><span>{label}</span>
          <span className="muted">{state === 'skipped' ? 'skipped' : state === 'failed' ? 'failed' : i === 2 && crawled ? `${crawled} URLs` : ''}</span></li>;
      })}</ol>
      <div className="logbox" style={{ padding: 0 }}>{lines.slice(-12).map((l) => l.msg).join('\n')}</div>
    </div></div>
  );
}

/* ================= Overview ================= */
function Overview({ data, go }) {
  const { summary: s, issues, causes } = data;
  const t = s.totals, st = s.stats || {}, k = st.counts || {};
  // Aggregates come from the summary (api/main.py crawl_summary): the
  // dashboard no longer downloads every page of the crawl (P2-07).
  const ov = s.overview || { status_classes: {}, max_depth: 0, depth_hist: [], median_ms: null, non_indexable: [] };
  const cls = [2, 3, 4, 5].map((c) => ({ c, n: ov.status_classes[String(c)] || 0 }));
  const total = cls.reduce((a, b) => a + b.n, 0) || 1;
  const maxD = ov.max_depth || 0;
  const hist = ov.depth_hist || [];
  const hmax = Math.max(1, ...hist);
  const median = ov.median_ms;
  const reasons = ov.non_indexable || [];
  const reasonQuery = { Redirect: 'status:3xx', 'Error status': 'status:>=400', noindex: 'robots:noindex', 'Canonicalised to another URL': 'canonical:other', 'Blocked by robots.txt': 'reason:blocked' };
  const color = { 2: 'var(--s2)', 3: 'var(--s3)', 4: 'var(--s4)', 5: 'var(--s5)' };

  // Clickable cells are real buttons for the keyboard (Tab + Enter/Space),
  // not just divs with a click handler.
  const act = (fn) => ({ role: 'button', tabIndex: 0, onClick: fn, onKeyDown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fn(); } } });
  const cell = (l, v, q, extra, cls = '') => <div className={`cell ${q !== undefined ? 'link-cell' : ''} ${cls}`} {...(q !== undefined ? act(() => go({ view: 'urls', q, insp: null, sel: null })) : {})}><div className="v">{v}{extra}</div><div className="l">{l}</div></div>;
  return (
    <div className="ov">
      {issues.some((i) => i.key === 'crawl-coverage') && <div className="notice warn">
        <b className="ink">Partial crawl.</b> Only {s.totals.crawled} URL{s.totals.crawled === 1 ? '' : 's'} could be reached by following links, so these findings do not describe the whole site. See the problem "{issues.find((i) => i.key === 'crawl-coverage').title}" for the reason.</div>}
      {issues.some((i) => i.key === 'bot-protection') && <div className="notice warn">
        <b className="ink">Some URLs returned bot protection pages.</b> They were skipped, not analysed. Allowlist the crawler and run the crawl again for complete results.</div>}
      {st.mode === 'js' && <div className="notice">
        <b className="ink">Browser crawl.</b> The HTML of this site is an empty shell, so every page was rendered in Chromium before analysis. Raw HTML findings are in the Rendering module.</div>}
      <div className="cells">
        {cell('Health score', st.health ?? '-', undefined, <small> /100</small>, `health-cell tone-${healthTone(st.health)}`)}
        {cell('URLs crawled', t.pages ?? t.crawled, '')}
        {cell('Indexable', t.indexable, 'indexable:yes', <small> {Math.round((100 * t.indexable) / Math.max(1, t.pages ?? t.crawled))}%</small>)}
        {cell('4xx', cls[2].n, 'status:4xx')}
        {cell('5xx and timeouts', cls[3].n, 'status:5xx')}
        {cell('Redirects', cls[1].n, 'status:3xx')}
        {cell('Max depth', maxD, 'depth:>3')}
        {cell('Median TTFB', median != null ? median : '-', undefined, median != null && <small> ms</small>)}
        {cell('In sitemap', t.sitemap, undefined)}
        <div className="cell link-cell" {...act(() => go({ view: 'causes' }))}><div className="v">{causes.length}</div><div className="l">Root causes</div></div>
        <div className="cell link-cell" {...act(() => go({ view: 'issues', cat: null }))}><div className="v">{issues.length}<small> ({k.Critical || 0} critical)</small></div><div className="l">Problems</div></div>
      </div>
      <div className="ovgrid">
        <section>
          <div className="sec-h"><h2>Root causes by rank</h2><span className="link" onClick={() => go({ view: 'causes' })}>Open</span></div>
          <div className="gridwrap" style={{ maxHeight: 330 }}>
            {causes.length ? <table className="g fixed"><colgroup><col style={{ width: 34 }} /><col /><col style={{ width: 62 }} /><col style={{ width: 86 }} /><col style={{ width: 58 }} /><col style={{ width: 72 }} /></colgroup>
              <thead><tr><th className="r">#</th><th>Cause</th><th>Impact</th><th>Effort</th><th className="r">Pages</th><th className="r">Problems</th></tr></thead>
              <tbody>{causes.slice(0, 10).map((c, i) => (
                <tr key={c.id} {...act(() => go({ view: 'causes', sel: c.id }))} style={{ cursor: 'pointer' }}>
                  <td className="r idx">{i + 1}</td><td style={{ color: 'var(--ink)' }} title={c.title}>{c.title}</td><td><Pips n={c.impact} /></td><td>{EFFORT_WORD[c.effort]}</td><td className="r">{c.pages_affected}</td><td className="r">{c.issue_keys.length}</td>
                </tr>))}</tbody></table>
              : <p className="muted" style={{ padding: 12 }}>No root causes detected.</p>}
          </div>
        </section>
        <section>
          <div className="sec-h"><h2>Response codes</h2><span className="muted">{total} internal URLs</span></div>
          <div className="sec-b">
            <div className="segbar" role="img" aria-label="Response code classes">
              {cls.filter((x) => x.n).map((x) => <div key={x.c} style={{ flex: x.n, background: color[x.c] }} title={`${x.c}xx: ${x.n} URLs (${Math.round((100 * x.n) / total)}%)`} />)}
            </div>
            <div className="legend">{cls.map((x) => (
              <span key={x.c} onClick={() => go({ view: 'urls', q: `status:${x.c}xx`, insp: null, sel: null })}><i style={{ background: color[x.c] }} />{x.c}xx <b>{x.n}</b></span>))}
            </div>
            <h2 style={{ fontSize: 13, margin: '16px 0 6px' }}>Crawl depth</h2>
            <div className="hist" role="img" aria-label="URLs per crawl depth">
              {hist.map((n, d) => (
                <div key={d} onClick={() => go({ view: 'urls', q: d === 10 ? 'depth:>=10' : `depth:${d}`, insp: null, sel: null })}>
                  <span className="tip">Depth {d === 10 ? '10+' : d}: {n} URLs</span>
                  <div className="bar" style={{ height: `${(n / hmax) * 100}%` }} />
                </div>))}
            </div>
            <div className="hist-x">{hist.map((_, d) => <span key={d}>{d === 10 ? '10+' : d}</span>)}</div>
          </div>
        </section>
        <section>
          <div className="sec-h"><h2>Problems by priority</h2></div>
          <table className="g" style={{ width: '100%' }}><tbody>
            {CATS.map((c) => <tr key={c} {...act(() => go({ view: 'issues', sel: null, insp: null, cat: c }))} style={{ cursor: 'pointer' }} title={`Show ${c} problems`}><td><span className={`catdot cat-${c.replace(/\s+/g, '-').toLowerCase()}`} />{c}</td><td className="r" style={{ color: 'var(--ink)' }}>{k[c] || 0}</td></tr>)}
          </tbody></table>
        </section>
        <section>
          <div className="sec-h"><h2>Why URLs are not indexable</h2></div>
          <table className="g" style={{ width: '100%' }}><tbody>
            {reasons.length ? reasons.map(([r, n]) => <tr key={r} onClick={() => go({ view: 'urls', q: reasonQuery[r] || `reason:"${r}"`, insp: null, sel: null })} style={{ cursor: 'pointer' }}><td>{r}</td><td className="r" style={{ color: 'var(--ink)' }}>{n}</td></tr>)
              : <tr><td className="muted">Every crawled URL is indexable.</td></tr>}
          </tbody></table>
        </section>
        {data.napListing && <LocalListings listing={data.napListing} />}
        {s.diff && <section style={{ gridColumn: '1 / -1' }}>
          <div className="sec-h"><h2>Changes since crawl #{s.diff.previous_crawl}</h2></div>
          <table className="g" style={{ width: '100%' }}><tbody>
            {s.diff.new.map((x) => <tr key={'n' + x}><td style={{ width: 70, color: 'var(--s4)' }}>New</td><td>{x}</td></tr>)}
            {s.diff.fixed.map((x) => <tr key={'f' + x}><td style={{ width: 70, color: 'var(--s2)' }}>Fixed</td><td>{x}</td></tr>)}
            {s.diff.changed.map((x) => <tr key={'c' + x.title}><td style={{ width: 70 }}>Changed</td><td>{x.title} ({x.before} to {x.after} URLs)</td></tr>)}
            {!s.diff.new.length && !s.diff.fixed.length && !s.diff.changed.length && <tr><td className="muted">No changes in detected problems.</td></tr>}
          </tbody></table>
        </section>}
      </div>
    </div>
  );
}

/* ================= Local listings ================= */
// What Google thinks the business is, next to what the site says (P2-08).
// Read-only: the listing is the stored nap_listings row, shown as fetched.
function LocalListings({ listing }) {
  const site = listing.site || {};
  const google = listing.google;
  const val = (v) => (v == null || v === '' ? <span className="faint">Not shown</span> : v);
  const link = (v) => (v ? <a className="u" href={v} target="_blank" rel="noopener noreferrer">{v}</a> : <span className="faint">Not shown</span>);
  const lines = (arr) => (arr && arr.length ? arr.map((h, i) => <div key={i}>{h}</div>) : <span className="faint">Not shown</span>);
  const rows = [
    ['Business name', val(site.name), val(google?.name)],
    ['Address', val(site.address), val(google?.address)],
    ['Phone', val(site.phone_display || site.phone), val(google?.phone)],
    ['Website', link(site.website), link(google?.website)],
    ['Opening hours', lines(site.hours), lines(google?.hours)],
  ];
  const note = { not_fetched: 'No Google listing was fetched for this site yet — the listing is looked up during the crawl, when a Google key is set on the server.',
    not_found: `Google was searched for "${listing.searched || ''}" (Knowledge Graph and Places) and no matching business was found.`,
    ambiguous: 'Several different businesses matched the name, so the top result is shown below — check it is the right business.' }[listing.status];
  const sourceName = (x) => (x === 'google_places' ? 'Google Places' : x === 'knowledge_graph' ? 'Knowledge Graph' : x);
  return (
    <section style={{ gridColumn: '1 / -1' }}>
      <div className="sec-h"><h2>Local listings</h2><span className="muted">Site vs Google</span></div>
      <div className="sec-b">
        {note && <p className="muted" style={{ margin: '0 0 8px' }}>{note}</p>}
        <table className="g" style={{ width: '100%' }}><thead><tr><th style={{ width: 130 }}></th><th>On this site</th><th>On Google</th></tr></thead>
          <tbody>{rows.map(([label, s, g]) => <tr key={label}><td>{label}</td><td>{s}</td><td>{g}</td></tr>)}</tbody></table>
        {google && <div className="meta">
          <span>Sources <b>{(listing.sources || []).map(sourceName).join(', ') || 'Google'}</b></span>
          {google.maps_url && <span><a className="link" href={google.maps_url} target="_blank" rel="noopener noreferrer">View on Google Maps</a></span>}
          {listing.fetched_at && <span>Fetched <b>{String(listing.fetched_at).slice(0, 10)}</b></span>}
        </div>}
        {(listing.alternatives || []).length > 0 && <p className="muted" style={{ margin: '8px 0 0' }}>Other listings found: {(listing.alternatives || []).map((a) => a.name || a).filter(Boolean).join(', ')}</p>}
      </div>
    </section>
  );
}

/* ================= Root causes ================= */
function Causes({ data, sel, go }) {
  const { causes, issues } = data;
  const byKey = Object.fromEntries(issues.map((i) => [i.key, i]));
  const cur = causes.find((c) => String(c.id) === String(sel)) || causes[0];
  if (!cur) return <p className="muted" style={{ padding: 12 }}>No root causes detected.</p>;
  const ev = cur.evidence || [];
  const evCols = ev.length ? Object.keys(ev[0]).map((k) => ({ key: k, label: k, r: typeof ev[0][k] === 'number', cls: typeof ev[0][k] === 'string' && /^https?:/.test(ev[0][k]) ? 'u' : '', cell: (r) => (typeof r[k] === 'string' && /^https?:/.test(r[k]) ? shortUrl(r[k]) : r[k]) })) : [];
  const symptoms = cur.issue_keys.filter((k) => byKey[k]).map((k) => byKey[k]);
  return (
    <div className="hsplit" style={{ '--left': '420px' }}>
      <div className="pane">
        <div className="toolbar"><span className="count-label">{causes.length} causes, ranked by impact x reach / effort</span></div>
        <Grid rows={causes} rowKey={(r) => r.id} cursor={cur.id} onCursor={(k) => go({ sel: k })}
          cols={[{ key: 'title', label: 'Cause', cls: 'wrap', cell: (r) => <span className="ink">{r.title}</span> }, { key: 'impact', label: 'Impact', cell: (r) => <Pips n={r.impact} /> }, { key: 'pages_affected', label: 'Pages', r: true }]} />
      </div>
      <div className="pane">
        <div className="dhead">
          <h2>{cur.title}</h2>
          <div className="meta"><span><Pips n={cur.impact} /> <b>{IMPACT_WORD[cur.impact]}</b></span><span>Effort <b>{EFFORT_WORD[cur.effort]}</b></span><span>Pages <b>{cur.pages_affected}</b></span><span>Rank score <b>{cur.rank}</b></span><span><Conf c={cur.confidence} /></span></div>
        </div>
        <div className="scroll">
          <div className="prose">
            <p className="ink">{cur.summary}</p>
            <h3>Mechanism</h3><p>{cur.mechanism}</p>
            <h3>Remediation</h3><ol>{cur.fix_steps.map((x) => <li key={x}>{x}</li>)}</ol>
            <h3>Evidence ({ev.length})</h3>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', maxHeight: 340, borderTop: '1px solid var(--grid)', borderBottom: '1px solid var(--grid)' }}><Grid rows={ev} cols={evCols} active={false} rowKey={(r, i) => i} /></div>
          <div className="prose"><h3>Symptoms explained ({symptoms.length})</h3></div>
          <table className="g" style={{ width: '100%' }}><tbody>{symptoms.map((i) => (
            <tr key={i.id} onClick={() => go({ view: 'issues', sel: i.id, insp: null })} style={{ cursor: 'pointer' }}><td style={{ width: 54 }}><Pips n={i.impact} /></td><td className="ink">{i.title}</td><td className="r">{i.pages.length}</td></tr>))}
          </tbody></table>
        </div>
      </div>
    </div>
  );
}

/* ================= Problems ================= */
function Issues({ data, sel, insp, cat, go, id }) {
  const { issues } = data;
  // Arriving from "Problems by priority" on the Overview (?cat=Critical):
  // group by priority and start on the top problem of that category. The
  // link used to set ?cat= that nothing read, so it just opened the list.
  const [group, setGroup] = useState(cat ? 'priority' : 'module');
  useEffect(() => { if (cat) setGroup('priority'); }, [cat]);
  const [closed, setClosed] = useState({});
  const inCat = cat ? issues.filter((i) => i.category === cat).sort((a, b) => b.priority - a.priority) : [];
  const cur = issues.find((i) => String(i.id) === String(sel)) || inCat[0] || issues[0];
  // Page rows for the selected issue only, fetched on demand (P2-07):
  // the dashboard no longer downloads every page of the crawl. Until the
  // fetch lands, rows show the URL alone, as they did for unmapped URLs.
  const [byUrl, setByUrl] = useState({});
  useEffect(() => {
    if (!cur) return;
    let stop = false;
    setByUrl({});
    api(`/api/crawls/${id}/pages?issue_id=${cur.id}&limit=5000`)
      .then((body) => { if (!stop) setByUrl(Object.fromEntries((body.rows || []).map((p) => [p.url, p]))); })
      .catch(() => {});
    return () => { stop = true; };
  }, [id, cur?.id]);
  const groups = useMemo(() => {
    const keyOf = group === 'module' ? (i) => i.module : (i) => i.category;
    const order = group === 'module' ? [...new Set(issues.map(keyOf))] : CATS;
    return order.map((g) => [g, issues.filter((i) => keyOf(i) === g).sort((a, b) => b.priority - a.priority)]).filter(([, l]) => l.length);
  }, [issues, group]);
  const [urlCursor, setUrlCursor] = useState(null);
  useEffect(() => setUrlCursor(null), [cur?.id]);
  if (!cur) return <p className="muted" style={{ padding: 12 }}>No problems found.</p>;
  const ev = cur.evidence || {};
  const evFor = (u) => { const v = ev[u]; return v == null ? '' : typeof v === 'object' ? Object.entries(v).map(([k, x]) => `${k.replace(/_/g, ' ')}: ${Array.isArray(x) ? x.map(shortUrl).join(', ') : x}`).join('; ') : String(v); };
  const rows = cur.pages.map((u) => ({ ...(byUrl[u] || { url: u }), evidence: evFor(u) }));
  const cols = [URL_COLS.url, URL_COLS.status, URL_COLS.indexable, URL_COLS.inlinks, URL_COLS.template, ...(rows.some((r) => r.evidence) ? [{ key: 'evidence', label: 'Evidence', w: 240 }] : [])];
  const flat = groups.flatMap(([, l]) => l);
  return (
    <div className="hsplit" style={{ '--left': '380px' }}>
      <div className="pane">
        <div className="toolbar"><span className="count-label">Group by</span>
          <div className="seg"><button className={group === 'module' ? 'on' : ''} onClick={() => setGroup('module')}>Module</button><button className={group === 'priority' ? 'on' : ''} onClick={() => setGroup('priority')}>Priority</button></div>
          <span className="count-label" style={{ marginLeft: 'auto' }}>{issues.length}</span></div>
        {cat && <div className="toolbar filter-chip"><span className="count-label">{inCat.length ? `${plural(inCat.length, 'problem')} in ${cat}` : `No ${cat} problems in this crawl`}</span><button className="btn" onClick={() => go({ cat: null })}>Clear</button></div>}
        <div className="tree" onKeyDown={(e) => {
          const i = flat.findIndex((x) => x.id === cur.id);
          if (e.key === 'ArrowDown' && i < flat.length - 1) { go({ sel: flat[i + 1].id, insp: null }); e.preventDefault(); }
          if (e.key === 'ArrowUp' && i > 0) { go({ sel: flat[i - 1].id, insp: null }); e.preventDefault(); }
        }} tabIndex={0}>
          {groups.map(([g, list]) => (
            <div key={g}>
              <div className="grp" onClick={() => setClosed({ ...closed, [g]: !closed[g] })}><span>{closed[g] ? '▸' : '▾'} {g}</span><span>{list.length}</span></div>
              {!closed[g] && list.map((i) => (
                <div key={i.id} className={`leaf ${i.id === cur.id ? 'cur' : ''}`} onClick={() => go({ sel: i.id, insp: null })} title={`${i.category}, score ${i.priority}`}>
                  <span className={`sevbox i${i.impact}`} /><span className="t">{i.title}</span><span className="n">{i.pages.length || ''}</span>
                </div>))}
            </div>))}
        </div>
      </div>
      <div className="pane">
        <div className="dhead">
          <h2>{cur.title}</h2>
          <div className="meta">
            <span><Pips n={cur.impact} /> <b>{IMPACT_WORD[cur.impact]}</b></span><span>{cur.category}</span><span>Score <b>{cur.priority}</b></span>
            <span>Effort <b>{EFFORT_WORD[cur.effort]}</b></span><span><Conf c={cur.confidence} /></span><span>Source <b>{cur.source}</b></span>
            {cur.templates?.fix?.length > 0 && <span>Template fix <b>{cur.templates.fix.map((t) => `${t.pattern} ${t.hits}/${t.total}`).join(', ')}</b></span>}
          </div>
        </div>
        {cur.causes?.map((c) => <span key={c.id} className="causeref">Root cause: <span className="link" onClick={() => go({ view: 'causes', sel: c.id, insp: null })}>{c.title}</span></span>)}
        <div className="prose" style={{ borderBottom: '1px solid var(--grid)' }}><p>{cur.detail}</p><p className="ink" style={{ marginBottom: 0 }}><b>Fix:</b> {cur.fix}</p></div>
        <div className="vsplit">
          <div className="toolbar"><span className="count-label">{rows.length} affected URLs</span><span className="faint">j / k to move, Enter to inspect</span>
            <button className="btn" style={{ marginLeft: 'auto' }} onClick={() => downloadCsv(`${cur.key}.csv`, cols, rows)}>Export</button></div>
          {rows.length ? <Grid rows={rows} cols={cols} cursor={urlCursor} onCursor={(k) => { setUrlCursor(k); if (insp) go({ insp: k }); }} onOpen={(r) => go({ insp: r.url })} />
            : <p className="muted" style={{ padding: 12 }}>This is a site-wide finding with no URL list. See the evidence in the root cause.</p>}
          {insp && <Inspector id={id} url={insp} go={go} />}
        </div>
      </div>
    </div>
  );
}

/* ================= URLs ================= */
const PAGE_SIZE = 100; // matches the spider /pages default limit (api/spider.py)

function Urls({ q, insp, cursorUrl, go, id, totalAll }) {
  const [draft, setDraft] = useState(q);
  const [colset, setColset] = useState('Indexability');
  const [page, setPage] = useState(0);
  const [sort, setSort] = useState(null);
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [exporting, setExporting] = useState(false);
  useEffect(() => setDraft(q), [q]);
  const compiled = useMemo(() => compile(q), [q]);
  const cols = COLSETS[colset].map((k) => URL_COLS[k]);
  // Server-side search + pagination (P2-07): one page of rows at a time,
  // the filter sent to the server as `q` (api/main.py pages). The dashboard
  // still validates the filter with compile() first, so an invalid query
  // shows its error without fetching.
  useEffect(() => {
    if (compiled.error) { setRows([]); setTotal(0); setLoading(false); setLoadError(''); return; }
    let stop = false;
    setLoading(true); setLoadError('');
    const params = new URLSearchParams({ q, limit: String(PAGE_SIZE), offset: String(page * PAGE_SIZE) });
    if (sort) { params.set('sort', sort[0]); params.set('dir', sort[1] === 1 ? 'asc' : 'desc'); }
    api(`/api/crawls/${id}/pages?${params}`).then((body) => {
      if (stop) return;
      const list = body.rows || [];
      // The filter shrank under the current page: fall back to the first
      // page instead of showing an empty grid for a filter with matches.
      if (!list.length && (body.total || 0) > 0 && page > 0) { setPage(0); return; }
      setRows(list); setTotal(body.total || 0); setLoading(false);
    }).catch((e) => { if (!stop) { setLoadError(e.message); setLoading(false); } });
    return () => { stop = true; };
  }, [id, q, page, sort, compiled.error]);
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const exportAll = () => {
    // Export downloads all matching rows, not just the visible page
    // (capped at 5000, the API limit — the old client-side export had
    // the same cap, from the 5000 rows it fetched up front).
    if (compiled.error || exporting) return;
    setExporting(true);
    const params = new URLSearchParams({ q, limit: '5000' });
    if (sort) { params.set('sort', sort[0]); params.set('dir', sort[1] === 1 ? 'asc' : 'desc'); }
    api(`/api/crawls/${id}/pages?${params}`).then((body) => {
      downloadCsv(`urls${q ? '-' + q.replace(/\W+/g, '_') : ''}.csv`, cols, body.rows || []);
    }).catch((e) => setLoadError(e.message)).finally(() => setExporting(false));
  };
  useEffect(() => {
    const h = () => exportAll();
    window.addEventListener('wb-export', h);
    return () => window.removeEventListener('wb-export', h);
  });
  return (
    <div className="vsplit">
      <div className="toolbar">
        <div className="seg">{PRESETS.map(([l, v]) => <button key={l} className={q === v ? 'on' : ''} onClick={() => { setPage(0); go({ q: v, sel: null }); }}>{l}</button>)}</div>
        <form className="grow" onSubmit={(e) => { e.preventDefault(); setPage(0); go({ q: draft, sel: null }); e.currentTarget.querySelector('input').blur(); }}>
          <label className={`query ${compiled.error ? 'bad' : ''}`} title="Press / to focus. Example: status:200 indexable:no depth:>3">
            <span>filter</span><input id="q" value={draft} onChange={(e) => setDraft(e.target.value)} onBlur={() => { if (draft !== q) { setPage(0); go({ q: draft, sel: null }); } }} placeholder="status:4xx depth:>3 template:/blog/*  (press ? for fields)" spellCheck={false} onKeyDown={(e) => { if (e.key === 'Escape') { setDraft(q); e.currentTarget.blur(); } }} />
          </label>
        </form>
        <select value={colset} onChange={(e) => setColset(e.target.value)} style={{ width: 'auto', height: 26 }} title="Column set">{Object.keys(COLSETS).map((c) => <option key={c}>{c}</option>)}</select>
        <span className="count-label">{loading ? 'Loading…' : `${total} of ${totalAll ?? total}`}</span>
        <button className="btn" disabled={exporting} onClick={exportAll} title="Export (e)">{exporting ? 'Exporting…' : 'Export'}</button>
      </div>
      {compiled.error && <div className="toolbar err" style={{ minHeight: 28 }}>{compiled.error}</div>}
      {loadError && <div className="toolbar err" style={{ minHeight: 28 }}>{loadError}</div>}
      {loading && !rows.length ? <p className="muted" style={{ padding: 12 }}>Loading URLs…</p>
        : <Grid rows={rows} cols={cols} cursor={cursorUrl} onCursor={(k) => go(insp ? { sel: k, insp: k } : { sel: k })} onOpen={(r) => go({ sel: r.url, insp: r.url })} empty="No URLs match this filter." indexOffset={page * PAGE_SIZE} sort={sort} onSort={(s) => { setSort(s); setPage(0); }} />}
      <div className="toolbar">
        <span className="count-label">{total ? `Showing ${page * PAGE_SIZE + 1} to ${Math.min(total, (page + 1) * PAGE_SIZE)} of ${total}` : 'No URLs match this filter.'}</span>
        <span style={{ marginLeft: 'auto' }} />
        <button className="btn" disabled={page === 0 || loading} onClick={() => setPage(page - 1)}>Previous</button>
        <span className="count-label">Page {page + 1} of {pageCount}</span>
        <button className="btn" disabled={page + 1 >= pageCount || loading} onClick={() => setPage(page + 1)}>Next</button>
      </div>
      {insp && <Inspector id={id} url={insp} go={go} />}
    </div>
  );
}

/* ================= URL inspector ================= */
function Inspector({ id, url, go }) {
  const [d, setD] = useState(null);
  const [tab, setTab] = useState('details');
  const [h, setH] = useState(null);
  const ref = useRef(null);
  // Moving the cursor with j / k while the inspector is open fires one
  // request per row; only the newest may land, or a slow earlier response
  // shows the details of a URL that is no longer selected.
  useEffect(() => {
    let stop = false;
    setD(null);
    api(`/api/crawls/${id}/url?u=${encodeURIComponent(url)}`).then((x) => { if (!stop) setD(x); }).catch((e) => { if (!stop) setD({ error: e.message }); });
    return () => { stop = true; };
  }, [id, url]);
  const dragOff = useRef(null);
  useEffect(() => () => dragOff.current?.(), []);
  const startDrag = (e) => {
    const parent = ref.current.parentElement.getBoundingClientRect();
    const move = (ev) => setH(Math.min(parent.height - 80, Math.max(120, parent.bottom - ev.clientY)));
    const up = () => { window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); dragOff.current = null; };
    dragOff.current = up;
    window.addEventListener('mousemove', move); window.addEventListener('mouseup', up); e.preventDefault();
  };
  const p = d?.page;
  const tabs = d && !d.error ? [['details', 'Details'], ['inlinks', 'Inlinks', d.inlinks.length], ['outlinks', 'Outlinks', d.outlinks.length], ['issues', 'Problems', d.issues.length],
    ['chain', 'Redirect chain', d.redirect_chain.length || null], ['path', 'Click path', d.click_path.length - 1], ['render', 'Raw vs rendered']] : [];
  const kv = (rows) => <div className="kv">{rows.filter(Boolean).map(([k, v]) => [<div key={k + 'k'}>{k}</div>, <div key={k + 'v'}>{v ?? <span className="faint">-</span>}</div>])}</div>;
  return (
    <div className="inspector" ref={ref} style={h ? { height: h } : null}>
      <div className="drag" onMouseDown={startDrag} title="Drag to resize" />
      <div className="tabs">
        {tabs.map(([k, l, c]) => <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}{c != null && <span className="c">{c}</span>}</button>)}
        <button className="x" onClick={() => go({ insp: null })} title="Close (Esc)">Close</button>
      </div>
      <div className="scroll">
        {!d && <p className="muted" style={{ padding: 10 }}>Loading {shortUrl(url)}</p>}
        {d?.error && <p className="err" style={{ padding: 10 }}>{d.error}</p>}
        {p && tab === 'details' && kv([
          ['Address', <span className="u" key="a">{p.url}</span>], ['Status', <Status code={p.status} key="s" />], ['Indexability', p.indexable ? 'Indexable' : p.index_reason],
          ['Title', p.title && `${p.title} (${p.title_len})`], ['Meta description', p.meta_description && `${p.meta_description} (${p.meta_len})`], ['H1', (p.h1 || []).join(' | ')],
          ['Canonical', p.canonical_url ? <span className="u" key="c">{p.canonical_url} ({p.canonical})</span> : 'none'], ['Robots', p.meta_robots || 'none'],
          ['Template', p.template], ['Depth', p.depth], ['Inlinks / outlinks', `${p.inlinks} / ${p.outlinks}`], ['First found on', p.found_from && <span className="u" key="f">{p.found_from}</span>],
          ['Words', p.word_count], ['Images (no alt)', `${p.images} (${p.images_no_alt})`], ['Schema', p.schema], ['Language', p.lang], ['Response', p.response_ms != null && `${p.response_ms} ms, ${((p.bytes || 0) / 1024).toFixed(1)} KB`],
          ['Content type', p.content_type], ['Root causes', d.causes.length ? d.causes.map((c) => <div key={c.id}><span className="link" onClick={() => go({ view: 'causes', sel: c.id, insp: null })}>{c.title}</span></div>) : null],
        ])}
        {d && !d.error && tab === 'inlinks' && <Grid rows={d.inlinks} rowKey={(r, i) => i} active={false} cols={[
          { key: 'from', label: 'From', cls: 'u', cell: (r) => shortUrl(r.from) }, { key: 'anchor', label: 'Anchor text' }, { key: 'zone', label: 'Position' },
          { key: 'nofollow', label: 'Follow', cell: (r) => (r.nofollow ? <span style={{ color: 'var(--s4)' }}>nofollow</span> : 'follow') }]} />}
        {d && !d.error && tab === 'outlinks' && <Grid rows={d.outlinks} rowKey={(r, i) => i} active={false} cols={[
          { key: 'to', label: 'To', cls: 'u', cell: (r) => (r.internal ? shortUrl(r.to) : r.to) }, { key: 'status', label: 'Status', cell: (r) => (r.status !== undefined ? <Status code={r.status} /> : <span className="faint">not crawled</span>) },
          { key: 'anchor', label: 'Anchor text' }, { key: 'zone', label: 'Position' }, { key: 'internal', label: 'Type', cell: (r) => (r.internal ? 'internal' : 'external') }]} />}
        {d && !d.error && tab === 'issues' && <table className="g" style={{ width: '100%' }}><tbody>{d.issues.length ? d.issues.map((i) => (
          <tr key={i.id} onClick={() => go({ view: 'issues', sel: i.id })} style={{ cursor: 'pointer' }}><td style={{ width: 54 }}><Pips n={i.impact} /></td><td className="ink">{i.title}</td><td className="muted">{i.module}</td></tr>))
          : <tr><td className="muted">No problems on this URL.</td></tr>}</tbody></table>}
        {d && !d.error && tab === 'chain' && (d.redirect_chain.length ? <table className="g" style={{ width: '100%' }}><tbody>{d.redirect_chain.map((c, i) => (
          <tr key={c.url}><td className="r idx">{i}</td><td><Status code={c.status} /></td><td className="u">{c.url}</td></tr>))}</tbody></table> : <p className="muted" style={{ padding: 10 }}>This URL does not redirect.</p>)}
        {d && !d.error && tab === 'path' && <table className="g" style={{ width: '100%' }}><tbody>{d.click_path.map((u, i) => (
          <tr key={u + i}><td className="r idx">{i}</td><td className="u">{u}</td></tr>))}</tbody></table>}
        {p && tab === 'render' && kv([
          ['Words', `HTML ${p.word_count ?? '-'}  /  JS ${p.rendered?.words ?? 'not sampled'}  /  mobile UA ${p.mobile?.words ?? 'not sampled'}`],
          ['Title', `HTML "${p.title || ''}"  /  JS "${p.rendered?.title ?? '-'}"`], ['Internal links', `HTML ${p.outlinks}  /  JS ${p.rendered?.links ?? '-'}`],
          ['Mobile status', p.mobile?.status], ['Framework hint', p.tech?.framework], ['Empty root element', p.tech?.empty_root && `#${p.tech.empty_root}`], ['Script tags', p.tech?.scripts],
        ])}
      </div>
    </div>
  );
}

/* ================= Templates ================= */
function Templates({ data, go }) {
  const { summary: s, issues } = data;
  const rows = s.templates.map((t) => ({ ...t, fixes: issues.filter((i) => (i.templates?.fix || []).some((x) => x.id === t.id)) }));
  const [cur, setCur] = useState(rows[0]?.id);
  const t = rows.find((r) => r.id === cur);
  return (
    <div className="vsplit">
      <div className="toolbar"><span className="count-label">{rows.length} templates. Grouped by URL pattern and HTML structure. Enter opens the URLs of a template.</span></div>
      <Grid rows={rows} rowKey={(r) => r.id} cursor={cur} onCursor={setCur} onOpen={(r) => go({ view: 'urls', q: `template:"${r.name}"`, sel: null })} cols={[
        { key: 'name', label: 'Template', cell: (r) => <span className="ink">{r.name}</span> }, { key: 'pattern', label: 'Pattern', cls: 'u' }, { key: 'page_count', label: 'URLs', r: true },
        { key: 'fixes', label: 'Template-level problems', r: true, sort: (r) => r.fixes.length, cell: (r) => r.fixes.length || <span className="faint">0</span> },
        { key: 'sample_url', label: 'Example', cls: 'u', cell: (r) => shortUrl(r.sample_url) }]} />
      {t && <div className="inspector" style={{ height: '38%' }}>
        <div className="tabs"><button className="on">Problems fixed in {t.name}</button></div>
        <div className="scroll"><table className="g" style={{ width: '100%' }}><tbody>{t.fixes.length ? t.fixes.map((i) => {
          const tf = i.templates.fix.find((x) => x.id === t.id);
          return <tr key={i.id} onClick={() => go({ view: 'issues', sel: i.id })} style={{ cursor: 'pointer' }}><td style={{ width: 54 }}><Pips n={i.impact} /></td><td className="ink">{i.title}</td><td className="r">{tf.hits} / {tf.total}</td></tr>;
        }) : <tr><td className="muted">No problem covers most of this template.</td></tr>}</tbody></table></div>
      </div>}
    </div>
  );
}

/* ================= Performance ================= */
const RATING = { FAST: ['Good', 'var(--s2)'], AVERAGE: ['Needs improvement', 'var(--s4)'], SLOW: ['Poor', 'var(--s5)'] };
function Performance({ psi }) {
  if (!psi?.length) return <p className="muted" style={{ padding: 12 }}>No PageSpeed data. Set PSI_API_KEY on the server and choose PageSpeed checks when starting the crawl.</p>;
  const rows = psi.filter((r) => !r.error).flatMap((r) => {
    const f = r.field || r.origin_field;
    return (f?.metrics || []).map((m) => ({ url: r.url, strategy: r.strategy, scope: r.field ? 'URL' : 'Origin', ...m, lab: r.lab?.score }));
  });
  const opps = psi.filter((r) => r.lab).flatMap((r) => (r.lab.opportunities || []).map((o) => ({ url: r.url, ...o })));
  return (
    <div className="vsplit">
      <div className="toolbar"><span className="count-label">CrUX p75 over 28 days. Origin rows are used where a URL lacks its own field data.</span></div>
      <Grid rows={rows} rowKey={(r, i) => i} active={false} cols={[
        { key: 'url', label: 'URL', cls: 'u', cell: (r) => shortUrl(r.url) }, { key: 'strategy', label: 'Device' }, { key: 'scope', label: 'Scope' }, { key: 'metric', label: 'Metric' },
        { key: 'p75', label: 'p75', r: true, cell: (r) => `${r.p75}${r.unit}` }, { key: 'good', label: 'Good under', r: true, cell: (r) => `${r.good}${r.unit}` },
        { key: 'category', label: 'Rating', cell: (r) => <span style={{ color: RATING[r.category]?.[1] }}>{RATING[r.category]?.[0] || r.category}</span> }, { key: 'lab', label: 'Lab score', r: true }]} />
      {opps.length > 0 && <div className="inspector" style={{ height: '40%' }}><div className="tabs"><button className="on">Lab opportunities<span className="c">{opps.length}</span></button></div>
        <Grid rows={opps} rowKey={(r, i) => i} active={false} cols={[{ key: 'url', label: 'URL', cls: 'u', cell: (r) => shortUrl(r.url) }, { key: 'title', label: 'Opportunity' },
          { key: 'savings_ms', label: 'Est. ms', r: true }, { key: 'savings_bytes', label: 'Est. KB', r: true, cell: (r) => (r.savings_bytes ? Math.round(r.savings_bytes / 1024) : '') }]} /></div>}
    </div>
  );
}

/* ================= Search Console ================= */
function Gsc({ gsc, issues }) {
  const [tab, setTab] = useState('index');
  if (!gsc) return <p className="muted" style={{ padding: 12 }}>Search Console is not connected. Set GSC_SERVICE_ACCOUNT on the server and add the service account email as a user on the property.</p>;
  const sd = issues.find((i) => i.key === 'striking-distance')?.evidence?.queries || [];
  const can = (issues.find((i) => i.key === 'cannibalization')?.evidence?.queries || []).flatMap((q) => (q.pages || []).map((p) => ({ query: q.query, total: q.impressions, ...p })));
  const inspections = gsc.inspections || [];
  return (
    <div className="vsplit">
      <div className="tabs"><button className={tab === 'index' ? 'on' : ''} onClick={() => setTab('index')}>URL Inspection<span className="c">{inspections.length}</span></button>
        <button className={tab === 'sd' ? 'on' : ''} onClick={() => setTab('sd')}>Positions 11 to 20<span className="c">{sd.length}</span></button>
        <button className={tab === 'can' ? 'on' : ''} onClick={() => setTab('can')}>Cannibalization<span className="c">{can.length}</span></button>
        <span className="count-label" style={{ marginLeft: 'auto', alignSelf: 'center', paddingRight: 10 }}>{gsc.property}, {gsc.start} to {gsc.end}</span></div>
      {tab === 'index' && <Grid rows={inspections} rowKey={(r) => r.url} active={false} cols={[{ key: 'url', label: 'URL', cls: 'u', cell: (r) => shortUrl(r.url) }, { key: 'verdict', label: 'Verdict' },
        { key: 'coverage_state', label: 'Coverage' }, { key: 'google_canonical', label: 'Google canonical', cls: 'u', cell: (r) => shortUrl(r.google_canonical || '') }, { key: 'last_crawl_time', label: 'Last crawl', cell: (r) => (r.last_crawl_time || '').slice(0, 10) }]} />}
      {tab === 'sd' && <Grid rows={sd} rowKey={(r, i) => i} active={false} cols={[{ key: 'query', label: 'Query' }, { key: 'page', label: 'URL', cls: 'u', cell: (r) => shortUrl(r.page) }, { key: 'position', label: 'Position', r: true }, { key: 'impressions', label: 'Impressions', r: true }]} />}
      {tab === 'can' && <Grid rows={can} rowKey={(r, i) => i} active={false} cols={[{ key: 'query', label: 'Query' }, { key: 'page', label: 'URL', cls: 'u', cell: (r) => shortUrl(r.page) }, { key: 'position', label: 'Position', r: true }, { key: 'impressions', label: 'Impr.', r: true }, { key: 'clicks', label: 'Clicks', r: true }]} />}
    </div>
  );
}

/* ================= Command palette ================= */
function Palette({ data, go, id, close }) {
  const [q, setQ] = useState('');
  const [i, setI] = useState(0);
  // URL matches come from the server (P2-07): the dashboard no longer
  // downloads every page of the crawl. Bare words search URL/title; a
  // filter expression (with ":") is left to the URL view.
  const [urlItems, setUrlItems] = useState([]);
  useEffect(() => {
    if (q.includes(':')) { setUrlItems([]); return; }
    let stop = false;
    const t = setTimeout(() => {
      api(`/api/crawls/${id}/pages?q=${encodeURIComponent(q)}&limit=20`).then((body) => {
        if (!stop) setUrlItems(body.rows || []);
      }).catch(() => {});
    }, 200);
    return () => { stop = true; clearTimeout(t); };
  }, [id, q]);
  const items = useMemo(() => {
    const out = VIEWS.map(([k, l, key]) => ({ kind: 'View', title: l, hint: `g ${key}`, run: () => go({ view: k, sel: null, insp: null, q: null, cat: null }) }));
    out.push({ kind: 'Action', title: 'Download PDF report', run: () => window.open(`${API}/api/crawls/${id}/report.pdf`, '_blank') });
    out.push({ kind: 'Action', title: 'Designed PDF report (PDF Studio)', run: () => window.open(`${API}/api/crawls/${id}/report-designed.pdf?cover_style=swoosh-dark-2`, '_blank') });
    out.push({ kind: 'Action', title: 'Export developer task list (CSV)', run: () => { window.location.href = `${API}/api/crawls/${id}/tasks.csv`; } });
    out.push({ kind: 'Action', title: 'Start a new audit', run: () => { window.location.href = '/new'; } });
    PRESETS.slice(1).forEach(([l, v]) => out.push({ kind: 'Filter', title: `URLs: ${l}`, hint: v, run: () => go({ view: 'urls', q: v, sel: null, insp: null }) }));
    data?.causes.forEach((c) => out.push({ kind: 'Cause', title: c.title, run: () => go({ view: 'causes', sel: c.id, insp: null, q: null }) }));
    data?.issues.forEach((x) => out.push({ kind: 'Problem', title: x.title, hint: x.module, run: () => go({ view: 'issues', sel: x.id, insp: null, q: null }) }));
    urlItems.forEach((p) => out.push({ kind: 'URL', title: shortUrl(p.url), hint: p.status, run: () => go({ view: 'urls', q: '', sel: p.url, insp: p.url }) }));
    return out;
  }, [data, urlItems, go, id]);
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const list = (words.length ? items.filter((x) => words.every((w) => `${x.kind} ${x.title} ${x.hint ?? ''}`.toLowerCase().includes(w))) : items).slice(0, 60);
  const run = (x) => { close(); x?.run(); };
  return (
    <div className="overlay" onMouseDown={close}>
      <div className="palette" role="dialog" aria-modal="true" aria-label="Command palette" onMouseDown={(e) => e.stopPropagation()}>
        <input autoFocus value={q} placeholder="Type a view, cause, problem, URL or action" onChange={(e) => { setQ(e.target.value); setI(0); }}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') { setI(Math.max(0, Math.min(list.length - 1, i + 1))); e.preventDefault(); }
            if (e.key === 'ArrowUp') { setI(Math.max(0, i - 1)); e.preventDefault(); }
            if (e.key === 'Enter') run(list[i]);
            if (e.key === 'Escape') close();
          }} />
        <ul>{list.map((x, n) => (
          <li key={x.kind + x.title + n} className={n === i ? 'cur' : ''} onMouseEnter={() => setI(n)} onClick={() => run(x)}>
            <span className="kind">{x.kind}</span><span className="t">{x.title}</span><span className="faint mono">{x.hint}</span></li>))}
          {!list.length && <li><span /><span className="muted">No match</span></li>}
        </ul>
      </div>
    </div>
  );
}

function Help({ close }) {
  const keys = [['Ctrl K', 'Command palette: jump to any view, cause, problem or URL'], ['g o / g a / g r / g k / g e', 'Overview, ask AI, AI review, internal links, content export'], ['g c / g i / g u', 'Root causes, problems, URLs'], ['g t / g p / g s / g l', 'Templates, performance, Search Console, crawl log'],
    ['j / k or arrows', 'Move the row cursor'], ['Enter', 'Open the URL inspector for the row'], ['Esc', 'Close the inspector or overlay'], ['/', 'Focus the URL filter'], ['e', 'Export the current URL grid as CSV'], ['?', 'This panel']];
  return (
    <div className="overlay" onMouseDown={close}>
      <div className="help" role="dialog" aria-modal="true" aria-label="Keyboard shortcuts" onMouseDown={(e) => e.stopPropagation()}>
        <h2 style={{ marginBottom: 8 }}>Keyboard</h2>
        <table><tbody>{keys.map(([k, v]) => <tr key={k}><td><kbd>{k}</kbd></td><td>{v}</td></tr>)}</tbody></table>
        <h2 style={{ margin: '14px 0 8px' }}>URL filter fields</h2>
        <table><tbody>
          <tr><td className="mono">status</td><td>200, 301, 4xx, &gt;=400, error</td></tr>
          <tr><td className="mono">depth inlinks outlinks words jswords ms bytes titlelen metalen h1</td><td>number, comparison (&gt;3, &lt;=1) or range (100..300)</td></tr>
          <tr><td className="mono">indexable</td><td>yes or no</td></tr>
          <tr><td className="mono">canonical</td><td>self, other or none</td></tr>
          <tr><td className="mono">robots reason template source title url schema</td><td>text match, * as wildcard, quotes for spaces</td></tr>
          <tr><td className="mono">-field:value</td><td>exclude matches, for example -source:sitemap</td></tr>
        </tbody></table>
        <p className="muted" style={{ marginTop: 10, marginBottom: 0 }}>Example: <span className="mono">status:200 indexable:yes canonical:none depth:&gt;2</span></p>
      </div>
    </div>
  );
}

export { FIELDS };
