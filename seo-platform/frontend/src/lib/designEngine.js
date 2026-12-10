// Generative Design Engine for Paperform Document Studio.
//
// This is how the chatbot "learns to design" — the way Claude designs a
// PDF: it does not pick 1 of 5,800 fixed templates. It COMPOSES a design
// from principles, for this document, right now:
//
//   1. Read the brief  -> tone (formal / modern / bold / elegant /
//      minimal / creative) from the message, default by document type.
//   2. Hierarchy       -> a type scale (display / title / heading / body /
//      caption) and a 12-column grid with margins + spacing scale.
//   3. Colour harmony  -> a palette generated from a base hue
//      (complementary / analogous / triadic / monochrome) with a WCAG
//      contrast check on body and heading text; a failing check is fixed
//      by darkening the ink and recorded in the spec.
//   4. Typography      -> one of 16 display+body pairings from real
//      Google Fonts families (SIL OFL — Inter, Libre Baskerville,
//      Playfair Display, Poppins, Roboto, Montserrat, Lato, Open Sans,
//      Vollkorn, Ubuntu).
//   5. Cover composer  -> a PARAMETERIZED composition (wave, diagonal,
//      geometric blocks, arcs, asymmetric panel, skyline, gradient
//      sweep) whose shape positions/sizes are seeded numbers, so the
//      cover is composed, not selected from the fixed 158.
//   6. Components      -> KPI cards, tables, callouts and timelines
//      styled to match the tone.
//   7. Rationale       -> a short human-readable explanation of WHY
//      these choices were made, shown in the chat.
//
// Rule-based, deterministic, no ML model, no network, no API key: the
// same seed always produces the same design spec, in the frontend and
// on the server. The PHP mirror is backend/app/Support/DesignEngine.php
// — keep the two in sync (same hash, same PRNG, same colour maths).
//
// Honest note: these are GENERATED original designs from encoded
// principles, not hand-designed templates and not ML training. A design
// spec is a serializable JSON object; the renderer (Dompdf in the app,
// reportlab in the sample PDFs) draws from it.
//
// One thing the engine does NOT design: chart colours. Johna's rule
// (2026-11-29) — graphs always use the standard basic colours
// (STANDARD_CHART_COLORS), whatever the design is. The composed
// palette drives the cover, headings and tables only.

import { STANDARD_CHART_COLORS } from '../data/catalog.js';

export const DESIGN_ENGINE_VERSION = 'design-engine/1';
export const DESIGN_COUNT_TARGET = 10000;

export const TONES = ['formal', 'modern', 'bold', 'elegant', 'minimal', 'creative'];
export const COVER_COMPOSITIONS = ['wave', 'diagonal', 'geometric', 'arcs', 'asymmetric', 'skyline', 'gradient'];

/** Display+body font pairings — real Google Fonts families (SIL OFL 1.1,
 * https://fonts.google.com — commercial use allowed, even in a product
 * you sell). The first 8 use the 4 families shipped as TTF files with
 * the app (Inter, Libre Baskerville, Playfair Display, Poppins — see
 * DocumentOptions::FONT_FILES). The extra 8 use Roboto, Montserrat,
 * Lato, Open Sans, Vollkorn and Ubuntu — also Google Fonts, also OFL —
 * whose TTFs are NOT yet shipped: download them with
 * backend/resources/fonts/google-fonts/download.sh and add FONT_FILES
 * entries (see that folder's README). Until then the renderer falls
 * back to the mapped shipped typography (PAIRING_TYPOGRAPHY) for those
 * pairings, and the pairing name is still recorded in the design spec.
 * basic-report (Typst Universe, MIT) uses Vollkorn + Ubuntu — that is
 * why those two families are in the list. */
