'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { api } from '../../lib/api';
import { useLang } from '../../lib/i18n';
import { isAdmin, useSession } from '../../lib/session';
import { Frame, ThemeToggle } from '../../components/ui';

const SECTIONS = [
  ['ai', 'AI', 'Used by the chat, AI review, AI fixes and AI visibility. Any OpenAI-compatible API works; Gemini is the default.',
    ['ai_api_url', 'ai_api_key', 'ai_api_model', 'ai_tools']],
  ['brand', 'Report branding', 'Your agency name, colour and logo on PDF reports instead of the tool name.',
    ['agency_name', 'brand_color', 'logo_data_url', 'report_language']],
  ['email', 'Email alerts', 'Sent after a crawl when health drops or new broken links appear. Any SMTP server works (Gmail needs an app password).',
    ['alert_emails', 'smtp_host', 'smtp_port', 'smtp_user', 'smtp_password', 'smtp_from', 'smtp_tls']],
  ['whatsapp', 'WhatsApp alerts', 'Through Twilio or the Meta WhatsApp Cloud API. Both need an approved sender number on that service.',
    ['whatsapp_provider', 'whatsapp_token', 'twilio_account_sid', 'whatsapp_from', 'whatsapp_phone_id', 'whatsapp_to']],
  ['rules', 'Alert rules', '', ['alert_health_drop', 'alert_on_new_errors']],
  ['google', 'Google data', 'One service account for Search Console and GA4. Add its email as a user on the GSC property and the GA4 property.',
    ['google_service_account']],
  ['visibility', 'AI visibility engines', 'Optional. With only the AI key above, visibility checks ask that model. Add these to also ask ChatGPT, Perplexity and Google AI Overview (via SerpApi).',
    ['openai_api_key', 'openai_model', 'perplexity_api_key', 'serpapi_key']],
];
const CHOICES = { report_language: [['en', 'English'], ['ur', 'Roman Urdu']], whatsapp_provider: [['none', 'Off'], ['twilio', 'Twilio'], ['meta', 'Meta Cloud API']] };
const SOURCE = { dashboard: 'saved here', env: 'from .env', default: 'default' };

function Field({ name, meta, value, onChange, onClear }) {
  if (!meta) return null;
  const src = <small className="faint">{SOURCE[meta.source]}</small>;
  if (meta.type === 'bool') {
    return <label className="check" style={{ margin: '6px 0 10px' }}><input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} /> {meta.label} {src}</label>;
  }
  if (CHOICES[name]) {
    return <label className="field"><span>{meta.label} {src}</span><select value={value ?? ''} onChange={(e) => onChange(e.target.value)}>
      {CHOICES[name].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>;
  }
  if (name === 'brand_color') {
    return <label className="field"><span>{meta.label} {src}</span><span className="color-row"><input type="color" value={value || '#1f4fd1'} onChange={(e) => onChange(e.target.value)} /><input type="text" value={value || ''} onChange={(e) => onChange(e.target.value)} spellCheck={false} /></span></label>;
  }
  if (name === 'logo_data_url') {
    const pick = (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const r = new FileReader();
      r.onload = () => onChange(String(r.result));
      r.readAsDataURL(file);
    };
    return <label className="field"><span>{meta.label} {src}</span>
      <span className="logo-row">{value ? <img src={value} alt="Logo preview" /> : <span className="faint">No logo</span>}
        <input type="file" accept="image/png,image/jpeg,image/svg+xml,image/webp" onChange={pick} />
        {value && <button type="button" className="btn" onClick={() => onChange('')}>Remove</button>}</span>
      <small>PNG, JPG, SVG or WebP, under about 300 KB.</small></label>;
  }
  if (meta.secret) {
    const v = meta.value || {};
    return <label className="field"><span>{meta.label} {src}</span>
      {name === 'google_service_account'
        ? <textarea rows={3} className="mono-area" value={value ?? ''} onChange={(e) => onChange(e.target.value)} placeholder={v.set ? `Saved (${v.hint}). Paste a new JSON to replace it.` : 'Paste the service account JSON'} spellCheck={false} />
        : <input type="password" value={value ?? ''} onChange={(e) => onChange(e.target.value)} placeholder={v.set ? `Saved (${v.hint}). Type to replace.` : 'Not set'} autoComplete="off" />}
      {v.set && meta.source === 'dashboard' && <small><button type="button" className="link-btn" onClick={onClear}>Remove the saved value</button></small>}</label>;
  }
  return <label className="field"><span>{meta.label} {src}</span><input type={meta.type === 'int' ? 'number' : 'text'} value={value ?? ''} onChange={(e) => onChange(meta.type === 'int' ? e.target.value : e.target.value)} spellCheck={false} /></label>;
}

