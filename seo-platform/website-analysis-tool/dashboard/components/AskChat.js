'use client';
import { Fragment, useEffect, useRef, useState } from 'react';
import { API, CHAT_TIMEOUT_MS, api } from '../lib/api';

const SUGGEST = [
  'What should I fix first?',
  'What are the root causes?',
  'Which pages are not indexable and why?',
  'Kitne redirects hain?',
  'Pages with duplicate titles',
  'Slowest pages',
  'Internal links check karo',
  'PDF report chahiye',
];

// Small, safe markdown: paragraphs, - and 1. lists, **bold**, `code`. No HTML is injected.
function inline(text, onPath, key) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((p, i) => {
    if (p.startsWith('**') && p.endsWith('**')) return <b key={`${key}-${i}`}>{inline(p.slice(2, -2), onPath, `${key}-${i}`)}</b>;
    if (p.startsWith('`') && p.endsWith('`')) {
      const v = p.slice(1, -1);
      return v.startsWith('/') && onPath
        ? <button key={`${key}-${i}`} className="chat-path" onClick={() => onPath(v)} title="Open in URL inspector">{v}</button>
        : <code key={`${key}-${i}`}>{v}</code>;
    }
    return <Fragment key={`${key}-${i}`}>{p}</Fragment>;
  });
}

export function Markdown({ text, onPath }) {
  const blocks = [];
  let list = null;
  text.split('\n').forEach((raw, n) => {
    const line = raw.replace(/\s+$/, '');
    const m = line.match(/^\s*(?:[-*]|(\d+)\.)\s+(.*)$/);
    if (m) {
      const ordered = !!m[1];
      if (!list || list.ordered !== ordered || /^\s{2,}/.test(raw) !== list.nested) {
        list = { ordered, nested: /^\s{2,}/.test(raw), items: [] };
        blocks.push(list);
      }
      list.items.push(inline(m[2], onPath, `l${n}`));
      return;
    }
    list = null;
    if (line.trim()) blocks.push({ p: inline(line.trim(), onPath, `p${n}`) });
  });
  return blocks.map((b, i) => b.items
    ? (b.ordered ? <ol key={i} className={b.nested ? 'nested' : ''}>{b.items.map((x, j) => <li key={j}>{x}</li>)}</ol>
      : <ul key={i} className={b.nested ? 'nested' : ''}>{b.items.map((x, j) => <li key={j}>{x}</li>)}</ul>)
    : <p key={i}>{b.p}</p>);
}

export default function AskChat({ id, site, origin, openUrl }) {
  const storeKey = `wb-chat-${id}`;
  const [msgs, setMsgs] = useState(() => {
    try { return JSON.parse(localStorage.getItem(storeKey) || '[]'); } catch { return []; }
  });
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [ai, setAi] = useState(null);
  const end = useRef(null);
  const box = useRef(null);
  // P3-06: the in-flight chat call, so a slow model can be cancelled from
  // the UI (Cancel button below) and does not outlive the component.
  const ctrl = useRef(null);

  useEffect(() => { api('/api/ai/status').then(setAi).catch(() => setAi({ configured: false })); }, []);
  useEffect(() => () => { ctrl.current?.abort(); }, []);
  useEffect(() => { try { localStorage.setItem(storeKey, JSON.stringify(msgs.slice(-40))); } catch {} end.current?.scrollIntoView({ block: 'end' }); }, [msgs, storeKey]);
  useEffect(() => { box.current?.focus(); }, []);

  async function send(text) {
    const q = (text ?? input).trim();
    if (!q || busy) return;
    const next = [...msgs, { role: 'user', content: q }];
    setMsgs(next); setInput(''); setBusy(true);
    const c = new AbortController();
    ctrl.current = c;
    try {
      const history = next.map(({ role, content }) => ({ role, content: content.slice(0, 4000) })).slice(-12);
      const r = await api(`/api/crawls/${id}/chat`, { method: 'POST', body: JSON.stringify({ messages: history }), signal: c.signal, timeout: CHAT_TIMEOUT_MS });
      setMsgs([...next, { role: 'assistant', content: r.answer, mode: r.mode, model: r.model, note: r.note, actions: r.actions }]);
    } catch (e) {
      // A user cancel stays quiet; a timeout (or any other failure) shows
      // as an error message, with the timeout wording telling the user to retry.
      if (!(e?.name === 'AbortError' && !e.timedOut)) {
        setMsgs([...next, { role: 'assistant', content: `Request failed: ${e.message}`, mode: 'error' }]);
      }
    } finally {
      if (ctrl.current === c) ctrl.current = null;
      setBusy(false);
    }
  }

  function cancel() { ctrl.current?.abort(); }

  const onPath = (path) => openUrl(origin + path);

  return (
    <div className="chat">
      <div className="toolbar">
        <b style={{ fontWeight: 600 }}>Ask about this crawl</b>
        <span className="count-label">{site}</span>
        <span style={{ marginLeft: 'auto' }} />
        {ai && <span className={`chat-mode ${ai.configured ? 'on' : ''}`}>{ai.configured ? `AI: ${ai.provider}, ${ai.model}` : 'No AI key: answers come from the crawl data rules'}</span>}
        {msgs.length > 0 && <button className="btn" onClick={() => setMsgs([])}>Clear</button>}
      </div>
      <div className="chat-log">
        {msgs.length === 0 && (
          <div className="chat-empty">
            <p>Ask in English or Roman Urdu. Every answer is built from this crawl only, and lists the URLs behind each number. Click a path to open it in the URL inspector.</p>
            <div className="chat-suggest">{SUGGEST.map((s) => <button key={s} className="btn" onClick={() => send(s)}>{s}</button>)}</div>
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`chat-msg ${m.role}`}>
            <div className="chat-who">{m.role === 'user' ? 'You' : m.mode === 'ai' ? `Assistant (AI, ${m.model})` : m.mode === 'error' ? 'Error' : 'Assistant (crawl data)'}</div>
            <div className="chat-body">{m.role === 'user' ? <p>{m.content}</p> : <Markdown text={m.content} onPath={onPath} />}</div>
            {m.note && <div className="chat-note">{m.note}</div>}
            {m.actions?.length > 0 && <div className="chat-actions">{m.actions.map((a) => <a key={a.href} className="btn" href={`${API}${a.href}`} target="_blank" rel="noopener noreferrer">{a.label}</a>)}</div>}
          </div>
        ))}
        {busy && <div className="chat-msg assistant"><div className="chat-who">Assistant</div><div className="chat-body muted">Reading the crawl data</div><div className="chat-actions"><button className="btn" onClick={cancel}>Cancel</button></div></div>}
        <div ref={end} />
      </div>
      <form className="chat-input" onSubmit={(e) => { e.preventDefault(); send(); }}>
        <textarea ref={box} rows={2} value={input} maxLength={4000} onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } e.stopPropagation(); }}
          placeholder="Ask a question about this crawl. Enter sends, Shift+Enter adds a line." />
        <button className="btn solid" disabled={busy || !input.trim()}>Send</button>
      </form>
    </div>
  );
}
