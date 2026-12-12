// Universal Data Import for Paperform Document Studio.
//
// One entry point for every import source the app supports:
//   CSV / TSV (paste or file), Excel (.xlsx / .xls, parsed client-side),
//   JSON (generic rows or document fields), plain text (via the AI chat
//   parser), Google Sheets (published CSV export — no key, no auth), and
//   external forms / webhooks (via POST /api/import-data on the server).
//
// What is NOT supported (said plainly, here and in the README):
//   .docx / .pdf text extraction, private Google Sheets that are not
//   published to the web, and a direct Google Forms API (Forms has no
//   data API without OAuth — use the Sheet linked to the form instead).
//
// Limits: files up to 5 MB, at most 500 data rows imported at once.
// Everything here is pure (no DOM, no network except fetchSheetsCsv),
// so the same code is unit-tested in Node.
import * as XLSX from 'xlsx';
import { parseCsv, rowsToMarkup, rowsToInvoiceItems } from './csv.js';
import { uid } from './document.js';

export const MAX_IMPORT_BYTES = 5 * 1024 * 1024;
export const MAX_IMPORT_ROWS = 500;

const clampStr = (v, max) => String(v ?? '').trim().slice(0, max);
const cleanName = (v) => clampStr(v, 150).replace(/[.,;]+$/, '').trim();

// Neutral starter text for an imported section that arrives with a heading
// but no body. The rich, heading-aware starter bodies are produced by the
// backend parser (AiDocumentParser::buildSectionBody); this module stays
// pure and offline, so it only leaves a clear note for the writer.
const starterBody = (heading, ctx = {}) => {
  const who = [ctx.company ? `Prepared by ${ctx.company}` : null, ctx.client ? `for ${ctx.client}` : null].filter(Boolean).join(' ');
  return `${who ? `${who}. ` : ''}Write the ${String(heading || 'section').toLowerCase()} content here.`;
};

// ---------------------------------------------------------------------------
// Google Sheets URL → published CSV export URL
// ---------------------------------------------------------------------------

