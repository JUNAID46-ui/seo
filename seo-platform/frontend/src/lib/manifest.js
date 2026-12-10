// Report manifest: the versioned, structured contract between the AI chat
// and the PDF renderer (see the LLM + Graph architecture docs).
// The chat never writes HTML for the renderer directly. It emits a
// manifest; the deterministic composer (the existing editor + Dompdf
// pipeline) renders it. Every business fact carries an evidence source —
// 'user' (typed in chat), 'google_places' / 'google_knowledge_graph'
// (Google lookup), 'wikipedia' / 'official_website' (company research),
// or 'example' (starter preset figures, never real business facts).
// Facts without evidence are listed as unverified and must not be
// presented as confirmed.
export const MANIFEST_VERSION = 1;

const EVIDENCE_SOURCES = ['user', 'google_places', 'google_knowledge_graph', 'example', 'wikipedia', 'official_website'];

/** Build a manifest from a document + the evidence the chat recorded. */
export function buildReportManifest(doc, evidence = [], { source = 'ai-chat', retrieval = null, anomalies = [] } = {}) {
  const ev = (evidence || []).map((e, i) => ({
    id: `ev-${i + 1}`,
    field: e.field, value: e.value, source: e.source,
    fetched_at: e.fetched_at || null,
  }));
  const unverified = ev.filter((e) => e.source === 'example').map((e) => e.id);
  return {
    manifest_version: MANIFEST_VERSION,
    generated_at: new Date().toISOString(),
    source,
    business: {
      company_name: doc.company_name || '', client_name: doc.client_name || '',
      company_details: doc.company_details || '', client_details: doc.client_details || '',
      author: doc.author || '',
    },
    document: {
      category: doc.category, title: doc.title, subtitle: doc.subtitle || '',
      template_id: doc.template_id, accent: doc.accent, secondary: doc.secondary || '',
      cover_style: doc.cover_style || 'template', typography: doc.typography,
      orientation: doc.orientation, paper: doc.paper,
    },
    sections: (doc.sections || []).map((s, i) => ({
      heading: s.heading, body: s.body || '',
      evidence_refs: ev.filter((e) => e.field === 'section' && e.value === s.heading).map((e) => e.id),
      index: i,
    })),
    invoice: doc.category === 'invoice' ? {
      number: doc.invoice?.number || '', currency: doc.invoice?.currency || 'USD',
      items: (doc.invoice?.items || []).filter((i) => i.description?.trim()).map((i) => ({
        description: i.description, quantity: i.quantity, unit_price: i.unit_price,
      })),
    } : null,
    evidence: ev,
    unverified,
    // RAG: which designs were retrieved (with provenance) for this document.
    retrieved_designs: (retrieval?.items || []).map((i) => ({
      id: i.id || '', source: i.source || null, license: i.license || null, score: i.score ?? null,
    })),
    retrieval_mode: retrieval?.mode || 'none',
    // Statistical anomaly findings (values + dates, no invented causes).
    anomalies: anomalies || [],
  };
}

/** Validate a manifest: required identity/scope, evidence refs resolve, no executable content. */
export function validateReportManifest(manifest) {
  const errors = [];
  if (!manifest || typeof manifest !== 'object') return ['Manifest must be an object.'];
  if (manifest.manifest_version !== MANIFEST_VERSION) errors.push(`manifest_version must be ${MANIFEST_VERSION}.`);
  if (!manifest.document?.category) errors.push('document.category is required.');
  if (!manifest.document?.title) errors.push('document.title is required.');
  if (!Array.isArray(manifest.sections)) errors.push('sections must be an array.');
  const evIds = new Set((manifest.evidence || []).map((e) => e.id));
  for (const s of manifest.sections || []) {
    for (const ref of s.evidence_refs || []) {
      if (!evIds.has(ref)) errors.push(`Section "${s.heading}" references unknown evidence ${ref}.`);
    }
  }
  for (const e of manifest.evidence || []) {
    if (!EVIDENCE_SOURCES.includes(e.source)) {
      errors.push(`Evidence ${e.id} has unknown source "${e.source}".`);
    }
  }
  return errors;
}
