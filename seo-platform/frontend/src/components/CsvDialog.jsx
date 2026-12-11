// Universal Import dialog — one entry point for every data source.
// Keeps the old CSV paste/file path working, and adds: Excel (.xlsx/.xls),
// JSON (rows or document fields), plain text (via the AI chat parser),
// Google Sheets (published CSV export), and .paperform.json project files.
//
// onInsert(markup) — insert rows as a table/chart/KPI/timeline block into
//   the current section (the original CsvDialog behaviour).
// onApply(result) — apply a parsed patch to the whole document
//   ({ patch }) or open a saved project ({ paperform: document }).
import { useMemo, useState } from 'react';
import { parseCsv, rowsToMarkup } from '../lib/csv.js';
import {
  MAX_IMPORT_BYTES, detectImportKind, parseRowsText, parseXlsxBuffer,
  parseJsonData, parseTextImport, fetchSheetsCsv, isSheetsUrl,
  rowsToInvoicePatch, describeRows,
} from '../lib/importData.js';
import { fetchAiChat } from '../lib/api.js';

// Plain sentences go to the server chat parser (POST /api/ai-chat).
const serverParse = ({ message, doc }) => fetchAiChat(message, doc);
const parseText = (content) => parseTextImport(content, {}, { parse: serverParse });

const SERIES_HINT = 'Column 1 = label. Every other column becomes a series, named by the header row.';
const KINDS = [
  { id: 'table', label: 'Table', hint: 'First row becomes the header.' },
  { id: 'column', label: 'Column', hint: SERIES_HINT },
  { id: 'stacked', label: 'Stacked', hint: SERIES_HINT },
  { id: 'line', label: 'Line', hint: SERIES_HINT },
  { id: 'area', label: 'Area', hint: SERIES_HINT },
  { id: 'bar', label: 'Bars', hint: SERIES_HINT },
  { id: 'pie', label: 'Pie', hint: 'Column 1 = label, column 2 = value.' },
  { id: 'donut', label: 'Donut', hint: 'Column 1 = label, column 2 = value.' },
  { id: 'progress', label: 'Progress', hint: 'Label, value, target.' },
  { id: 'funnel', label: 'Funnel', hint: 'Stage, value. Top stage first.' },
  { id: 'treemap', label: 'Tree map', hint: 'Label, value.' },
  { id: 'map', label: 'World map', hint: 'Country or continent, value.' },
  { id: 'scatter', label: 'Scatter', hint: 'Label, x value, y value.' },
  { id: 'heatmap', label: 'Heatmap', hint: SERIES_HINT },
  { id: 'kpis', label: 'KPI cards', hint: 'Value, label, note (up to 8).' },
  { id: 'timeline', label: 'Timeline', hint: 'When, title, detail.' },
];
const CHART_KINDS = ['column', 'stacked', 'line', 'area', 'bar', 'pie', 'donut', 'progress', 'funnel', 'treemap', 'map', 'scatter', 'heatmap'];

const SOURCES = [
  { id: 'csv', label: 'CSV / TSV', accept: '.csv,.tsv,.txt,text/csv,text/plain', hint: 'Paste rows from Excel or Google Sheets, or upload a .csv / .tsv file (up to 5 MB).' },
  { id: 'excel', label: 'Excel', accept: '.xlsx,.xls', hint: 'Upload a .xlsx or .xls file — the first sheet is imported, first row = header. Parsed in your browser, no server needed.' },
  { id: 'json', label: 'JSON', accept: '.json,application/json', hint: 'Paste or upload JSON: an array of objects (rows), or an object with title / company / client / sections / items (document fields). A .paperform.json project file opens as a whole document.' },
  { id: 'text', label: 'Text', accept: '.txt,text/plain', hint: 'Paste free text — the AI chat parser turns it into document fields and sections, e.g. “Company profile for Acme, sections: About Us, Services”.' },
  { id: 'sheets', label: 'Google Sheets', accept: '', hint: 'Paste a Google Sheets link. The sheet must be published (File → Share → Publish to web) — no sign-in or API key needed. Google Forms: open the form’s linked Sheet and paste that link here (Forms has no direct data API).' },
];

const fmtErr = (err) => (err && err.message) || 'Could not import this. — Import nahi ho saka.';