export const FONT_PAIRINGS = [
  { id: 'inter-modern', display: 'Inter', body: 'Inter', label: 'Inter / Inter' },
  { id: 'playfair-inter', display: 'Playfair Display', body: 'Inter', label: 'Playfair Display / Inter' },
  { id: 'baskerville', display: 'Libre Baskerville', body: 'Libre Baskerville', label: 'Libre Baskerville / Libre Baskerville' },
  { id: 'poppins-inter', display: 'Poppins', body: 'Inter', label: 'Poppins / Inter' },
  { id: 'playfair-baskerville', display: 'Playfair Display', body: 'Libre Baskerville', label: 'Playfair Display / Libre Baskerville' },
  { id: 'poppins-baskerville', display: 'Poppins', body: 'Libre Baskerville', label: 'Poppins / Libre Baskerville' },
  { id: 'inter-baskerville', display: 'Inter', body: 'Libre Baskerville', label: 'Inter / Libre Baskerville' },
  { id: 'baskerville-inter', display: 'Libre Baskerville', body: 'Inter', label: 'Libre Baskerville / Inter' },
  { id: 'montserrat-roboto', display: 'Montserrat', body: 'Roboto', label: 'Montserrat / Roboto' },
  { id: 'roboto-lato', display: 'Roboto', body: 'Lato', label: 'Roboto / Lato' },
  { id: 'lato-open-sans', display: 'Lato', body: 'Open Sans', label: 'Lato / Open Sans' },
  { id: 'open-sans-roboto', display: 'Open Sans', body: 'Roboto', label: 'Open Sans / Roboto' },
  { id: 'vollkorn-ubuntu', display: 'Vollkorn', body: 'Ubuntu', label: 'Vollkorn / Ubuntu' },
  { id: 'ubuntu-vollkorn', display: 'Ubuntu', body: 'Vollkorn', label: 'Ubuntu / Vollkorn' },
  { id: 'montserrat-open-sans', display: 'Montserrat', body: 'Open Sans', label: 'Montserrat / Open Sans' },
  { id: 'vollkorn-inter', display: 'Vollkorn', body: 'Inter', label: 'Vollkorn / Inter' },
];

/** The typography option name each pairing maps to (DocumentOptions::TYPOGRAPHY). */
export const PAIRING_TYPOGRAPHY = {
  'inter-modern': 'Modern Sans',
  'playfair-inter': 'Editorial Serif',
  baskerville: 'Classic Serif',
  'poppins-inter': 'Geometric',
  'playfair-baskerville': 'Editorial Serif',
  'poppins-baskerville': 'Geometric',
  'inter-baskerville': 'Modern Sans',
  'baskerville-inter': 'Classic Serif',
  'montserrat-roboto': 'Geometric',
  'roboto-lato': 'Modern Sans',
  'lato-open-sans': 'Modern Sans',
  'open-sans-roboto': 'Modern Sans',
  'vollkorn-ubuntu': 'Classic Serif',
  'ubuntu-vollkorn': 'Classic Serif',
  'montserrat-open-sans': 'Geometric',
  'vollkorn-inter': 'Editorial Serif',
};

/** Default tone per document type when the message names none. */
export const DEFAULT_TONE = {
  website_audit: 'formal', audit_report: 'formal', report: 'formal',
  business_proposal: 'modern', proposal: 'modern', seo: 'modern',
  development: 'modern', social_media_report: 'creative', social_media: 'creative',
  company: 'elegant', marketing: 'bold', invoice: 'minimal',
};

/** Tone words the chatbot listens for (English + Roman Urdu). */
export const TONE_WORDS = {
  formal: ['formal', 'official', 'serious', 'corporate', 'professional', 'rasmi', 'sanjiida', 'daftar'],
  modern: ['modern', 'contemporary', 'jadeed', 'naya', 'fresh'],
  bold: ['bold', 'strong', 'striking', 'vibrant', 'zabardast', 'taqatwar', 'numaya'],
  elegant: ['elegant', 'premium', 'luxury', 'classy', 'shandar', 'shaandaar', 'nafees', 'luxury'],
  minimal: ['minimal', 'simple', 'clean', 'plain', 'saaf', 'halka', 'seedha', 'sada'],
  creative: ['creative', 'playful', 'fun', 'artistic', 'rang', 'rang bhara', 'rangbhara', 'mazaydaar'],
};

