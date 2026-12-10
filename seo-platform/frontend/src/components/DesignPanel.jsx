import { useEffect, useMemo, useState } from 'react';
import { STANDARD_CHART_COLORS, FONTS, REFERENCE_PALETTES, TEMPLATES, THEMES } from '../data/catalog.js';
import { fetchCovers, fetchTemplates } from '../lib/api.js';
import { buildVariants, searchVariants, VARIANT_FORMULA } from '../lib/templates.js';
import { Group } from './ui.jsx';

const HEX = /^#[0-9A-F]{6}$/;

/** Sketch of where the title sits on a cover, drawn over the real cover art. */
function CoverSketch({ layout }) {
  const light = (tone) => (tone === 'light' ? 'rgba(255,255,255,.92)' : 'rgba(29,35,48,.85)');
  const left = `${(layout.text_left ?? 0.1) * 100}%`;
  const width = `${layout.text_width * 100 * 0.8}%`;
  const center = layout.align === 'center';
  const base = { position: 'absolute', left: center ? '20%' : left, borderRadius: 1 };
  return (
    <>
      <i style={{ ...base, top: `${layout.title_top * 100 + 4}%`, width: center ? '60%' : width, height: '5%', background: light(layout.title_tone) }} />
      <i style={{ ...base, top: `${layout.title_top * 100 + 11}%`, width: center ? '40%' : `calc(${width} * .6)`, height: '5%', background: light(layout.title_tone) }} />
      <i style={{ ...base, top: `${layout.title_top * 100 + 19}%`, width: center ? '50%' : `calc(${width} * .75)`, height: '2%', background: light(layout.title_tone), opacity: 0.5 }} />
    </>
  );
}

