// Node tests for Universal Import (frontend/src/lib/importData.js).
// Run:  node test-import.mjs        (from frontend/)
// Not part of the Vite bundle. Exit code 0 = all pass.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as XLSX from 'xlsx';
import {
  parseRowsText, parseXlsxBuffer, parseJsonData, jsonToPatch,
  parseSheetsUrl, isSheetsUrl, fetchSheetsCsv, parseTextImport,
  looksTabular, detectImportKind, rowsToInvoicePatch, describeRows,
  MAX_IMPORT_BYTES,
} from './src/lib/importData.js';
import { parseAiChat, detectChartTypes, REPORT_TYPES, REPORT_METHODS, CHART_TYPES } from './src/lib/aiChat.js';
import { PRESETS } from './src/data/presets.js';

let pass = 0, fail = 0;
const results = [];
function check(name, fn) {
  try { fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}
async function checkAsync(name, fn) {
  try { await fn(); pass++; results.push(`ok   ${name}`); }
  catch (e) { fail++; results.push(`FAIL ${name} — ${e.message}`); }
}

// 1. CSV
check('CSV: header + 3 rows parsed', () => {
  const rows = parseRowsText('Month,Sales\nJanuary,1200\nFebruary,1540\nMarch,1810');
  assert.equal(rows.length, 4);
  assert.deepEqual(rows[0], ['Month', 'Sales']);
  assert.equal(rows[2][1], '1540');
});
check('CSV: quoted fields with commas', () => {
  const rows = parseRowsText('Name,Note\n"Acme, Ltd","hello, world"');
  assert.equal(rows[1][0], 'Acme, Ltd');
});
check('TSV: tab delimiter detected', () => {
  const rows = parseRowsText('Month\tSales\nJanuary\t1200');
  assert.deepEqual(rows[0], ['Month', 'Sales']);
});
check('CSV: empty text returns no rows', () => {
  assert.deepEqual(parseRowsText('   '), []);
});

// 2. Excel — build a small .xlsx in the test, then parse it back
check('XLSX: write + parse round-trip', () => {
  const ws = XLSX.utils.aoa_to_sheet([['Month', 'Sales', 'Orders'], ['January', 1200, 34], ['February', 1540, 41], ['March', 1810, 52]]);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, 'Sales');
  const buf = XLSX.write(wb, { type: 'array', bookType: 'xlsx' });
  const out = parseXlsxBuffer(buf);
  assert.equal(out.sheet, 'Sales');
  assert.deepEqual(out.columns, ['Month', 'Sales', 'Orders']);
  assert.equal(out.rows.length, 4);
  assert.equal(out.rows[1][1], '1200');
});
check('XLSX: empty buffer throws a clear error', () => {
  assert.throws(() => parseXlsxBuffer(new Uint8Array(0).buffer), /empty/i);
});
check('XLSX: garbage buffer throws a clear error', () => {
  assert.throws(() => parseXlsxBuffer(new TextEncoder().encode('not an excel file at all, just text,,,,,,,,').buffer), /Excel/i);
});

// 3. JSON
check('JSON: array of objects → rows', () => {
  const r = parseJsonData(JSON.stringify([{ Month: 'January', Sales: 1200 }, { Month: 'February', Sales: 1540 }]));
  assert.equal(r.kind, 'rows');
  assert.deepEqual(r.columns, ['Month', 'Sales']);
  assert.equal(r.rows.length, 3);
});
check('JSON: object with document fields → patch', () => {
  const r = parseJsonData(JSON.stringify({ title: 'Sales Report', company_name: 'Acme Studio', client_name: 'Sara', sections: [{ heading: 'About Us', body: 'We sell things.' }] }));
  assert.equal(r.kind, 'patch');
  assert.equal(r.patch.title, 'Sales Report');
  assert.equal(r.patch.company_name, 'Acme Studio');
  assert.equal(r.patch.sections[0].heading, 'About Us');
});
check('JSON: bare section names get bodies', () => {
  const p = jsonToPatch({ title: 'X', sections: ['About Us', 'Services'] });
  assert.equal(p.sections.length, 2);
  assert.ok(p.sections[0].body.length > 10);
});
check('JSON: invoice items mapped', () => {
  const p = jsonToPatch({ items: [{ description: 'Design', quantity: 2, unit_price: 500 }] });
  assert.equal(p.invoice.items[0].description, 'Design');
  assert.equal(p.invoice.items[0].unit_price, '500');
});
check('JSON: .paperform.json detected as a project file', () => {
  const r = parseJsonData(JSON.stringify({ app: 'paperform-document-studio', category: 'proposal', title: 'T', sections: [{ heading: 'A', body: 'b' }] }));
  assert.equal(r.kind, 'paperform');
});
check('JSON: bad JSON throws a clear error', () => {
  assert.throws(() => parseJsonData('{not json'), /JSON/i);
});
check('JSON: empty array throws', () => {
  assert.throws(() => parseJsonData('[]'), /empty/i);
});
check('JSON: object with neither rows nor fields throws', () => {
  assert.throws(() => parseJsonData(JSON.stringify({ foo: 1 })), /rows or document fields/i);
});

