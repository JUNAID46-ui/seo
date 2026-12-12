'use client';
import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { api } from '../../lib/api';
import { useLang } from '../../lib/i18n';
import { Frame, ThemeToggle } from '../../components/ui';

// Same numbers as api/automation.py PRESETS, so a scheduled crawl with a
// preset matches what this page starts.
const PRESETS = {
  quick: { max_pages: 50, render_count: 0, psi_pages: 1, gsc_inspect: 0, mobile_count: 3, concurrency: 4, delay_ms: 150 },
  normal: { max_pages: 500, render_count: 10, psi_pages: 3, gsc_inspect: 30, mobile_count: 5, concurrency: 4, delay_ms: 150 },
  full: { max_pages: 5000, render_count: 25, psi_pages: 5, gsc_inspect: 200, mobile_count: 10, concurrency: 4, delay_ms: 150 },
};
const PRESET_TEXT = {
  quick: ['Quick', 'Up to 50 pages, a few minutes. Good for a first look or a sales call.'],
  normal: ['Normal', 'Up to 500 pages with JavaScript, speed and Search Console samples. Right for most small business sites.'],
  full: ['Full', 'Up to 5,000 pages with bigger samples. Takes longer; use it for large sites.'],
};
// Competitor crawls are kept small and polite.
const COMPETITOR = { ...PRESETS.quick, concurrency: 2, delay_ms: 400, respect_robots: true, rendering: 'auto' };
const NUM = ['max_pages', 'render_count', 'psi_pages', 'gsc_inspect', 'mobile_count', 'concurrency', 'delay_ms'];

