import { useCallback, useEffect, useRef, useState } from 'react';
import './PdfGenerator.css';
import { categoryName, newDocument } from './lib/document.js';
import { applyAiPatch } from './lib/aiChat.js';
import AiChat from './components/AiChat.jsx';
import { loadSaved, save } from './lib/storage.js';
import { fetchPdf } from './lib/api.js';
import PreviewPane from './components/PreviewPane.jsx';

// Chat-only Studio: the whole frontend is one chat thread plus a
// preview of what the chat built. All parsing, design, RAG and
// research happen on the backend (POST /api/ai-chat). There are no
// sidebar panels, no editors and no local engines in this file.
const slug = (t) => (t || 'document').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'document';

export default function PdfGenerator() {
  const saved = useRef(loadSaved());
  const [doc, setDoc] = useState(() => saved.current?.doc || newDocument('proposal'));
  const [logo, setLogo] = useState(() => saved.current?.logo || '');
  const [busy, setBusy] = useState('');
  const [toast, setToast] = useState(null);
  const [pdfUrl, setPdfUrl] = useState('');
  const [savedAt, setSavedAt] = useState(null);

  const notify = useCallback((message, tone = 'ok') => setToast({ message, tone, at: Date.now() }), []);
  // AI Chat: merge a server patch into the document. Starter content
  // for a new type comes from the patch itself; sections are never
  // wiped unless the patch says replace.
  const applyPatch = useCallback((patch) => { setDoc((d) => applyAiPatch(d, patch)); }, []);

  // Autosave (debounced, local history only)
  useEffect(() => {
    const t = setTimeout(() => { if (save(doc, logo)) setSavedAt(new Date()); }, 500);
    return () => clearTimeout(t);
  }, [doc, logo]);

  useEffect(() => { if (!toast) return undefined; const t = setTimeout(() => setToast(null), 5000); return () => clearTimeout(t); }, [toast]);
  useEffect(() => () => pdfUrl && URL.revokeObjectURL(pdfUrl), [pdfUrl]);

  function onNew() {
    if (!window.confirm('Start a new document? This clears the current one from this browser.')) return;
    setDoc(newDocument('proposal'));
    setLogo('');
  }

  function validate() {
    if (!doc.title.trim()) return 'Please enter a document title. Ask the chat to set one, for example: "Title: Sales Report".';
    if (doc.category !== 'invoice' && !doc.sections.length) return 'The document has no sections yet. Ask the chat to build them first.';
    if (doc.sections.some((s) => !s.heading.trim())) return 'Every section needs a heading.';
    if (doc.category === 'invoice' && !doc.invoice.items.some((i) => i.description.trim())) return 'Add at least one invoice line with a description.';
    return '';
  }

  async function generate(mode) {
    const problem = validate();
    if (problem) { notify(problem, 'error'); return; }
    setBusy(mode);
    const ctl = new AbortController();
    const timeout = setTimeout(() => ctl.abort(), 90000);
    try {
      const blob = await fetchPdf(doc, logo, { preview: mode === 'preview', signal: ctl.signal });
      const url = URL.createObjectURL(blob);
      if (mode === 'preview') {
        setPdfUrl(url);
      } else {
        const a = Object.assign(document.createElement('a'), { href: url, download: `${slug(doc.title)}.pdf` });
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1500);
        notify('PDF exported.');
      }
    } catch (err) {
      notify(err.name === 'AbortError' ? 'PDF generation timed out. Please try again.' : (err.message === 'Failed to fetch' ? 'Cannot reach the PDF API.' : err.message), 'error');
    } finally {
      clearTimeout(timeout);
      setBusy('');
    }
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand"><span className="brand-mark">P</span><span><b>Paperform</b><small>Document Studio</small></span></div>
        <div className="doc-name">
          <span className="doc-type">{categoryName(doc.category)}</span>
          <b title={doc.title}>{doc.title || 'Untitled document'}</b>
          <span className="save-state">{savedAt ? `Saved in this browser ${savedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : 'Not saved yet'}</span>
        </div>
        <div className="top-actions">
          <button className="btn primary" onClick={() => generate('download')} disabled={!!busy}>{busy === 'download' ? 'Exporting…' : 'Export PDF ↓'}</button>
        </div>
      </header>

      <div className="workspace">
        <aside className="chat-col">
          <AiChat doc={doc} applyPatch={applyPatch} notify={notify} onNew={onNew} />
        </aside>

        <PreviewPane doc={doc} logo={logo} busy={busy} onOpenPdf={() => generate('preview')} />
      </div>

      {toast && (
        <div className={`toast ${toast.tone}`} role="status">
          <span>{toast.message}</span>
          <button onClick={() => setToast(null)} aria-label="Dismiss">×</button>
        </div>
      )}

      {pdfUrl && (
        <div className="pdf-modal" role="dialog" aria-modal="true" aria-label="PDF preview">
          <div className="pdf-modal-head">
            <div><b>Exact PDF preview</b><small>This is the final output from the PDF engine.</small></div>
            <div className="row-gap">
              <a className="btn ghost sm" href={pdfUrl} download={`${slug(doc.title)}.pdf`}>Download</a>
              <button className="btn primary sm" onClick={() => setPdfUrl('')}>Close</button>
            </div>
          </div>
          <iframe title="PDF preview" src={pdfUrl} />
        </div>
      )}
    </div>
  );
}