export default function DesignPanel({ doc, set }) {
  const [covers, setCovers] = useState(null);
  const [coverError, setCoverError] = useState('');
  const [variantQuery, setVariantQuery] = useState('');
  const [variants, setVariants] = useState([]);
  const [variantTotal, setVariantTotal] = useState(6320);
  const [variantError, setVariantError] = useState('');
  const [tone, setTone] = useState('all');
  const [family, setFamily] = useState('all');
  const accentOk = HEX.test(doc.accent);
  const secondaryOk = !doc.secondary || HEX.test(doc.secondary);

  useEffect(() => {
    if (!accentOk || !secondaryOk) return undefined;
    const ctl = new AbortController();
    const t = setTimeout(() => {
      fetchCovers({ accent: doc.accent, secondary: doc.secondary, orientation: doc.orientation }, ctl.signal)
        .then((data) => {
          // Raw SVG compresses well over the wire; turn it into image URLs once here.
          data.styles = data.styles.map((c) => ({ ...c, src: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(c.svg)}` }));
          setCovers(data);
          setCoverError('');
        })
        .catch((e) => { if (e.name !== 'AbortError') setCoverError('Cover previews need the API to be running.'); });
    }, 250);
    return () => { clearTimeout(t); ctl.abort(); };
  }, [doc.accent, doc.secondary, doc.orientation, accentOk, secondaryOk]);

  const visible = useMemo(() => (covers?.styles || []).filter((c) => (tone === 'all' || c.tone === tone) && (family === 'all' || c.family === family)), [covers, tone, family]);

  // Template variants (6,320 generated): search the server catalog, and
  // fall back to generating the same variants locally from the cover list.
  useEffect(() => {
    const ctl = new AbortController();
    const t = setTimeout(() => {
      fetchTemplates({ q: variantQuery, per_page: 12 }, ctl.signal)
        .then((data) => { setVariants(data.variants || []); setVariantTotal(data.total || 0); setVariantError(''); })
        .catch((e) => {
          if (e.name === 'AbortError') return;
          const local = buildVariants({
            coverIds: (covers?.styles || []).map((c) => c.id),
            palettes: Object.fromEntries(REFERENCE_PALETTES.map((p) => [p.id, [p.name, p.colors]])),
            typographies: FONTS.map((f) => f.id),
            templates: TEMPLATES.map((x) => x.id),
          });
          const found = searchVariants(local, variantQuery);
          setVariants(found.slice(0, 12));
          setVariantTotal(found.length);
          setVariantError('API unreachable — showing generated variants locally.');
        });
    }, 300);
    return () => { clearTimeout(t); ctl.abort(); };
  }, [variantQuery, covers]);
  const current = (covers?.styles || []).find((c) => c.id === doc.cover_style);
  const groups = useMemo(() => THEMES.reduce((acc, t) => ({ ...acc, [t.group]: [...(acc[t.group] || []), t] }), {}), []);
  const autoSecondary = !doc.secondary;
  const effectiveSecondary = doc.secondary || covers?.secondary || '#999999';

  return (
    <>
      <Group title="Template">
        <div className="template-grid">
          {TEMPLATES.map((t) => (
            <button key={t.id} className={`template-card${doc.template_id === t.id ? ' on' : ''}`} onClick={() => set({ template_id: t.id })} style={{ '--a': doc.accent }}>
              <span className={`thumb thumb-${t.id}`}><i /><i /><i /></span>
              <b>{t.name}</b>
              <small>{t.desc}</small>
            </button>
          ))}
        </div>
      </Group>

      <Group title={`Template variants (${variantTotal.toLocaleString()} generated)`}>
        <p className="muted-note top">{VARIANT_FORMULA}. Generated combinations of the 158 shipped covers — not 5,800 individually designed templates. Imported dataset templates (if any) appear first.</p>
        <input className="input" value={variantQuery} placeholder="Search variants — e.g. swoosh, Corporate Blue, Geometric…" onChange={(e) => setVariantQuery(e.target.value)} aria-label="Search template variants" />
        <div className="variant-list">
          {variants.map((v) => (
            <button key={v.id} className={`variant-card${doc.cover_style === v.cover_style && doc.accent === v.accent && doc.typography === v.typography ? ' on' : ''}`}
              onClick={() => set({ template_id: v.template_id, cover_style: v.cover_style, accent: v.accent, secondary: v.secondary || '', typography: v.typography, chart_palette: v.chart_palette || 'brand', theme: 'Custom', include_cover: true })}
              title={v.description || v.name}>
              <i style={{ background: `linear-gradient(135deg, ${v.accent} 0 60%, ${v.secondary || '#999'} 60% 100%)` }} />
              <span><b>{v.name}</b><small>{v.source === 'imported' ? 'Imported dataset' : 'Generated'} · {v.template_id} · {v.id}</small></span>
            </button>
          ))}
        </div>
        {variantError && <p className="field-hint">{variantError}</p>}
        {!variants.length && !variantError && <p className="field-hint">No variants match that search.</p>}
      </Group>

      <Group title={`Cover design${covers ? ` (${covers.styles.length + 1})` : ''}`} action={!doc.include_cover && <button className="link-btn" onClick={() => set({ include_cover: true })}>Turn cover on</button>}>
        <p className="muted-note top">Any cover works with any template, paper size and colour. Selected: <b>{current?.name || 'Template default'}</b></p>
        <div className="cover-filters">
          <div className="segmented small">
            {['all', 'light', 'dark'].map((t) => <button key={t} className={tone === t ? 'on' : ''} onClick={() => setTone(t)}>{t === 'all' ? 'All' : t === 'light' ? 'Light' : 'Dark'}</button>)}
          </div>
          <select className="input" value={family} onChange={(e) => setFamily(e.target.value)} aria-label="Design family">
            <option value="all">All design families</option>
            {Object.entries(covers?.families || {}).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
        </div>
        <div className={`cover-grid ${doc.orientation}`}>
          <button className={`cover-card${doc.cover_style === 'template' ? ' on' : ''}`} onClick={() => set({ cover_style: 'template' })}>
            <span className={`cover-thumb thumb thumb-${doc.template_id}`} style={{ '--a': doc.accent }}><i /><i /><i /></span>
            <small>Template default</small>
          </button>
          {visible.map((c) => (
            <button key={c.id} className={`cover-card${doc.cover_style === c.id ? ' on' : ''}`} onClick={() => set({ cover_style: c.id, include_cover: true })} title={c.name}>
              <span className="cover-thumb"><img src={c.src} alt="" loading="lazy" /><CoverSketch layout={c.layout} /></span>
              <small>{c.name}</small>
            </button>
          ))}
        </div>
        {coverError && <p className="field-hint">{coverError}</p>}
      </Group>

      <Group title="Colour themes">
        {Object.entries(groups).map(([group, themes]) => (
          <div key={group} className="theme-group">
            <span className="eyebrow">{group}</span>
            <div className="swatches">
              {themes.map((t) => (
                <button key={t.name} className={`swatch${doc.theme === t.name ? ' on' : ''}`} title={`${t.name}: ${t.accent} + ${t.secondary}`}
                  onClick={() => set({ theme: t.name, accent: t.accent, secondary: t.secondary, ...(t.chart ? { chart_palette: t.chart } : {}) })}>
                  <i style={{ background: t.swatch
                    ? `linear-gradient(135deg, ${t.swatch[0]} 0 25%, ${t.swatch[1]} 25% 50%, ${t.swatch[2]} 50% 75%, ${t.swatch[3]} 75%)`
                    : `linear-gradient(135deg, ${t.accent} 0 62%, ${t.secondary} 62% 100%)` }} />
                  <span>{t.name}</span>
                </button>
              ))}
            </div>
          </div>
        ))}
        <div className="colour-pickers">
          <label className="custom-colour">
            <input type="color" value={accentOk ? doc.accent : '#4568F5'} onChange={(e) => set({ accent: e.target.value.toUpperCase(), theme: 'Custom' })} />
            <span><b>Main colour</b><small>Headings, accents</small></span>
            <input className="input hex" value={doc.accent} maxLength={7}
              onChange={(e) => { const v = e.target.value.toUpperCase(); if (/^#[0-9A-F]{0,6}$/.test(v)) set({ accent: v, theme: 'Custom' }); }} />
          </label>
          <label className="custom-colour">
            <input type="color" value={HEX.test(effectiveSecondary) ? effectiveSecondary : '#999999'} onChange={(e) => set({ secondary: e.target.value.toUpperCase(), theme: 'Custom' })} />
            <span><b>Secondary colour</b><small>{autoSecondary ? `Auto: ${effectiveSecondary}` : 'Cover details'}</small></span>
            <span className="row-gap tight">
              <input className="input hex" value={doc.secondary} placeholder="Auto" maxLength={7}
                onChange={(e) => { const v = e.target.value.toUpperCase(); if (/^(#[0-9A-F]{0,6})?$/.test(v)) set({ secondary: v, theme: 'Custom' }); }} />
              {!autoSecondary && <button className="link-btn" onClick={() => set({ secondary: '', theme: 'Custom' })}>Auto</button>}
            </span>
          </label>
        </div>
        {(!accentOk || !secondaryOk) && <p className="field-hint warn">Enter a full 6-digit hex colour, such as #4568F5.</p>}
      </Group>

      <Group title="Chart colours">
        <p className="muted-note top">Charts always use the standard basic colours — blue, green, yellow, orange, red, purple, teal, pink — whatever the design is. The design palette drives the cover, headings and tables only.</p>
        <div className="palette-list">
          <span className="palette-card on">
            <span className="palette-strip">{STANDARD_CHART_COLORS.map((c, i) => <i key={i} style={{ background: c }} />)}</span>
            <b>Standard basic colours</b>
          </span>
        </div>
      </Group>

      <Group title="Typography">
        <div className="font-list">
          {FONTS.map((f) => (
            <button key={f.id} className={`font-card${doc.typography === f.id ? ' on' : ''}`} onClick={() => set({ typography: f.id })}>
              <span className="font-sample" style={{ fontFamily: f.css }}>Aa</span>
              <span><b>{f.id}</b><small>{f.note}</small></span>
            </button>
          ))}
        </div>
      </Group>
    </>
  );
}