// 4. Google Sheets URL
check('Sheets: edit link → export CSV URL', () => {
  const p = parseSheetsUrl('https://docs.google.com/spreadsheets/d/abc123XYZ/edit#gid=0');
  assert.equal(p.id, 'abc123XYZ');
  assert.equal(p.gid, '0');
  assert.equal(p.csvUrl, 'https://docs.google.com/spreadsheets/d/abc123XYZ/export?format=csv&gid=0');
});
check('Sheets: non-Sheets link returns null', () => {
  assert.equal(parseSheetsUrl('https://example.com/not-a-sheet'), null);
  assert.equal(isSheetsUrl('https://example.com/x'), false);
});
await checkAsync('Sheets: fake fetch success → rows', async () => {
  const fake = async () => ({ ok: true, text: async () => 'Month,Sales\nJanuary,1200\nFebruary,1540' });
  const r = await fetchSheetsCsv('https://docs.google.com/spreadsheets/d/abc123/edit#gid=0', fake);
  assert.equal(r.rows.length, 3);
  assert.equal(r.source, 'google-sheets');
});
await checkAsync('Sheets: 404 → publish-to-web error', async () => {
  const fake = async () => ({ ok: false, status: 404 });
  await assert.rejects(() => fetchSheetsCsv('https://docs.google.com/spreadsheets/d/abc123/edit', fake), /Publish to web/i);
});
await checkAsync('Sheets: bad link → clear error', async () => {
  await assert.rejects(() => fetchSheetsCsv('https://example.com/x', async () => ({})), /not a Google Sheets link/i);
});

// 5. Plain text via the AI chat parser
check('Text: company profile sentence → patch', () => {
  const r = parseTextImport('Company profile for Acme Studio, Lahore, sections: About Us, Services, Contact');
  assert.equal(r.kind, 'patch');
  assert.equal(r.patch.company_name, 'Acme Studio');
  assert.deepEqual(r.patch.sections.map((s) => s.heading), ['About Us', 'Services', 'Contact']);
});
check('Text: tabular paste → rows, not a patch', () => {
  const r = parseTextImport('Month,Sales\nJanuary,1200\nFebruary,1540\nMarch,1810');
  assert.equal(r.kind, 'rows');
  assert.equal(r.rows.length, 4);
});
check('Text: gibberish throws a clear error', () => {
  assert.throws(() => parseTextImport('asdf qwer zxcv'), /Could not understand/i);
});
check('Text: looksTabular needs real columns', () => {
  assert.equal(looksTabular('Just one sentence here.'), false);
  assert.equal(looksTabular('a,b\nc,d\ne,f'), true);
});

// 6. Detection + mapping helpers
check('Detect: filename drives the kind', () => {
  assert.equal(detectImportKind({ filename: 'sales.xlsx' }), 'excel');
  assert.equal(detectImportKind({ filename: 'data.json' }), 'json');
  assert.equal(detectImportKind({ filename: 'data.tsv' }), 'tsv');
  assert.equal(detectImportKind({ text: 'https://docs.google.com/spreadsheets/d/abc/edit' }), 'sheets');
  assert.equal(detectImportKind({ text: '[{"a":1}]' }), 'json');
});
check('Rows → invoice patch', () => {
  const p = rowsToInvoicePatch([['Description', 'Qty', 'Price'], ['Design', '2', '500'], ['Hosting', '1', '200']]);
  assert.equal(p.invoice.items.length, 2);
  assert.equal(p.invoice.items[0].description, 'Design');
  assert.equal(p.invoice.items[0].unit_price, '500');
});
check('describeRows: columns + row count + preview', () => {
  const d = describeRows([['A', 'B'], ['1', '2'], ['3', '4']]);
  assert.deepEqual(d.columns, ['A', 'B']);
  assert.equal(d.rowCount, 2);
  assert.equal(d.preview.length, 3);
});
check('Limits: 5 MB cap is defined', () => {
  assert.equal(MAX_IMPORT_BYTES, 5 * 1024 * 1024);
});
check('aiChat still parses an invoice (no regression)', () => {
  const r = parseAiChat({ message: 'Make an invoice for Acme, bill to Sara, items: Design 2 x $500, Hosting 1 x $200' });
  assert.equal(r.patch.company_name, 'Acme');
  assert.equal(r.patch.invoice.items.length, 2);
});