/** Detect the design tone from a message (lower-cased). Falls back to the type default. */
export function detectTone(lower, category = 'proposal') {
  const text = ` ${String(lower || '')} `;
  for (const tone of TONES) {
    for (const word of TONE_WORDS[tone]) {
      if (text.includes(word)) return tone;
    }
  }
  return DEFAULT_TONE[category] || 'modern';
}

/** "Design it yourself" — the user asks the chatbot to design, not pick a template. */
export function detectDesignRequest(lower) {
  return /\b(design it|design it yourself|design this|design this pdf|khud design karo|khud se design|design kar ke do|design bana do|claude jaisa design|claude jesi design|apna design banao|tum design karo|khud design|design kar do)\b/i.test(String(lower || ''));
}

// ---------------------------------------------------------------------------
// Deterministic randomness — same seed, same design, JS and PHP alike.
// FNV-1a 32-bit string hash + mulberry32. Keep in sync with DesignEngine.php.
// ---------------------------------------------------------------------------

export function hashSeed(str) {
  let h = 0x811c9dc5;
  const s = String(str ?? '');
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

export function mulberry32(a) {
  let state = a >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const round2 = (n) => Math.round(n * 100) / 100;
const roundHalf = (n) => Math.round(n * 2) / 2;

// ---------------------------------------------------------------------------
// Colour maths — HSL <-> hex, mix, WCAG contrast. Keep in sync with PHP.
// ---------------------------------------------------------------------------

export function hexToRgb(hex) {
  const h = String(hex).replace('#', '');
  return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
}

export function rgbToHex(r, g, b) {
  const p = (v) => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, '0').toUpperCase();
  return `#${p(r)}${p(g)}${p(b)}`;
}

export function hslToHex(h, s, l) {
  const hh = ((h % 360) + 360) % 360;
  const c = (1 - Math.abs(2 * l - 1)) * s;
  const x = c * (1 - Math.abs(((hh / 60) % 2) - 1));
  const m = l - c / 2;
  let r = 0, g = 0, b = 0;
  if (hh < 60) [r, g, b] = [c, x, 0];
  else if (hh < 120) [r, g, b] = [x, c, 0];
  else if (hh < 180) [r, g, b] = [0, c, x];
  else if (hh < 240) [r, g, b] = [0, x, c];
  else if (hh < 300) [r, g, b] = [x, 0, c];
  else [r, g, b] = [c, 0, x];
  return rgbToHex((r + m) * 255, (g + m) * 255, (b + m) * 255);
}

export function hexToHsl(hex) {
  const [r, g, b] = hexToRgb(hex).map((v) => v / 255);
  const max = Math.max(r, g, b), min = Math.min(r, g, b);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  let h;
  if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) * 60;
  else if (max === g) h = ((b - r) / d + 2) * 60;
  else h = ((r - g) / d + 4) * 60;
  return [h, s, l];
}

export function mixHex(a, b, weightOfB) {
  const [r1, g1, b1] = hexToRgb(a);
  const [r2, g2, b2] = hexToRgb(b);
  return rgbToHex(r1 + (r2 - r1) * weightOfB, g1 + (g2 - g1) * weightOfB, b1 + (b2 - b1) * weightOfB);
}

export function luminance(hex) {
  const cs = hexToRgb(hex).map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * cs[0] + 0.7152 * cs[1] + 0.0722 * cs[2];
}

/** WCAG contrast ratio between two colours (1–21). Body text needs >= 4.5. */
export function contrastRatio(a, b) {
  const [l1, l2] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return round2((l1 + 0.05) / (l2 + 0.05));
}

// ---------------------------------------------------------------------------
// Per-tone design direction — the "taste" the engine applies.
// ---------------------------------------------------------------------------

