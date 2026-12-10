import { dataUrlToBlob } from './storage.js';

// import.meta.env exists under Vite; in plain Node (unit tests) it is
// undefined, so read it defensively.
const ENV_API_BASE = (typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.VITE_API_BASE_URL) || '';
export const API_BASE = (ENV_API_BASE || 'http://127.0.0.1:8000').replace(/\/$/, '');

const FIELDS = ['category', 'title', 'company_name', 'company_details', 'client_name', 'client_details', 'subtitle',
  'author', 'document_date', 'reference', 'footer_note', 'template_id', 'accent', 'secondary', 'cover_style', 'chart_palette',
  'typography', 'orientation', 'paper', 'status'];
const FLAGS = ['include_cover', 'include_toc', 'page_numbers', 'include_signoff'];

export async function buildFormData(doc, logoDataUrl, extra = {}) {
  const data = new FormData();
  FIELDS.forEach((k) => data.append(k, doc[k] ?? ''));
  FLAGS.forEach((k) => data.append(k, doc[k] ? '1' : '0'));
  Object.entries(extra).forEach(([k, v]) => data.append(k, v));
  doc.sections.forEach((s, i) => {
    data.append(`sections[${i}][heading]`, s.heading);
    data.append(`sections[${i}][body]`, s.body);
  });
  if (doc.category === 'invoice') {
    const inv = doc.invoice;
    ['number', 'due_date', 'currency', 'tax_label', 'tax_rate', 'discount', 'amount_paid', 'payment_details', 'notes']
      .forEach((k) => data.append(`invoice[${k}]`, inv[k] ?? ''));
    inv.items.filter((i) => i.description.trim()).forEach((item, i) => {
      data.append(`invoice[items][${i}][description]`, item.description);
      data.append(`invoice[items][${i}][details]`, item.details || '');
      data.append(`invoice[items][${i}][quantity]`, item.quantity || '0');
      data.append(`invoice[items][${i}][unit_price]`, item.unit_price || '0');
    });
  }
  if (logoDataUrl) {
    const blob = await dataUrlToBlob(logoDataUrl);
    data.append('logo', blob, blob.type === 'image/png' ? 'logo.png' : 'logo.jpg');
  }
  return data;
}

async function errorFrom(response) {
  const payload = await response.json().catch(() => ({}));
  if (response.status === 429) return new Error('Too many requests. Please wait a moment and try again.');
  const first = payload.errors ? Object.values(payload.errors).flat()[0] : null;
  return new Error(first || payload.message || `Request failed (${response.status}).`);
}

export async function fetchPreviewHtml(doc, logo, signal) {
  const response = await fetch(`${API_BASE}/api/preview-html`, {
    method: 'POST', headers: { Accept: 'application/json' }, body: await buildFormData(doc, logo), signal,
  });
  if (!response.ok) throw await errorFrom(response);
  return (await response.json()).html;
}

export async function fetchPdf(doc, logo, { preview = false, signal } = {}) {
  const response = await fetch(`${API_BASE}/api/generate-pdf`, {
    method: 'POST', headers: { Accept: 'application/pdf, application/json' },
    body: await buildFormData(doc, logo, { preview: preview ? '1' : '0' }), signal,
  });
  if (!response.ok) throw await errorFrom(response);
  if (!(response.headers.get('content-type') || '').includes('application/pdf')) throw new Error('The server response was not a PDF.');
  const blob = await response.blob();
  if (!blob.size) throw new Error('The generated PDF is empty.');
  return blob;
}

/**
 * AI chat: POST to the server. All parsing, design, RAG retrieval and
 * anomaly detection happen on the server; this client only sends the
 * prompt and returns what the server answered.
 *
 * There is no local fallback parser here. If the server cannot be
 * reached, the reply says so honestly (and, when the status endpoint
 * answers, whether an AI key is even set). A failed message never
 * applies anything to the document.
 *
 * @param {object} opts.research — confirmed researched company facts
 *   ({facts: [{field, value, source}]}) the LLM must prefer over guesses.
 */
export async function fetchAiChat(message, doc, { signal, research } = {}) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 45000);
  try {
    const response = await fetch(`${API_BASE}/api/ai-chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ message, doc, research: research || undefined }),
      signal: signal ?? ctl.signal,
    });
    if (!response.ok) throw await errorFrom(response);
    const data = await response.json();
    return {
      reply: data.reply, patch: data.patch || {}, appliedSummary: data.summary || [],
      checklist: data.checklist || [], needsMore: !!data.needs_more,
      fullBuild: !!data.full_build, source: data.source || 'api',
      llmConfigured: data.llm_configured !== false, provider: data.provider || 'Gemini',
      model: data.model || null, manifest: data.manifest || null,
      evidence: data.evidence || [], retrieval: data.retrieval || { mode: 'none', items: [] },
      anomalies: data.anomalies || [],
    };
  } catch (err) {
    // Server unreachable (or the request failed): ask the status
    // endpoint (best effort) so the reply can say whether an AI key
    // is even set. Nothing is parsed locally and nothing is applied.
    let status = null;
    try { status = await fetchAiChatStatus(); } catch { /* unreachable, say so */ }
    let reply = 'The server could not be reached, so this message was not processed. Check that the backend is running and try again.';
    if (status && status.llm_configured === false) {
      reply = 'The server answered but no AI key is set. Set AI_API_KEY in backend/.env and restart the API, then try again.';
    } else if (err && err.name === 'AbortError') {
      reply = 'The chat request timed out. Please try again.';
    }
    return {
      reply, patch: {}, appliedSummary: [], checklist: [], needsMore: true,
      fullBuild: false, source: 'error',
      llmConfigured: status ? !!status.llm_configured : null,
      provider: status?.provider || null, model: status?.model || null,
      manifest: null, evidence: [], retrieval: { mode: 'none', items: [] },
      anomalies: [],
    };
  } finally {
    clearTimeout(timer);
  }
}

/** GET /api/ai-chat/status — is the real AI configured? What does RAG have? */
export async function fetchAiChatStatus({ signal } = {}) {
  const response = await fetch(`${API_BASE}/api/ai-chat/status`, {
    headers: { Accept: 'application/json' }, signal,
  });
  if (!response.ok) throw new Error(`AI chat status failed (${response.status}).`);
  return response.json();
}

/**
 * Record an Apply/approval for the feedback loop + fine-tuning export.
 * Fire-and-forget: never blocks the chat, failures are swallowed.
 */
export async function sendFeedback({ kind, ref, design_id, message, patch, retrieved, recommendation } = {}) {
  try {
    const response = await fetch(`${API_BASE}/api/ai-chat/feedback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ kind, ref, design_id, message, patch, retrieved, recommendation }),
    });
    return response.ok;
  } catch {
    return false;
  }
}

/** Google business lookup (server-side, needs GOOGLE_API_KEY). */
export async function fetchBusinessLookup({ name, city, place_id, kg_id } = {}) {
  const response = await fetch(`${API_BASE}/api/business-lookup`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ name, city, place_id, kg_id }),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    return { status: 'error', business: null, message: payload.message || `Business lookup failed (${response.status}).` };
  }
  return response.json();
}
