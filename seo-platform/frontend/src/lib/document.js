import { PRESETS } from '../data/presets.js';

// Document type names only. The old data/catalog.js (templates, themes,
// palettes, limits) belonged to the deleted design panels; the chat-only
// frontend needs nothing but the type name for starter content.
const TYPES = [
  { id: 'company', name: 'Company Profile' },
  { id: 'proposal', name: 'Business Proposal' },
  { id: 'seo', name: 'SEO Audit & Report' },
  { id: 'social_media', name: 'Social Media Plan' },
  { id: 'marketing', name: 'Marketing Strategy' },
  { id: 'development', name: 'Development Proposal' },
  { id: 'report', name: 'Business Report' },
  { id: 'invoice', name: 'Invoice / Estimate' },
];

/** Display name for a document category id. */
export function categoryName(id) {
  return TYPES.find((t) => t.id === id)?.name || 'Document';
}

export const DOC_VERSION = 2;

let counter = 0;
export const uid = (p = 'id') => `${p}_${Date.now().toString(36)}_${(counter++).toString(36)}`;

const today = () => new Date().toISOString().slice(0, 10);
const plusDays = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);

export function blankInvoice() {
  return {
    number: '', due_date: plusDays(30), currency: 'USD', tax_label: 'Tax', tax_rate: '0',
    discount: '0', amount_paid: '0', payment_details: '', notes: '',
    items: [{ id: uid('item'), description: '', details: '', quantity: '1', unit_price: '0' }],
  };
}

/** Starter content for a document type, merged into a document. */
export function applyPreset(doc, category) {
  const preset = PRESETS[category];
  const type = TYPES.find((t) => t.id === category);
  const isInvoice = category === 'invoice';
  return {
    ...doc,
    category,
    title: preset?.title || type?.name || doc.title,
    subtitle: preset?.subtitle ?? doc.subtitle,
    include_cover: preset?.include_cover ?? true,
    include_toc: preset?.include_toc ?? true,
    include_signoff: preset?.include_signoff ?? false,
    cover_style: preset?.cover_style ?? 'template',
    sections: (preset?.sections || []).map((x) => ({ id: uid('sec'), ...x })),
    invoice: isInvoice
      ? { ...blankInvoice(), ...preset.invoice, items: preset.invoice.items.map((i) => ({ id: uid('item'), ...i })) }
      : doc.invoice,
    status: isInvoice ? 'none' : doc.status,
  };
}

export function newDocument(category = 'proposal') {
  return applyPreset({
    version: DOC_VERSION,
    category,
    title: '',
    subtitle: '',
    company_name: 'Your Company',
    company_details: '',
    client_name: 'Client Name',
    client_details: '',
    author: '',
    document_date: today(),
    reference: '',
    footer_note: '',
    template_id: 'atelier',
    theme: 'Cobalt',
    accent: '#4568F5',
    secondary: '#F5A524',
    cover_style: 'template',
    chart_palette: 'standard',
    typography: 'Editorial Serif',
    orientation: 'portrait',
    paper: 'A4',
    status: 'draft',
    include_cover: true,
    include_toc: true,
    page_numbers: true,
    include_signoff: false,
    sections: [],
    invoice: blankInvoice(),
  }, category);
}

/** Accept older or hand-edited JSON and return a complete, valid document. */
export function normalizeDocument(raw) {
  const base = newDocument(raw?.category || 'proposal');
  if (!raw || typeof raw !== 'object') return base;
  const doc = { ...base, ...raw, version: DOC_VERSION };
  doc.sections = Array.isArray(raw.sections)
    ? raw.sections.slice(0, 30).map((x) => ({ id: x.id || uid('sec'), heading: String(x.heading ?? ''), body: String(x.body ?? '') }))
    : base.sections;
  const inv = { ...blankInvoice(), ...(raw.invoice || {}) };
  inv.items = Array.isArray(inv.items) && inv.items.length
    ? inv.items.slice(0, 100).map((i) => ({ id: i.id || uid('item'), description: String(i.description ?? ''), details: String(i.details ?? ''), quantity: String(i.quantity ?? '1'), unit_price: String(i.unit_price ?? '0') }))
    : blankInvoice().items;
  doc.invoice = inv;
  return doc;
}