const TONE_DIRECTION = {
  formal: {
    baseHue: 215, sat: 0.65, light: 0.32, hueJitter: 12,
    display: 30, title: 24, heading: 13, body: 10.5, caption: 8.5, bodyLeading: 1.45,
    marginMm: 20, gutterMm: 6, sectionGapMm: 10, header: 'rule', footer: 'numbered',
    coverWeights: { skyline: 0.3, diagonal: 0.3, geometric: 0.2, gradient: 0.2 },
    components: { kpi: 'rule', tableHeader: 'filled', callout: 'band', timeline: 'line' },
  },
  modern: {
    baseHue: 222, sat: 0.7, light: 0.38, hueJitter: 16,
    display: 32, title: 26, heading: 14, body: 11, caption: 9, bodyLeading: 1.4,
    marginMm: 18, gutterMm: 6, sectionGapMm: 12, header: 'band', footer: 'numbered',
    coverWeights: { diagonal: 0.3, geometric: 0.25, wave: 0.2, asymmetric: 0.25 },
    components: { kpi: 'card', tableHeader: 'filled', callout: 'band', timeline: 'line' },
  },
  bold: {
    baseHue: 18, sat: 0.85, light: 0.5, hueJitter: 14,
    display: 36, title: 28, heading: 15, body: 11, caption: 9, bodyLeading: 1.35,
    marginMm: 16, gutterMm: 8, sectionGapMm: 12, header: 'band', footer: 'numbered',
    coverWeights: { geometric: 0.3, gradient: 0.3, diagonal: 0.2, arcs: 0.2 },
    components: { kpi: 'band', tableHeader: 'filled', callout: 'band', timeline: 'steps' },
  },
  elegant: {
    baseHue: 42, sat: 0.6, light: 0.38, hueJitter: 10,
    display: 30, title: 24, heading: 13, body: 10.5, caption: 8.5, bodyLeading: 1.5,
    marginMm: 22, gutterMm: 6, sectionGapMm: 12, header: 'minimal', footer: 'numbered',
    coverWeights: { arcs: 0.3, gradient: 0.25, wave: 0.25, asymmetric: 0.2 },
    components: { kpi: 'card', tableHeader: 'rule', callout: 'outline', timeline: 'line' },
  },
  minimal: {
    baseHue: 220, sat: 0.25, light: 0.35, hueJitter: 8,
    display: 28, title: 22, heading: 12, body: 10.5, caption: 8.5, bodyLeading: 1.5,
    marginMm: 24, gutterMm: 6, sectionGapMm: 14, header: 'minimal', footer: 'rule',
    coverWeights: { asymmetric: 0.35, diagonal: 0.25, geometric: 0.2, wave: 0.2 },
    components: { kpi: 'rule', tableHeader: 'rule', callout: 'outline', timeline: 'line' },
  },
  creative: {
    baseHue: 275, sat: 0.7, light: 0.45, hueJitter: 20,
    display: 34, title: 26, heading: 14, body: 11, caption: 9, bodyLeading: 1.4,
    marginMm: 18, gutterMm: 8, sectionGapMm: 12, header: 'band', footer: 'numbered',
    coverWeights: { arcs: 0.3, wave: 0.3, geometric: 0.2, gradient: 0.2 },
    components: { kpi: 'card', tableHeader: 'filled', callout: 'band', timeline: 'steps' },
  },
};

/** Composition -> closest fixed cover id, used only as a renderer fallback. */
export const COVER_FALLBACK = {
  wave: { light: 'waves-light-1', dark: 'waves-dark-1' },
  diagonal: { light: 'diagonal-light-1', dark: 'diagonal-dark-1' },
  geometric: { light: 'geoblocks-light-1', dark: 'geoblocks-dark-1' },
  arcs: { light: 'orbit-light-1', dark: 'orbit-dark-1' },
  asymmetric: { light: 'sidebar-light-1', dark: 'sidebar-dark-1' },
  skyline: { light: 'skyline-light-1', dark: 'skyline-dark-1' },
  gradient: { light: 'duotone-light-1', dark: 'duotone-dark-1' },
};