function Users() {
  const [users, setUsers] = useState(null);
  const [sites, setSites] = useState([]);
  const [f, setF] = useState({ email: '', name: '', password: '', role: 'team', site_ids: [] });
  const [msg, setMsg] = useState('');
  const load = () => Promise.all([api('/api/users'), api('/api/sites')]).then(([u, s]) => { setUsers(u.users); setSites(s); }).catch((e) => setMsg(e.message));
  useEffect(() => { load(); }, []);
  const add = async (e) => {
    e.preventDefault(); setMsg('');
    try { await api('/api/users', { method: 'POST', body: JSON.stringify(f) }); setF({ email: '', name: '', password: '', role: 'team', site_ids: [] }); load(); setMsg('User added. Accounts are now switched on: everyone logs in from here on.'); }
    catch (err) { setMsg(err.message); }
  };
  const patch = async (u, body) => { setMsg(''); try { await api(`/api/users/${u.id}`, { method: 'PATCH', body: JSON.stringify(body) }); load(); } catch (err) { setMsg(err.message); } };
  const del = async (u) => { if (!window.confirm(`Delete ${u.email}?`)) return; try { await api(`/api/users/${u.id}`, { method: 'DELETE' }); load(); } catch (err) { setMsg(err.message); } };
  const toggleSite = (ids, id) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]);
  return (
    <section className="set-section" id="users">
      <h2>Users and client logins</h2>
      <p className="muted">Admin: everything. Team: audits and fixes, no settings or users. Client: read-only reports for the sites you share, plus the chat. With no users the dashboard has no login.</p>
      {users && users.length > 0 && <table className="g set-users"><thead><tr><th>Email</th><th>Name</th><th>Role</th><th>Sites (clients)</th><th>Active</th><th /></tr></thead><tbody>
        {users.map((u) => <tr key={u.id}>
          <td>{u.email}</td><td>{u.name}</td>
          <td><select value={u.role} onChange={(e) => patch(u, { role: e.target.value })}><option value="admin">admin</option><option value="team">team</option><option value="client">client</option></select></td>
          <td>{u.role === 'client' ? <span className="site-picks">{sites.map((s) => <label key={s.id} className="check"><input type="checkbox" checked={u.site_ids.includes(s.id)} onChange={() => patch(u, { site_ids: toggleSite(u.site_ids, s.id) })} />{s.domain}</label>)}</span> : <span className="faint">all</span>}</td>
          <td><input type="checkbox" checked={u.active} onChange={(e) => patch(u, { active: e.target.checked })} aria-label="Active" /></td>
          <td><button className="btn" onClick={() => del(u)}>Delete</button></td>
        </tr>)}</tbody></table>}
      <form className="user-add" onSubmit={add}>
        <input type="email" placeholder="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} required />
        <input type="text" placeholder="name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
        <input type="password" placeholder="password (8+)" value={f.password} minLength={8} onChange={(e) => setF({ ...f, password: e.target.value })} required autoComplete="new-password" />
        <select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}><option value="admin">admin</option><option value="team">team</option><option value="client">client</option></select>
        <button className="btn solid">Add user</button>
        {f.role === 'client' && <span className="site-picks">{sites.map((s) => <label key={s.id} className="check"><input type="checkbox" checked={f.site_ids.includes(s.id)} onChange={() => setF({ ...f, site_ids: toggleSite(f.site_ids, s.id) })} />{s.domain}</label>)}</span>}
      </form>
      {users && users.length === 0 && <p className="muted">Tip: add yourself as an admin first, then your team and clients.</p>}
      {msg && <p className={/added/.test(msg) ? 'ok-text' : 'err'}>{msg}</p>}
    </section>
  );
}

