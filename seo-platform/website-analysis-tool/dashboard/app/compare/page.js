'use client';
import { Suspense, useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { api } from '../../lib/api';
import { useLang } from '../../lib/i18n';
import { Frame, Health, ThemeToggle, date } from '../../components/ui';

const ROWS = [
  ['health', 'Health score', (v) => <Health value={v} />],
  ['pages', 'Pages crawled'],
  ['indexable', 'Indexable pages'],
  ['errors', 'Broken URLs (4xx/5xx)'],
  ['redirects', 'Redirects'],
  ['problems', 'Problems found'],
  ['median_response_ms', 'Median response (ms)'],
  ['median_words', 'Median words per page'],
];
const CATS = ['Critical', 'Quick win', 'Strategic', 'Nice to have'];

function Compare() {
  const sp = useSearchParams();
  const router = useRouter();
  const [, t] = useLang();
  const [sites, setSites] = useState(null);
  const [pick, setPick] = useState([]);
  const [data, setData] = useState(null);
  const [waiting, setWaiting] = useState(null);
  const [error, setError] = useState('');
  const crawlIds = sp.get('crawl_ids') || '';
  const siteIds = sp.get('site_ids') || '';

  useEffect(() => { api('/api/sites').then(setSites).catch((e) => setError(e.message)); }, []);
  useEffect(() => { setPick(siteIds.split(',').filter(Boolean).map(Number)); }, [siteIds]);

  useEffect(() => {
    if (!crawlIds && !siteIds) { setData(null); return undefined; }
    let live = true;
    let timer = null;
    const run = async () => {
      setError('');
      try {
        if (crawlIds) {
          // Competitor crawls may still be running: wait for all of them.
          const ids = crawlIds.split(',').filter(Boolean);
          const st = await Promise.all(ids.map((id) => api(`/api/crawls/${id}`).then((c) => ({ id, status: c.status, domain: c.site?.domain })).catch(() => ({ id, status: 'missing' }))));
          if (!live) return;
          const open = st.filter((x) => x.status === 'queued' || x.status === 'running');
          if (open.length) { setWaiting(st); timer = setTimeout(run, 5000); return; }
          setWaiting(null);
        }
        const q = crawlIds ? `crawl_ids=${crawlIds}` : `site_ids=${siteIds}`;
        const d = await api(`/api/compare?${q}`);
        if (live) setData(d);
      } catch (e) { if (live) setError(e.message); }
    };
    run();
    return () => { live = false; if (timer) clearTimeout(timer); };
  }, [crawlIds, siteIds]);

  const toggle = (id) => setPick(pick.includes(id) ? pick.filter((x) => x !== id) : [...pick, id].slice(0, 5));
  const go = () => router.push(`/compare?site_ids=${pick.join(',')}`);
  const cols = data?.columns || [];
  const best = data?.best || {};
  return (
    <Frame nav="compare" crumb={<><Link href="/">Sites</Link><span>/</span><b>{t('Compare')}</b></>} actions={<ThemeToggle />}
      status={<span>{cols.length ? `${cols.length} sites side by side` : 'Pick 2 to 5 sites'}</span>}>
      <div className="page"><div className="page-inner wide">
        <h1>{t('Compare')}</h1>
        <p className="muted">Your site next to competitors, from each site's latest finished crawl. To add a competitor, start a new audit and list it under Competitors, or audit it on its own.</p>
        <div className="site-picks" style={{ margin: '10px 0' }}>
          {(sites || []).filter((s) => s.last_crawl).map((s) => <label key={s.id} className="check"><input type="checkbox" checked={pick.includes(s.id)} onChange={() => toggle(s.id)} />{s.domain}{s.client_name ? <span className="faint"> ({s.client_name})</span> : null}</label>)}
          <button className="btn solid" disabled={pick.length < 2} onClick={go}>{t('Compare')} {pick.length || ''}</button>
        </div>
        {error && <p className="err">{error}</p>}
        {waiting && <div className="notice"><p><b>Waiting for crawls to finish.</b> This page refreshes on its own.</p>
          <ul>{waiting.map((w) => <li key={w.id}>#{w.id} {w.domain || ''}: {w.status} {w.status !== 'done' && <Link className="link" href={`/crawls/${w.id}`}>watch</Link>}</li>)}</ul></div>}
        {cols.length > 0 && <div className="cmp-wrap"><table className="g cmp">
          <thead><tr><th />{cols.map((c) => <th key={c.crawl_id}><Link className="link" href={`/crawls/${c.crawl_id}`}>{c.domain}</Link><br /><small className="faint">#{c.crawl_id} {date(c.date)}</small></th>)}</tr></thead>
          <tbody>
            {ROWS.map(([k, label, fmt]) => <tr key={k}><th>{label}</th>{cols.map((c, i) => {
              const win = best[k]?.includes(i) && cols.length > 1;
              return <td key={c.crawl_id} className={`r${win ? ' best' : ''}`}>{c[k] == null ? <span className="faint">-</span> : fmt ? fmt(c[k]) : c[k].toLocaleString()}{win && <span className="best-tag" title="Best of these sites">best</span>}</td>;
            })}</tr>)}
            {CATS.map((cat) => <tr key={cat}><th>{cat}</th>{cols.map((c) => <td key={c.crawl_id} className="r">{c.by_category?.[cat] ?? 0}</td>)}</tr>)}
          </tbody></table></div>}
        {data?.only_some_have?.length > 0 && <>
          <h2 style={{ marginTop: 18 }}>Problems only some sites have</h2>
          <p className="muted">A cross means the site has this problem. Where a competitor has no cross, they got this right.</p>
          <div className="cmp-wrap"><table className="g cmp">
            <thead><tr><th>Problem</th>{cols.map((c) => <th key={c.crawl_id}>{c.domain}</th>)}</tr></thead>
            <tbody>{data.only_some_have.map((d) => <tr key={d.key}><td className="wrap">{d.title}</td>{d.has.map((h, i) => <td key={i} className="r">{h ? <span className="err" aria-label="has this problem">✕</span> : <span className="ok-text" aria-label="does not have it">✓</span>}</td>)}</tr>)}</tbody>
          </table></div></>}
      </div></div>
    </Frame>
  );
}

export default function ComparePage() {
  return <Suspense fallback={null}><Compare /></Suspense>;
}
