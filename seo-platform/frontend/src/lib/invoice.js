import { CURRENCIES } from '../data/catalog.js';

const minor = (v) => Math.round(Math.max(0, parseFloat(v) || 0) * 100);

/** Mirrors backend InvoiceCalculator so the editor shows the same totals. */
export function invoiceTotals(invoice) {
  const symbol = CURRENCIES[invoice.currency] ?? '';
  const fmt = (m) => symbol + (m / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  let subtotal = 0;
  const lines = invoice.items.map((item) => {
    const qty = Math.round((parseFloat(item.quantity) || 0) * 100) / 100;
    const amount = item.description.trim() ? Math.round(qty * minor(item.unit_price)) : 0;
    subtotal += amount;
    return fmt(amount);
  });
  const discount = Math.min(minor(invoice.discount), subtotal);
  const rate = Math.min(100, Math.max(0, parseFloat(invoice.tax_rate) || 0));
  const tax = Math.round(((subtotal - discount) * rate) / 100);
  const total = subtotal - discount + tax;
  const paid = Math.min(minor(invoice.amount_paid), total);
  return { lines, subtotal: fmt(subtotal), discount: fmt(discount), tax: fmt(tax), total: fmt(total), paid: fmt(paid), balance: fmt(total - paid), hasDiscount: discount > 0, hasTax: rate > 0, hasPaid: paid > 0 };
}