export default function Settings() {
  const session = useSession();
  const [, t] = useLang();
  const [meta, setMeta] = useState(null);
  const [vals, setVals] = useState({});
  const [dirty, setDirty] = useState({});
  const [msg, setMsg] = useState('');
  const [aiTest, setAiTest] = useState(null);
  const [alertTest, setAlertTest] = useState(null);
  const [busy, setBusy] = useState(false);
  const apply = (d) => {
    setMeta(d.settings);
    setVals(Object.fromEntries(Object.entries(d.settings).map(([k, m]) => [k, m.secret ? '' : m.value])));
    setDirty({});
  };
  useEffect(() => { api('/api/settings').then(apply).catch((e) => setMsg(e.message)); }, []);
  const change = (k) => (v) => { setVals({ ...vals, [k]: v }); setDirty({ ...dirty, [k]: true }); };
  const save = async (clear = []) => {
    setBusy(true); setMsg('');
    try {
      const values = Object.fromEntries(Object.keys(dirty).map((k) => [k, meta[k].type === 'int' ? Number(vals[k]) : vals[k]]));
      apply(await api('/api/settings', { method: 'PUT', body: JSON.stringify({ values, clear }) }));
      setMsg(t('Saved'));
    } catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };
  const testAi = async () => {
    setAiTest({ running: true });
    try {
      const body = { ai_api_url: vals.ai_api_url || null, ai_api_key: vals.ai_api_key || null, ai_api_model: vals.ai_api_model || null };
      setAiTest(await api('/api/settings/ai/test', { method: 'POST', body: JSON.stringify(body), timeout: 30000 }));
    } catch (e) { setAiTest({ ok: false, error: e.message }); }
  };
  const testAlert = async () => {
    setAlertTest({ running: true });
    try { setAlertTest(await api('/api/alerts/test', { method: 'POST' })); } catch (e) { setAlertTest({ error: e.message }); }
  };
  const nDirty = Object.keys(dirty).length;
  const notAdmin = session && !isAdmin(session);
  return (
    <Frame nav="settings" crumb={<><Link href="/">Sites</Link><span>/</span><b>{t('Settings')}</b></>}
      actions={<><ThemeToggle /><button className="btn solid" disabled={!nDirty || busy || notAdmin} onClick={() => save()}>{busy ? '...' : `${t('Save')}${nDirty ? ` (${nDirty})` : ''}`}</button></>}
      status={<span>{msg || (nDirty ? `${nDirty} unsaved change${nDirty === 1 ? '' : 's'}` : 'Settings saved here override the .env file')}</span>}
      rail={<div className="rail-group"><div className="rail-head">Sections</div>{[...SECTIONS.map(([id, title]) => [id, title]), ['users', 'Users']].map(([id, title]) => <a key={id} href={`#${id}`}><span>{title}</span></a>)}</div>}>
      <div className="page"><div className="page-inner settings">
        <h1>{t('Settings')}</h1>
        {notAdmin && <p className="notice warn">Only an admin can change settings. You can see them here.</p>}
        {msg && <p className={msg === t('Saved') ? 'ok-text' : 'err'}>{msg}</p>}
        {!meta && !msg && <p className="muted">Loading...</p>}
        {meta && SECTIONS.map(([id, title, help, keys]) => (
          <section className="set-section" id={id} key={id}>
            <h2>{title}</h2>
            {help && <p className="muted">{help}</p>}
            <div className="cols2">{keys.map((k) => <Field key={k} name={k} meta={meta[k]} value={vals[k]} onChange={change(k)} onClear={() => save([k])} />)}</div>
            {id === 'ai' && <div className="test-row">
              <button className="btn" onClick={testAi} disabled={aiTest?.running}>{aiTest?.running ? 'Testing...' : t('Test connection')}</button>
              {aiTest && !aiTest.running && (aiTest.ok
                ? <span className="ok-text">Works. Model {aiTest.model} answered in {(aiTest.ms / 1000).toFixed(1)} s.</span>
                : <span className="err">Did not work: {aiTest.error}</span>)}
              <span className="faint">Tests the values typed above (or the saved ones) before you save.</span>
            </div>}
            {id === 'rules' && <div className="test-row">
              <button className="btn" onClick={testAlert} disabled={alertTest?.running}>{alertTest?.running ? 'Sending...' : 'Send a test alert'}</button>
              {alertTest && !alertTest.running && (alertTest.error ? <span className="err">{alertTest.error}</span>
                : <span>{(alertTest.results || []).map((r) => <span key={r.channel} className={r.ok ? 'ok-text' : r.configured ? 'err' : 'faint'} style={{ marginRight: 12 }}>{r.channel}: {r.ok ? 'sent' : r.configured ? r.error : 'not set up'}</span>)}</span>)}
              <span className="faint">Save first: the test uses the saved settings.</span>
            </div>}
          </section>))}
        {session && isAdmin(session) && <Users />}
      </div></div>
    </Frame>
  );
}
