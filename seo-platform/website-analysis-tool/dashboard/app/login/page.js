'use client';
import { Suspense, useEffect, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { api } from '../../lib/api';
import { LangToggle, useLang } from '../../lib/i18n';
import { loadSession } from '../../lib/session';

function Login() {
  const sp = useSearchParams();
  const [, t] = useLang();
  const [state, setState] = useState(null);
  const [f, setF] = useState({ email: '', password: '', name: '' });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => { loadSession(true).then(setState); }, []);
  const next = sp.get('next') && sp.get('next').startsWith('/') && !sp.get('next').startsWith('//') ? sp.get('next') : '/';
  const setup = state?.needs_setup;
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  async function submit(e) {
    e.preventDefault();
    setBusy(true); setError('');
    try {
      await api(setup ? '/api/auth/setup' : '/api/auth/login', { method: 'POST', body: JSON.stringify(setup ? f : { email: f.email, password: f.password }) });
      window.location.href = next;
    } catch (err) { setError(err.message); setBusy(false); }
  }

  return (
    <div className="login-wrap">
      <form className="login-card" onSubmit={submit}>
        <div className="login-top"><b>Crawl workbench</b><LangToggle /></div>
        <h1>{setup ? 'Create the first admin' : t('Log in')}</h1>
        {setup && <p className="muted">No accounts exist yet. This first account is the admin: it can add team members and client logins in Settings.</p>}
        {state?.error && <p className="err">Could not reach the API: {state.error}</p>}
        {state && !state.error && !state.multi_user && !setup && <p className="muted">This dashboard runs without accounts. <a className="link" href="/">Open it</a>.</p>}
        {setup && <label className="field"><span>Name</span><input type="text" value={f.name} onChange={set('name')} required autoComplete="name" /></label>}
        <label className="field"><span>{t('Email')}</span><input type="email" value={f.email} onChange={set('email')} required autoFocus autoComplete="username" /></label>
        <label className="field"><span>{t('Password')}</span><input type="password" value={f.password} onChange={set('password')} required minLength={8} autoComplete={setup ? 'new-password' : 'current-password'} />
          {setup && <small>At least 8 characters.</small>}</label>
        {error && <p className="err">{error}</p>}
        <button className="btn solid" disabled={busy || !state} style={{ height: 32, width: '100%' }}>{busy ? '...' : setup ? 'Create admin and log in' : t('Log in')}</button>
      </form>
    </div>
  );
}

export default function LoginPage() {
  return <Suspense fallback={null}><Login /></Suspense>;
}