export default function CsvDialog({ onInsert, onApply, onClose }) {
  const [source, setSource] = useState('csv');
  const [text, setText] = useState('');
  const [fileName, setFileName] = useState('');
  const [parsed, setParsed] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [kind, setKind] = useState('table');
  const [title, setTitle] = useState('');
  const [target, setTarget] = useState('section'); // 'section' | 'invoice'

  const activeSource = SOURCES.find((s) => s.id === source);
  const rowsInfo = useMemo(() => (parsed?.kind === 'rows' ? describeRows(parsed.rows) : null), [parsed]);
  const markup = useMemo(() => (parsed?.kind === 'rows' ? rowsToMarkup(parsed.rows, kind, title) : ''), [parsed, kind, title]);
  const patchSummary = useMemo(() => {
    if (!parsed || parsed.kind !== 'patch') return [];
    const p = parsed.patch;
    const lines = [];
    if (p.title) lines.push(`Title: ${p.title}`);
    if (p.category) lines.push(`Type: ${p.category}`);
    if (p.company_name) lines.push(`Company: ${p.company_name}`);
    if (p.client_name) lines.push(`Client: ${p.client_name}`);
    if (p.author) lines.push(`Prepared by: ${p.author}`);
    if (p.template_id) lines.push(`Template: ${p.template_id}`);
    if (p.accent) lines.push(`Accent: ${p.accent}`);
    if (p.sections?.length) lines.push(`Sections: ${p.sections.map((s) => s.heading).join(', ')}`);
    if (p.invoice?.items?.length) lines.push(`Invoice items: ${p.invoice.items.length}`);
    return lines.length ? lines : ['Document fields detected.'];
  }, [parsed]);

  function resetFor(newSource) {
    setSource(newSource);
    setParsed(null);
    setError('');
    setTarget('section');
  }

  async function parsePasted() {
    setError('');
    setParsed(null);
    const trimmed = text.trim();
    if (!trimmed) { setError('Paste something first. — Pehle kuch paste karein.'); return; }
    try {
      if (source === 'sheets' || isSheetsUrl(trimmed)) { void fetchSheets(); return; }
      const kindId = source === 'csv' || source === 'tsv' ? 'csv' : detectImportKind({ filename: fileName, text: trimmed });
      if (kindId === 'json') setParsed(parseJsonData(trimmed));
      else if (kindId === 'text') { setBusy(true); try { setParsed(await parseText(trimmed)); } finally { setBusy(false); } }
      else {
        const rows = parseRowsText(trimmed);
        if (!rows.length) throw new Error('No rows found. — Koi row nahi mili.');
        setParsed({ kind: 'rows', rows, columns: rows[0], source: 'csv' });
      }
    } catch (err) {
      setError(fmtErr(err));
    }
  }

  async function fetchSheets() {
    setBusy(true);
    setError('');
    setParsed(null);
    try {
      const result = await fetchSheetsCsv(text);
      setParsed({ kind: 'rows', rows: result.rows, columns: result.columns, source: 'google-sheets' });
    } catch (err) {
      setError(fmtErr(err));
    } finally {
      setBusy(false);
    }
  }

  async function onFile(e) {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setError('');
    setParsed(null);
    setFileName(file.name);
    if (file.size > MAX_IMPORT_BYTES) {
      setError('This file is over 5 MB. Split it into smaller files. — File 5 MB se bari hai, choti files mein split karein.');
      return;
    }
    try {
      const kindId = detectImportKind({ filename: file.name });
      if (kindId === 'excel') {
        const buffer = await file.arrayBuffer();
        const result = parseXlsxBuffer(buffer);
        setSource('excel');
        setParsed({ kind: 'rows', rows: result.rows, columns: result.columns, source: 'excel', sheet: result.sheet });
        return;
      }
      const content = await file.text();
      setText(content);
      if (kindId === 'json') setParsed(parseJsonData(content));
      else if (kindId === 'text' && !looksLikeRows(content)) setParsed(await parseText(content));
      else {
        const rows = parseRowsText(content);
        if (rows.length >= 2) {
          setParsed({ kind: 'rows', rows, columns: rows[0], source: kindId });
        } else {
          // A .txt file of sentences, not a table — run it through the
          // AI chat parser instead of showing a one-row "table".
          setParsed(await parseText(content));
        }
      }
    } catch (err) {
      setError(fmtErr(err));
    }
  }

  function looksLikeRows(content) {
    try { return parseCsv(content).length >= 2; } catch { return false; }
  }

  function primaryAction() {
    if (!parsed) return;
    if (parsed.kind === 'rows') {
      if (target === 'invoice') {
        onApply?.({ patch: rowsToInvoicePatch(parsed.rows), source: parsed.source, summary: [`Invoice items imported: ${Math.max(0, parsed.rows.length - 1)} rows`] });
      } else {
        onInsert?.(markup);
      }
      return;
    }
    if (parsed.kind === 'patch') onApply?.({ patch: parsed.patch, source: parsed.source, summary: parsed.summary || patchSummary });
    if (parsed.kind === 'paperform') onApply?.({ paperform: parsed.document, source: parsed.source });
  }

  const primaryLabel = !parsed ? 'Preview import'
    : parsed.kind === 'rows' ? (target === 'invoice' ? 'Apply as invoice items' : 'Insert into section')
    : parsed.kind === 'patch' ? 'Apply to document'
    : 'Open this document';

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Import data">
      <div className="modal">
        <header className="modal-head">
          <div><h2>Import data</h2><p>CSV, Excel, JSON, text, Google Sheets — then make the PDF. .docx / .pdf files and private sheets are not supported.</p></div>
          <button className="icon-btn" onClick={onClose} aria-label="Close">×</button>
        </header>
        <div className="modal-body">
          <div className="kind-row">
            {SOURCES.map((s) => (
              <button key={s.id} className={source === s.id ? 'chip on' : 'chip'} onClick={() => resetFor(s.id)}>{s.label}</button>
            ))}
          </div>
          <small className="field-hint">{activeSource.hint}</small>

          {source === 'sheets' ? (
            <input className="input mono" value={text} onChange={(e) => setText(e.target.value)}
              placeholder="https://docs.google.com/spreadsheets/d/…/edit#gid=0" />
          ) : source === 'excel' ? (
            <p className="muted-note">Choose an Excel file below — paste is not used for Excel. The first sheet is imported.</p>
          ) : (
            <textarea className="input mono" rows={7} value={text} onChange={(e) => setText(e.target.value)}
              placeholder={source === 'json' ? '[{"Month": "January", "Sales": 1200}, {"Month": "February", "Sales": 1540}]' : source === 'text' ? 'Company profile for Acme Studio, Lahore, sections: About Us, Services, Contact' : 'Month,Visitors\nJanuary,1200\nFebruary,1540\nMarch,1810'} />
          )}

          {activeSource.accept && (
            <label className="file-link">Or choose a file{fileName ? ` — ${fileName}` : ''}<input type="file" accept={activeSource.accept} onChange={onFile} /></label>
          )}

          {error && <p className="field-hint" style={{ color: '#B3261E' }}>{error}</p>}

          {parsed?.kind === 'rows' && rowsInfo && (
            <div className="csv-preview">
              <span className="eyebrow">
                {parsed.source === 'google-sheets' ? 'Google Sheets' : parsed.source === 'excel' ? `Excel${parsed.sheet ? ` — sheet “${parsed.sheet}”` : ''}` : parsed.source === 'json' ? 'JSON rows' : 'CSV / TSV'}
                {' · '}{rowsInfo.rowCount} data rows · columns: {rowsInfo.columns.join(', ')}
              </span>
              <table style={{ width: '100%', fontSize: 12, borderCollapse: 'collapse' }}>
                <tbody>
                  {rowsInfo.preview.map((r, i) => (
                    <tr key={i} style={i === 0 ? { fontWeight: 700 } : {}}>
                      {r.map((c, j) => (<td key={j} style={{ borderBottom: '1px solid #eee', padding: '2px 6px' }}>{c}</td>))}
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="kind-row" style={{ marginTop: 8 }}>
                <button className={target === 'section' ? 'chip on' : 'chip'} onClick={() => setTarget('section')}>Into a section (table / chart)</button>
                <button className={target === 'invoice' ? 'chip on' : 'chip'} onClick={() => setTarget('invoice')}>As invoice items</button>
              </div>
              {target === 'section' && (
                <>
                  <div className="kind-row">
                    {KINDS.map((k) => (
                      <button key={k.id} className={kind === k.id ? 'chip on' : 'chip'} onClick={() => setKind(k.id)}>{k.label}</button>
                    ))}
                  </div>
                  <small className="field-hint">{KINDS.find((k) => k.id === kind).hint}</small>
                  {CHART_KINDS.includes(kind) && <input className="input" placeholder="Chart title (optional)" value={title} onChange={(e) => setTitle(e.target.value)} />}
                  <pre>{markup || 'Nothing to insert yet.'}</pre>
                </>
              )}
              {target === 'invoice' && <small className="field-hint">First column = description, second = quantity, third = unit price, fourth = details. Existing invoice items are replaced.</small>}
            </div>
          )}

          {parsed?.kind === 'patch' && (
            <div className="csv-preview">
              <span className="eyebrow">Detected fields — check before applying · {parsed.source === 'text-ai-chat' ? 'from text (AI chat parser)' : 'from JSON'}</span>
              <ul style={{ margin: '6px 0', paddingLeft: 18, fontSize: 13 }}>
                {(parsed.summary || patchSummary).map((line) => (<li key={line}>{line}</li>))}
              </ul>
              <small className="field-hint">Applying fills the document title, company, client, sections and invoice items. Existing sections are replaced only when the import lists sections.</small>
            </div>
          )}

          {parsed?.kind === 'paperform' && (
            <div className="csv-preview">
              <span className="eyebrow">Saved Paperform project</span>
              <p style={{ fontSize: 13, margin: '6px 0' }}>
                <b>{parsed.document.title || 'Untitled document'}</b>
                {' — '}{parsed.document.category || ''} · {(parsed.document.sections || []).length} sections.
                Opening it replaces the current document in the editor.
              </p>
            </div>
          )}
        </div>
        <footer className="modal-foot">
          <button className="btn ghost" onClick={onClose}>Cancel</button>
          {!parsed && (
            <button className="btn primary" disabled={busy || !text.trim()} onClick={parsePasted}>
              {busy ? 'Loading…' : source === 'sheets' ? 'Fetch sheet' : 'Preview import'}
            </button>
          )}
          {parsed && (
            <>
              <button className="btn ghost" onClick={() => { setParsed(null); setError(''); }}>Back</button>
              <button className="btn primary" disabled={parsed.kind === 'rows' && target === 'section' && !markup} onClick={primaryAction}>{primaryLabel}</button>
            </>
          )}
        </footer>
      </div>
    </div>
  );
}