check('Business-report JSON: report_text + daily/monthly/stores/products/employees/feedback/inventory', () => {
  const report = {
    report_text: 'ANNUAL BUSINESS PERFORMANCE REPORT 2026\nCompany: Nova Traders Pvt Ltd\nPrepared by: Finance and Analytics Department\nReport Date: 27 November 2026\n\n1. INTRODUCTION\nNova Traders runs 23 stores.\n\n2. CONCLUSION\nA profitable year.',
    daily_sales: [
      { Date: '2026-01-01', Day: 'Thursday', Total_Sales_PKR: 100, Total_Expenses_PKR: 60, Net_Profit_PKR: 40, Customers: 10, Orders: 12, Online_Sales_PKR: 0 },
      { Date: '2026-01-02', Day: 'Friday', Total_Sales_PKR: 200, Total_Expenses_PKR: 120, Net_Profit_PKR: 80, Customers: 20, Orders: 22, Online_Sales_PKR: 0 },
    ],
    monthly: [{ Month: 'January', Sales_PKR: 300, Expenses_PKR: 180, Profit_PKR: 120, 'Margin_%': 40 }],
    stores: [{ Store_ID: 'LHR-01', City: 'Lahore', Annual_Revenue_PKR: 300, Rating_5: 4.5 }],
    products: [{ Product_Name: 'TV', Category: 'Electronics', Revenue_PKR: 100000, Gross_Profit_PKR: 20000, Units_Sold: 5, Stock_Status: 'In Stock' }],
    employees: [{ Name: 'Ali', Department: 'Sales', 'Attendance_%': 95, Performance_Score: 90, Monthly_Salary_PKR: 50000 }],
    feedback: [{ Overall_Rating: 5, Product_Rating: 5, Staff_Rating: 4, Channel: 'SMS' }],
    inventory: [{ Type: 'Purchase', Total_Value_PKR: 1000 }],
  };
  const r = parseJsonData(JSON.stringify(report));
  assert.equal(r.kind, 'patch');
  assert.equal(r.source, 'json-report');
  assert.equal(r.patch.title, 'ANNUAL BUSINESS PERFORMANCE REPORT 2026');
  assert.equal(r.patch.company_name, 'Nova Traders Pvt Ltd');
  assert.ok(r.patch.sections.some((s) => s.heading === 'INTRODUCTION'));
  const kf = r.patch.sections.find((s) => s.heading === 'Key Figures');
  assert.ok(kf.body.includes('PKR 300') && kf.body.includes('PKR 120'));
  const ms = r.patch.sections.find((s) => s.heading === 'Monthly Sales Summary');
  assert.ok(ms.body.includes('| January | 300 |') && ms.body.includes('::: bar'));
  const ev = r.patch.sections.find((s) => s.heading === 'Sources & Evidence');
  assert.ok(ev.body.includes('100,000') && ev.body.includes('333'));
});

