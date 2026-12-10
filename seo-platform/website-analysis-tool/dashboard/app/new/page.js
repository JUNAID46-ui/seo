'use client';
import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { api } from '../../lib/api';
import { Frame, ThemeToggle } from '../../components/ui';

export default function NewAudit() {
  const router = useRouter();
  const [f, setF] = useState({ url: '', client_name: '', max_pages: 1000, render_count: 10, psi_pages: 3, gsc_inspect: 30, concurrency: 4, delay_ms: 150, respect_robots: true, force_nap_refresh: false, rendering: 'auto', list_urls_text: '', confirm_permission: false });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value });
  // List mode: one URL per line, trimmed, de-duplicated, order kept.
  const listUrls = [...new Set(f.list_urls_text.split('\n').map((l) => l.trim()).filter(Boolean))];

  async function submit(e) {
    e.preventDefault();
    setBusy(true); setError('');
    try {
      if (listUrls.length > 50000) throw new Error(`List mode allows at most 50,000 URLs (got ${listUrls.length.toLocaleString()}).`);
      const num = ['max_pages', 'render_count', 'psi_pages', 'gsc_inspect', 'concurrency', 'delay_ms'];
      const { list_urls_text, ...rest } = f;
      // The engine expects the first listed URL as `start` too (see
      // crawler/engine.py list-mode seeding), so it becomes the start URL.
      const body = { ...rest, client_name: f.client_name || null, ...Object.fromEntries(num.map((k) => [k, +f[k]])),
        url: listUrls.length ? listUrls[0] : f.url, list_urls: listUrls.length ? listUrls : null };
      const c = await api('/api/crawls', { method: 'POST', body: JSON.stringify(body) });
      router.push(`/crawls/${c.id}`);
    } catch (err) { setError(err.message); setBusy(false); }
  }

  const num = (k, label, help, attrs) => (
    <label className="field"><span>{label}</span><input type="text" inputMode="numeric" value={f[k]} onChange={set(k)} {...attrs} /><small>{help}</small></label>
  );
  return (
    <Frame
      rail={<div className="rail-group"><Link href="/"><span>All sites</span></Link><Link href="/new" className="on"><span>New audit</span></Link></div>}
      crumb={<><Link href="/">Sites</Link><span>/</span><b>New audit</b></>}
      actions={<ThemeToggle />}
      status={<span>Crawler config</span>}
    >
      <div className="page"><div className="page-inner">
        <form className="form" onSubmit={submit}>
          <h1 style={{ marginBottom: 12 }}>New crawl</h1>
          <label className="field"><span>Start URL</span><input type="text" placeholder="https://www.example.com/" value={f.url} onChange={set('url')} required={!listUrls.length} autoFocus spellCheck={false} />
            <small>Crawl scope is this host. www and non-www are treated as one site.{listUrls.length ? ' In list mode the first listed URL is used instead.' : ''}</small></label>
          <label className="field"><span>Client</span><input type="text" value={f.client_name} onChange={set('client_name')} /><small>Printed on the PDF cover. Optional.</small></label>
          <div className="cols2">
            {num('max_pages', 'URL limit', 'Crawl stops queueing new URLs at this count.')}
            {num('concurrency', 'Concurrent requests', '1 to 10. Lower for shared hosting.')}
            {num('delay_ms', 'Delay per worker (ms)', 'Pause after each request.')}
            {num('render_count', 'JS render sample', 'URLs rendered in Chromium and diffed against raw HTML.')}
            {num('psi_pages', 'PageSpeed URLs', 'Top URLs by depth and inlinks. Needs PSI_API_KEY.')}
            {num('gsc_inspect', 'URL Inspection quota', 'GSC allows about 2,000 per property per day.')}
            <label className="field"><span>Rendering</span><select value={f.rendering} onChange={set('rendering')}>
              <option value="auto">Auto — render in a browser only if the page is an empty shell</option>
              <option value="raw">Raw — never render, raw HTML only</option>
              <option value="js">JS — render every page in Chromium (slower)</option>
            </select><small>Use JS for JavaScript-heavy sites whose content is not in the raw HTML.</small></label>
          </div>
          <label className="field"><span>List of URLs (list mode)</span><textarea rows={6} value={f.list_urls_text} onChange={set('list_urls_text')} placeholder={'https://www.example.com/page-1/\nhttps://www.example.com/page-2/'} spellCheck={false} style={{ height: 'auto', padding: '6px 8px', resize: 'vertical', lineHeight: 1.5, fontFamily: 'var(--mono)', fontSize: 12 }} />
            <small>Crawl exactly these URLs and do not follow links. One URL per line; the first URL is used as the start URL. Leave empty for a normal crawl.{listUrls.length ? ` ${listUrls.length.toLocaleString()} URL${listUrls.length === 1 ? '' : 's'} listed.` : ''}</small></label>
          <label className="check" style={{ marginBottom: 8 }}><input type="checkbox" checked={f.respect_robots} onChange={set('respect_robots')} /> Obey robots.txt (user agent group *)</label>
          <label className="check" style={{ marginBottom: 8 }}><input type="checkbox" checked={f.force_nap_refresh} onChange={set('force_nap_refresh')} /> Re-check Google Business Profile (ignore the cached listing for this site)</label>
          <label className="check" style={{ marginBottom: 14 }}><input type="checkbox" checked={f.confirm_permission} onChange={set('confirm_permission')} required /> I have written authorisation from the site owner to crawl this site.</label>
          {error && <p className="err">{error}</p>}
          <button className="btn solid" disabled={busy} style={{ height: 30, padding: '0 14px' }}>{busy ? 'Queuing' : 'Start crawl'}</button>
        </form>
      </div></div>
    </Frame>
  );
}
