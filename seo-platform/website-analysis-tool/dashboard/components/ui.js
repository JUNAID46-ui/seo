'use client';
import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';

export const EFFORT_WORD = { 1: '< 1 h', 2: 'Few hours', 3: '1 to 2 days', 4: 'Several days', 5: 'Project' };
export const IMPACT_WORD = { 5: 'Critical', 4: 'High', 3: 'Medium', 2: 'Low', 1: 'Low' };
export const CATS = ['Critical', 'Quick win', 'Strategic', 'Nice to have'];

export function shortUrl(u) {
  try { const x = new URL(u); return (x.pathname || '/') + (x.search || ''); } catch { return u || ''; }
}
export const date = (d) => (d ? new Date(d).toLocaleString(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '');

export function Status({ code }) {
  if (code == null) return <span className="st faint">blocked</span>;
  const c = Math.floor(code / 100);
  return <span className={`st s${c === 0 ? 5 : c}`}>{code === 0 ? 'ERR' : code}</span>;
}

export function Pips({ n }) {
  return <span className={`pips p${n}`} title={`Impact ${n} of 5 (${IMPACT_WORD[n]})`}>{[1, 2, 3, 4, 5].map((i) => <i key={i} className={i <= n ? 'on' : ''} />)}</span>;
}

export function Conf({ c }) {
  return <span className={c === 'Confirmed' ? 'conf-c' : c === 'Likely' ? 'conf-l' : 'conf-m'}>{c === 'Needs manual check' ? 'Manual check' : c}</span>;
}

export function downloadCsv(name, cols, rows) {
  const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const body = [cols.map((c) => esc(c.label)).join(','), ...rows.map((r) => cols.map((c) => esc(c.csv ? c.csv(r) : r[c.key])).join(','))].join('\r\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob(['﻿' + body], { type: 'text/csv' }));
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

export function typing(e) {
  const t = e.target;
  return t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable);
}

/**
 * Dense data grid. Columns: { key, label, w, r (right align), cell(row), sort(row), csv(row), cls }
 * j / k move the cursor, Enter opens, Home / End jump. Click a header to sort.
 */
export function Grid({ cols, rows, cursor, onCursor, onOpen, active = true, rowKey = (r, i) => r.url || r.id || i, empty = 'No rows', index = true, indexOffset = 0, sort: sortProp, onSort: onSortProp }) {
  const [sortState, setSortState] = useState(null);
  // Controlled sort (sortProp/onSortProp) lets a caller sort server-side
  // and keep the header state in sync; otherwise the grid sorts its own
  // rows as before. indexOffset keeps row numbers global across pages.
  const sort = sortProp !== undefined ? sortProp : sortState;
  const setSort = onSortProp || setSortState;
  const wrap = useRef(null);
  const sorted = sort ? [...rows].sort((a, b) => {
    const c = cols.find((x) => x.key === sort[0]);
    const g = c.sort || ((r) => r[c.key]);
    const x = g(a), y = g(b);
    if (x == null && y == null) return 0; if (x == null) return 1; if (y == null) return -1;
    return (typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y))) * sort[1];
  }) : rows;
  const idx = Math.max(0, sorted.findIndex((r, i) => rowKey(r, i) === cursor));

  useEffect(() => {
    if (!active) return;
    const h = (e) => {
      if (e.defaultPrevented || typing(e) || e.metaKey || e.ctrlKey || e.altKey || !sorted.length || e.target.closest?.('.tree, .palette')) return;
      let n = null;
      if (e.key === 'j' || e.key === 'ArrowDown') n = Math.min(sorted.length - 1, idx + 1);
      else if (e.key === 'k' || e.key === 'ArrowUp') n = Math.max(0, idx - 1);
      else if (e.key === 'Home') n = 0;
      else if (e.key === 'End') n = sorted.length - 1;
      else if (e.key === 'Enter') { onOpen?.(sorted[idx]); e.preventDefault(); return; }
      if (n != null) { e.preventDefault(); onCursor?.(rowKey(sorted[n], n), sorted[n]); }
    };
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  });

  useEffect(() => {
    const el = wrap.current?.querySelector('tr.cur');
    el?.scrollIntoView({ block: 'nearest' });
  }, [cursor]);

  if (!rows.length) return <div className="gridwrap"><p className="muted" style={{ padding: 12 }}>{empty}</p></div>;
  return (
    <div className="gridwrap" ref={wrap}>
      <table className="g">
        <thead><tr>
          {index && <th className="r idx">#</th>}
          {cols.map((c) => (
            <th key={c.key} className={c.r ? 'r' : ''} style={c.w ? { minWidth: c.w } : null}
              onClick={() => setSort(sort && sort[0] === c.key ? (sort[1] === 1 ? [c.key, -1] : null) : [c.key, 1])}
              title="Sort">{c.label}{sort && sort[0] === c.key ? (sort[1] === 1 ? ' ▲' : ' ▼') : ''}</th>))}
        </tr></thead>
        <tbody>{sorted.slice(0, 5000).map((r, i) => {
          const k = rowKey(r, i);
          return (
            <tr key={k} className={i === idx && cursor != null ? 'cur' : ''} onClick={() => onCursor?.(k, r)} onDoubleClick={() => onOpen?.(r)}>
              {index && <td className="r idx">{indexOffset + i + 1}</td>}
              {cols.map((c) => <td key={c.key} className={`${c.r ? 'r ' : ''}${c.cls || ''}`} title={typeof r[c.key] === 'string' ? r[c.key] : undefined}>{c.cell ? c.cell(r) : r[c.key] ?? ''}</td>)}
            </tr>);
        })}</tbody>
      </table>
    </div>
  );
}

// Frame used by the simple pages (sites list, new audit).
export function Frame({ rail, crumb, actions, status, children, onPalette }) {
  return (
    <div className="frame">
      <header className="appbar">
        <Link href="/" className="brand">Crawl workbench</Link>
        <div className="crumb">{crumb}</div>
        <button className="palette-btn" onClick={onPalette} title="Command palette">
          <span className="ph">Jump to a view, cause, problem or URL</span><kbd>Ctrl K</kbd>
        </button>
        {actions}
      </header>
      <nav className="rail">{rail}</nav>
      <main className="work">{children}</main>
      <footer className="statusbar">{status}<span className="right"><kbd>Ctrl K</kbd> commands <kbd>?</kbd> shortcuts</span></footer>
    </div>
  );
}

export function ThemeToggle() {
  const flip = () => {
    const el = document.documentElement;
    const dark = el.dataset.theme === 'dark' || (!el.dataset.theme && matchMedia('(prefers-color-scheme: dark)').matches);
    el.dataset.theme = dark ? 'light' : 'dark';
    try { localStorage.setItem('wb-theme', el.dataset.theme); } catch {}
  };
  return <button className="btn" onClick={flip} title="Switch light / dark (t)">Theme</button>;
}
