// Author the source-collected designs dataset.
// Run:  node generate-source-designs.mjs        (from frontend/)
// Writes backend/resources/data/designs-source-collected.jsonl.
//
// These are REAL designs from free-license sources (Chrome free-source
// survey, 29 Nov 2026 — no login, no proprietary copying). Each record
// carries provenance {source, license, url} so the origin of every
// design is recorded. Nothing here is copied code or assets: the
// records are metadata + an adaptation mapping onto the app's own
// renderer (fallback cover_style + accent + typography); the original
// template's own files are NOT bundled.
//
// Contents (15 records):
//  - CoverVerse (MIT, https://github.com/tahsan2544/CoverVerse):
//    10 LAYOUTS. The repo's README states "500+ template variations
//    (10 layouts x 50 colour palettes)" — the 500 are combinations,
//    so only the 10 layouts are counted as source designs.
//  - Eisvogel / pandoc-latex-template (BSD 3-Clause, 4.5k stars):
//    1 highly configurable template, title page + TOC.
//  - basic-report v0.5.0, Typst Universe, by Roland Schätzle (MIT):
//    1 report template (title page, TOC, fonts Vollkorn + Ubuntu).
//  - typst-ori (MIT): 1 template.
//  - latex-template-whitepaper-basic (MIT): 1 template.
//  - OIST latex-templates (MIT): 1 record, structure only —
//    university branding is NOT used.
//
// EXCLUDED on purpose (see README): Figma Community (no blanket
// licence, login required, some paid — inspiration only, per-file
// clearance only) and Canva (proprietary, excluded entirely).
//
// Honest count: these sources give 15 real designs — hundreds at
// most, NOT thousands. The 10,000+ total is 15 source designs +
// 10,000 engine-generated distinct designs (see README).
import { writeFileSync } from 'node:fs';

const OUT = new URL('../backend/resources/data/designs-source-collected.jsonl', import.meta.url);

const COVERVERSE_URL = 'https://github.com/tahsan2544/CoverVerse';
// Layouts verified by reading the repo (src/lib/templates.ts):
// 10 layouts, each with its categories. Accent/typography below are
// the APP's mapping for rendering (the repo ships 50 palettes per
// layout; no palette hex is claimed to be CoverVerse's).
const COVERVERSE_LAYOUTS = [
  { layout: 'classic-frame', name: 'Classic Frame', categories: ['Formal', 'Academic', 'Elegant'], category: 'report', template_id: 'monograph', cover_style: 'frame-light-1', accent: '#1F3A5F', secondary: '#C47A2C', typography: 'Classic Serif' },
  { layout: 'modern-gradient', name: 'Modern Gradient', categories: ['Modern', 'Colorful', 'Premium'], category: 'proposal', template_id: 'northstar', cover_style: 'duotone-light-1', accent: '#4568F5', secondary: '#F5A524', typography: 'Modern Sans' },
  { layout: 'minimal-centered', name: 'Minimal Centered', categories: ['Minimal', 'Elegant', 'Thesis'], category: 'report', template_id: 'monograph', cover_style: 'minframe-light-1', accent: '#475569', secondary: '#94A3B8', typography: 'Modern Sans' },
  { layout: 'ribbon-top', name: 'Ribbon Top', categories: ['Formal', 'Academic', 'Modern'], category: 'proposal', template_id: 'atelier', cover_style: 'ribbon-light-1', accent: '#B74755', secondary: '#D97706', typography: 'Classic Serif' },
  { layout: 'split-side', name: 'Split Side', categories: ['Modern', 'Premium', 'Colorful'], category: 'proposal', template_id: 'signal', cover_style: 'splitdiag-light-1', accent: '#1D4ED8', secondary: '#38BDF8', typography: 'Geometric' },
  { layout: 'geometric-corner', name: 'Geometric Corner', categories: ['Creative', 'Colorful', 'Modern'], category: 'marketing', template_id: 'signal', cover_style: 'geoblocks-light-1', accent: '#EA580C', secondary: '#FBBF24', typography: 'Geometric' },
  { layout: 'watermark-large', name: 'Watermark', categories: ['Elegant', 'Premium', 'Academic'], category: 'report', template_id: 'monograph', cover_style: 'overlay-light-1', accent: '#6B7280', secondary: '#D1D5DB', typography: 'Classic Serif' },
  { layout: 'academic-seal', name: 'Academic Seal', categories: ['Academic', 'Formal', 'Elegant'], category: 'report', template_id: 'monograph', cover_style: 'numeral-light-1', accent: '#1F3A5F', secondary: '#D97706', typography: 'Classic Serif' },
  { layout: 'notebook', name: 'Notebook', categories: ['Creative', 'Academic', 'Minimal'], category: 'report', template_id: 'atelier', cover_style: 'sidebar-light-1', accent: '#16866A', secondary: '#5EEAD4', typography: 'Modern Sans' },
  { layout: 'prism', name: 'Prism', categories: ['Creative', 'Colorful', 'Modern'], category: 'marketing', template_id: 'canvas', cover_style: 'prism-light-1', accent: '#7C3AED', secondary: '#38BDF8', typography: 'Geometric' },
];

