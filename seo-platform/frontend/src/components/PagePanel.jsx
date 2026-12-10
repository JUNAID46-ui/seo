import { useRef } from 'react';
import { STATUSES } from '../data/catalog.js';
import { Field, Group, Segmented, Toggle } from './ui.jsx';

export default function PagePanel({ doc, set, logo, onLogo, onRemoveLogo, onExport, onImport, onReset }) {
  const importRef = useRef(null);
  const isInvoice = doc.category === 'invoice';
  return (
    <>
      <Group title="Page setup">
        <Field label="Paper size"><Segmented value={doc.paper} onChange={(v) => set({ paper: v })} options={['A4', 'Letter', 'Legal'].map((v) => ({ value: v, label: v }))} /></Field>
        <Field label="Orientation"><Segmented value={doc.orientation} onChange={(v) => set({ orientation: v })} options={[{ value: 'portrait', label: 'Portrait' }, { value: 'landscape', label: 'Landscape' }]} /></Field>
        <Field label="Status watermark" hint="Printed faintly across every content page.">
          <select className="input" value={doc.status} onChange={(e) => set({ status: e.target.value })}>
            {STATUSES.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </Field>
      </Group>
      <Group title="Document elements">
        <Toggle label="Cover page" note="Full-bleed title page" checked={doc.include_cover} onChange={(v) => set({ include_cover: v })} />
        {!isInvoice && <Toggle label="Table of contents" note="Lists every section" checked={doc.include_toc} onChange={(v) => set({ include_toc: v })} />}
        <Toggle label="Header, footer & page numbers" note="Shown on every content page" checked={doc.page_numbers} onChange={(v) => set({ page_numbers: v })} />
        {!isInvoice && <Toggle label="Acceptance & sign-off" note="Signature block for both parties" checked={doc.include_signoff} onChange={(v) => set({ include_signoff: v })} />}
        <Field label="Footer text" hint="Defaults to your company name and document type.">
          <input className="input" value={doc.footer_note} maxLength={120} onChange={(e) => set({ footer_note: e.target.value })} placeholder="e.g. Confidential · For Client Name only" />
        </Field>
      </Group>
      <Group title="Brand logo">
        <label className="upload">
          <input type="file" accept="image/png,image/jpeg" onChange={onLogo} />
          {logo ? <img src={logo} alt="Logo preview" /> : <span className="upload-icon">↑</span>}
          <span><b>{logo ? 'Replace logo' : 'Upload logo'}</b><small>PNG or JPG, up to 3 MB</small></span>
        </label>
        {logo && <button className="link-btn danger" onClick={onRemoveLogo}>Remove logo</button>}
      </Group>
      <Group title="Project file">
        <p className="muted-note">Your work autosaves in this browser. Export a project file to back it up or move it to another device.</p>
        <div className="row-gap">
          <button className="btn ghost sm" onClick={onExport}>Export .json</button>
          <button className="btn ghost sm" onClick={() => importRef.current?.click()}>Import .json</button>
          <input ref={importRef} type="file" accept="application/json,.json" hidden onChange={onImport} />
          <button className="btn ghost sm danger" onClick={onReset}>Start over</button>
        </div>
      </Group>
    </>
  );
}