function pickWeighted(rng, weights) {
  let total = 0;
  for (const w of Object.values(weights)) total += w;
  let roll = rng() * total;
  for (const [key, w] of Object.entries(weights)) {
    roll -= w;
    if (roll <= 0) return key;
  }
  return Object.keys(weights)[0];
}

function coverParams(rng, composition) {
  const r = (lo, hi) => round2(lo + rng() * (hi - lo));
  switch (composition) {
    case 'wave':
      return { waves: 2 + Math.floor(rng() * 3), amplitude: r(0.06, 0.16), phase: r(0, 1), band_y: r(0.55, 0.8) };
    case 'diagonal':
      return { angle: Math.round(18 + rng() * 24), split: r(0.35, 0.65), band: r(0.04, 0.12) };
    case 'geometric': {
      const cols = 3 + Math.floor(rng() * 3);
      const rows = 2 + Math.floor(rng() * 3);
      const blocks = [];
      const n = 3 + Math.floor(rng() * 4);
      for (let i = 0; i < n; i++) {
        blocks.push({ x: r(0, 0.7), y: r(0, 0.7), w: r(0.12, 0.35), h: r(0.1, 0.3) });
      }
      return { cols, rows, blocks };
    }
    case 'arcs': {
      const circles = [];
      const n = 2 + Math.floor(rng() * 3);
      for (let i = 0; i < n; i++) {
        circles.push({ cx: r(0.1, 0.9), cy: r(0.1, 0.9), r: r(0.12, 0.38) });
      }
      return { circles };
    }
    case 'asymmetric':
      return { panel_x: r(0.55, 0.75), panel_w: r(0.25, 0.45), bar_y: r(0.2, 0.4), bar_h: r(0.03, 0.06) };
    case 'skyline': {
      const buildings = [];
      const n = 5 + Math.floor(rng() * 5);
      let x = 0.02;
      for (let i = 0; i < n; i++) {
        const w = r(0.07, 0.13);
        buildings.push({ x: round2(x), w, h: r(0.25, 0.75) });
        x += w + 0.015;
      }
      return { buildings };
    }
    case 'gradient':
      return { angle: Math.round(rng() * 24) * 15, stops: 3, band_y: r(0.5, 0.75) };
    default:
      return {};
  }
}

const CATEGORY_LABELS = {
  company: 'Company Profile', proposal: 'Business Proposal', seo: 'Website Technical Audit',
  social_media: 'Social Media Report', marketing: 'Marketing Strategy',
  development: 'Development Proposal', report: 'Business Report', invoice: 'Invoice',
  website_audit: 'Website Technical Audit', social_media_report: 'Social Media Report',
  business_proposal: 'Business Proposal', audit_report: 'Audit Report',
};

/**
 * Compose a design spec for one document.
 *
 * @param {object} opts
 * @param {string} opts.category   document/report type
 * @param {string} [opts.tone]     design tone (detected from the message)
 * @param {string} [opts.company]  company name (affects the seed)
 * @param {string} [opts.title]    document title (affects the seed)
 * @param {string} [opts.accent]   user-chosen accent hex — base hue is taken from it
 * @param {number|string} [opts.seed] explicit seed (number, or a string that is hashed)
 * @returns {object} serializable design spec
 */
