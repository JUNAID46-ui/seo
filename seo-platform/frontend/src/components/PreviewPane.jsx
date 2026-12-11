import { useEffect, useMemo, useRef, useState } from 'react';
import { fetchPreviewHtml } from '../lib/api.js';

const ZOOMS = [0.5, 0.65, 0.8, 1, 1.25];

/**
 * Live preview. The HTML comes from the same Blade template that renders the
 * PDF, so layout, fonts and colours match. It runs in a sandboxed iframe
 * (no scripts, opaque origin).
 */
export default function PreviewPane({ doc, logo, onOpenPdf, busy }) {
  const [html, setHtml] = useState('');
  const [state, setState] = useState('idle');
  const [error, setError] = useState('');
  const [zoom, setZoom] = useState(() => (window.innerWidth < 1400 ? 0.65 : 0.8));
  const timer = useRef(null);
  const controller = useRef(null);
  const key = useMemo(() => JSON.stringify(doc) + (logo ? logo.length : 0), [doc, logo]);

  useEffect(() => {
    window.clearTimeout(timer.current);
    const hex = /^#[0-9A-Fa-f]{6}$/;
    if (!hex.test(doc.accent) || (doc.secondary && !hex.test(doc.secondary))) return undefined; // wait for a full colour
    timer.current = window.setTimeout(async () => {
      controller.current?.abort();
      const ctl = new AbortController();
      controller.current = ctl;
      setState('loading');
      try {
        const next = await fetchPreviewHtml(doc, logo, ctl.signal);
        setHtml(next);
        setError('');
        setState('ready');
      } catch (e) {
        if (e.name === 'AbortError') return;
        setError(e.message === 'Failed to fetch' ? 'Cannot reach the PDF API. Check that the backend is running and VITE_API_BASE_URL is correct.' : e.message);
        setState('error');
      }
    }, 650);
    return () => window.clearTimeout(timer.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  // Abort a preview request still in flight when the pane unmounts.
  useEffect(() => () => { window.clearTimeout(timer.current); controller.current?.abort(); }, []);

  const zi = ZOOMS.indexOf(zoom);
  const srcDoc = useMemo(() => (html ? html.replace('</head>', `<style>html{zoom:${zoom}}</style></head>`) : ''), [html, zoom]);

  return (
    <main className="canvas">
      <div className="canvas-bar">
        <span className={`live-dot ${state}`} />
        <span className="canvas-status">
          {state === 'loading' && 'Updating preview…'}
          {state === 'ready' && 'Live preview · rendered by the PDF template'}
          {state === 'error' && 'Preview unavailable'}
          {state === 'idle' && 'Starting preview…'}
        </span>
        <span className="canvas-spacer" />
        <div className="zoom" role="group" aria-label="Zoom">
          <button onClick={() => setZoom(ZOOMS[Math.max(0, zi - 1)])} disabled={zi <= 0} aria-label="Zoom out">−</button>
          <span>{Math.round(zoom * 100)}%</span>
          <button onClick={() => setZoom(ZOOMS[Math.min(ZOOMS.length - 1, zi + 1)])} disabled={zi >= ZOOMS.length - 1} aria-label="Zoom in">+</button>
        </div>
        <button className="btn ghost sm" onClick={onOpenPdf} disabled={!!busy}>{busy === 'preview' ? 'Rendering…' : 'Exact PDF preview'}</button>
      </div>
      <div className="canvas-stage">
        {error && <div className="canvas-error"><b>Preview unavailable</b><p>{error}</p></div>}
        {!srcDoc && !error && (
          <div className="canvas-empty">
            <b>Live preview</b>
            <p>Your document preview appears here, rendered by the same template as the exported PDF. Ask the AI Chat to make a document.</p>
          </div>
        )}
        {srcDoc && <iframe title="Document preview" sandbox="" srcDoc={srcDoc} className={state === 'loading' ? 'dim' : ''} />}
      </div>
      <div className="canvas-foot">Page breaks are marked in the preview. The exported PDF has the final pagination.</div>
    </main>
  );
}
