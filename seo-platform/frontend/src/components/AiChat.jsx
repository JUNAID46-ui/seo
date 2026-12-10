import { useEffect, useRef, useState } from 'react';
import { EXAMPLE_PROMPTS, shouldAutoApply, sourceLabel, retrievalLabel, formatCitation } from '../lib/aiChat.js';
import { fetchAiChat, fetchAiChatStatus, fetchBusinessLookup, sendFeedback } from '../lib/api.js';

/**
 * AI Chat: the only screen in the app. Type a plain-language request
 * (or paste raw data, a table, CSV, JSON), the backend turns it into
 * a document patch. Complete patches are auto-applied to the document.
 * Partial patches show the manual "Apply to document" button.
 *
 * Everything below only presents what the backend returned: the reply
 * text, the source badge, RAG citations, the manifest and the company
 * profile from POST /api/business-lookup. No parsing, no design, no
 * retrieval and no research happens in this file.
 */

/** One-line-per-field summary of a researched profile, for the chat reply. */
function formatProfileSummary(profile) {
  if (!profile) return '';
  const lines = [];
  if (profile.description) lines.push(`${profile.name || ''}: ${String(profile.description).slice(0, 300)}`);
  if (profile.founded) lines.push(`Founded: ${profile.founded}`);
  if (profile.headquarters) lines.push(`Headquarters: ${profile.headquarters}`);
  if (profile.industry) lines.push(`Industry: ${profile.industry}`);
  if (profile.products_services) lines.push(`Products/services: ${String(profile.products_services).slice(0, 200)}`);
  if (profile.website) lines.push(`Website: ${profile.website}`);
  if (profile.address) lines.push(`Address: ${profile.address}`);
  if (profile.phone) lines.push(`Phone: ${profile.phone}`);
  if (profile.rating != null) lines.push(`Rating: ${profile.rating}${profile.user_rating_count ? ` (${profile.user_rating_count} reviews)` : ''}`);
  if (profile.social_links?.length) lines.push(`Social: ${profile.social_links.join(', ')}`);
  return lines.join('\n');
}

/** Conflicts (two sources disagree) as chat-readable lines. */
function conflictsSummary(conflicts = []) {
  return (conflicts || []).map((c) => {
    const vals = (c.values || []).map((v) => `${v.value} (${v.source})`).join(' vs ');
    return `! ${c.field}: ${vals}, please confirm which is right.`;
  });
}

/** Human label for a research source. */
function researchSourceLabel(source) {
  return {
    wikipedia: 'Wikipedia', knowledge_graph: 'Google Knowledge Graph',
    google_places: 'Google Places', places: 'Google Places',
    official_website: 'official website', user: 'you',
  }[source] || source;
}

/** Profile facts as manifest evidence (each fact keeps its source). */
function profileToEvidence(profile, facts = []) {
  const src = (s) => (['user', 'google_places', 'google_knowledge_graph', 'example', 'wikipedia', 'official_website'].includes(s) ? s : 'user');
  if (Array.isArray(facts) && facts.length) {
    return facts.map((f) => ({ field: f.field, value: String(f.value ?? ''), source: src(f.source) }));
  }
  const out = [];
  const push = (field, value, source) => {
    if (value === null || value === undefined || value === '') return;
    out.push({ field, value: Array.isArray(value) ? value.join(', ') : String(value), source });
  };
  push('company_name', profile.name, 'user');
  push('description', profile.description, 'wikipedia');
  push('founded', profile.founded, 'wikipedia');
  push('headquarters', profile.headquarters, 'wikipedia');
  push('industry', profile.industry, 'wikipedia');
  push('website', profile.website, 'google_places');
  push('address', profile.address, 'google_places');
  push('phone', profile.phone, 'google_places');
  return out;
}

/** Profile as a company_details string for the document. */
function profileToCompanyDetails(profile) {
  if (!profile) return '';
  const parts = [];
  if (profile.address) parts.push(profile.address);
  if (profile.phone) parts.push(`Phone: ${profile.phone}`);
  if (profile.website) parts.push(`Website: ${profile.website}`);
  if (profile.headquarters) parts.push(`Headquarters: ${profile.headquarters}`);
  if (profile.founded) parts.push(`Founded: ${profile.founded}`);
  if (profile.industry) parts.push(`Industry: ${profile.industry}`);
  if (profile.rating != null) parts.push(`Rating: ${profile.rating}${profile.user_rating_count ? ` (${profile.user_rating_count} reviews)` : ''}`);
  return parts.join('\n');
}