export function designDocument({ category = 'proposal', tone, company = '', title = '', accent = null, seed = null } = {}) {
  const resolvedTone = TONES.includes(tone) ? tone : (DEFAULT_TONE[category] || 'modern');
  const dir = TONE_DIRECTION[resolvedTone];
  const seedNum = typeof seed === 'number' ? seed >>> 0 : hashSeed(seed ?? `${category}|${title}|${company}`);
  const rng = mulberry32(seedNum);
  const pick = (arr) => arr[Math.floor(rng() * arr.length)];

  // --- Palette: harmony generated from a base hue -----------------------
  let baseHue = dir.baseHue + (rng() * 2 - 1) * dir.hueJitter;
  let sat = Math.max(0.15, Math.min(0.9, dir.sat + (rng() * 2 - 1) * 0.08));
  let light = Math.max(0.25, Math.min(0.55, dir.light + (rng() * 2 - 1) * 0.04));
  if (accent && /^#[0-9A-Fa-f]{6}$/.test(accent)) {
    const [h, s, l] = hexToHsl(accent);
    baseHue = h; sat = Math.max(0.3, s); light = Math.max(0.28, Math.min(0.5, l));
  }
  const harmony = pick(['complementary', 'analogous', 'triadic', 'monochrome']);
  const hue2 = harmony === 'complementary' ? baseHue + 180
    : harmony === 'analogous' ? baseHue + (rng() < 0.5 ? -28 : 28)
      : harmony === 'triadic' ? baseHue + 120 : baseHue;
  const primary = hslToHex(baseHue, sat, light);
  const secondary = harmony === 'monochrome'
    ? hslToHex(baseHue, sat, Math.min(0.75, light + 0.22))
    : hslToHex(hue2, sat, Math.min(0.6, light + 0.08));
  const background = hslToHex(baseHue, sat * 0.12, 0.97);
  const surface = hslToHex(baseHue, sat * 0.18, 0.93);
  // Ink: start dark, darken until body text passes WCAG AA (4.5:1).
  let ink = '#1D2330';
  let bodyRatio = contrastRatio(ink, background);
  let guard = 0;
  while (bodyRatio < 4.5 && guard < 6) {
    ink = mixHex(ink, '#000000', 0.25);
    bodyRatio = contrastRatio(ink, background);
    guard++;
  }
  let heading = primary;
  let headingRatio = contrastRatio(heading, background);
  guard = 0;
  while (headingRatio < 4.5 && guard < 6) {
    heading = mixHex(heading, '#000000', 0.25);
    headingRatio = contrastRatio(heading, background);
    guard++;
  }
  const muted = mixHex(ink, background, 0.45);
  const line = mixHex(primary, background, 0.82);
  // Charts never follow the design (Johna's rule, 2026-11-29): the
  // standard basic colours, whatever the design is.
  const chart = [...STANDARD_CHART_COLORS];
  const paletteName = `${resolvedTone[0].toUpperCase() + resolvedTone.slice(1)} ${harmony[0].toUpperCase() + harmony.slice(1)}`;

  // --- Typography: one of the 8 pairings, type scale by tone -----------
  const pairing = pick(FONT_PAIRINGS);
  const jitter = (base) => roundHalf(base + (rng() * 2 - 1) * 1);

  // --- Layout: 12-column grid, margins + spacing by tone ---------------
  const layout = {
    columns: 12,
    margin_mm: dir.marginMm,
    gutter_mm: dir.gutterMm,
    spacing: [4, 8, 12, 16, 24, 32],
    section_gap_mm: dir.sectionGapMm,
    header: dir.header,
    footer: dir.footer,
    header_height_mm: dir.header === 'band' ? 14 : 8,
  };

  // --- Cover: parameterized composition, seeded --------------------------
  const composition = pickWeighted(rng, dir.coverWeights);
  const darkCover = resolvedTone === 'minimal' ? false : rng() < (resolvedTone === 'bold' || resolvedTone === 'creative' ? 0.45 : 0.35);
  const coverBackground = darkCover ? hslToHex(baseHue, Math.min(0.8, sat + 0.1), 0.14) : background;
  const titleColor = darkCover ? '#FFFFFF' : heading;
  const titleBlock = pick(['top-left', 'center', 'bottom-left']);
  const cover = {
    composition,
    tone: darkCover ? 'dark' : 'light',
    background: coverBackground,
    title_color: titleColor,
    params: coverParams(rng, composition),
    title_block: titleBlock,
    fallback_cover_style: COVER_FALLBACK[composition][darkCover ? 'dark' : 'light'],
  };

  const spec = {
    engine: DESIGN_ENGINE_VERSION,
    id: `des-${String(seedNum % 100000).padStart(5, '0')}`,
    seed: seedNum,
    category,
    tone: resolvedTone,
    layout,
    typography: {
      pairing: pairing.id,
      pairing_label: pairing.label,
      display_font: pairing.display,
      body_font: pairing.body,
      typography: PAIRING_TYPOGRAPHY[pairing.id],
      display_size: jitter(dir.display),
      display_leading: round2(dir.display * 1.12),
      title_size: jitter(dir.title),
      heading_size: jitter(dir.heading),
      body_size: roundHalf(dir.body),
      caption_size: dir.caption,
      body_leading: dir.bodyLeading,
    },
    palette: {
      name: paletteName,
      base_hue: Math.round(((baseHue % 360) + 360) % 360),
      harmony,
      primary,
      secondary,
      accent: primary,
      background,
      surface,
      ink,
      heading,
      muted,
      line,
      chart,
      contrast: {
        body: { ratio: bodyRatio, pass: bodyRatio >= 4.5 },
        heading: { ratio: headingRatio, pass: headingRatio >= 4.5 },
      },
    },
    cover,
    components: { ...dir.components, chart_palette: 'standard' },
    rationale: '',
  };
  spec.rationale = buildRationale(spec, category);
  return spec;
}

