'use client';
import { useEffect, useState } from 'react';
import { API, api } from '../lib/api';

// Dialog that renders the crawl through PDF Studio with a chosen template, cover and colour.
export default function DesignedPdf({ id, close }) {
  const [opt, setOpt] = useState(null);
  const [error, setError] = useState('');
  const [f, setF] = useState(() => {
    const defaults = { template_id: 'northstar', cover_style: 'swoosh-dark-2', accent: '#1F4BD8', typography: 'Modern Sans', chart_palette: 'brand', status: 'none', paper: 'A4', company: '', author: '' };
    try { return { ...defaults, ...(JSON.parse(localStorage.getItem('wb-pdf') || 'null') || {}) }; } catch { return defaults; }
  });
  useEffect(() => { api('/api/pdf-studio/options').then(setOpt).catch((e) => setError(e.message)); }, []);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const open = () => {
    try { localStorage.setItem('wb-pdf', JSON.stringify(f)); } catch {}
    window.open(`${API}/api/crawls/${id}/report-designed.pdf?${new URLSearchParams(f)}`, '_blank');
    close();
  };
  const sel = (k, label, list) => (
    <label className="field"><span>{label}</span>
      <select value={f[k]} onChange={set(k)}>{list.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
  );
  return (
    <div className="overlay" onMouseDown={close}>
      <div className="help" style={{ width: 'min(560px, 94vw)' }} onMouseDown={(e) => e.stopPropagation()}>
        <h2 style={{ marginBottom: 4 }}>Designed PDF report</h2>
        <p className="muted" style={{ marginTop: 0 }}>Rendered by PDF Studio with a cover, charts and your branding. Takes 2 to 5 seconds.</p>
        {error && <div className="err" role="alert" style={{ padding: 10 }}>
          <p style={{ margin: '0 0 8px' }}>{error}</p>
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
            <button className="btn" onClick={close}>Close</button>
            <a className="btn solid" href={`${API}/api/crawls/${id}/report.pdf`} target="_blank" rel="noopener noreferrer" onClick={close}>Open normal PDF</a>
          </div>
        </div>}
        {opt && <>
          <div className="cols2">
            {sel('template_id', 'Template', Object.entries(opt.templates))}
            {sel('cover_style', 'Cover design', [['template', 'Template default'], ...opt.cover_styles.map((c) => [c, c.replace(/-/g, ' ')])])}
            <label className="field"><span>Accent colour</span>
              <span style={{ display: 'flex', gap: 6 }}><input type="color" value={f.accent} onChange={set('accent')} style={{ width: 44, height: 28, padding: 0, border: '1px solid var(--grid)' }} />
                <input type="text" value={f.accent} onChange={set('accent')} pattern="#[0-9A-Fa-f]{6}" /></span></label>
            {sel('typography', 'Typography', opt.typography.map((t) => [t, t]))}
            {sel('chart_palette', 'Chart palette', opt.chart_palettes.map((t) => [t, t.replace(/_/g, ' ')]))}
            {sel('status', 'Watermark', opt.statuses.map((t) => [t, t]))}
            <label className="field"><span>Prepared by (agency)</span><input type="text" value={f.company} onChange={set('company')} placeholder="AchiveX SEO" /></label>
            <label className="field"><span>Author</span><input type="text" value={f.author} onChange={set('author')} /></label>
          </div>
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
            <button className="btn" onClick={close}>Cancel</button>
            <button className="btn solid" onClick={open} disabled={!/^#[0-9A-Fa-f]{6}$/.test(f.accent)}>Generate PDF</button>
          </div>
        </>}
        {!opt && !error && <p className="muted">Loading PDF Studio options</p>}
      </div>
    </div>
  );
}