// 7. Modern report types — website audit (internal/external/both),
// social media report, business proposal, general audit (EN + Roman Urdu)
const AUDIT_SECTIONS = ['Executive Summary', 'Scope & Method', 'Performance', 'SEO', 'Security', 'Accessibility', 'Mobile & UX', 'Content & Structure', 'Findings', 'Priority Action Plan', 'Conclusion'];
check('Website audit internal (EN): type, scope, sections, method', () => {
  const r = parseAiChat({ message: 'Website technical audit for Acme Studio, Lahore, internal audit' });
  assert.equal(r.patch.category, 'seo');
  assert.equal(r.patch.report_type, 'website_audit');
  assert.equal(r.patch.audit_scope, 'internal');
  assert.equal(r.patch.title, 'Website Technical Audit — Acme Studio');
  assert.deepEqual(r.patch.sections.map((s) => s.heading), AUDIT_SECTIONS);
  assert.ok(r.appliedSummary.some((s) => s === 'Method: Scope & Method → Performance → SEO → Security → Accessibility → Findings → Action Plan'));
  assert.ok(r.appliedSummary.some((s) => s === 'Audit scope: internal'));
});
check('Website audit external (EN): scope external', () => {
  const r = parseAiChat({ message: 'External website audit for Acme Studio' });
  assert.equal(r.patch.report_type, 'website_audit');
  assert.equal(r.patch.audit_scope, 'external');
  assert.ok(r.patch.sections.some((s) => s.heading === 'Findings'));
});
check('Website audit both (Roman Urdu): andar se aur bahar se', () => {
  const r = parseAiChat({ message: 'Website ka technical audit banao, Acme Studio ke liye, andar se aur bahar se' });
  assert.equal(r.patch.report_type, 'website_audit');
  assert.equal(r.patch.audit_scope, 'both');
  assert.equal(r.patch.company_name, 'Acme Studio');
  assert.deepEqual(r.patch.sections.map((s) => s.heading), AUDIT_SECTIONS);
});
check('Social media report (EN): type, sections, platform table', () => {
  const r = parseAiChat({ message: 'Social media report for Acme Studio, Lahore' });
  assert.equal(r.patch.category, 'social_media');
  assert.equal(r.patch.report_type, 'social_media_report');
  assert.equal(r.patch.title, 'Social Media Report — Acme Studio');
  assert.deepEqual(r.patch.sections.map((s) => s.heading), ['Executive Summary', 'Platforms Overview', 'Audience & Growth', 'Content Performance', 'Engagement Analysis', 'Competitor Snapshot', 'Findings & Recommendations']);
  const platforms = r.patch.sections.find((s) => s.heading === 'Platforms Overview');
  assert.ok(platforms.body.includes('| Instagram | 12,400 | 4.8% | +18% |'));
  assert.ok(platforms.body.includes('| TikTok | 21,300 | 7.2% | +41% |'));
});
check('Social media report (Roman Urdu)', () => {
  const r = parseAiChat({ message: 'Social media report banao Acme Studio ke liye' });
  assert.equal(r.patch.report_type, 'social_media_report');
  assert.equal(r.patch.company_name, 'Acme Studio');
});
check('Business proposal (EN): type, sections, company + client', () => {
  const r = parseAiChat({ message: 'Business proposal banao, company XYZ, client ABC, investment $24,500' });
  assert.equal(r.patch.category, 'proposal');
  assert.equal(r.patch.report_type, 'business_proposal');
  assert.equal(r.patch.company_name, 'XYZ');
  assert.equal(r.patch.client_name, 'ABC');
  assert.deepEqual(r.patch.sections.map((s) => s.heading), ['Executive Summary', 'About Us', 'Problem / Opportunity', 'Proposed Solution', 'Scope of Work', 'Timeline', 'Investment / Pricing', 'Why Us', 'Terms', 'Next Steps']);
  assert.ok(r.appliedSummary.some((s) => s === 'Method: Problem → Solution → Scope → Timeline → Investment → Next Steps'));
});
check('General audit report (EN + Roman Urdu)', () => {
  const en = parseAiChat({ message: 'Audit report for Acme Studio — scope, findings and action plan' });
  assert.equal(en.patch.category, 'report');
  assert.equal(en.patch.report_type, 'audit_report');
  assert.deepEqual(en.patch.sections.map((s) => s.heading), ['Executive Summary', 'Scope', 'Methodology', 'Findings', 'Risk Rating', 'Recommendations', 'Action Plan']);
  const ur = parseAiChat({ message: 'Audit report banao Acme Studio ke liye' });
  assert.equal(ur.patch.report_type, 'audit_report');
  assert.equal(ur.patch.company_name, 'Acme Studio');
});
check('Report writing method: Annual/Business Report preset follows Executive Summary → Performance → Financials → Challenges → Outlook', () => {
  assert.deepEqual(PRESETS.report.sections.map((s) => s.heading), ['Executive Summary', 'Performance', 'Financials', 'Challenges', 'Outlook']);
  assert.deepEqual(REPORT_METHODS.report.steps, ['Executive Summary', 'Performance', 'Financials', 'Challenges', 'Outlook']);
  const r = parseAiChat({ message: 'Poora PDF banao — business report for Acme' });
  assert.ok(r.appliedSummary.some((s) => s === 'Method: Executive Summary → Performance → Financials → Challenges → Outlook'));
  assert.ok(PRESETS.report.sections.find((s) => s.heading === 'Financials').body.includes('::: waterfall'));
  assert.ok(PRESETS.report.sections.find((s) => s.heading === 'Outlook').body.includes('Renegotiate'));
});