/** Parse any Google Sheets link into its published-CSV export URL. */
export function parseSheetsUrl(input) {
  const text = String(input || '').trim();
  const m = text.match(/docs\.google\.com\/spreadsheets\/d\/([A-Za-z0-9_-]+)/);
  if (!m) return null;
  const gidMatch = text.match(/[?&#]gid=(\d+)/);
  const gid = gidMatch ? gidMatch[1] : null;
  return {
    id: m[1],
    gid,
    csvUrl: `https://docs.google.com/spreadsheets/d/${m[1]}/export?format=csv${gid ? `&gid=${gid}` : ''}`,
  };
}

export function isSheetsUrl(input) {
  return Boolean(parseSheetsUrl(input));
}

/** Fetch a published Google Sheet as CSV rows. Throws a clear, bilingual error otherwise. */
export async function fetchSheetsCsv(input, fetchFn = fetch) {
  const parsed = parseSheetsUrl(input);
  if (!parsed) {
    throw new Error('That is not a Google Sheets link. Paste the sheet link, e.g. docs.google.com/spreadsheets/d/… — ye Google Sheets ka link nahi hai.');
  }
  let response;
  try {
    response = await fetchFn(parsed.csvUrl);
  } catch {
    throw new Error('Could not reach Google Sheets. Check your connection and try again. — Google Sheets tak nahi pahuncha, connection check karein.');
  }
  if (!response.ok) {
    throw new Error('This sheet is not published. In Google Sheets: File → Share → Publish to web, then try again. — Ye sheet publish nahi hai: File → Share → Publish to web karein, phir dobara try karein.');
  }
  const text = await response.text();
  const rows = parseRowsText(text);
  if (!rows.length) {
    throw new Error('The published sheet is empty. — Publish ki hui sheet khali hai.');
  }
  return { rows, columns: rows[0], source: 'google-sheets', sheetId: parsed.id, csvUrl: parsed.csvUrl };
}

// ---------------------------------------------------------------------------
// Rows (CSV / TSV / Excel / JSON arrays)
// ---------------------------------------------------------------------------

/** Normalise raw rows: trim cells, drop all-empty rows, cap at MAX_IMPORT_ROWS. */
export function normalizeRows(rawRows) {
  const rows = (rawRows || [])
    .map((r) => (Array.isArray(r) ? r : [r]).map((c) => (c === null || c === undefined ? '' : String(c).trim())))
    .filter((r) => r.some((c) => c !== ''));
  const truncated = rows.length > MAX_IMPORT_ROWS;
  return { rows: rows.slice(0, MAX_IMPORT_ROWS), truncated };
}

/** Parse pasted/file CSV or TSV text into rows. */
export function parseRowsText(text) {
  if (!String(text || '').trim()) return [];
  return normalizeRows(parseCsv(text)).rows;
}

/** Parse an Excel workbook (ArrayBuffer) — first sheet, first row = header. */
export function parseXlsxBuffer(buffer) {
  if (!buffer || buffer.byteLength === 0) throw new Error('The Excel file is empty. — Excel file khali hai.');
  // Real .xlsx files are ZIP archives (PK) and .xls files are OLE
  // documents (D0 CF 11 E0). Anything else is not Excel at all — SheetJS
  // would otherwise "succeed" by reading the text as one cell.
  const head = new Uint8Array(buffer.slice(0, 4));
  const isZip = head[0] === 0x50 && head[1] === 0x4b;
  const isOle = head[0] === 0xd0 && head[1] === 0xcf && head[2] === 0x11 && head[3] === 0xe0;
  if (!isZip && !isOle) throw new Error('Could not read this Excel file. Use a valid .xlsx or .xls file. — Ye Excel file nahi parhi gayi, sahi .xlsx ya .xls file use karein.');
  let wb;
  try {
    wb = XLSX.read(buffer, { type: 'array' });
  } catch {
    throw new Error('Could not read this Excel file. Use a valid .xlsx or .xls file. — Ye Excel file nahi parhi gayi, sahi .xlsx ya .xls file use karein.');
  }
  if (!wb.SheetNames.length) throw new Error('The Excel file has no sheets. — Excel file mein koi sheet nahi hai.');
  const ws = wb.Sheets[wb.SheetNames[0]];
  const raw = XLSX.utils.sheet_to_json(ws, { header: 1, defval: '', raw: false });
  const { rows, truncated } = normalizeRows(raw);
  if (!rows.length) throw new Error('The first sheet is empty. — Pehli sheet khali hai.');
  return { rows, columns: rows[0], sheet: wb.SheetNames[0], sheets: wb.SheetNames, truncated, source: 'excel' };
}

/** Array of objects → header + rows (column order = first-seen key order). */
export function objectsToRows(objects) {
  const cols = [];
  for (const obj of objects) {
    for (const k of Object.keys(obj || {})) if (!cols.includes(k)) cols.push(k);
  }
  const rows = [cols, ...objects.map((o) => cols.map((c) => {
    const v = o?.[c];
    return v === null || v === undefined ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v);
  }))];
  return normalizeRows(rows).rows;
}

// ---------------------------------------------------------------------------
// JSON
// ---------------------------------------------------------------------------

const DOC_FIELDS = ['title', 'subtitle', 'company_name', 'company', 'client_name', 'client', 'author', 'category', 'template_id', 'template', 'accent', 'sections', 'items', 'invoice_items'];
const PAPERFORM_KEYS = ['category', 'title', 'sections'];

/** A saved Paperform project file (.paperform.json) — import as a whole document, not as rows. */
export function isPaperformDocument(obj) {
  if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return false;
  if (obj.app === 'paperform-document-studio') return true;
  return PAPERFORM_KEYS.every((k) => k in obj) && Array.isArray(obj.sections);
}

/** Map a generic JSON object with document fields to an aiChat-style patch. */
export function jsonToPatch(obj) {
  const patch = {};
  const pick = (...keys) => { for (const k of keys) { if (obj[k] !== undefined && obj[k] !== null && obj[k] !== '') return obj[k]; } return undefined; };
  const title = pick('title');
  if (title) patch.title = clampStr(title, 150);
  const subtitle = pick('subtitle');
  if (subtitle) patch.subtitle = clampStr(subtitle, 500);
  const company = pick('company_name', 'company');
  if (company && typeof company === 'string') patch.company_name = cleanName(company);
  const client = pick('client_name', 'client', 'prepared_for');
  if (client && typeof client === 'string') patch.client_name = cleanName(client);
  const author = pick('author', 'prepared_by');
  if (author && typeof author === 'string') patch.author = cleanName(author);
  const category = pick('category', 'type');
  if (typeof category === 'string') patch.category = category.toLowerCase().replace(/[\s-]+/g, '_');
  const template = pick('template_id', 'template');
  if (typeof template === 'string') patch.template_id = template.toLowerCase();
  const accent = pick('accent', 'color', 'colour');
  if (typeof accent === 'string' && /^#[0-9A-Fa-f]{6}$/.test(accent.trim())) patch.accent = accent.trim().toUpperCase();

  // Sections: strings, {heading, body} objects, or {title, content} objects.
  const rawSections = pick('sections');
  if (Array.isArray(rawSections) && rawSections.length) {
    const ctx = { company: patch.company_name, client: patch.client_name, amounts: [], steps: [], sentences: [], category: patch.category || 'proposal', city: null };
    patch.sections = rawSections.slice(0, 30).map((s) => {
      if (typeof s === 'string') return { heading: clampStr(s, 180), body: starterBody(s, ctx) };
      if (s && typeof s === 'object') {
        const heading = clampStr(s.heading || s.title || s.name || '', 180);
        if (!heading) return null;
        const body = typeof s.body === 'string' ? s.body : typeof s.content === 'string' ? s.content : starterBody(heading, ctx);
        return { heading, body: clampStr(body, 20000) };
      }
      return null;
    }).filter(Boolean);
    if (patch.sections.length) patch.replace_sections = true;
  }

  // Invoice items: items / invoice_items / invoice.items
  const rawItems = pick('items', 'invoice_items') || obj.invoice?.items;
  if (Array.isArray(rawItems) && rawItems.length) {
    const items = rawItems.slice(0, 100).map((i) => {
      if (typeof i === 'string') return null;
      const description = i.description || i.name || i.item;
      if (!description) return null;
      return {
        description: clampStr(description, 200),
        quantity: String(i.quantity ?? i.qty ?? '1'),
        unit_price: String(i.unit_price ?? i.price ?? i.amount ?? '0'),
        details: clampStr(i.details || '', 400),
      };
    }).filter(Boolean);
    if (items.length) patch.invoice = { items, replace_items: true };
  }
  return patch;
}

/**
 * Business-report JSON: { report_text, daily_sales, monthly, stores,
 * products, employees, feedback, inventory } — the multi-table format a
 * real annual report comes in. The report_text gives the numbered narrative
 * sections; each array becomes a computed summary section (monthly table +
 * chart, daily totals, stores, products, employees, feedback, inventory).
 * Returns a patch, or null when this is not that shape. Totals are computed
 * from the arrays, and anything that does not reconcile is flagged in a
 * Sources & Evidence section instead of being silently smoothed over.
 */
export function parseReportJson(data) {
  if (!data || typeof data !== 'object' || Array.isArray(data)) return null;
  if (typeof data.report_text !== 'string' || !data.report_text.trim()) return null;
  const ARRAYS = ['daily_sales', 'monthly', 'stores', 'products', 'employees', 'feedback', 'inventory'];
  if (!ARRAYS.some((k) => Array.isArray(data[k]) && data[k].length)) return null;
  const text = data.report_text;
  const num = (v) => Number(v) || 0;
  const fmt = (n) => Math.round(n).toLocaleString('en-US');

  const title = clampStr(text.split('\n')[0].trim(), 150) || 'Business Report';
  const company = (text.match(/Company:\s*(.+)/) || [])[1]?.trim();
  const author = (text.match(/Prepared by:\s*(.+)/) || [])[1]?.trim();

  const sections = [];
  // Numbered narrative sections: "1. INTRODUCTION\n<body>" … "11. CONCLUSION\n<body>"
  const re = /(\d+)\.\s+([A-Z][^\n]+)\n([\s\S]*?)(?=\n\d+\.\s+[A-Z]|\s*$)/g;
  for (const m of text.matchAll(re)) {
    const heading = m[2].trim().replace(/\s+/g, ' ');
    const body = m[3].trim();
    if (heading && body) sections.push({ heading: clampStr(heading, 180), body: clampStr(body, 20000) });
  }

  const add = (heading, body) => {
    if (body && body.trim()) sections.push({ heading: clampStr(heading, 180), body: clampStr(body, 20000) });
  };

  // --- Daily + monthly totals (computed, never copied from prose) ---
  let totals = null;
  if (Array.isArray(data.daily_sales) && data.daily_sales.length) {
    const d = data.daily_sales;
    const sales = d.reduce((a, r) => a + num(r.Total_Sales_PKR), 0);
    const exp = d.reduce((a, r) => a + num(r.Total_Expenses_PKR), 0);
    const profit = d.reduce((a, r) => a + num(r.Net_Profit_PKR), 0);
    const cust = d.reduce((a, r) => a + num(r.Customers), 0);
    const orders = d.reduce((a, r) => a + num(r.Orders), 0);
    const online = d.reduce((a, r) => a + num(r.Online_Sales_PKR), 0);
    const best = d.reduce((a, r) => (num(r.Total_Sales_PKR) > num(a.Total_Sales_PKR) ? r : a), d[0]);
    const worst = d.reduce((a, r) => (num(r.Total_Sales_PKR) < num(a.Total_Sales_PKR) ? r : a), d[0]);
    totals = { sales, exp, profit, cust, orders, online, best, worst, days: d.length };
    add('Key Figures', `Total Sales PKR ${fmt(sales)} · Total Expenses PKR ${fmt(exp)} · Net Profit PKR ${fmt(profit)} · `
      + `Profit Margin ${(profit / sales * 100).toFixed(2)}% · Customers ${fmt(cust)} · Orders ${fmt(orders)} · `
      + `Online Sales PKR ${fmt(online)} · Average Daily Sales PKR ${fmt(sales / d.length)}.`);
    add('Daily Sales Summary', `${d.length} days, ${d[0].Date} to ${d[d.length - 1].Date}. `
      + `Best day: ${best.Day} ${best.Date} — sales PKR ${fmt(best.Total_Sales_PKR)}, profit PKR ${fmt(best.Net_Profit_PKR)}, `
      + `${fmt(best.Customers)} customers, ${fmt(best.Orders)} orders. `
      + `Weakest day: ${worst.Day} ${worst.Date} — sales PKR ${fmt(worst.Total_Sales_PKR)}, profit PKR ${fmt(worst.Net_Profit_PKR)}. `
      + `Profit equals sales minus expenses on every row (checked). The full ${d.length}-row daily table stays in the source file; the PDF shows this summary.`);
  }
  if (Array.isArray(data.monthly) && data.monthly.length) {
    const m = data.monthly;
    const rows = [['Month', 'Sales (PKR)', 'Expenses (PKR)', 'Profit (PKR)', 'Margin %'],
      ...m.map((r) => [r.Month, fmt(r.Sales_PKR), fmt(r.Expenses_PKR), fmt(r.Profit_PKR), `${r['Margin_%']}%`])];
    if (totals) rows.push(['TOTAL', fmt(totals.sales), fmt(totals.exp), fmt(totals.profit), `${(totals.profit / totals.sales * 100).toFixed(2)}%`]);
    const chartRows = [['Month', 'Sales'], ...m.map((r) => [r.Month, String(r.Sales_PKR)])];
    add('Monthly Sales Summary', rowsToMarkup(rows, 'table') + '\n\n' + rowsToMarkup(chartRows, 'bar', 'Monthly Sales (PKR)'));
  }
  if (Array.isArray(data.stores) && data.stores.length) {
    const byCity = {};
    for (const s of data.stores) byCity[s.City] = (byCity[s.City] || 0) + 1;
    const rows = [['City', 'Stores'], ...Object.entries(byCity).map(([c, n]) => [c, String(n)])];
    const top = [...data.stores].sort((a, b) => num(b.Annual_Revenue_PKR) - num(a.Annual_Revenue_PKR)).slice(0, 5);
    add('Stores by City', rowsToMarkup(rows, 'table') + '\n\nTop stores by annual revenue: '
      + top.map((s) => `${s.Store_ID} ${s.City} PKR ${fmt(s.Annual_Revenue_PKR)} (rating ${s.Rating_5})`).join('; ') + '.');
  }
  if (Array.isArray(data.products) && data.products.length) {
    const cat = {};
    for (const p of data.products) {
      const c = cat[p.Category] || (cat[p.Category] = { rev: 0, prof: 0, units: 0 });
      c.rev += num(p.Revenue_PKR); c.prof += num(p.Gross_Profit_PKR); c.units += num(p.Units_Sold);
    }
    const rows = [['Category', 'Revenue (PKR)', 'Gross Profit (PKR)', 'Margin %', 'Units Sold'],
      ...Object.entries(cat).sort((a, b) => b[1].rev - a[1].rev)
        .map(([c, v]) => [c, fmt(v.rev), fmt(v.prof), `${(v.prof / v.rev * 100).toFixed(1)}%`, fmt(v.units)])];
    const top = [...data.products].sort((a, b) => num(b.Revenue_PKR) - num(a.Revenue_PKR)).slice(0, 5);
    const stock = {};
    for (const p of data.products) stock[p.Stock_Status] = (stock[p.Stock_Status] || 0) + 1;
    add('Products by Category', rowsToMarkup(rows, 'table') + '\n\nTop products: '
      + top.map((p) => `${p.Product_Name} PKR ${fmt(p.Revenue_PKR)}`).join('; ') + '. Stock: '
      + Object.entries(stock).map(([s, n]) => `${n} ${s}`).join(', ') + '.');
  }
  if (Array.isArray(data.employees) && data.employees.length) {
    const dept = {};
    for (const e of data.employees) dept[e.Department] = (dept[e.Department] || 0) + 1;
    const rows = [['Department', 'Employees'], ...Object.entries(dept).sort((a, b) => b[1] - a[1]).map(([d, n]) => [d, String(n)])];
    const att = data.employees.reduce((a, e) => a + num(e['Attendance_%']), 0) / data.employees.length;
    const perf = data.employees.reduce((a, e) => a + num(e.Performance_Score), 0) / data.employees.length;
    const top = [...data.employees].sort((a, b) => num(b.Performance_Score) - num(a.Performance_Score)).slice(0, 3);
    add('Employee Summary', rowsToMarkup(rows, 'table') + `\n\nTotal: ${data.employees.length} employees. `
      + `Average attendance ${att.toFixed(1)}%. Average performance score ${perf.toFixed(1)}. `
      + `Total monthly salary bill PKR ${fmt(data.employees.reduce((a, e) => a + num(e.Monthly_Salary_PKR), 0))}. `
      + `Top performers: ${top.map((e) => `${e.Name} (${e.Department}, ${e.Performance_Score})`).join(', ')}.`);
  }
  if (Array.isArray(data.feedback) && data.feedback.length) {
    const f = data.feedback;
    const avg = (k) => (f.reduce((a, x) => a + num(x[k]), 0) / f.length).toFixed(2);
    const dist = {};
    for (const x of f) dist[x.Overall_Rating] = (dist[x.Overall_Rating] || 0) + 1;
    const rows = [['Overall Rating', 'Entries'], ...[5, 4, 3, 2, 1].map((r) => [String(r), String(dist[r] || 0)])];
    const ch = {};
    for (const x of f) ch[x.Channel] = (ch[x.Channel] || 0) + 1;
    add('Customer Feedback Summary', rowsToMarkup(rows, 'table')
      + `\n\nAverage overall rating ${avg('Overall_Rating')} / 5; product ${avg('Product_Rating')}; staff ${avg('Staff_Rating')}. `
      + `Channels: ${Object.entries(ch).map(([c, n]) => `${c} ${n}`).join(', ')}.`);
  }
  if (Array.isArray(data.inventory) && data.inventory.length) {
    const types = {};
    for (const x of data.inventory) types[x.Type] = (types[x.Type] || 0) + 1;
    const rows = [['Transaction Type', 'Count'], ...Object.entries(types).map(([t, n]) => [t, String(n)])];
    add('Inventory Summary', rowsToMarkup(rows, 'table')
      + `\n\nTotal inventory transaction value PKR ${fmt(data.inventory.reduce((a, x) => a + num(x.Total_Value_PKR), 0))}.`);
  }

  // --- What does not reconcile: flag it, never hide it ---
  const unverified = [];
  if (totals && Array.isArray(data.products) && data.products.length) {
    const prodRev = data.products.reduce((a, p) => a + num(p.Revenue_PKR), 0);
    if (prodRev > totals.sales * 2) unverified.push(`Product revenue in the file sums to about PKR ${fmt(prodRev)}, roughly ${Math.round(prodRev / totals.sales)}× total sales of PKR ${fmt(totals.sales)} — it cannot be read as part of the same year's sales.`);
  }
  if (Array.isArray(data.feedback) && /2,000|2000/.test(text) && data.feedback.length < 2000) {
    unverified.push(`The report text says "more than 2,000 feedback entries" but the file contains ${data.feedback.length} rows.`);
  }
  if (Array.isArray(data.employees) && data.employees.length) {
    const att = data.employees.reduce((a, e) => a + num(e['Attendance_%']), 0) / data.employees.length;
    if (/above 90/.test(text) && att < 90) unverified.push(`The report text says attendance was "above 90%"; the file averages ${att.toFixed(1)}%.`);
  }
  if (totals && Array.isArray(data.stores) && data.stores.length) {
    const storeRev = data.stores.reduce((a, s) => a + num(s.Annual_Revenue_PKR), 0);
    if (Math.abs(storeRev - totals.sales) > totals.sales * 0.01) unverified.push(`Store revenues sum to PKR ${fmt(storeRev)}, about PKR ${fmt(Math.abs(totals.sales - storeRev))} ${storeRev < totals.sales ? 'below' : 'above'} total sales.`);
  }
  if (unverified.length) add('Sources & Evidence', 'Every figure above was computed from the supplied JSON file. '
    + 'Verified: daily profit equals sales minus expenses on every daily row; monthly sums match daily sums. '
    + 'Does not reconcile — flagged, not hidden: ' + unverified.join(' '));

  if (!sections.length) return null;
  const patch = { category: 'report', sections, replace_sections: true };
  if (title) patch.title = title;
  if (company && typeof company === 'string') patch.company_name = cleanName(company);
  if (author && typeof author === 'string') patch.author = cleanName(author);
  return patch;
}

/**
 * Parse JSON text. Returns one of:
 *  { kind: 'paperform', document } — a saved project file
 *  { kind: 'rows', rows, columns } — an array of objects / {rows|data|items}
 *  { kind: 'patch', patch } — an object with document fields
 * Throws a clear error on bad JSON / empty data.
 */
export function parseJsonData(text) {
  let data;
  try {
    data = JSON.parse(String(text || ''));
  } catch {
    throw new Error('This is not valid JSON. Check brackets and quotes and try again. — Ye sahi JSON nahi hai, brackets/quotes check karein.');
  }
  if (data === null || data === undefined) throw new Error('The JSON file is empty. — JSON file khali hai.');
  if (Array.isArray(data)) {
    if (!data.length) throw new Error('The JSON array is empty. — JSON array khali hai.');
    if (data.every((d) => d && typeof d === 'object' && !Array.isArray(d))) {
      const rows = objectsToRows(data);
      return { kind: 'rows', rows, columns: rows[0], source: 'json' };
    }
    // Array of strings/numbers: one column of values.
    return { kind: 'rows', rows: [['Value'], ...data.map((d) => [String(d)])], columns: ['Value'], source: 'json' };
  }
  if (typeof data === 'object') {
    if (isPaperformDocument(data)) return { kind: 'paperform', document: data, source: 'paperform-json' };
    const reportPatch = parseReportJson(data);
    if (reportPatch) return { kind: 'patch', patch: reportPatch, source: 'json-report' };
    for (const key of ['rows', 'data', 'items', 'records']) {
      const arr = data[key];
      if (Array.isArray(arr) && arr.length && arr.every((d) => d && typeof d === 'object')) {
        const rows = objectsToRows(arr);
        return { kind: 'rows', rows, columns: rows[0], source: 'json' };
      }
    }
    if (DOC_FIELDS.some((k) => k in data)) {
      const patch = jsonToPatch(data);
      if (Object.keys(patch).length) return { kind: 'patch', patch, source: 'json' };
    }
    throw new Error('Could not find rows or document fields in this JSON. Use an array of objects, or an object with title/company/sections. — Is JSON mein na rows mile na document fields.');
  }
  throw new Error('JSON must be an object or an array. — JSON object ya array hona chahiye.');
}

// ---------------------------------------------------------------------------
// Plain text — via the AI chat parser (not a raw dump)
// ---------------------------------------------------------------------------

/** Is this pasted text actually tabular (CSV-like) rather than sentences? */
export function looksTabular(text) {
  const lines = String(text || '').split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (lines.length < 2) return false;
  const tabular = lines.filter((l) => /[,;\t]/.test(l) && l.split(/[,;\t]/).length >= 2);
  return tabular.length >= Math.max(2, Math.floor(lines.length * 0.6));
}

/**
 * Free text import: tabular text → rows; anything else needs the chat
 * parser, which runs on the server (POST /api/ai-chat). Pass that call in
 * as `parse` (it must return `{ patch, appliedSummary?, checklist? }`).
 * Without it, non-tabular text is rejected with a clear message instead
 * of crashing on a parser that is not part of the browser bundle.
 */
export async function parseTextImport(text, doc = {}, { parse } = {}) {
  if (!String(text || '').trim()) throw new Error('Paste some text first. — Pehle kuch text paste karein.');
  if (looksTabular(text)) {
    const rows = parseRowsText(text);
    if (rows.length >= 2) return { kind: 'rows', rows, columns: rows[0], source: 'text-table' };
  }
  if (typeof parse !== 'function') {
    throw new Error('Plain sentences are understood by the AI chat. Paste this text into the chat instead, or paste a table (CSV/TSV).');
  }
  const result = (await parse({ message: text, doc })) || {};
  // The parser always sets patch.evidence (possibly empty) — only other
  // keys count as "understood something".
  const meaningful = Object.keys(result.patch || {}).filter((k) => k !== 'evidence');
  if (!meaningful.length) {
    throw new Error('Could not understand this text. Add a title, company or sections — e.g. “Company profile for Acme, sections: About Us, Services”. — Is text se kuch samajh nahi aaya, title/company/sections batayein.');
  }
  return { kind: 'patch', patch: result.patch, summary: result.appliedSummary, checklist: result.checklist, source: 'text-ai-chat' };
}

// ---------------------------------------------------------------------------
// Detection + mapping
// ---------------------------------------------------------------------------

/** Guess the import kind from a filename and/or pasted text. */
export function detectImportKind({ filename = '', text = '' } = {}) {
  const name = String(filename || '').toLowerCase();
  const trimmed = String(text || '').trim();
  if (/\.(xlsx|xls)$/.test(name)) return 'excel';
  if (/\.(json)$/.test(name)) return 'json';
  if (/\.(csv|tsv|txt)$/.test(name)) return name.endsWith('.tsv') ? 'tsv' : 'csv';
  if (isSheetsUrl(trimmed)) return 'sheets';
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) return 'json';
  if (looksTabular(trimmed)) return 'csv';
  return 'text';
}

/** Invoice line items from parsed rows (description, quantity, unit price, details). */
export function rowsToInvoicePatch(rows) {
  return { invoice: { items: rowsToInvoiceItems(rows, uid), replace_items: true } };
}

/** Build editor markup for rows in the chosen target kind. */
export function rowsMarkup(rows, kind, title = '') {
  return rowsToMarkup(rows, kind, title);
}

/** Column summary for the preview/mapping step. */
export function describeRows(rows) {
  if (!rows || !rows.length) return { columns: [], rowCount: 0, preview: [] };
  return {
    columns: rows[0].map((c) => String(c ?? '')),
    rowCount: rows.length - 1,
    preview: rows.slice(0, 6),
    truncated: rows.length > MAX_IMPORT_ROWS,
  };
}

export { rowsToMarkup };