const OTHER_TEMPLATES = [
  {
    id: 'eisvogel', name: 'Eisvogel pandoc LaTeX template', source: 'eisvogel', license: 'BSD 3-Clause',
    url: 'https://github.com/Wandmalfarbe/pandoc-latex-template',
    note: 'One highly configurable template (4.5k stars): title page + table of contents, pandoc/LaTeX.',
    category: 'report', template_id: 'monograph', cover_style: 'frame-light-1', accent: '#1F3A5F', secondary: '#C47A2C', typography: 'Classic Serif',
  },
  {
    id: 'basic-report', name: 'basic-report v0.5.0 (Typst Universe)', source: 'typst-universe', license: 'MIT',
    url: 'https://typst.app/universe/package/basic-report/',
    note: 'Report template by Roland Schätzle: title page, table of contents, fonts Vollkorn + Ubuntu.',
    category: 'report', template_id: 'monograph', cover_style: 'minframe-light-1', accent: '#374151', secondary: '#6B7280', typography: 'Classic Serif',
  },
  {
    id: 'typst-ori', name: 'typst-ori', source: 'typst-universe', license: 'MIT',
    url: 'https://typst.app/universe/',
    note: 'Typst template (MIT), package "ori" on Typst Universe.',
    category: 'report', template_id: 'monograph', cover_style: 'frame-light-1', accent: '#475569', secondary: '#94A3B8', typography: 'Modern Sans',
  },
  {
    id: 'latex-whitepaper-basic', name: 'latex-template-whitepaper-basic', source: 'github', license: 'MIT',
    url: null,
    note: 'LaTeX whitepaper template (MIT), basic structure.',
    category: 'report', template_id: 'monograph', cover_style: 'minframe-light-1', accent: '#374151', secondary: '#9CA3AF', typography: 'Modern Sans',
  },
  {
    id: 'oist-latex-templates', name: 'OIST latex-templates', source: 'github', license: 'MIT',
    url: null,
    note: 'OIST LaTeX templates (MIT). Structure only — university branding is NOT used.',
    category: 'report', template_id: 'monograph', cover_style: 'frame-light-1', accent: '#1F3A5F', secondary: '#8AA1B8', typography: 'Modern Sans',
  },
];

const VALID_CATEGORIES = new Set(['company', 'proposal', 'seo', 'social_media', 'marketing', 'development', 'report', 'invoice']);
const VALID_TEMPLATES = new Set(['atelier', 'northstar', 'monograph', 'signal', 'gridline', 'canvas']);
const VALID_TYPOGRAPHY = new Set(['Modern Sans', 'Classic Serif', 'Editorial Serif', 'Geometric']);

const records = [];
let n = 0;
const add = (rec) => {
  n += 1;
  const record = {
    id: `src-${String(n).padStart(5, '0')}`,
    ...rec,
    design_tokens: rec.design_tokens,
    provenance: rec.provenance,
  };
  // Same rules as TemplateVariants::validateDatasetRecord().
  if (!record.name) throw new Error('name required');
  if (!VALID_CATEGORIES.has(record.category)) throw new Error(`bad category ${record.category}`);
  if (!VALID_TEMPLATES.has(record.template_id)) throw new Error(`bad template ${record.template_id}`);
  if (!/^[a-z]+-(light|dark)-[123]$/.test(record.cover_style)) throw new Error(`bad cover ${record.cover_style}`);
  if (!/^#[0-9A-F]{6}$/.test(record.accent)) throw new Error(`bad accent ${record.accent}`);
  if (!VALID_TYPOGRAPHY.has(record.typography)) throw new Error(`bad typography ${record.typography}`);
  if (!record.provenance?.source || !record.provenance?.license) throw new Error('provenance.source + license required');
  if (['canva', 'figma'].includes(record.provenance.source)) throw new Error('proprietary source excluded');
  records.push(record);
};

for (const l of COVERVERSE_LAYOUTS) {
  add({
    name: `CoverVerse: ${l.name} (MIT)`,
    category: l.category, template_id: l.template_id, cover_style: l.cover_style,
    accent: l.accent, secondary: l.secondary, typography: l.typography, palette: 'coververse',
    design_tokens: {
      source_template: {
        project: 'CoverVerse', layout: l.layout, layout_name: l.name,
        categories: l.categories, original: 'CoverVerse assignment cover layout',
      },
      adapted: true,
      note: 'CoverVerse ships 500+ variations = 10 layouts × 50 palettes (combinations). Only the 10 layouts are counted as source designs; colours here are the app\'s mapping, not CoverVerse palettes.',
    },
    provenance: {
      source: 'coververse', license: 'MIT', url: COVERVERSE_URL,
      note: 'Layout adapted from CoverVerse (MIT). No CoverVerse code, image or text is bundled.',
    },
  });
}
for (const t of OTHER_TEMPLATES) {
  add({
    name: `${t.name} (${t.license})`,
    category: t.category, template_id: t.template_id, cover_style: t.cover_style,
    accent: t.accent, secondary: t.secondary, typography: t.typography, palette: t.source,
    design_tokens: {
      source_template: { project: t.name, original: t.note },
      adapted: true,
    },
    provenance: {
      source: t.source, license: t.license, ...(t.url ? { url: t.url } : {}),
      note: t.note,
    },
  });
}

if (records.length !== 15) throw new Error(`expected 15 source records, got ${records.length}`);
const layouts = new Set(records.filter((r) => r.provenance.source === 'coververse').map((r) => r.design_tokens.source_template.layout));
if (layouts.size !== 10) throw new Error(`expected 10 CoverVerse layouts, got ${layouts.size}`);

writeFileSync(OUT, records.map((r) => JSON.stringify(r)).join('\n') + '\n');
console.log(`Wrote ${OUT.pathname} — ${records.length} records (10 CoverVerse layouts + 5 templates)`);
console.log('Sources:', [...new Set(records.map((r) => `${r.provenance.source} (${r.provenance.license})`))].join(', '));