// 8. Chart types from Johna's images — the chatbot picks them by name
check('Charts: bar + pie picked from plain language', () => {
  const r = parseAiChat({ message: 'Add a bar chart and a pie chart to the business report for Acme' });
  assert.deepEqual(r.patch.chart_types, ['bar', 'pie']);
  assert.ok(r.appliedSummary.some((s) => s === 'Charts: Bar Chart, Pie Chart'));
  assert.deepEqual(detectChartTypes('add a bar chart and a pie chart'), ['bar', 'pie']);
});
check('Charts: sunburst + gauge (Roman Urdu)', () => {
  const r = parseAiChat({ message: 'Sunburst chart aur gauge chart banao' });
  assert.deepEqual(r.patch.chart_types, ['gauge', 'sunburst']);
});
check('Charts: stacked bar matches stackedbar, not bar; donut progress → ring; table chart → heatmap', () => {
  assert.deepEqual(detectChartTypes('add a stacked bar chart'), ['stackedbar']);
  assert.deepEqual(detectChartTypes('add a donut progress chart'), ['ring']);
  assert.deepEqual(detectChartTypes('add a table chart'), ['heatmap']);
  assert.deepEqual(detectChartTypes('add a stacked column chart'), ['stacked']);
  assert.deepEqual(detectChartTypes('100% stacked column chart'), ['percent']);
  assert.equal(CHART_TYPES.length, 30);
});

