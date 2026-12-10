// Generate the 10,000 distinct engine designs dataset.
// Run:  node generate-designs-10000.mjs        (from frontend/)
// Writes backend/resources/data/designs-generated-10000.jsonl.
//
// Each record is a FULL design spec from the Design Engine
// (frontend/src/lib/designEngine.js) — layout, typography, palette
// harmony, parameterized cover composition, components, rationale —
// seeded deterministically, so the file is reproducible: run this
// script again and you get the same 10,000 records.
//
// Uniqueness rule (this is what makes these 10,000 DESIGNS, not
// combinations): no two records share the same
// (cover composition + cover params, layout, typography, palette)
// tuple — see designSpecKey(). A collision re-seeds that record
// until its tuple is unique. The script asserts the final count and
// uniqueness and exits non-zero if either fails.
//
// Provenance: every record carries
//   provenance: {source: "generated", generator: "design-engine/1"}
// so source-collected designs (free-license only, merged later as a
// separate file) can carry their own provenance per record.
//
// The file is importable with:
//   php artisan templates:import backend/resources/data/designs-generated-10000.jsonl
// Records satisfy TemplateVariants::validateDatasetRecord(): cover_style
// is the engine cover's fallback id (the real composed cover lives in
// design_tokens.cover), typography is one of the 4 options, and the
// palette is the generated harmony name.
import { writeFileSync } from 'node:fs';
import {
  designDocument, designSpecKey, validateDesignSpec, TONES,
} from './src/lib/designEngine.js';

const OUT = new URL('../backend/resources/data/designs-generated-10000.jsonl', import.meta.url);
const COUNT = 10000;
const CATEGORIES = ['proposal', 'report', 'seo', 'social_media', 'company', 'marketing', 'development', 'invoice'];
const TEMPLATE_FOR_CATEGORY = {
  proposal: 'northstar', report: 'monograph', seo: 'gridline', social_media: 'canvas',
  company: 'atelier', marketing: 'signal', development: 'gridline', invoice: 'monograph',
};
const VALID_CATEGORIES = new Set(CATEGORIES);
const VALID_TEMPLATES = new Set(['atelier', 'northstar', 'monograph', 'signal', 'gridline', 'canvas']);
const VALID_TYPOGRAPHY = new Set(['Modern Sans', 'Classic Serif', 'Editorial Serif', 'Geometric']);

const seenKeys = new Set();
const seenNames = new Set();
const seenIds = new Set();
const compositionCounts = {};
const toneCounts = {};
let retries = 0;
const lines = [];

for (let i = 0; i < COUNT; i++) {
  const tone = TONES[i % TONES.length];
  const category = CATEGORIES[i % CATEGORIES.length];
  let attempt = 0;
  let spec;
  let key;
  // Re-seed on a tuple collision until this design is unique.
  for (;;) {
    const seed = attempt === 0 ? `gen-${i + 1}` : `gen-${i + 1}-r${attempt}`;
    spec = designDocument({ category, tone, seed });
    key = designSpecKey(spec);
    if (!seenKeys.has(key)) break;
    attempt++;
    retries++;
    if (attempt > 50) throw new Error(`could not make design ${i + 1} unique after 50 retries`);
  }
  seenKeys.add(key);
  const specErrors = validateDesignSpec(spec);
  if (specErrors.length) throw new Error(`design ${i + 1} invalid: ${specErrors.join('; ')}`);

  const toneLabel = tone[0].toUpperCase() + tone.slice(1);
  let name = `${toneLabel} ${spec.cover.composition} · ${spec.palette.name} · ${spec.typography.pairing_label}`;
  if (seenNames.has(name)) name = `${name} · ${i + 1}`;
  seenNames.add(name);
  const id = `des-${String(i + 1).padStart(5, '0')}`;
  seenIds.add(id);

  const record = {
    id,
    name,
    category,
    template_id: TEMPLATE_FOR_CATEGORY[category],
    cover_style: spec.cover.fallback_cover_style,
    accent: spec.palette.primary,
    secondary: spec.palette.secondary,
    typography: spec.typography.typography,
    palette: `${tone}-${spec.palette.harmony}`,
    design_tokens: spec,
    provenance: { source: 'generated', generator: 'design-engine/1' },
  };
  // Same rules as TemplateVariants::validateDatasetRecord().
  if (!VALID_CATEGORIES.has(record.category)) throw new Error(`bad category ${record.category}`);
  if (!VALID_TEMPLATES.has(record.template_id)) throw new Error(`bad template ${record.template_id}`);
  if (!/^[a-z]+-(light|dark)-[123]$/.test(record.cover_style)) throw new Error(`bad cover ${record.cover_style}`);
  if (!/^#[0-9A-F]{6}$/.test(record.accent)) throw new Error(`bad accent ${record.accent}`);
  if (!VALID_TYPOGRAPHY.has(record.typography)) throw new Error(`bad typography ${record.typography}`);
  if (!record.provenance.source) throw new Error('provenance.source required');

  lines.push(JSON.stringify(record));
  compositionCounts[spec.cover.composition] = (compositionCounts[spec.cover.composition] || 0) + 1;
  toneCounts[tone] = (toneCounts[tone] || 0) + 1;
}

if (lines.length !== COUNT) throw new Error(`expected ${COUNT} records, got ${lines.length}`);
if (seenKeys.size !== COUNT) throw new Error(`expected ${COUNT} unique design tuples, got ${seenKeys.size}`);
if (seenNames.size !== COUNT) throw new Error(`expected ${COUNT} unique names, got ${seenNames.size}`);
if (seenIds.size !== COUNT) throw new Error(`expected ${COUNT} unique ids, got ${seenIds.size}`);

writeFileSync(OUT, lines.join('\n') + '\n');
console.log(`Wrote ${OUT.pathname} — ${lines.length} records`);
console.log(`Unique design tuples: ${seenKeys.size} / ${COUNT} (collisions re-seeded: ${retries})`);
console.log('Compositions:', JSON.stringify(compositionCounts));
console.log('Tones:', JSON.stringify(toneCounts));