export default function NewAudit() {
  const router = useRouter();
  const [, t] = useLang();
  const [preset, setPreset] = useState('normal');
  const [adv, setAdv] = useState(false);
  const [f, setF] = useState({ url: '', client_name: '', ...PRESETS.normal, respect_robots: true, force_nap_refresh: false, rendering: 'auto', list_urls_text: '', competitors_text: '', competitor_ok: false, confirm_permission: false, sitemap_only: true });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value });
  const pick = (p) => { setPreset(p); setF({ ...f, ...PRESETS[p] }); };
  const lines = (txt) => [...new Set(txt.split('\n').map((l) => l.trim()).filter(Boolean))];
  const listUrls = lines(f.list_urls_text);
  const competitors = lines(f.competitors_text).slice(0, 4);

  async function submit(e) {
    e.preventDefault();
    setBusy(true); setError('');
    try {
      if (listUrls.length > 50000) throw new Error(`List mode allows at most 50,000 URLs (got ${listUrls.length.toLocaleString()}).`);
      if (competitors.length && !f.competitor_ok) throw new Error('Tick the competitor box, or clear the competitor list.');
      const { list_urls_text, competitors_text, competitor_ok, sitemap_only, ...rest } = f;
      const body = { ...rest, client_name: f.client_name || null, ...Object.fromEntries(NUM.map((k) => [k, +f[k]])),
        url: listUrls.length ? listUrls[0] : f.url, list_urls: listUrls.length ? listUrls : null,
        sitemap_scope: sitemap_only && !listUrls.length ? 'posts_pages' : null };
      const c = await api('/api/crawls', { method: 'POST', body: JSON.stringify(body) });
      const ids = [c.id];
      for (const url of competitors) {
        const x = await api('/api/crawls', { method: 'POST', body: JSON.stringify({ url, ...COMPETITOR, client_name: 'Competitor', confirm_permission: true }) });
        ids.push(x.id);
      }
      router.push(ids.length > 1 ? `/compare?crawl_ids=${ids.join(',')}` : `/crawls/${c.id}`);
    } catch (err) { setError(err.message); setBusy(false); }
  }

  const num = (k, label, help) => (
    <label className="field"><span>{label}</span><input type="text" inputMode="numeric" value={f[k]} onChange={(e) => { setPreset('custom'); set(k)(e); }} /><small>{help}</small></label>
  );
  return (
    <Frame
      nav="new"
      crumb={<><Link href="/">Sites</Link><span>/</span><b>{t('New audit')}</b></>}
      actions={<ThemeToggle />}
      status={<span>{preset === 'custom' ? 'Custom settings' : `${t(PRESET_TEXT[preset][0])} preset`}</span>}
    >
      <div className="page"><div className="page-inner">
        <form className="form" onSubmit={submit}>
          <h1 style={{ marginBottom: 12 }}>{t('New audit')}</h1>
          <label className="field"><span>Website address</span><input type="text" placeholder="https://www.example.com/" value={f.url} onChange={set('url')} required={!listUrls.length} autoFocus spellCheck={false} />
            <small>We check this site and its pages. www and non-www count as one site.</small></label>
          <label className="field"><span>Client name</span><input type="text" value={f.client_name} onChange={set('client_name')} /><small>Shown on the PDF report. Optional.</small></label>

          <div className="field"><span>How deep?</span>
            <div className="presets" role="radiogroup" aria-label="Audit size">
              {Object.entries(PRESET_TEXT).map(([k, [label, help]]) => (
                <button type="button" key={k} role="radio" aria-checked={preset === k} className={`preset${preset === k ? ' on' : ''}`} onClick={() => pick(k)}>
                  <b>{t(label)}</b><small>{help}</small>
                </button>))}
            </div>
          </div>

          <label className="field"><span>Competitors (optional)</span>
            <textarea rows={3} value={f.competitors_text} onChange={set('competitors_text')} placeholder={'https://competitor-one.com/\nhttps://competitor-two.com/'} spellCheck={false} className="mono-area" />
            <small>Up to 4, one per line. Each gets a small, slow crawl (50 pages, robots.txt obeyed) and you land on a side by side comparison.</small></label>
          {competitors.length > 0 && <label className="check" style={{ marginBottom: 8 }}><input type="checkbox" checked={f.competitor_ok} onChange={set('competitor_ok')} /> I am allowed to run a light crawl of these competitor sites.</label>}

          <button type="button" className="btn adv-toggle" onClick={() => setAdv(!adv)} aria-expanded={adv}>{adv ? '▾' : '▸'} {t('Advanced')}</button>
          {adv && <div className="advanced">
            <div className="cols2">
              {num('max_pages', 'URL limit', 'Crawl stops queueing new URLs at this count.')}
              {num('concurrency', 'Concurrent requests', '1 to 10. Lower for shared hosting.')}
              {num('delay_ms', 'Delay per worker (ms)', 'Pause after each request.')}
              {num('render_count', 'JS render sample', 'URLs rendered in Chromium and compared with raw HTML.')}
              {num('mobile_count', 'Mobile check sample', 'URLs fetched as a phone and compared with desktop.')}
              {num('psi_pages', 'PageSpeed URLs', 'Top URLs by depth and inlinks. Needs PSI_API_KEY.')}
              {num('gsc_inspect', 'URL Inspection quota', 'GSC allows about 2,000 per property per day.')}
              <label className="field"><span>Rendering</span><select value={f.rendering} onChange={set('rendering')}>
                <option value="auto">Auto: render in a browser only if the page is an empty shell</option>
                <option value="raw">Raw: never render, raw HTML only</option>
                <option value="js">JS: render every page in Chromium (slower)</option>
              </select><small>Use JS for JavaScript-heavy sites whose content is not in the raw HTML.</small></label>
            </div>
            <label className="field"><span>List of URLs (list mode)</span><textarea rows={6} value={f.list_urls_text} onChange={set('list_urls_text')} placeholder={'https://www.example.com/page-1/\nhttps://www.example.com/page-2/'} spellCheck={false} className="mono-area" />
              <small>Crawl exactly these URLs and do not follow links. One URL per line; the first URL is used as the start URL. Leave empty for a normal crawl.{listUrls.length ? ` ${listUrls.length.toLocaleString()} URL${listUrls.length === 1 ? '' : 's'} listed.` : ''}</small></label>
            <label className="check" style={{ marginBottom: 8 }}><input type="checkbox" checked={f.respect_robots} onChange={set('respect_robots')} /> Obey robots.txt (user agent group *)</label>
            <label className="check" style={{ marginBottom: 8 }}><input type="checkbox" checked={f.force_nap_refresh} onChange={set('force_nap_refresh')} /> Re-check Google Business Profile (ignore the cached listing for this site)</label>
          </div>}

          <label className="check" style={{ margin: '12px 0 2px' }}><input type="checkbox" checked={f.sitemap_only && !listUrls.length} disabled={!!listUrls.length} onChange={set('sitemap_only')} /> {t('Only posts and pages from the sitemap')}</label>
          <small className="muted" style={{ display: 'block', marginLeft: 22 }}>{listUrls.length ? 'Off while a URL list is given: list mode crawls exactly your URLs.' : t('Skips tags, categories, authors, date archives and everything else, and does not follow links. Untick for a full crawl.')}</small>
          <label className="check" style={{ margin: '12px 0 14px' }}><input type="checkbox" checked={f.confirm_permission} onChange={set('confirm_permission')} required /> I have written authorisation from the site owner to crawl this site.</label>
          {error && <p className="err">{error}</p>}
          <button className="btn solid" disabled={busy} style={{ height: 32, padding: '0 16px' }}>{busy ? 'Queuing' : t('Start crawl')}</button>
        </form>
      </div></div>
    </Frame>
  );
}
