'use client';
// Views added to the crawl page: This week, Progress, AI fixes,
// AI visibility and Automation (schedule, alerts, WordPress, GA4).
import { useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';
import { useLang } from '../lib/i18n';
import { EFFORT_WORD, date, plural, shortUrl } from './ui';

const CAT_CLASS = { Critical: 'cat-crit', 'Quick win': 'cat-quick', Strategic: 'cat-strat', 'Nice to have': 'cat-nice' };

function useLoad(path, deps = []) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const reload = () => api(path).then((d) => { setData(d); setError(''); }).catch((e) => setError(e.message));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { setData(null); reload(); }, [path, ...deps]);
  return [data, setData, error, reload];
}

/* ================= This week ================= */
export function WeekView({ siteId, crawlId, edit, openIssue }) {
  const [, t] = useLang();
  const [d, setD, error] = useLoad(`/api/sites/${siteId}/checklist`);
  const [busy, setBusy] = useState(null);
  const [msg, setMsg] = useState('');
  const mark = async (key, status) => {
    setBusy(key); setMsg('');
    try { setD(await api(`/api/sites/${siteId}/checklist/${encodeURIComponent(key)}`, { method: 'POST', body: JSON.stringify({ status }) })); }
    catch (e) { setMsg(e.message); } finally { setBusy(null); }
  };
  if (error) return <div className="page"><p className="err">{error}</p></div>;
  if (!d) return <div className="page"><p className="muted">Loading...</p></div>;
  const STATE = { waiting: ['Waiting for the next crawl', 'st-wait'], fixed: ['Verified fixed', 'st-fixed'], still_there: ['Still found', 'st-still'] };
  return (
    <div className="page"><div className="page-inner">
      <h1>{t('This week')}</h1>
      <p className="muted">The {d.todo.length} most important jobs from the latest crawl{d.crawl_id && d.crawl_id !== Number(crawlId) ? ` (#${d.crawl_id})` : ''}, ordered by how much they matter{d.traffic_weighted ? ' and how much traffic the affected pages get' : ''}. Tick one when it is done: the next crawl checks it for you.</p>
      {msg && <p className="err">{msg}</p>}
      {!d.todo.length && <div className="notice"><p>Nothing left in the list. Run a new crawl to check the work.</p></div>}
      <ol className="week-list">
        {d.todo.map((it, n) => (
          <li key={it.key} className="week-item">
            <span className="week-n">{n + 1}</span>
            <div className="week-body">
              <div className="week-title"><b>{it.title}</b>{it.reopened && <span className="tag st-still">{t('Still found')}</span>}</div>
              <div className="week-meta">
                <span className={`tag ${CAT_CLASS[it.category] || ''}`}>{it.category}</span>
                {it.pages > 0 && <span>{plural(it.pages, 'page')}</span>}
                {it.effort && <span>Effort: {EFFORT_WORD[it.effort]}</span>}
                {it.traffic > 0 && <span title="Clicks (Search Console) plus views (GA4) on the affected pages">Traffic on these pages: {it.traffic.toLocaleString()}</span>}
              </div>
              {it.fix && <p className="week-fix"><b>{t('How to fix')}:</b> {it.fix}</p>}
              <button className="link-btn" onClick={() => openIssue(it.issue_id)}>See the pages</button>
            </div>
            {edit && <button className="btn solid week-done" disabled={busy === it.key} onClick={() => mark(it.key, 'done')}>{busy === it.key ? '...' : `✓ ${t('Done')}`}</button>}
          </li>))}
      </ol>
      {d.done.length > 0 && <>
        <h2 style={{ marginTop: 18 }}>{t('Marked done')}</h2>
        <table className="g week-done-table"><tbody>{d.done.map((x) => (
          <tr key={x.key}>
            <td className="wrap">{x.title || x.key}</td>
            <td><span className={`tag ${STATE[x.state][1]}`}>{t(STATE[x.state][0])}</span></td>
            <td className="faint">{x.marked_by ? `${x.marked_by}, ` : ''}{date(x.marked_at)}</td>
            <td>{edit && <button className="btn" disabled={busy === x.key} onClick={() => mark(x.key, 'open')}>{t('Undo')}</button>}</td>
          </tr>))}</tbody></table>
        <p className="faint" style={{ marginTop: 6 }}>Verified fixed means a crawl after you ticked it no longer finds the problem. Still found means it does: check the fix.</p>
      </>}
    </div></div>
  );
}

