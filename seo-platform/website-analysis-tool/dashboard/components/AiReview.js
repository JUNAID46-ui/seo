'use client';
import { useEffect, useRef, useState } from 'react';
import { REVIEW_LOAD_TIMEOUT_MS, REVIEW_TIMEOUT_MS, api } from '../lib/api';
import { Markdown } from './AskChat';

// AI review: a post-crawl expert pass over the full audit. The deterministic
// issues and root causes stay the ground truth; this is the interpretation
// layer on top — what the rules likely missed, ranked by business impact,
// with a specific fix per finding. Every finding shown here passed
// server-side grounding validation (its evidence URL is in this crawl);
// findings the model suggested but could not be verified were dropped
// and are counted, not shown.
export default function AiReview({ id, origin, openUrl }) {
  const [review, setReview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // P3-06: the in-flight review call, so a slow model can be cancelled
  // from the UI (Cancel button below) and does not outlive the component.
  const ctrl = useRef(null);

  function run(promise) {
    // A user cancel stays quiet; a timeout shows in the error slot below,
    // with wording telling the user to try again.
    return promise.catch((e) => { if (!(e?.name === 'AbortError' && !e.timedOut)) setError(e.message); });
  }

  async function load() {
    ctrl.current?.abort();
    const c = new AbortController();
    ctrl.current = c;
    const r = await run(api(`/api/ai/review/${id}`, { signal: c.signal, timeout: REVIEW_LOAD_TIMEOUT_MS }));
    if (r !== undefined) setReview(r);
  }
  useEffect(() => { load(); }, [id]);
  useEffect(() => () => { ctrl.current?.abort(); }, []);

  async function generate(refresh) {
    setBusy(true); setError('');
    ctrl.current?.abort();
    const c = new AbortController();
    ctrl.current = c;
    try {
      const r = await api(`/api/ai/review/${id}`, { method: 'POST', body: JSON.stringify({ refresh: !!refresh }), signal: c.signal, timeout: REVIEW_TIMEOUT_MS });
      setReview(r);
    } catch (e) {
      if (!(e?.name === 'AbortError' && !e.timedOut)) setError(e.message);
    } finally {
      if (ctrl.current === c) ctrl.current = null;
      setBusy(false);
    }
  }

  function cancel() { ctrl.current?.abort(); }

  const evUrl = (u) => (u && u.startsWith('http') ? u : origin + (u || ''));

  return (
    <div className="chat">
      <div className="toolbar">
        <b style={{ fontWeight: 600 }}>AI review</b>
        <span className="count-label">Expert pass over this audit: missed problems, business impact, fix-first plan</span>
        <span style={{ marginLeft: 'auto' }} />
        {review?.model && <span className="count-label">Model: {review.model}</span>}
        {review?.status === 'ready' && <button className="btn" disabled={busy} onClick={() => generate(true)}>Regenerate</button>}
      </div>
      <div className="chat-log">
        {error && <div className="chat-msg assistant"><div className="chat-who">Error</div><div className="chat-body">{error}</div></div>}
        {review === null && !error && <div className="chat-msg assistant"><div className="chat-body muted">Loading review</div></div>}
        {review?.status === 'none' && (
          <div className="chat-msg assistant">
            <div className="chat-body"><p>No AI review yet for this crawl. The review reads the whole audit — issues, root causes, speed, contact and footer signals — and finds what the rules likely missed, ranked by what it costs the business.</p></div>
            <div className="chat-actions"><button className="btn solid" disabled={busy} onClick={() => generate(false)}>{busy ? 'Reading the audit' : 'Generate AI review'}</button></div>
          </div>
        )}
        {review?.status === 'unavailable' && (
          <div className="chat-msg assistant">
            <div className="chat-who">AI review unavailable</div>
            <div className="chat-body"><p>{review.error || 'The AI service did not return a review.'}</p><p className="muted">The rules-based report is unaffected. Try again in a little while, or check AI_API_KEY in the tool&apos;s .env.</p></div>
            <div className="chat-actions"><button className="btn solid" disabled={busy} onClick={() => generate(true)}>{busy ? 'Retrying' : 'Try again'}</button></div>
          </div>
        )}
        {review?.status === 'ready' && (
          <>
            {review.summary && <div className="chat-msg assistant"><div className="chat-who">Summary</div><div className="chat-body"><Markdown text={review.summary} onPath={(p) => openUrl(origin + p)} /></div></div>}
            {!(review.findings || []).length && !review.summary && <div className="chat-msg assistant"><div className="chat-body muted">The review finished but returned no findings for this crawl.</div></div>}
            {review.roadmap?.length > 0 && (
              <div className="chat-msg assistant">
                <div className="chat-who">Fix first — top {review.roadmap.length}</div>
                <div className="chat-body"><ol>{review.roadmap.map((s, i) => <li key={i}><b>{s.action}</b>{s.why_first ? ` — ${s.why_first}` : ''}</li>)}</ol></div>
              </div>
            )}
            {(review.findings || []).map((f, i) => (
              <div key={i} className="chat-msg assistant">
                <div className="chat-who">{f.priority === 'critical' ? 'Critical' : f.priority === 'high' ? 'High' : f.priority === 'low' ? 'Low' : 'Medium'} priority</div>
                <div className="chat-body">
                  <p><b>{f.title}</b></p>
                  <p>{f.why_it_matters}</p>
                  <p><b>Business impact:</b> {f.business_impact}</p>
                  <p><b>Fix:</b> {f.fix}</p>
                  <p className="muted">Evidence: {f.evidence_fact} — <button className="chat-path" onClick={() => openUrl(evUrl(f.evidence_url))} title="Open in URL inspector">{f.evidence_url}</button></p>
                </div>
              </div>
            ))}
            {review.dropped_unverified > 0 && <div className="chat-note">{review.dropped_unverified} finding{review.dropped_unverified > 1 ? 's' : ''} the AI suggested could not be verified against this crawl and {review.dropped_unverified > 1 ? 'were' : 'was'} left out.
              {(review.dropped_numbers || []).length > 0 && <> Numbers not found in the crawl data: {review.dropped_numbers.map((d) => `${d.title} (${d.numbers.join(', ')})`).join('; ')}.</>}</div>}
            {review.created_at && <div className="faint" style={{ fontSize: 11.5 }}>Reviewed {new Date(review.created_at).toLocaleString()} · {review.prompt_chars} characters of audit data sent to the model</div>}
          </>
        )}
        {busy && <div className="chat-msg assistant"><div className="chat-who">Assistant</div><div className="chat-body muted">Reading the audit</div><div className="chat-actions"><button className="btn" onClick={cancel}>Cancel</button></div></div>}
      </div>
    </div>
  );
}
