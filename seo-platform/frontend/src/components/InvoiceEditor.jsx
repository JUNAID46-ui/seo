import { useState } from 'react';
import { CURRENCIES, LIMITS } from '../data/catalog.js';
import { parseCsv, rowsToInvoiceItems } from '../lib/csv.js';
import { invoiceTotals } from '../lib/invoice.js';
import { uid } from '../lib/document.js';
import { Field, Group } from './ui.jsx';

export default function InvoiceEditor({ invoice, onChange }) {
  const [paste, setPaste] = useState(null);
  const totals = invoiceTotals(invoice);
  const set = (patch) => onChange({ ...invoice, ...patch });
  const setItem = (i, patch) => set({ items: invoice.items.map((it, j) => (j === i ? { ...it, ...patch } : it)) });
  const addItem = () => invoice.items.length < LIMITS.invoiceItems
    && set({ items: [...invoice.items, { id: uid('item'), description: '', details: '', quantity: '1', unit_price: '0' }] });
  const removeItem = (i) => set({ items: invoice.items.length > 1 ? invoice.items.filter((_, j) => j !== i) : invoice.items });

  function importRows() {
    const items = rowsToInvoiceItems(parseCsv(paste), uid).filter((i) => i.description);
    if (items.length) set({ items: [...invoice.items.filter((i) => i.description.trim()), ...items].slice(0, LIMITS.invoiceItems) });
    setPaste(null);
  }

  return (
    <>
      <Group title="Invoice details">
        <div className="grid-2">
          <Field label="Invoice number"><input className="input" value={invoice.number} maxLength={40} onChange={(e) => set({ number: e.target.value })} /></Field>
          <Field label="Due date"><input className="input" type="date" value={invoice.due_date} onChange={(e) => set({ due_date: e.target.value })} /></Field>
          <Field label="Currency">
            <select className="input" value={invoice.currency} onChange={(e) => set({ currency: e.target.value })}>
              {Object.keys(CURRENCIES).map((c) => <option key={c}>{c}</option>)}
            </select>
          </Field>
          <Field label="Tax label"><input className="input" value={invoice.tax_label} maxLength={30} onChange={(e) => set({ tax_label: e.target.value })} placeholder="VAT, GST, Sales tax" /></Field>
          <Field label="Tax rate %"><input className="input" type="number" min="0" max="100" step="0.01" value={invoice.tax_rate} onChange={(e) => set({ tax_rate: e.target.value })} /></Field>
          <Field label="Discount (amount)"><input className="input" type="number" min="0" step="0.01" value={invoice.discount} onChange={(e) => set({ discount: e.target.value })} /></Field>
          <Field label="Amount already paid"><input className="input" type="number" min="0" step="0.01" value={invoice.amount_paid} onChange={(e) => set({ amount_paid: e.target.value })} /></Field>
        </div>
      </Group>

      <Group title={`Line items (${invoice.items.length})`}
        action={<span className="group-actions">
          <button className="link-btn" onClick={() => setPaste(paste === null ? '' : null)}>⇪ Paste rows</button>
          <button className="link-btn" onClick={addItem}>+ Add item</button>
        </span>}>
        {paste !== null && (
          <div className="paste-box">
            <small className="field-hint">One item per row: description, quantity, unit price, details (optional). Copy straight from a spreadsheet.</small>
            <textarea className="input mono" rows={4} value={paste} onChange={(e) => setPaste(e.target.value)} placeholder={'Logo design,1,850\nBrand guidelines,1,600,PDF and source files'} />
            <div className="row-end"><button className="btn ghost sm" onClick={() => setPaste(null)}>Cancel</button><button className="btn primary sm" onClick={importRows} disabled={!paste.trim()}>Add rows</button></div>
          </div>
        )}
        <div className="items">
          {invoice.items.map((item, i) => (
            <div className="item" key={item.id}>
              <div className="item-main">
                <input className="input" placeholder="Description" value={item.description} maxLength={200} onChange={(e) => setItem(i, { description: e.target.value })} />
                <input className="input subtle" placeholder="Details (optional)" value={item.details} maxLength={400} onChange={(e) => setItem(i, { details: e.target.value })} />
              </div>
              <div className="item-nums">
                <input className="input" type="number" min="0" step="0.01" aria-label="Quantity" value={item.quantity} onChange={(e) => setItem(i, { quantity: e.target.value })} />
                <span>×</span>
                <input className="input" type="number" min="0" step="0.01" aria-label="Unit price" value={item.unit_price} onChange={(e) => setItem(i, { unit_price: e.target.value })} />
                <b className="item-amount">{totals.lines[i]}</b>
                <button className="icon-btn" onClick={() => removeItem(i)} aria-label="Remove item" disabled={invoice.items.length === 1}>✕</button>
              </div>
            </div>
          ))}
        </div>
        <dl className="totals">
          <div><dt>Subtotal</dt><dd>{totals.subtotal}</dd></div>
          {totals.hasDiscount && <div><dt>Discount</dt><dd>−{totals.discount}</dd></div>}
          {totals.hasTax && <div><dt>{invoice.tax_label || 'Tax'} ({invoice.tax_rate}%)</dt><dd>{totals.tax}</dd></div>}
          <div className="strong"><dt>Total</dt><dd>{totals.total}</dd></div>
          {totals.hasPaid && <div><dt>Paid</dt><dd>−{totals.paid}</dd></div>}
          <div className="balance"><dt>Balance due</dt><dd>{totals.balance}</dd></div>
        </dl>
      </Group>

      <Group title="Payment & notes">
        <Field label="Payment details"><textarea className="input" rows={3} maxLength={1000} value={invoice.payment_details} onChange={(e) => set({ payment_details: e.target.value })} /></Field>
        <Field label="Notes"><textarea className="input" rows={2} maxLength={2000} value={invoice.notes} onChange={(e) => set({ notes: e.target.value })} /></Field>
      </Group>
    </>
  );
}
