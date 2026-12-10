'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { api } from '../../lib/api';
import { Frame, ThemeToggle, date } from '../../components/ui';

export default function SpiderStart() {
  const router = useRouter();
  const [mode, setMode] = useState('spider');
  const [f, setF] = useState({ url: '', list: '', max_pages: 1000, concurrency: 6, delay_ms: 100, rendering: 'auto', render_count: 10, respect_robots: true, confirm_permission: false });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [recent, setRecent] = useState([]);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value });
  useEffect(() => { api('/api/crawls').then((r) => setRecent(r.slice(0, 12))).catch(() => {}); }, []);

  const listUrls = f.list.split(/\s+/).map((x) => x.trim()).filter((x) => /^https?:\/\//i.test(x));
  async function submit(e) {
    e.preventDefault();
    setBusy(true); setError('');
    try {
      const start = mode === 'list' ? listUrls[0] : f.url;
      if (!start) throw new Error('Paste at least one URL that starts with http:// or https://');
      const body = { url: start, max_pages: mode === 'list' ? listUrls.length : +f.max_pages, concurrency: +f.concurrency, delay_ms: +f.delay_ms, rendering: f.rendering,
        render_count: +f.render_count, psi_pages: 0, gsc_inspect: 0, respect_robots: f.respect_robots, confirm_permission: f.confirm_permission, list_urls: mode === 'list' ? listUrls : null };
      const c = await api('/api/crawls', { method: 'POST', body: JSON.stringify(body) });
      router.push(`/spider/${c.id}`);
    } catch (err) { setError(err.message); setBusy(false); }
  }
  const num = (k, label, help) => <label className="field"><span>{label}</span><input type="text" inputMode="numeric" value={f[k]} onChange={set(k)} /><small>{help}</small></label>;

  return (
    <Frame
      rail={<div className="rail-group"><Link href="/"><span>All sites</span></Link><Link href="/new"><span>New audit</span></Link><Link href="/spider" className="on"><span>SEO Spider</span></Link></div>}
      crumb={<><Link href="/">Sites</Link><span>/</span><b>SEO Spider</b></>}
      actions={<ThemeToggle />}
      status={<span>{mode === 'list' ? `List mode: ${listUrls.length} URLs` : 'Spider mode'}</span>}
    >
      <div className="page"><div className="page-inner">
        <form className="form" onSubmit={submit}>
          <h1 style={{ marginBottom: 4 }}>SEO Spider</h1>
          <p className="muted" style={{ marginBottom: 12 }}>Raw crawl data in tabs and filters: response codes, titles, meta, headings, canonicals, directives, hreflang, images, links, schema, Open Graph, local NAP, security headers and sitemaps. Custom search and extraction run on the saved HTML.</p>
          <div className="seg" style={{ marginBottom: 12 }}>
            <button type="button" className={mode === 'spider' ? 'on' : ''} onClick={() => setMode('spider')}>Spider</button>
            <button type="button" className={mode === 'list' ? 'on' : ''} onClick={() => setMode('list')}>List</button>
          </div>
          {mode === 'spider'
            ? <label className="field"><span>Start URL</span><input type="text" placeholder="https://www.example.com/" value={f.url} onChange={set('url')} required autoFocus spellCheck={false} /><small>Follows internal links on this host.</small></label>
            : <label className="field"><span>URLs, one per line</span><textarea rows={8} value={f.list} onChange={set('list')} spellCheck={false} placeholder={'https://www.example.com/\nhttps://www.example.com/contact/'} style={{ fontFamily: 'var(--mono)', fontSize: 12 }} />
                <small>Only these URLs are fetched. Links are recorded but not followed. All URLs must be on one host. {listUrls.length} valid.</small></label>}
          <div className="cols2">
            {mode === 'spider' && num('max_pages', 'URL limit', 'Stops queueing new URLs at this count.')}
            {num('concurrency', 'Concurrent requests', '1 to 10. Lower for shared hosting.')}
            {num('delay_ms', 'Delay per worker (ms)', 'Pause after each request.')}
            <label className="field"><span>Rendering</span><select value={f.rendering} onChange={set('rendering')}><option value="auto">Auto (browser when HTML is an empty shell)</option><option value="raw">Text only (HTML)</option><option value="js">JavaScript (Chromium)</option></select><small>JavaScript mode is slower, about 3 minutes per 1,000 URLs in tests.</small></label>
            {num('render_count', 'Raw vs rendered sample', 'URLs rendered and compared with raw HTML.')}
          </div>
          <label className="check" style={{ marginBottom: 8 }}><input type="checkbox" checked={f.respect_robots} onChange={set('respect_robots')} /> Obey robots.txt</label>
          <label className="check" style={{ marginBottom: 14 }}><input type="checkbox" checked={f.confirm_permission} onChange={set('confirm_permission')} required /> I have authorisation from the site owner to crawl this site.</label>
          {error && <p className="err">{error}</p>}
          <button className="btn solid" disabled={busy} style={{ height: 30, padding: '0 14px' }}>{busy ? 'Queuing' : 'Start'}</button>
        </form>
        {recent.length > 0 && <>
          <h2 style={{ margin: '26px 0 6px' }}>Open an existing crawl in the Spider</h2>
          <table className="g" style={{ maxWidth: 760 }}><tbody>{recent.map((c) => <tr key={c.id}><td className="mono">#{c.id}</td><td><Link href={`/spider/${c.id}`}>{c.domain}</Link></td><td className="muted">{c.status}</td><td className="muted num">{c.fetched ?? ''}</td><td className="muted">{date(c.started_at)}</td></tr>)}</tbody></table>
        </>}
      </div></div>
    </Frame>
  );
}