/** Profile description as an About section, or null. */
function profileToAboutSection(profile) {
  if (!profile?.description) return null;
  return { heading: `About ${profile.name || 'the Company'}`, body: String(profile.description).slice(0, 1500) };
}

export default function AiChat({ doc, applyPatch, notify, onNew }) {
  const [messages, setMessages] = useState([
    {
      role: 'assistant',
      text: 'Tell me what PDF you need: the type, company and client, and your data. I will build the whole document for you: sections, formatting and design. You can also paste your data (a table, CSV or JSON).',
      source: 'intro',
    },
  ]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState(null);
  const [enrichment, setEnrichment] = useState(null);
  const [manifest, setManifest] = useState(null);
  // Header status: is the real AI connected? Checked once on mount.
  // Display only; the per-message source badge stays the authority.
  const [aiStatus, setAiStatus] = useState(null);
  const lastLookup = useRef('');
  useEffect(() => {
    let alive = true;
    fetchAiChatStatus()
      .then((s) => { if (alive) setAiStatus({ ai: !!s.llm_configured, provider: s.provider || 'Gemini' }); })
      .catch(() => { if (alive) setAiStatus({ ai: false }); });
    return () => { alive = false; };
  }, []);
  // Confirmed researched company facts, sent with later chat messages so
  // the LLM prefers them over anything it might guess.
  const confirmedResearch = useRef(null);

  async function send(text) {
    const message = (text ?? input).trim();
    if (!message || busy) return;
    setInput('');
    setEnrichment(null);
    setMessages((m) => [...m, { role: 'user', text: message }]);
    setBusy(true);
    try {
      const result = await fetchAiChat(message, doc, {
        research: confirmedResearch.current ? { facts: confirmedResearch.current.facts } : undefined,
      });
      const hasPatch = result.patch && Object.keys(result.patch).filter((k) => k !== 'evidence').length > 0;
      if (result.manifest) setManifest(result.manifest);
      const msg = {
        role: 'assistant', text: result.reply,
        summary: result.appliedSummary || [], checklist: result.checklist || [],
        source: sourceLabel(result), retrieval: result.retrieval || null,
        anomalies: result.anomalies || [],
      };
      if (hasPatch && shouldAutoApply(result)) {
        // Complete patch: apply it straight away (feedback loop records it).
        applyPatch(result.patch);
        msg.autoApplied = true;
        sendFeedback({
          kind: 'chat_apply', message, patch: result.patch,
          retrieved: (result.retrieval?.items || []).map((i) => i.id),
          design_id: result.patch.design?.id || result.patch.design_tokens?.id || null,
        });
        notify?.('Applied. Your document is ready, use Export PDF.');
      } else if (hasPatch) {
        setPending(result);
      }
      setMessages((m) => [...m, msg]);
      // Company/brand research: when the chat named a company, fetch its
      // full profile from the backend and ask before using it.
      const name = result.patch?.company_name;
      if (name && (result.patch.category || result.fullBuild) && lastLookup.current !== name.toLowerCase()) {
        lastLookup.current = name.toLowerCase();
        const lookup = await fetchBusinessLookup({ name, city: result.patch.city });
        if (lookup.status === 'found' && lookup.profile) {
          setEnrichment({ lookup });
          setMessages((m) => [...m, {
            role: 'assistant',
            text: `I found this company profile online. Is it correct? Confirm and I will use these details in your PDF.\n${formatProfileSummary(lookup.profile)}${lookup.conflicts?.length ? `\n${conflictsSummary(lookup.conflicts).join('\n')}` : ''}\nSources: ${(lookup.sources_used || []).map(researchSourceLabel).join(', ')}.`,
            source: 'company research',
          }]);
        } else if (lookup.status === 'ambiguous' && lookup.alternatives?.length) {
          setEnrichment({ lookup });
          setMessages((m) => [...m, {
            role: 'assistant', text: `I found several companies called "${name}". Which one is yours?`,
            source: 'company research',
          }]);
        } else if (lookup.status === 'not_found' || lookup.status === 'error') {
          setMessages((m) => [...m, { role: 'assistant', text: lookup.message || `I could not find "${name}" online, so I am using only the details you gave me.` }]);
        }
      }
    } catch (err) {
      setMessages((m) => [...m, { role: 'assistant', text: `Chat failed: ${err.message}` }]);
    } finally {
      setBusy(false);
    }
  }

  function applyPending() {
    if (!pending) return;
    applyPatch(pending.patch);
    sendFeedback({
      kind: 'chat_apply', message: '(manual apply)', patch: pending.patch,
      retrieved: (pending.retrieval?.items || []).map((i) => i.id),
      design_id: pending.patch.design?.id || pending.patch.design_tokens?.id || null,
    });
    notify?.('Applied. Your document is ready, use Export PDF.');
    setMessages((m) => [...m, { role: 'assistant', text: 'Applied. Your document is ready. Use Export PDF, or tell me more changes here.' }]);
    setPending(null);
  }

  async function pickAlternative(alt) {
    setEnrichment(null);
    setBusy(true);
    try {
      const lookup = await fetchBusinessLookup({
        name: alt.name, place_id: alt.place_id || undefined, kg_id: alt.kg_id || undefined,
      });
      if (lookup.status === 'found' && lookup.profile) {
        setEnrichment({ lookup });
        setMessages((m) => [...m, {
          role: 'assistant',
          text: `I found this profile. Is it correct? Confirm and I will use these details in your PDF.\n${formatProfileSummary(lookup.profile)}`,
          source: 'company research',
        }]);
      } else {
        setMessages((m) => [...m, { role: 'assistant', text: lookup.message || 'No profile found for that option.' }]);
      }
    } catch (err) {
      setMessages((m) => [...m, { role: 'assistant', text: `Research failed: ${err.message}` }]);
    } finally {
      setBusy(false);
    }
  }

  function confirmBusiness() {
    if (!enrichment || !enrichment.lookup?.profile) { setEnrichment(null); return; }
    const profile = enrichment.lookup.profile;
    const facts = enrichment.lookup.facts || [];
    const details = profileToCompanyDetails(profile);
    const about = profileToAboutSection(profile);
    const patch = {
      company_name: profile.name,
      ...(details ? { company_details: details } : {}),
      ...(about ? { extra_sections: [about] } : {}),
    };
    applyPatch(patch);
    confirmedResearch.current = { facts: profileToEvidence(profile, facts), profile };
    setEnrichment(null);
    notify?.('Company research applied. Your document is ready to export.');
    setMessages((m) => [...m, { role: 'assistant', text: `Confirmed. I added the researched details for ${profile.name} (every fact with its source) to your document. Use Export PDF when you are ready.` }]);
  }

  function rejectBusiness() {
    setEnrichment(null);
    setMessages((m) => [...m, { role: 'assistant', text: 'OK, I will only use the details you gave me.' }]);
  }

  return (
    <div className="ai-chat">
      <div className="ai-chat-head">
        <div><b>AI Chat</b><small>Describe the document, or paste your data. Complete replies apply themselves.</small></div>
        <div className="row-gap">
          {onNew && <button className="btn ghost sm" onClick={onNew}>New document</button>}
          {aiStatus && (
            <span className={`ai-status ${aiStatus.ai ? 'ai' : 'parser'}`} title={aiStatus.ai ? 'Real AI is connected' : 'No AI key set, the built-in parser answers instead'}>
              {aiStatus.ai ? `AI, ${aiStatus.provider}` : 'Built-in parser'}
            </span>
          )}
        </div>
      </div>

      <div className="ai-messages" aria-live="polite">
        {messages.map((m, i) => (
          <div key={i} className={`ai-msg ${m.role}`}>
            {m.role === 'assistant' && <span className="ai-avatar" aria-hidden="true">AI</span>}
            <div className="ai-bubble">
              <p>{m.text}</p>
              {m.summary?.length > 0 && (
                <ul className="ai-summary">{m.summary.map((s, j) => <li key={j}>{s}</li>)}</ul>
              )}
              {m.checklist?.length > 0 && (
                <ul className="ai-checklist">{m.checklist.map((s, j) => <li key={j}>{s}</li>)}</ul>
              )}
              {m.anomalies?.length > 0 && (
                <ul className="ai-checklist">{m.anomalies.map((a, j) => <li key={j}>! {a.date ? `${a.date} - ` : ''}{a.field} = {a.value} ({a.direction}, z = {a.z})</li>)}</ul>
              )}
              {m.retrieval?.items?.length > 0 && (
                <div className="ai-retrieval">
                  <small>RAG, {retrievalLabel(m.retrieval.mode)}, retrieved designs</small>
                  <div className="ai-citations">
                    {m.retrieval.items.map((it, j) => <span key={j} className="ai-citation">{formatCitation(it)}</span>)}
                  </div>
                </div>
              )}
              {m.retrieval && m.retrieval.mode !== 'none' && !m.retrieval.items?.length && (
                <small className="ai-source">RAG: no design matched above the threshold.</small>
              )}
              {m.autoApplied && <div className="ai-applied">Applied to your document. Use Export PDF.</div>}
              {m.source && m.source !== 'intro' && (
                <small className={`ai-source${m.source.startsWith('AI (') ? '' : ' parser'}`}>via {m.source}</small>
              )}
            </div>
          </div>
        ))}
        {busy && <div className="ai-typing"><span className="dots"><i /><i /><i /></span>Working on it…</div>}
      </div>

      {enrichment?.lookup?.status === 'ambiguous' && (
        <div className="ai-confirm">
          <b>Which company?</b>
          <div className="row-gap">
            {(enrichment.lookup.alternatives || []).map((alt, i) => (
              <button key={i} className="btn ghost sm" onClick={() => pickAlternative(alt)}>
                {alt.name}{alt.address ? `, ${alt.address}` : ''}
              </button>
            ))}
            <button className="btn ghost sm" onClick={rejectBusiness}>None of these, use my details</button>
          </div>
        </div>
      )}

      {enrichment?.lookup?.status === 'found' && enrichment.lookup.profile && (
        <div className="ai-confirm">
          <b>Use this company profile?</b>
          <p>{formatProfileSummary(enrichment.lookup.profile)}</p>
          {(enrichment.lookup.conflicts || []).length > 0 && (
            <p className="muted-note">{conflictsSummary(enrichment.lookup.conflicts).join(' ')}</p>
          )}
          <div className="row-gap">
            <button className="btn primary sm" onClick={confirmBusiness}>Yes, use this profile</button>
            <button className="btn ghost sm" onClick={rejectBusiness}>No, use what I typed</button>
          </div>
        </div>
      )}

      {pending && !enrichment && (
        <div className="ai-pending">
          <b>Ready to apply</b>
          <p className="muted-note">Review the summary above, then apply it to the document.</p>
          <div className="row-gap">
            <button className="btn primary sm" onClick={applyPending}>Apply to document</button>
            <button className="btn ghost sm" onClick={() => setPending(null)}>Discard</button>
          </div>
        </div>
      )}

      {manifest && (
        <details className="ai-manifest">
          <summary>Report manifest v{manifest.manifest_version} (evidence contract, {(manifest.evidence || []).length} facts, {(manifest.unverified || []).length} unverified{(manifest.retrieved_designs || []).length ? `, ${manifest.retrieved_designs.length} retrieved designs` : ''}{(manifest.anomalies || []).length ? `, ${manifest.anomalies.length} anomalies` : ''})</summary>
          <pre>{JSON.stringify(manifest, null, 2)}</pre>
          <p className="muted-note">Every business fact lists its source (user, Google, Wikipedia, official website, example). Example figures are unverified, replace them before sending.</p>
        </details>
      )}

      <div className="ai-chips">
        <small className="muted-note">Examples. You can also send your own data:</small>
        {EXAMPLE_PROMPTS.map((p) => (
          <button key={p} className="chip" onClick={() => send(p)} disabled={busy}>{p.length > 52 ? `${p.slice(0, 52)}…` : p}</button>
        ))}
      </div>

      <div className="ai-composer">
        <div className="ai-input-row">
          <textarea
            className="input" rows={3} value={input} disabled={busy}
            placeholder="e.g. Make an invoice for Acme, bill to Sara, items: Design 2 x $500. Or paste your data (table, CSV, JSON)."
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } }}
            aria-label="Message the AI chatbot"
          />
          <button className="ai-send" onClick={() => send()} disabled={busy || !input.trim()} aria-label="Send message">{busy ? '…' : '↑'}</button>
        </div>

        <div className="ai-foot">
          <span className="muted-note">The backend answers every message. For real AI, set AI_API_KEY in backend/.env. Otherwise the built-in parser answers, and the chat says so.</span>
        </div>
      </div>
    </div>
  );
}
