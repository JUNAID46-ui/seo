// Build the universal-import samples:
//  ~/workspace/paperform/sample-import.xlsx / .json / .csv  (monthly sales)
//  ~/workspace/paperform/output-sample-import-doc.json + -manifest.json
// The doc is built ONLY through the import parsers (xlsx + JSON fields),
// exactly as the app would do it. Rendering to PDF is done separately
// by the reportlab fallback script — NOT by Dompdf (see final report).
import * as XLSX from 'xlsx';
import fs from 'node:fs';
import { parseXlsxBuffer, parseJsonData, jsonToPatch, rowsMarkup } from './src/lib/importData.js';
import { normalizeDocument, applyPreset } from './src/lib/document.js';
import { parseAiChat, applyAiPatch } from './src/lib/aiChat.js';
import { buildReportManifest, validateReportManifest } from './src/lib/manifest.js';

const OUT = '/home/hatch/workspace/paperform';
const ROWS = [
  ['Month', 'Sales', 'Orders'],
  ['January', 1200, 34],
  ['February', 1540, 41],
  ['March', 1810, 52],
  ['April', 1690, 47],
  ['May', 2140, 63],
  ['June', 2480, 71],
];

// --- sample files ---
const ws = XLSX.utils.aoa_to_sheet(ROWS);
const wb = XLSX.utils.book_new();
XLSX.utils.book_append_sheet(wb, ws, 'Sales');
XLSX.writeFile(wb, `${OUT}/sample-import.xlsx`);
const jsonRows = ROWS.slice(1).map(([Month, Sales, Orders]) => ({ Month, Sales, Orders }));
fs.writeFileSync(`${OUT}/sample-import.json`, JSON.stringify(jsonRows, null, 2));
fs.writeFileSync(`${OUT}/sample-import.csv`, ROWS.map((r) => r.join(',')).join('\n'));

// --- import them the way the app does ---
const xlsxBuf = fs.readFileSync(`${OUT}/sample-import.xlsx`);
const xlsx = parseXlsxBuffer(xlsxBuf.buffer.slice(xlsxBuf.byteOffset, xlsxBuf.byteOffset + xlsxBuf.byteLength));
const json = parseJsonData(fs.readFileSync(`${OUT}/sample-import.json`, 'utf8'));
if (xlsx.rows.length !== 7 || json.rows.length !== 7) throw new Error('sample row counts wrong');
const total = jsonRows.reduce((s, r) => s + r.Sales, 0);
const orders = jsonRows.reduce((s, r) => s + r.Orders, 0);

// Document fields come from a JSON-fields import (as a form/webhook would send).
const patch = jsonToPatch({
  title: 'Monthly Sales Report',
  company_name: 'Acme Studio',
  client_name: 'Sara Malik',
  author: 'Johna',
  category: 'report',
  sections: ['About Us'],
});
patch.sections.push({
  heading: 'Monthly Sales',
  body: `${rowsMarkup(xlsx.rows, 'table')}\n\n${rowsMarkup(xlsx.rows, 'column', 'Monthly Sales')}`,
});
patch.sections.push({
  heading: 'Key Highlights',
  body: `::: kpis\n${total.toLocaleString('en-US')} | Total Sales (Jan–Jun) | From imported file\n${orders} | Total Orders | From imported file\n$${(total / orders).toFixed(2)} | Average Order Value | Calculated\n:::`,
});
patch.replace_sections = true;

const base = normalizeDocument({ category: 'report' });
const doc = applyAiPatch(base, patch);
const manifest = buildReportManifest(doc, [
  { field: 'company_name', value: 'Acme Studio', source: 'user' },
  { field: 'client_name', value: 'Sara Malik', source: 'user' },
  { field: 'imported_rows', value: '6 rows from sample-import.xlsx', source: 'user' },
], { source: 'import-data' });
const errors = validateReportManifest(manifest);
if (errors.length) throw new Error('manifest invalid: ' + errors.join('; '));

fs.writeFileSync(`${OUT}/output-sample-import-doc.json`, JSON.stringify({ doc }, null, 2));
fs.writeFileSync(`${OUT}/output-sample-import-manifest.json`, JSON.stringify(manifest, null, 2));
console.log('samples written: xlsx rows', xlsx.rows.length, '| json rows', json.rows.length);
console.log('doc:', doc.title, '| sections:', doc.sections.map((s) => s.heading).join(', '));
console.log('manifest errors:', errors.length, '| total sales:', total, '| orders:', orders);