function buildRationale(spec, category) {
  const label = CATEGORY_LABELS[category] || category;
  const t = spec.tone;
  const p = spec.palette;
  const ty = spec.typography;
  const toneWhy = {
    formal: 'formal aur readable — audit aur report ke liye sahi',
    modern: 'modern aur clean — business ke liye sahi',
    bold: 'bold aur numaya — attention chahiye is liye',
    elegant: 'elegant aur premium — company profile ke liye sahi',
    minimal: 'minimal aur saaf — content hi hero hai is liye',
    creative: 'creative aur rang bhara — social media ke liye sahi',
  }[t];
  return `${label} ke liye ${t} tone chuna — ${toneWhy}. ${p.name} palette (${p.harmony} harmony, base hue ${p.base_hue}°) ` +
    `aur ${ty.pairing_label} fonts: display ${ty.display_font}, body ${ty.body_font}. ` +
    `Cover ${spec.cover.composition} composition hai, title ${spec.cover.title_block} par, ` +
    `aur body text ka contrast ${p.contrast.body.ratio}:1 hai (WCAG AA pass).`;
}

/** Uniqueness key: cover composition + layout + typography + palette. */
export function designSpecKey(spec) {
  return JSON.stringify([
    spec.cover.composition, spec.cover.params,
    spec.layout.margin_mm, spec.layout.header, spec.layout.section_gap_mm,
    spec.typography.pairing, spec.palette.primary, spec.palette.harmony,
  ]);
}

/** Validate a design spec. Returns a list of error strings (empty = valid). */
export function validateDesignSpec(spec) {
  const errors = [];
  if (!spec || typeof spec !== 'object') return ['spec is not an object'];
  if (spec.engine !== DESIGN_ENGINE_VERSION) errors.push('engine version must be design-engine/1');
  if (!TONES.includes(spec.tone)) errors.push(`unknown tone ${spec.tone}`);
  if (!COVER_COMPOSITIONS.includes(spec.cover?.composition)) errors.push(`unknown cover composition ${spec.cover?.composition}`);
  if (!spec.cover?.params || typeof spec.cover.params !== 'object') errors.push('cover params missing');
  if (!FONT_PAIRINGS.some((p) => p.id === spec.typography?.pairing)) errors.push(`unknown font pairing ${spec.typography?.pairing}`);
  if (!spec.palette?.primary || !/^#[0-9A-F]{6}$/.test(spec.palette.primary)) errors.push('palette.primary must be a hex colour');
  if (!spec.palette?.contrast?.body?.pass) errors.push('body contrast must pass WCAG AA (4.5:1)');
  if (!spec.palette?.contrast?.heading?.pass) errors.push('heading contrast must pass WCAG AA (4.5:1)');
  if (!spec.rationale || spec.rationale.length < 20) errors.push('rationale is required');
  if (spec.layout?.columns !== 12) errors.push('layout must be a 12-column grid');
  return errors;
}