// 9. Modern design dataset — generated from the tool's own 158 covers
// and Johna's 10 named palettes (see backend/resources/data/
// generate-modern-dataset.py). 158 × 10 × 4 = 6,320 records.
check('Modern dataset: 6,320 records = 158 covers × 10 palettes × 4 typographies', () => {
  const file = new URL('../backend/resources/data/templates-modern-5800.jsonl', import.meta.url);
  const lines = readFileSync(file, 'utf8').trim().split('\n');
  assert.equal(lines.length, 6320);
  const recs = lines.map((l) => JSON.parse(l));
  assert.equal(new Set(recs.map((r) => r.cover_style)).size, 158);
  assert.equal(new Set(recs.map((r) => r.palette)).size, 10);
  assert.equal(new Set(recs.map((r) => r.typography)).size, 4);
  assert.equal(new Set(recs.map((r) => r.id)).size, 6320);
  assert.equal(new Set(recs.map((r) => r.name)).size, 6320);
  assert.equal(recs[0].name, 'Swoosh curves light 1 · Corporate Blue · Modern Sans');
  assert.equal(recs[0].id, 'mod-0001');
  assert.equal(recs[6319].id, 'mod-6320');
  assert.equal(recs[6319].name, 'Corner bracket dark 1 · Creative Gradient · Geometric');
  const validTemplates = ['atelier', 'northstar', 'monograph', 'signal', 'gridline', 'canvas'];
  const validTypos = ['Modern Sans', 'Classic Serif', 'Editorial Serif', 'Geometric'];
  const validCats = ['company', 'proposal', 'seo', 'social_media', 'marketing', 'development', 'report', 'invoice'];
  for (const r of recs) {
    assert.ok(r.name && typeof r.name === 'string', 'name required');
    assert.ok(validCats.includes(r.category), `bad category ${r.category}`);
    assert.ok(validTemplates.includes(r.template_id), `bad template ${r.template_id}`);
    assert.ok(/^[a-z]+-(light|dark)-[123]$/.test(r.cover_style), `bad cover ${r.cover_style}`);
    assert.ok(/^#[0-9A-Fa-f]{6}$/.test(r.accent), `bad accent ${r.accent}`);
    assert.ok(validTypos.includes(r.typography), `bad typography ${r.typography}`);
    assert.equal(r.design_tokens.palette_set, 'modern');
    assert.deepEqual(r.design_tokens.source_images, ['Professional_PDF_Design_Library.jpg', 'Professional_PDF_Design_Showcase.jpg', '100_Modern_PDF_Cover_Templates_Grid.png']);
  }
  // Same count as the generated variants: 158 × 10 × 4 = 6,320.
  assert.equal(158 * 10 * 4, 6320);
});

// 10. Design Engine — the chatbot designs instead of picking a template
import {
  designDocument, designSpecKey, validateDesignSpec, detectTone, detectDesignRequest,
  FONT_PAIRINGS, TONES, COVER_COMPOSITIONS,
} from './src/lib/designEngine.js';

check('Engine: tone detection EN + Roman Urdu + default by category', () => {
  assert.equal(detectTone('make it formal and official', 'proposal'), 'formal');
  assert.equal(detectTone('rasmi design chahiye', 'proposal'), 'formal');
  assert.equal(detectTone('modern and fresh look', 'proposal'), 'modern');
  assert.equal(detectTone('jadeed design banao', 'proposal'), 'modern');
  assert.equal(detectTone('bold and striking', 'proposal'), 'bold');
  assert.equal(detectTone('zabardast design', 'proposal'), 'bold');
  assert.equal(detectTone('elegant premium luxury', 'proposal'), 'elegant');
  assert.equal(detectTone('shandar design', 'proposal'), 'elegant');
  assert.equal(detectTone('simple minimal clean', 'proposal'), 'minimal');
  assert.equal(detectTone('saaf sada design', 'proposal'), 'minimal');
  assert.equal(detectTone('creative and colourful', 'proposal'), 'creative');
  assert.equal(detectTone('rang bhara design', 'proposal'), 'creative');
  assert.equal(detectTone('no tone words here', 'website_audit'), 'formal');
  assert.equal(detectTone('no tone words here', 'social_media_report'), 'creative');
  assert.equal(detectTone('no tone words here', 'company'), 'elegant');
});
check('Engine: design request detection (EN + Roman Urdu)', () => {
  assert.equal(detectDesignRequest('khud design karo'), true);
  assert.equal(detectDesignRequest('design it yourself'), true);
  assert.equal(detectDesignRequest('Claude jaisa design banao'), true);
  assert.equal(detectDesignRequest('design kar ke do'), true);
  assert.equal(detectDesignRequest('use the northstar template'), false);
  assert.equal(detectDesignRequest('make a proposal'), false);
});
check('Engine: same seed -> identical spec; different seed -> different design', () => {
  const a = designDocument({ category: 'website_audit', tone: 'formal', company: 'Acme Studio', title: 'Website Technical Audit — Acme Studio' });
  const b = designDocument({ category: 'website_audit', tone: 'formal', company: 'Acme Studio', title: 'Website Technical Audit — Acme Studio' });
  const c = designDocument({ category: 'website_audit', tone: 'formal', company: 'Acme Studio', title: 'Website Technical Audit — Acme Studio', seed: 'other-seed' });
  assert.deepEqual(a, b);
  assert.notEqual(designSpecKey(a), designSpecKey(c));
  assert.equal(validateDesignSpec(a).length, 0);
  assert.ok(a.rationale.length > 50 && a.rationale.includes('formal'));
  assert.equal(a.layout.columns, 12);
});
check('Engine: 16 font pairings, all Google Fonts families, all valid', () => {
  assert.equal(FONT_PAIRINGS.length, 16);
  assert.equal(new Set(FONT_PAIRINGS.map((p) => p.id)).size, 16);
  const families = new Set(FONT_PAIRINGS.flatMap((p) => [p.display, p.body]));
  for (const f of ['Roboto', 'Inter', 'Montserrat', 'Poppins', 'Lato', 'Open Sans', 'Vollkorn', 'Ubuntu']) {
    assert.ok(families.has(f), `missing Google Fonts family ${f}`);
  }
  assert.ok(FONT_PAIRINGS.some((p) => p.id === 'vollkorn-ubuntu'), 'basic-report pairing Vollkorn/Ubuntu present');
});
check('Engine: palette contrast passes WCAG AA for 200 seeds', () => {
  for (let i = 0; i < 200; i++) {
    const s = designDocument({ category: 'report', tone: TONES[i % TONES.length], seed: `contrast-${i}` });
    assert.ok(s.palette.contrast.body.pass, `body contrast failed seed ${i}: ${s.palette.contrast.body.ratio}`);
    assert.ok(s.palette.contrast.heading.pass, `heading contrast failed seed ${i}`);
    assert.ok(s.palette.contrast.body.ratio >= 4.5);
  }
});
check('Engine: cover variety — all 7 compositions and all 6 tones across 300 seeds', () => {
  const comps = new Set(), tones = new Set(), pairings = new Set();
  for (let i = 0; i < 300; i++) {
    const s = designDocument({ category: 'proposal', tone: TONES[i % TONES.length], seed: `variety-${i}` });
    comps.add(s.cover.composition);
    tones.add(s.tone);
    pairings.add(s.typography.pairing);
  }
  assert.deepEqual([...comps].sort(), [...COVER_COMPOSITIONS].sort());
  assert.deepEqual([...tones].sort(), [...TONES].sort());
  assert.ok(pairings.size >= 12, `expected >=12 pairings, got ${pairings.size}`);
});
check('Engine: validateDesignSpec rejects a broken spec', () => {
  const good = designDocument({ category: 'proposal', seed: 'ok' });
  assert.deepEqual(validateDesignSpec(good), []);
  const bad = { ...good, palette: { ...good.palette, contrast: { body: { ratio: 2.1, pass: false }, heading: { ratio: 3, pass: false } } } };
  assert.ok(validateDesignSpec(bad).some((e) => /contrast/.test(e)));
  assert.ok(validateDesignSpec({ ...good, tone: 'nope' }).some((e) => /tone/.test(e)));
});
check('Chatbot: full build with "khud design karo" composes a design + rationale', () => {
  const r = parseAiChat({ message: 'Poora PDF banao — website audit for Acme Studio, khud design karo, modern tone' });
  assert.ok(r.patch.design, 'patch.design missing');
  assert.equal(r.patch.design.tone, 'modern');
  assert.equal(r.patch.design_tokens, r.patch.design);
  assert.ok(r.patch.design.rationale.includes('modern'));
  assert.equal(r.patch.accent, r.patch.design.palette.primary);
  assert.ok(r.appliedSummary.some((s) => s.startsWith('Design: modern tone')));
  assert.ok(r.appliedSummary.some((s) => s.startsWith('Design rationale:')));
});
check('Chatbot: "design it yourself" without full build still composes a design', () => {
  const r = parseAiChat({ message: 'Design it yourself — social media report for Acme Studio, creative' });
  assert.ok(r.patch.design, 'patch.design missing');
  assert.equal(r.patch.design.tone, 'creative');
  assert.equal(r.patch.design.cover.composition && typeof r.patch.design.cover.composition, 'string');
});
check('Chatbot: a named template wins — no engine design override', () => {
  const r = parseAiChat({ message: 'Poora PDF banao — proposal for Acme, template northstar' });
  assert.equal(r.patch.template_id, 'northstar');
  assert.equal(r.patch.design, undefined);
});

// 11. Charts: standard basic colours, whatever the design is (Johna, 2026-11-29)
import { STANDARD_CHART_COLORS, CHART_PALETTES } from './src/data/catalog.js';

check('Charts: STANDARD_CHART_COLORS is the 8 standard basic colours, in order', () => {
  assert.deepEqual(STANDARD_CHART_COLORS, [
    '#2563EB', // blue
    '#16A34A', // green
    '#EAB308', // yellow
    '#EA580C', // orange
    '#DC2626', // red
    '#7C3AED', // purple
    '#0D9488', // teal
    '#DB2777', // pink
  ]);
});
check('Charts: only one chart palette is offered — Standard basic colours', () => {
  assert.deepEqual(CHART_PALETTES, [
    { id: 'standard', name: 'Standard basic colours', colors: STANDARD_CHART_COLORS },
  ]);
});
check('Charts: engine designs carry standard chart colours, never the design palette', () => {
  // Every tone, many seeds: the composed palette may be anything, but
  // palette.chart is always the standard basic colours.
  for (let i = 0; i < 60; i++) {
    const s = designDocument({ category: 'proposal', tone: TONES[i % TONES.length], seed: `stdchart-${i}` });
    assert.deepEqual(s.palette.chart, STANDARD_CHART_COLORS, `seed ${i} tone ${s.tone}`);
    assert.equal(s.components.chart_palette, 'standard');
  }
});
check('Charts: a Luxury Gold design and a Minimal Gray design still chart in blue/green/yellow', () => {
  // Gold (#D97706, Luxury Gold) and grey (#6B7280, Minimal Gray) accents:
  // the accents steer the design palette, but the charts must not follow.
  const gold = designDocument({ category: 'report', tone: 'elegant', accent: '#D97706', seed: 'gold' });
  const grey = designDocument({ category: 'report', tone: 'minimal', accent: '#6B7280', seed: 'grey' });
  // The engine takes the hue from the accent, so the gold design is gold
  // and the grey design is a grey-blue — the two designs genuinely differ.
  assert.equal(gold.palette.primary, '#D97706');
  assert.notEqual(grey.palette.primary, gold.palette.primary);
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(grey.palette.primary.slice(i, i + 2), 16));
  assert.ok(b > r, `grey design primary should be blue-grey, got ${grey.palette.primary}`);
  // …but both chart in the standard basic colours.
  assert.deepEqual(gold.palette.chart, STANDARD_CHART_COLORS);
  assert.deepEqual(grey.palette.chart, STANDARD_CHART_COLORS);
  assert.equal(gold.palette.chart[0], '#2563EB');
  assert.equal(gold.palette.chart[1], '#16A34A');
  assert.equal(gold.palette.chart[2], '#EAB308');
  assert.equal(gold.components.chart_palette, 'standard');
  assert.equal(grey.components.chart_palette, 'standard');
});
check('Charts: chatbot full build composes a design whose charts are standard colours', () => {
  const r = parseAiChat({ message: 'Poora PDF banao — website audit for Acme Studio, khud design karo, modern tone' });
  assert.ok(r.patch.design, 'patch.design missing');
  assert.deepEqual(r.patch.design.palette.chart, STANDARD_CHART_COLORS);
  assert.equal(r.patch.design.components.chart_palette, 'standard');
});

