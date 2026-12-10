/** Small RFC 4180 style CSV/TSV parser: quoted fields, escaped quotes, commas or tabs. */
export function parseCsv(text) {
  const src = String(text || '').replace(/\r\n?/g, '\n').trim();
  if (!src) return [];
  const delimiter = (src.split('\n')[0].match(/\t/g) || []).length > (src.split('\n')[0].match(/,/g) || []).length ? '\t'
    : (src.split('\n')[0].match(/;/g) || []).length > (src.split('\n')[0].match(/,/g) || []).length ? ';' : ',';
  const rows = [];
  let row = [], field = '', quoted = false;
  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (quoted) {
      if (ch === '"' && src[i + 1] === '"') { field += '"'; i++; }
      else if (ch === '"') quoted = false;
      else field += ch;
    } else if (ch === '"' && field === '') quoted = true;
    else if (ch === delimiter) { row.push(field.trim()); field = ''; }
    else if (ch === '\n') { row.push(field.trim()); rows.push(row); row = []; field = ''; }
    else field += ch;
  }
  row.push(field.trim());
  rows.push(row);
  return rows.filter((r) => r.some((c) => c !== ''));
}

const clean = (v) => String(v ?? '').replace(/\|/g, '/').replace(/\n/g, ' ');

/** Convert parsed rows into editor markup. */
export function rowsToMarkup(rows, kind, title = '') {
  if (!rows.length) return '';
  if (kind === 'table') {
    const width = Math.min(8, Math.max(...rows.map((r) => r.length)));
    const pad = (r) => Array.from({ length: width }, (_, i) => clean(r[i]));
    const [head, ...body] = rows;
    return [`| ${pad(head).join(' | ')} |`, `|${' --- |'.repeat(width)}`, ...body.map((r) => `| ${pad(r).join(' | ')} |`)].join('\n');
  }
  const header = isHeader(rows);
  const body = rows.slice(header ? 1 : 0, 41);
  const multi = ['column', 'stacked', 'line', 'area', 'bar', 'scatter', 'heatmap'];
  if (multi.includes(kind) || kind === 'chart') {
    const width = Math.min(7, Math.max(...rows.map((r) => r.length)));
    const cols = (r) => Array.from({ length: width }, (_, i) => clean(r[i])).join(' | ');
    const type = kind === 'chart' ? 'bar' : kind;
    const head = header && width > 2 ? [cols(rows[0])] : [];
    return [`::: ${type} ${clean(title)}`.trim(), ...head, ...body.map(cols), ':::'].join('\n');
  }
  if (['pie', 'donut', 'funnel', 'treemap', 'map'].includes(kind)) return [`::: ${kind} ${clean(title)}`.trim(), ...body.map((r) => `${clean(r[0])} | ${clean(r[1])}`), ':::'].join('\n');
  if (kind === 'progress') return [`::: progress ${clean(title)}`.trim(), ...body.map((r) => [r[0], r[1], r[2]].filter((v) => v !== undefined && v !== '').map(clean).join(' | ')), ':::'].join('\n');
  if (kind === 'kpis') return ['::: kpis', ...body.slice(0, 8).map((r) => `${clean(r[0])} | ${clean(r[1])} | ${clean(r[2])}`), ':::'].join('\n');
  if (kind === 'timeline') return ['::: timeline', ...body.map((r) => `${clean(r[0])} | ${clean(r[1])} | ${clean(r[2])}`), ':::'].join('\n');
  return '';
}

/** Treat the first row as a header when its second column is not numeric but later rows are. */
function isHeader(rows) {
  if (rows.length < 2) return false;
  const num = (v) => /^[\s$€£₹-]*[\d.,]+\s*[%kKmM]?$/.test(String(v ?? ''));
  return !num(rows[0][1]) && num(rows[1][1]);
}

/** Invoice line items from CSV: description, quantity, unit price, details. */
export function rowsToInvoiceItems(rows, uid) {
  const body = rows.slice(isHeader(rows) || !/\d/.test(rows[0]?.[1] ?? '') ? 1 : 0);
  return body.slice(0, 100).map((r) => ({
    id: uid('item'),
    description: String(r[0] ?? '').slice(0, 200),
    quantity: String(parseFloat(String(r[1] ?? '1').replace(/,/g, '')) || 1),
    unit_price: String(parseFloat(String(r[2] ?? '0').replace(/[^\d.-]/g, '')) || 0),
    details: String(r[3] ?? '').slice(0, 400),
  }));
}
