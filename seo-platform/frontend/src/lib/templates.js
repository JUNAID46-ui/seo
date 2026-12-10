// Template variants (frontend mirror of backend App\Support\TemplateVariants).
// Same deterministic formula, so the panel works even if /api/templates is
// unreachable: 158 covers × 10 signature palettes × 4 typography options
// = 6,320 generated variants. These are generated combinations of the
// shipped designs — not 5,800 individually designed templates.
export const VARIANT_FORMULA = '158 covers × 10 signature palettes × 4 typography options = 6,320 variants';

const titleCase = (s) => s.replace(/(^|[- ])\w/g, (c) => c.toUpperCase());

export function buildVariants({ coverIds = [], palettes = {}, typographies = [], templates = [] } = {}) {
  const paletteEntries = Object.entries(palettes);
  const out = [];
  let index = 0;
  for (const coverId of coverIds) {
    const [family, tone] = coverId.split('-');
    const coverName = `${titleCase(family || coverId)} ${tone === 'dark' ? 'dark' : 'light'}`;
    for (const [paletteId, palette] of paletteEntries) {
      const paletteName = Array.isArray(palette) ? palette[0] : paletteId;
      const colors = Array.isArray(palette) ? palette[1] : [];
      for (const typography of typographies) {
        const templateId = templates.length ? templates[index % templates.length] : 'atelier';
        out.push({
          id: `tpl-${String(index + 1).padStart(4, '0')}`,
          name: `${coverName} · ${paletteName} · ${typography}`,
          cover_style: coverId, family, tone: tone || 'light',
          palette_id: paletteId, palette_name: paletteName,
          accent: (colors[2] || '#4568F5').toUpperCase(),
          secondary: (colors[3] || '#F5A524').toUpperCase(),
          typography, template_id: templateId, chart_palette: paletteId,
          source: 'generated',
        });
        index++;
      }
    }
  }
  return out;
}

export function searchVariants(variants, q) {
  const needle = (q || '').trim().toLowerCase();
  if (!needle) return variants;
  return variants.filter((v) => `${v.name} ${v.cover_style} ${v.palette_name} ${v.template_id} ${v.typography}`.toLowerCase().includes(needle));
}