// 12. Datasets — 10,000 engine designs + 15 source designs
check('Dataset: designs-generated-10000.jsonl — 10,000 records, unique design tuples', () => {
  const file = new URL('../backend/resources/data/designs-generated-10000.jsonl', import.meta.url);
  const lines = readFileSync(file, 'utf8').trim().split('\n');
  assert.equal(lines.length, 10000);
  const keys = new Set(), ids = new Set(), names = new Set(), comps = new Set(), tones = new Set();
  let badContrast = 0;
  for (const l of lines) {
    const r = JSON.parse(l);
    assert.equal(validateDesignSpec(r.design_tokens).length, 0, `invalid spec ${r.id}`);
    assert.equal(r.provenance.source, 'generated');
    assert.equal(r.provenance.generator, 'design-engine/1');
    keys.add(designSpecKey(r.design_tokens));
    ids.add(r.id); names.add(r.name);
    comps.add(r.design_tokens.cover.composition);
    tones.add(r.design_tokens.tone);
    if (!r.design_tokens.palette.contrast.body.pass) badContrast++;
  }
  assert.equal(keys.size, 10000, 'design tuples must all be unique');
  assert.equal(ids.size, 10000);
  assert.equal(names.size, 10000);
  assert.equal(badContrast, 0);
  assert.deepEqual([...comps].sort(), [...COVER_COMPOSITIONS].sort());
  assert.deepEqual([...tones].sort(), [...TONES].sort());
});
check('Dataset: designs-source-collected.jsonl — 15 real designs with provenance', () => {
  const file = new URL('../backend/resources/data/designs-source-collected.jsonl', import.meta.url);
  const lines = readFileSync(file, 'utf8').trim().split('\n');
  assert.equal(lines.length, 15);
  const validCats = ['company', 'proposal', 'seo', 'social_media', 'marketing', 'development', 'report', 'invoice'];
  const validTemplates = ['atelier', 'northstar', 'monograph', 'signal', 'gridline', 'canvas'];
  const validTypos = ['Modern Sans', 'Classic Serif', 'Editorial Serif', 'Geometric'];
  const layouts = new Set();
  const sources = new Set();
  for (const l of lines) {
    const r = JSON.parse(l);
    assert.ok(validCats.includes(r.category), `bad category ${r.category}`);
    assert.ok(validTemplates.includes(r.template_id), `bad template ${r.template_id}`);
    assert.ok(/^[a-z]+-(light|dark)-[123]$/.test(r.cover_style), `bad cover ${r.cover_style}`);
    assert.ok(/^#[0-9A-F]{6}$/.test(r.accent), `bad accent ${r.accent}`);
    assert.ok(validTypos.includes(r.typography), `bad typography ${r.typography}`);
    assert.ok(r.provenance?.source && r.provenance?.license, 'provenance source + license required');
    assert.ok(!['canva', 'figma'].includes(r.provenance.source), 'proprietary source excluded');
    sources.add(`${r.provenance.source} (${r.provenance.license})`);
    if (r.provenance.source === 'coververse') layouts.add(r.design_tokens.source_template.layout);
  }
  assert.equal(layouts.size, 10, 'CoverVerse contributes its 10 layouts, not 500');
  assert.ok(sources.has('coververse (MIT)'));
  assert.ok(sources.has('eisvogel (BSD 3-Clause)'));
  assert.ok(sources.has('typst-universe (MIT)'));
  // Combined honest total: 15 source + 10,000 engine = 10,015.
  assert.equal(lines.length + 10000, 10015);
});

console.log(results.join('\n'));
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