/* ================= Progress ================= */
// One measure per chart (no dual axis). Single series, so no legend: the
// title names it. Hover shows the exact value; a table view is one click away.
function LineChart({ points, field, label, max, fmt = (v) => v }) {
  const W = 640, H = 200, L = 40, R = 16, T = 14, B = 28;
  const [hover, setHover] = useState(null);
  const svg = useRef(null);
  const vals = points.map((p) => p[field]).filter((v) => v != null);
  // Round the top to a clean step so the ticks read 0, 5, 10, 15, 20.
  const step = (() => {
    const raw = Math.max(1, ...vals) / 4;
    const mag = 10 ** Math.floor(Math.log10(raw));
    return [1, 2, 2.5, 5, 10].map((m) => m * mag).find((m) => m >= raw) || raw;
  })();
  const top = max ?? Math.max(1, Math.ceil((Math.max(1, ...vals) * 1.05) / step)) * step;
  const x = (i) => L + (points.length === 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (points.length - 1));
  const y = (v) => T + (H - T - B) * (1 - v / top);
  const tickStep = max ? max / 4 : step;
  const ticks = Array.from({ length: Math.round(top / tickStep) + 1 }, (_, i) => +(i * tickStep).toFixed(2));
  const segs = [];
  let cur = [];
  points.forEach((p, i) => { if (p[field] == null) { if (cur.length) segs.push(cur); cur = []; } else cur.push([x(i), y(p[field])]); });
  if (cur.length) segs.push(cur);
  const onMove = (e) => {
    const r = svg.current.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    let best = 0;
    points.forEach((_, i) => { if (Math.abs(x(i) - px) < Math.abs(x(best) - px)) best = i; });
    setHover(best);
  };
  const hp = hover != null ? points[hover] : null;
  return (
    <figure className="chart">
      <figcaption>{label}</figcaption>
      <div className="chart-box">
        <svg ref={svg} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${label} over ${points.length} crawls`} onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
          {ticks.map((v) => <g key={v}><line x1={L} x2={W - R} y1={y(v)} y2={y(v)} className="ch-grid" /><text x={L - 6} y={y(v) + 4} className="ch-axis" textAnchor="end">{v}</text></g>)}
          {points.map((p, i) => (points.length <= 8 || i % Math.ceil(points.length / 8) === 0) && <text key={i} x={x(i)} y={H - 8} className="ch-axis" textAnchor="middle">#{p.crawl_id}</text>)}
          {hp && <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} className="ch-cross" />}
          {segs.map((sg, i) => <polyline key={i} points={sg.map((pt) => pt.join(',')).join(' ')} className="ch-line" />)}
          {points.map((p, i) => p[field] != null && <circle key={i} cx={x(i)} cy={y(p[field])} r={hover === i ? 5 : 4} className="ch-dot" />)}
          <rect x={L} y={T} width={W - L - R} height={H - T - B} fill="transparent" />
        </svg>
        {hp && <div className="ch-tip" style={{ left: `${(x(hover) / W) * 100}%` }}><b>{hp[field] == null ? 'no data' : fmt(hp[field])}</b><span>Crawl #{hp.crawl_id}</span><span>{date(hp.date)}</span></div>}
      </div>
    </figure>
  );
}

export function ProgressView({ siteId }) {
  const [, t] = useLang();
  const [d, , error] = useLoad(`/api/sites/${siteId}/history?limit=60`);
  const [table, setTable] = useState(false);
  if (error) return <div className="page"><p className="err">{error}</p></div>;
  if (!d) return <div className="page"><p className="muted">Loading...</p></div>;
  const pts = d.points || [];
  const first = pts[0], last = pts[pts.length - 1];
  const delta = (k) => (first && last && first[k] != null && last[k] != null ? last[k] - first[k] : null);
  const Stat = ({ k, label, good }) => {
    const dv = delta(k);
    const better = dv == null || dv === 0 ? null : good === 'up' ? dv > 0 : dv < 0;
    return <div className="stat"><span className="stat-label">{label}</span><b>{last?.[k] ?? '-'}</b>
      {pts.length > 1 && dv != null && <small className={better == null ? 'faint' : better ? 'ok-text' : 'err'}>{dv > 0 ? '+' : ''}{dv} since #{first.crawl_id} {better == null ? '' : better ? '(better)' : '(worse)'}</small>}</div>;
  };
  return (
    <div className="page"><div className="page-inner wide">
      <h1>{t('Progress')}: {d.domain}</h1>
      {pts.length < 2 && <div className="notice"><p>Only one finished crawl so far. Charts fill in as you crawl again; set a schedule on the Automation view to do it for you.</p></div>}
      <div className="stats">
        <Stat k="health" label={t('Health')} good="up" />
        <Stat k="problems" label={t('Problems')} good="down" />
        <Stat k="errors" label="Broken URLs" good="down" />
        <Stat k="indexable" label="Indexable pages" good="up" />
      </div>
      <div className="toolbar" style={{ padding: '8px 0' }}><button className="btn" onClick={() => setTable(!table)}>{table ? 'Show charts' : 'Show as table'}</button></div>
      {table ? (
        <table className="g"><thead><tr><th>Crawl</th><th>Date</th><th className="r">Health</th><th className="r">Problems</th><th className="r">Broken URLs</th><th className="r">Pages</th><th className="r">Indexable</th><th className="r">Median ms</th></tr></thead>
          <tbody>{pts.map((p) => <tr key={p.crawl_id}><td>#{p.crawl_id}</td><td>{date(p.date)}</td><td className="r">{p.health ?? '-'}</td><td className="r">{p.problems}</td><td className="r">{p.errors}</td><td className="r">{p.pages}</td><td className="r">{p.indexable}</td><td className="r">{p.median_response_ms ?? '-'}</td></tr>)}</tbody></table>
      ) : (
        <div className="chart-grid">
          <LineChart points={pts} field="health" label="Health score (0 to 100)" max={100} />
          <LineChart points={pts} field="problems" label="Problems found" />
          <LineChart points={pts} field="errors" label="Broken URLs (4xx and 5xx)" />
          <LineChart points={pts} field="median_response_ms" label="Median response time (ms)" fmt={(v) => `${v} ms`} />
        </div>
      )}
    </div></div>
  );
}

/* ================= AI fixes ================= */
const KIND_LABEL = { title: 'Title', meta_description: 'Meta description', schema: 'Schema (JSON-LD)' };

export function FixesView({ crawlId, done }) {
  const [, t] = useLang();
  const [d, setD, error, reload] = useLoad(`/api/crawls/${crawlId}/ai-fixes`);
  const [busy, setBusy] = useState('');
  const [msg, setMsg] = useState(null);
  const [edits, setEdits] = useState({});
  const [filter, setFilter] = useState('all');
  const run = async (what, fn) => { setBusy(what); setMsg(null); try { await fn(); } catch (e) { setMsg({ err: e.message }); } finally { setBusy(''); } };
  const generate = () => run('gen', async () => {
    const r = await api(`/api/crawls/${crawlId}/ai-fixes/generate`, { method: 'POST', body: JSON.stringify({}), timeout: 300000 });
    setD(r);
    setMsg({ ok: `${plural(r.created, 'draft')} for ${plural(r.pages_with_problems, 'page')}. ${r.ai_used} written by AI${r.ai_rejected ? `, ${r.ai_rejected} AI drafts rejected (too long or short, a dash, or a number not on the page) and replaced by a rule-based draft` : ''}.` });
  });
  const patch = (f, body) => run(`p${f.id}`, async () => { await api(`/api/ai-fixes/${f.id}`, { method: 'PATCH', body: JSON.stringify(body) }); setEdits((e) => { const n = { ...e }; delete n[f.id]; return n; }); await reload(); });
  const check = () => run('check', async () => { const r = await api(`/api/crawls/${crawlId}/wordpress/check`, { method: 'POST' }); setMsg(r.ok ? { ok: r.message } : { err: r.message }); });
  const push = () => run('push', async () => {
    if (!window.confirm('Send every approved title and meta description to the live WordPress site?')) return;
    const r = await api(`/api/crawls/${crawlId}/ai-fixes/push`, { method: 'POST', body: JSON.stringify({}) });
    setD(r);
    const ok = r.results.filter((x) => x.ok).length;
    setMsg(ok === r.results.length ? { ok: `${plural(ok, 'change')} saved on WordPress.` } : { err: `${ok} of ${r.results.length} saved. See the result on each row.` });
  });
  if (!done) return <div className="page"><p className="muted">Available when the crawl has finished.</p></div>;
  if (error) return <div className="page"><p className="err">{error}</p></div>;
  if (!d) return <div className="page"><p className="muted">Loading...</p></div>;
  const rows = d.rows.filter((f) => filter === 'all' || f.status === filter);
  const approved = d.rows.filter((f) => f.status === 'approved' && f.kind !== 'schema').length;
  return (
    <div className="page"><div className="page-inner wide">
      <h1>{t('AI fixes')}</h1>
      <p className="muted">Drafts for weak titles, meta descriptions and missing schema. AI drafts are written only from each page's own text and are checked: no dashes, the right length, and no number that is not on the page. Nothing changes on your site until you approve a draft and push it.</p>
      <div className="toolbar" style={{ padding: '8px 0', flexWrap: 'wrap', gap: 6 }}>
        <button className="btn solid" disabled={!!busy} onClick={generate}>{busy === 'gen' ? 'Writing drafts...' : t('Generate drafts')}</button>
        {d.wordpress ? <>
          <button className="btn" disabled={!!busy} onClick={check}>{busy === 'check' ? '...' : 'Check WordPress'}</button>
          <button className="btn" disabled={!!busy || !approved} onClick={push}>{busy === 'push' ? 'Sending...' : `${t('Push approved to WordPress')} (${approved})`}</button>
        </> : <span className="faint">Connect WordPress on the Automation view to push changes. Without it, copy the text into your site.</span>}
        <span style={{ marginLeft: 'auto' }} />
        <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter by status">
          {['all', 'draft', 'approved', 'pushed', 'failed', 'rejected'].map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </div>
      {msg && <p className={msg.err ? 'err' : 'ok-text'}>{msg.err || msg.ok}</p>}
      {!d.rows.length && <div className="notice"><p>No drafts yet. Click {t('Generate drafts')}.</p></div>}
      <div className="fix-list">{rows.map((f) => {
        const val = edits[f.id] ?? f.proposed;
        const len = val.length;
        return (
          <div key={f.id} className={`fix-card fs-${f.status}`}>
            <div className="fix-head">
              <a className="link u" href={f.url} target="_blank" rel="noopener noreferrer">{shortUrl(f.url)}</a>
              <span className="tag">{KIND_LABEL[f.kind]}</span>
              <span className={`tag ${f.source === 'ai' ? 'src-ai' : ''}`}>{f.source === 'ai' ? 'AI' : 'Rule'}</span>
              <span className={`tag status-${f.status}`}>{f.status}</span>
              {f.result && <span className="faint fix-why">{f.result}</span>}
            </div>
            {f.kind !== 'schema' && <div className="fix-now"><span className="faint">Now:</span> {f.current || <i className="faint">empty</i>}</div>}
            {f.kind === 'schema'
              ? <textarea className="mono-area" rows={8} value={val} onChange={(e) => setEdits({ ...edits, [f.id]: e.target.value })} disabled={f.status === 'pushed'} />
              : <textarea rows={2} value={val} onChange={(e) => setEdits({ ...edits, [f.id]: e.target.value })} disabled={f.status === 'pushed'} />}
            <div className="fix-actions">
              {f.kind !== 'schema' && <small className={(f.kind === 'title' ? len > 60 || len < 30 : len > 160 || len < 70) ? 'err' : 'faint'}>{len} characters ({f.kind === 'title' ? '30 to 60' : '70 to 160'} is best)</small>}
              <span style={{ marginLeft: 'auto' }} />
              {edits[f.id] != null && <button className="btn" disabled={!!busy} onClick={() => patch(f, { proposed: val })}>Save edit</button>}
              {f.status !== 'pushed' && f.status !== 'approved' && <button className="btn solid" disabled={!!busy} onClick={() => patch(f, { proposed: edits[f.id] != null ? val : undefined, status: 'approved' })}>{t('Approve')}</button>}
              {f.status === 'approved' && <button className="btn" disabled={!!busy} onClick={() => patch(f, { status: 'draft' })}>Unapprove</button>}
              {f.status !== 'pushed' && f.status !== 'rejected' && <button className="btn" disabled={!!busy} onClick={() => patch(f, { status: 'rejected' })}>{t('Reject')}</button>}
              <button className="btn" onClick={() => navigator.clipboard?.writeText(val)}>Copy</button>
            </div>
          </div>);
      })}</div>
    </div></div>
  );
}

/* ================= AI visibility ================= */
const ENGINE = { ai: 'Your AI model', chatgpt: 'ChatGPT', perplexity: 'Perplexity', google: 'Google AI Overview' };

export function VisibilityView({ siteId, edit }) {
  const [, t] = useLang();
  const [d, , error, reload] = useLoad(`/api/sites/${siteId}/visibility`);
  const [qs, setQs] = useState(null);
  const [brand, setBrand] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  useEffect(() => { if (d && qs == null) { setQs((d.suggested?.queries || []).join('\n')); setBrand(d.suggested?.brand || ''); } }, [d, qs]);
  const runIt = async () => {
    setBusy(true); setMsg('');
    try { await api(`/api/sites/${siteId}/visibility`, { method: 'POST', body: JSON.stringify({ queries: qs.split('\n'), brand }), timeout: 600000 }); await reload(); }
    catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };
  if (error) return <div className="page"><p className="err">{error}</p></div>;
  if (!d) return <div className="page"><p className="muted">Loading...</p></div>;
  const latest = d.runs[0];
  return (
    <div className="page"><div className="page-inner wide">
      <h1>{t('AI visibility')}</h1>
      <p className="muted">Asks AI assistants the questions your customers ask and checks whether they name your business. Answers change from day to day and person to person, so treat this as a sample, and compare runs over time.</p>
      <p className="faint">Engines set up: {d.engines.length ? d.engines.map((e) => ENGINE[e]).join(', ') : 'none (add an AI key in Settings)'}.</p>
      {edit && <div className="vis-form">
        <label className="field"><span>Business name to look for</span><input type="text" value={brand ?? ''} onChange={(e) => setBrand(e.target.value)} /></label>
        <label className="field"><span>Questions (one per line, up to 10)</span><textarea rows={5} value={qs ?? ''} onChange={(e) => setQs(e.target.value)} /><small>Started from your service pages and city. Edit them to match how customers search.</small></label>
        <button className="btn solid" disabled={busy || !d.engines.length} onClick={runIt}>{busy ? 'Asking...' : t('Run check')}</button>
        {msg && <p className="err">{msg}</p>}
      </div>}
      {latest && <>
        <h2 style={{ marginTop: 16 }}>Latest check, {date(latest.created_at)}: named in {latest.score.mentioned} of {latest.score.asked} answers</h2>
        <table className="g vis-table"><thead><tr><th>Question</th><th>Engine</th><th>Result</th><th>Also named</th></tr></thead>
          <tbody>{latest.results.map((r, i) => (
            <tr key={i}>
              <td className="wrap">{r.query}</td>
              <td>{ENGINE[r.engine] || r.engine}</td>
              <td className="wrap">{r.error ? <span className="err">{r.error}</span>
                : r.mentioned == null ? <span className="faint">{r.note || 'No answer'}{r.organic_position ? `; organic position ${r.organic_position}` : ''}</span>
                  : r.mentioned ? <span className="ok-text">{t('Mentioned')}{r.rank ? `, item ${r.rank}` : ''}{r.organic_position ? `; organic position ${r.organic_position}` : ''}</span>
                    : <span className="err">{t('Not mentioned')}</span>}
                {r.snippet && <div className="faint vis-snip">{r.snippet}</div>}</td>
              <td className="wrap faint">{(r.others || []).join(', ')}</td>
            </tr>))}</tbody></table>
      </>}
      {d.runs.length > 1 && <>
        <h2 style={{ marginTop: 16 }}>Earlier checks</h2>
        <table className="g"><tbody>{d.runs.slice(1).map((r) => <tr key={r.id}><td>{date(r.created_at)}</td><td>{r.queries.length} questions</td><td className="r">named in {r.score.mentioned} of {r.score.asked}</td></tr>)}</tbody></table>
      </>}
    </div></div>
  );
}

/* ================= Automation ================= */
export function AutomationView({ siteId, crawlId, edit }) {
  const [d, setD, error] = useLoad(`/api/sites/${siteId}/automation`);
  const [alerts] = useLoad(`/api/sites/${siteId}/alerts`);
  const [traffic, setTraffic] = useLoad(`/api/crawls/${crawlId}/traffic`);
  const [f, setF] = useState(null);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState('');
  useEffect(() => {
    if (d) setF({ schedule: { ...d.schedule }, wordpress: { url: d.wordpress.url || '', user: d.wordpress.user || '', app_password: '' }, ga4: { property_id: d.ga4.property_id || '' } });
  }, [d]);
  const save = async (part) => {
    setBusy(part); setMsg(null);
    try { setD(await api(`/api/sites/${siteId}/automation`, { method: 'PUT', body: JSON.stringify({ [part]: f[part] }) })); setMsg({ ok: 'Saved.' }); }
    catch (e) { setMsg({ err: e.message }); } finally { setBusy(''); }
  };
  const fetchGa4 = async () => {
    setBusy('ga4fetch'); setMsg(null);
    try { const r = await api(`/api/crawls/${crawlId}/traffic/ga4`, { method: 'POST', timeout: 120000 }); setTraffic(r); setMsg({ ok: `GA4 views loaded for ${plural(r.pages, 'page')}. Problem order now follows traffic.` }); }
    catch (e) { setMsg({ err: e.message }); } finally { setBusy(''); }
  };
  if (error) return <div className="page"><p className="err">{error}</p></div>;
  if (!d || !f) return <div className="page"><p className="muted">Loading...</p></div>;
  const set = (part, k) => (e) => setF({ ...f, [part]: { ...f[part], [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value } });
  const sc = f.schedule;
  return (
    <div className="page"><div className="page-inner wide">
      <h1>Automation</h1>
      {msg && <p className={msg.err ? 'err' : 'ok-text'}>{msg.err || msg.ok}</p>}

      <section className="set-section">
        <h2>Scheduled crawls</h2>
        <p className="muted">Crawls this site on its own and sends an alert (Settings: email and WhatsApp) when health drops or new broken links appear.</p>
        <div className="cols3">
          <label className="check"><input type="checkbox" checked={!!sc.enabled} onChange={set('schedule', 'enabled')} disabled={!edit} /> Crawl automatically</label>
          <label className="field"><span>Every</span><select value={sc.every_days} onChange={(e) => setF({ ...f, schedule: { ...sc, every_days: Number(e.target.value) } })} disabled={!edit}>
            {[[1, 'day'], [7, 'week'], [14, '2 weeks'], [30, '30 days']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
          <label className="field"><span>Size</span><select value={sc.preset} onChange={set('schedule', 'preset')} disabled={!edit}>
            <option value="quick">Quick (50 pages)</option><option value="normal">Normal (500 pages)</option><option value="full">Full (5,000 pages)</option></select></label>
        </div>
        {d.schedule.enabled && d.schedule.next_run_at && <p className="faint">Next crawl: {date(d.schedule.next_run_at)}{d.schedule.last_run_at ? `. Last: ${date(d.schedule.last_run_at)}` : ''}.</p>}
        {edit && <button className="btn solid" disabled={!!busy} onClick={() => save('schedule')}>Save schedule</button>}
      </section>

      <section className="set-section">
        <h2>Alerts sent for this site</h2>
        {!alerts?.rows?.length ? <p className="faint">None yet.</p> : <table className="g"><tbody>{alerts.rows.map((a) => <tr key={a.id}><td>{date(a.created_at)}</td><td>{a.channel}</td><td className={a.ok ? 'ok-text' : 'err'}>{a.ok ? 'sent' : a.error}</td><td className="wrap faint">{(a.message || '').split('\n')[0]}</td></tr>)}</tbody></table>}
      </section>

      <section className="set-section">
        <h2>WordPress</h2>
        <p className="muted">Lets the AI fixes view save approved titles and meta descriptions on the live site. Use an <b>application password</b> (WordPress: Users, Profile, Application Passwords), not your login password. Meta descriptions need Yoast or Rank Math with their fields open to the REST API; the tool checks after saving and tells you if the plugin ignored it.</p>
        <div className="cols3">
          <label className="field"><span>Site URL</span><input type="text" value={f.wordpress.url} onChange={set('wordpress', 'url')} placeholder="https://www.example.com" disabled={!edit} /></label>
          <label className="field"><span>User name</span><input type="text" value={f.wordpress.user} onChange={set('wordpress', 'user')} disabled={!edit} /></label>
          <label className="field"><span>Application password</span><input type="password" value={f.wordpress.app_password} onChange={set('wordpress', 'app_password')} placeholder={d.wordpress.app_password.set ? `Saved (${d.wordpress.app_password.hint})` : 'xxxx xxxx xxxx xxxx'} autoComplete="off" disabled={!edit} /></label>
        </div>
        {edit && <button className="btn solid" disabled={!!busy} onClick={() => save('wordpress')}>Save WordPress</button>}
      </section>

      <section className="set-section">
        <h2>Traffic (Search Console and GA4)</h2>
        <p className="muted">With traffic data, problems on busy pages move up the list in This week. Search Console clicks come in with each crawl when the service account is set; GA4 views are loaded here.</p>
        <div className="cols3">
          <label className="field"><span>GA4 property ID</span><input type="text" value={f.ga4.property_id} onChange={set('ga4', 'property_id')} placeholder="123456789" disabled={!edit} /></label>
        </div>
        {edit && <div className="test-row"><button className="btn" disabled={!!busy} onClick={() => save('ga4')}>Save property</button>
          <button className="btn solid" disabled={!!busy || !d.ga4.property_id} onClick={fetchGa4}>{busy === 'ga4fetch' ? 'Loading...' : 'Load GA4 views for this crawl'}</button></div>}
        {traffic && <p className="faint">Search Console data: {traffic.gsc ? 'yes' : 'no'}. GA4 data: {traffic.ga4 ? 'yes' : 'no'}. Service account: {traffic.service_account ? 'set' : 'not set (Settings)'}.</p>}
        {traffic?.issues_on_busy_pages?.length > 0 && <table className="g"><thead><tr><th>Problem</th><th>Category</th><th className="r">Traffic on its pages</th></tr></thead>
          <tbody>{traffic.issues_on_busy_pages.map((i) => <tr key={i.id}><td className="wrap">{i.title}</td><td>{i.category}</td><td className="r">{i.traffic.toLocaleString()}</td></tr>)}</tbody></table>}
      </section>
    </div></div>
  );
}
