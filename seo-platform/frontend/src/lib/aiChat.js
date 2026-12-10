// Chat client helpers for Paperform Document Studio.
//
// This module is deliberately thin: it only applies the patch the
// backend returns (POST /api/ai-chat) to the local document. All
// parsing, design, RAG retrieval, anomaly detection and company
// research happen on the server. There is no local parser here and
// no local design engine, RAG, workflow, pipeline or acquisition
// logic. If the server cannot be reached, the chat says so; it never
// pretends a local fallback is AI.
import { applyPreset, uid } from './document.js';
import { PRESETS } from '../data/presets.js';

/**
 * Should the chat auto-apply this result to the document? Yes for a
 * complete patch (full build, or a patch with real content and nothing
 * missing). Partial patches (needs_more) still show the manual
 * "Apply to document" button. The chat must never end with data
 * understood but nothing in the document.
 */
export function shouldAutoApply(result) {
  if (!result || !result.patch || typeof result.patch !== 'object') return false;
  const keys = Object.keys(result.patch).filter((k) => k !== 'evidence');
  if (keys.length === 0) return false;
  if (result.fullBuild) return true;
  return !result.needsMore;
}

/** Plain-language label for who answered. Rule-parser output is never called AI. */
export function sourceLabel(result) {
  if (!result) return 'built-in parser';
  if (result.source === 'ai') return `AI (${result.provider || 'Gemini'})`;
  if (result.source === 'local') return 'built-in parser (server unreachable)';
  if (result.source === 'error') return 'server error';
  return 'built-in parser (AI key not set)';
}

/** Plain-language label for a retrieval mode, keyword search is never called ML. */
export function retrievalLabel(mode) {
  if (mode === 'ml') return 'ML embeddings';
  if (mode === 'keyword') return 'keyword search, not ML embeddings';
  return 'no retrieval';
}

/** One-line citation for a retrieved item (id + score + provenance). */
export function formatCitation(item) {
  const prov = [item.source, item.license ? `license ${item.license}` : null].filter(Boolean).join(', ');
  return `${item.id} (score ${item.score}${item.boosted ? ', approved before' : ''}${prov ? `, ${prov}` : ''})`;
}

/**
 * Merge a server patch into a document (pure, no React).
 * Never wipes sections/items unless the patch says replace, or the
 * category changed (starter content for the new type).
 */
export function applyAiPatch(doc, patch) {
  if (!patch || typeof patch !== 'object') return doc;
  let base = { ...doc };
  const categoryChanged = patch.category && patch.category !== doc.category;
  // Full build / new type: load the starter content for the type, all
  // sections, already formatted. A modern report type loads its own
  // preset (same category, different sections) instead of the category
  // preset.
  if (categoryChanged || patch.use_starter) {
    if (patch.report_type && PRESETS[patch.report_type]) {
      const preset = PRESETS[patch.report_type];
      base = {
        ...doc, category: patch.category || doc.category,
        title: preset.title || doc.title, subtitle: preset.subtitle ?? doc.subtitle,
        cover_style: preset.cover_style ?? doc.cover_style,
        sections: (preset.sections || []).map((x) => ({ id: uid('sec'), ...x })),
      };
    } else {
      base = applyPreset({ ...doc }, patch.category || doc.category);
    }
  }

  const next = { ...base };
  for (const k of ['title', 'subtitle', 'company_name', 'company_details', 'client_name', 'client_details', 'author', 'reference', 'footer_note', 'document_date', 'template_id', 'accent', 'secondary', 'cover_style', 'chart_types', 'design', 'design_tokens']) {
    if (patch[k] !== undefined) next[k] = patch[k];
  }
  // A composed design also sets the document typography and, when no
  // cover was chosen, the fallback cover style for renderers that need
  // a fixed cover id (the real cover lives in design.cover).
  if (patch.design && typeof patch.design === 'object') {
    if (patch.design.typography?.typography) next.typography = patch.design.typography.typography;
    if (patch.design.cover?.fallback_cover_style && !patch.cover_style) next.cover_style = patch.design.cover.fallback_cover_style;
  }
  if (Array.isArray(patch.extra_sections) && patch.extra_sections.length) {
    const extra = patch.extra_sections.map((s) => ({ id: uid('sec'), heading: clampStr(s.heading, 180), body: clampStr(s.body || '', 20000) }));
    next.sections = [...extra, ...(next.sections || [])].slice(0, 30);
  }
  if (Array.isArray(patch.sections) && patch.sections.length) {
    const incoming = patch.sections.map((s) => ({ id: uid('sec'), heading: clampStr(s.heading, 180), body: clampStr(s.body || '', 20000) }));
    next.sections = (patch.replace_sections || categoryChanged)
      ? incoming.slice(0, 30)
      : [...(base.sections || []), ...incoming].slice(0, 30);
  }
  if (patch.invoice && typeof patch.invoice === 'object') {
    const inv = { ...next.invoice };
    for (const k of ['number', 'due_date', 'currency', 'tax_label', 'tax_rate', 'discount', 'amount_paid', 'payment_details', 'notes']) {
      if (patch.invoice[k] !== undefined) inv[k] = patch.invoice[k];
    }
    if (Array.isArray(patch.invoice.items) && patch.invoice.items.length) {
      const items = patch.invoice.items.map((i) => ({
        id: uid('item'), description: clampStr(i.description, 200), details: clampStr(i.details || '', 400),
        quantity: String(i.quantity ?? '1'), unit_price: String(i.unit_price ?? '0'),
      }));
      inv.items = (patch.invoice.replace_items || categoryChanged)
        ? items.slice(0, 100)
        : [...(next.invoice.items || []).filter((i) => i.description && i.description.trim()), ...items].slice(0, 100);
      if (!inv.items.length) inv.items = next.invoice.items;
    }
    next.invoice = inv;
  }
  return next;
}

const clampStr = (v, max) => String(v ?? '').trim().slice(0, max);

export const EXAMPLE_PROMPTS = [
  'Make an invoice for Acme, bill to Sara, items: Design 2 x $500, Hosting 1 x $200',
  'Make a proposal for XYZ, client ABC, sections: Summary, Timeline, Investment',
  'SEO report for MyShop, template northstar, accent teal, sections: Summary, Technical Findings, Action Plan',
  'Make a full PDF: proposal for Acme, client Sara, budget $24,500, timeline Week 1 discovery, Week 3 design',
  'Website technical audit for Acme Studio, Lahore, internal and external',
  'Social media report for Acme Studio, Lahore',
  'Make a business proposal, company XYZ, client ABC, investment $24,500',
  'Audit report for Acme Studio: scope, findings and action plan',
  'Make a full PDF: website audit for Acme Studio, design it yourself, modern tone',
  'Design it yourself: social media report for Acme Studio, creative',
  'Company profile for Acme Studio, Lahore: design it yourself, elegant',
];
