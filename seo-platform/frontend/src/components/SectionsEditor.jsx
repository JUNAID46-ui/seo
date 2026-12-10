import { useRef, useState } from 'react';
import { CHART_GROUPS, LIMITS, SNIPPETS } from '../data/catalog.js';
import ChartIcon from './ChartIcon.jsx';
import { uid } from '../lib/document.js';
import CsvDialog from './CsvDialog.jsx';
import { Group } from './ui.jsx';

const HELP = [
  ['## Heading', 'Subheading'], ['- item', 'Bullet list'], ['1. item', 'Numbered list'],
  ['**bold** *italic*', 'Emphasis'], ['| a | b |', 'Table (first row = header)'], ['> text', 'Quote, add "> -- Name"'],
  ['::: kpis', 'value | label | note'], ['::: column Title', 'label | value (also line, area, bar, pie, donut, stacked)'],
  ['Label | A | B', 'First chart row with names = several series'], ['::: gauge / progress', 'label | value | target'],
  ['::: timeline', 'when | title | detail'],
  ['::: callout Title', 'Also success, warning'], ['[page-break]', 'Start a new page'],
];

export default function SectionsEditor({ sections, active, setActive, onChange, onApplyImport }) {
  const textRef = useRef(null);
  const [showHelp, setShowHelp] = useState(false);
  const [csvOpen, setCsvOpen] = useState(false);
  const [chartMenu, setChartMenu] = useState(false);
  const [chartQuery, setChartQuery] = useState('');
  const current = sections[active];

  const update = (index, patch) => onChange(sections.map((s, i) => (i === index ? { ...s, ...patch } : s)));

  function add() {
    if (sections.length >= LIMITS.sections) return;
    onChange([...sections, { id: uid('sec'), heading: `New section ${sections.length + 1}`, body: '' }]);
    setActive(sections.length);
  }
  function remove(index) {
    if (!window.confirm(`Delete "${sections[index].heading || 'this section'}"?`)) return;
    const next = sections.filter((_, i) => i !== index);
    onChange(next);
    setActive(Math.max(0, Math.min(index, next.length - 1)));
  }
  function duplicate(index) {
    if (sections.length >= LIMITS.sections) return;
    const copy = { ...sections[index], id: uid('sec'), heading: `${sections[index].heading} (copy)` };
    onChange([...sections.slice(0, index + 1), copy, ...sections.slice(index + 1)]);
    setActive(index + 1);
  }
  function move(index, dir) {
    const to = index + dir;
    if (to < 0 || to >= sections.length) return;
    const next = [...sections];
    [next[index], next[to]] = [next[to], next[index]];
    onChange(next);
    setActive(to);
  }
  function insert(text) {
    if (!current) return;
    const el = textRef.current;
    const body = current.body;
    const start = el ? el.selectionStart : body.length;
    const end = el ? el.selectionEnd : body.length;
    const before = body.slice(0, start).replace(/\s*$/, '');
    const after = body.slice(end).replace(/^\s*/, '');
    const glue = (s) => (s ? '\n\n' : '');
    const next = `${before}${glue(before)}${text}${glue(after)}${after}`;
    update(active, { body: next });
    requestAnimationFrame(() => {
      if (!el) return;
      const caret = before.length + glue(before).length + text.length;
      el.focus();
      el.setSelectionRange(caret, caret);
    });
  }

  return (
    <Group title={`Sections (${sections.length}/${LIMITS.sections})`}
      action={<button className="link-btn" onClick={add} disabled={sections.length >= LIMITS.sections}>+ Add section</button>}>
      <ol className="section-list">
        {sections.map((s, i) => (
          <li key={s.id} className={i === active ? 'active' : ''}>
            <button className="section-pick" onClick={() => setActive(i)}>
              <span className="num">{String(i + 1).padStart(2, '0')}</span>
              <span className="name">{s.heading || 'Untitled section'}</span>
            </button>
            <span className="section-tools">
              <button onClick={() => move(i, -1)} disabled={i === 0} title="Move up" aria-label="Move up">↑</button>
              <button onClick={() => move(i, 1)} disabled={i === sections.length - 1} title="Move down" aria-label="Move down">↓</button>
              <button onClick={() => duplicate(i)} title="Duplicate" aria-label="Duplicate">⧉</button>
              <button onClick={() => remove(i)} title="Delete" aria-label="Delete">✕</button>
            </span>
          </li>
        ))}
      </ol>

      {current ? (
        <div className="section-editor">
          <input className="input heading-input" value={current.heading} maxLength={180}
            onChange={(e) => update(active, { heading: e.target.value })} placeholder="Section heading" />
          <div className="snippet-bar" role="toolbar" aria-label="Insert content block">
            {SNIPPETS.map((sn) => (
              <button key={sn.id} onClick={() => insert(sn.text)} title={`Insert ${sn.label}`}><b>{sn.icon}</b><span>{sn.label}</span></button>
            ))}
            <button className={`accent${chartMenu ? ' open' : ''}`} onClick={() => setChartMenu(!chartMenu)} aria-expanded={chartMenu} title="Insert a chart"><b>▮</b><span>Chart ▾</span></button>
            <button className="accent" onClick={() => setCsvOpen(true)} title="Import CSV or pasted spreadsheet data"><b>⇪</b><span>Import data</span></button>
          </div>
          {chartMenu && (
            <div className="chart-menu" role="menu">
              <input className="input chart-search" placeholder="Search 31 chart types" value={chartQuery} onChange={(e) => setChartQuery(e.target.value)} autoFocus />
              {CHART_GROUPS.map((g) => {
                const q = chartQuery.trim().toLowerCase();
                const items = g.charts.filter((c) => !q || `${c.label} ${c.desc} ${c.id}`.toLowerCase().includes(q));
                if (!items.length) return null;
                return (
                  <div key={g.name} className="chart-group">
                    <span className="eyebrow">{g.name}</span>
                    <div className="chart-grid">
                      {items.map((c) => (
                        <button key={c.id} role="menuitem" onClick={() => { insert(c.text); setChartMenu(false); setChartQuery(''); }}>
                          <ChartIcon id={c.id} />
                          <span><b>{c.label}</b><small>{c.desc}</small></span>
                        </button>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
          <textarea ref={textRef} className="input body-input" rows={14} value={current.body} maxLength={LIMITS.sectionBody}
            onChange={(e) => update(active, { body: e.target.value })}
            placeholder="Write here. Use the toolbar to add tables, KPI cards, charts and timelines." />
          <div className="editor-foot">
            <button className="link-btn" onClick={() => setShowHelp(!showHelp)}>{showHelp ? 'Hide' : 'Show'} formatting guide</button>
            <span>{current.body.length.toLocaleString()} / {LIMITS.sectionBody.toLocaleString()}</span>
          </div>
          {showHelp && (
            <dl className="syntax-help">
              {HELP.map(([code, what]) => (<div key={code}><dt><code>{code}</code></dt><dd>{what}</dd></div>))}
            </dl>
          )}
        </div>
      ) : (
        <p className="empty-note">No sections yet. Add one to start writing.</p>
      )}

      {csvOpen && <CsvDialog onClose={() => setCsvOpen(false)} onInsert={(m) => { insert(m); setCsvOpen(false); }} onApply={(result) => { onApplyImport?.(result); setCsvOpen(false); }} />}
    </Group>
  );
}
