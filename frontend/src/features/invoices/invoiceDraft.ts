import { isDecimal, lineTotal, sumAmounts } from '../../lib/formatting/decimal'
import type { InvoiceDetail } from '../../lib/api/types'
import { qty } from '../../lib/formatting/format'

/** Manual invoice entry / correction (INV-04, INV-08). The server re-validates and re-matches. */
export interface InvoiceLineDraft {
  description: string
  quantity: string
  unit_of_measure: string
  unit_price: string
  purchase_order_line_id: string
  /** Kept as-is so a correction never drops the catalogue link (INV-21). */
  material_id?: string
}

export interface InvoiceDraft {
  invoice_number: string
  vendor_id: string
  purchase_order_id: string
  invoice_date: string
  due_date: string
  tax_amount: string
  shipping_amount: string
  discount_amount: string
  total_amount: string
  lines: InvoiceLineDraft[]
}

export const EMPTY_INVOICE_LINE: InvoiceLineDraft = { description: '', quantity: '', unit_of_measure: '', unit_price: '', purchase_order_line_id: '' }

export const EMPTY_INVOICE: InvoiceDraft = {
  invoice_number: '',
  vendor_id: '',
  purchase_order_id: '',
  invoice_date: '',
  due_date: '',
  tax_amount: '0.00',
  shipping_amount: '0.00',
  discount_amount: '0.00',
  total_amount: '',
  lines: [{ ...EMPTY_INVOICE_LINE }],
}

export function draftFromInvoice(d: InvoiceDetail): InvoiceDraft {
  return {
    invoice_number: d.invoice_number,
    vendor_id: d.vendor_id ?? '',
    purchase_order_id: d.purchase_order_id ?? '',
    invoice_date: d.invoice_date ?? '',
    due_date: d.due_date ?? '',
    tax_amount: d.tax_amount,
    shipping_amount: d.shipping_amount,
    discount_amount: d.discount_amount,
    total_amount: d.total_amount,
    lines: d.lines.map((l) => ({
      description: l.description,
      quantity: qty(l.quantity),
      unit_of_measure: l.unit_of_measure ?? '',
      unit_price: qty(l.unit_price),
      purchase_order_line_id: l.purchase_order_line_id ?? '',
      material_id: l.material_id ?? '',
    })),
  }
}

export type InvoiceErrors = Partial<Record<keyof Omit<InvoiceDraft, 'lines'>, string>> & { lines?: Record<number, Partial<Record<keyof InvoiceLineDraft, string>>> }

const MONEY = (v: string) => isDecimal(v.trim(), 2) && !v.trim().startsWith('-')

/** Client-side checks so obvious mistakes never need a server round trip. */
export function validateInvoice(d: InvoiceDraft, mode: 'create' | 'edit'): InvoiceErrors {
  const e: InvoiceErrors = {}
  if (!d.invoice_number.trim()) e.invoice_number = 'Invoice number is required'
  else if (d.invoice_number.trim().length > 100) e.invoice_number = 'Max 100 characters'
  if (mode === 'create' && !d.vendor_id) e.vendor_id = 'Choose the vendor'
  if (d.invoice_date && d.due_date && d.due_date < d.invoice_date) e.due_date = 'Due date is before the invoice date'
  for (const k of ['tax_amount', 'shipping_amount', 'discount_amount'] as const) {
    if (d[k].trim() && !MONEY(d[k])) e[k] = 'Enter an amount like 12.50'
  }
  if (!d.total_amount.trim()) e.total_amount = 'Total is required'
  else if (!MONEY(d.total_amount)) e.total_amount = 'Enter an amount like 1250.00'
  const lines: NonNullable<InvoiceErrors['lines']> = {}
  d.lines.forEach((l, i) => {
    const le: Partial<Record<keyof InvoiceLineDraft, string>> = {}
    if (!l.description.trim()) le.description = 'Description is required'
    if (!isDecimal(l.quantity.trim(), 4) || l.quantity.trim().startsWith('-')) le.quantity = 'Quantity must be a number'
    if (!isDecimal(l.unit_price.trim(), 4) || l.unit_price.trim().startsWith('-')) le.unit_price = 'Unit price must be a number'
    if (Object.keys(le).length) lines[i] = le
  })
  if (d.lines.length === 0) e.lines = { 0: { description: 'Add at least one line' } }
  else if (Object.keys(lines).length) e.lines = lines
  return e
}

export function hasErrors(e: InvoiceErrors): boolean {
  return Object.keys(e).length > 0
}

/** Lines + tax + shipping - discount, for the "does it add up?" preview. Null if any line is incomplete. */
export function computedTotal(d: InvoiceDraft): string | null {
  const totals = d.lines.map((l) => lineTotal(l.quantity, l.unit_price))
  if (totals.some((t) => t === null)) return null
  const subtotal = sumAmounts(totals)
  const discount = MONEY(d.discount_amount) ? d.discount_amount.trim() : '0'
  return sumAmounts([subtotal, d.tax_amount || '0', d.shipping_amount || '0', discount === '0' ? '0' : `-${discount}`])
}

function linePayload(l: InvoiceLineDraft) {
  return {
    description: l.description.trim(),
    quantity: l.quantity.trim(),
    unit_price: l.unit_price.trim(),
    unit_of_measure: l.unit_of_measure.trim() || null,
    purchase_order_line_id: l.purchase_order_line_id || null,
    material_id: l.material_id || null,
  }
}

export function createPayload(d: InvoiceDraft): Record<string, unknown> {
  return {
    invoice_number: d.invoice_number.trim(),
    vendor_id: d.vendor_id || null,
    purchase_order_id: d.purchase_order_id || null,
    invoice_date: d.invoice_date || null,
    due_date: d.due_date || null,
    tax_amount: d.tax_amount.trim() || '0',
    shipping_amount: d.shipping_amount.trim() || '0',
    discount_amount: d.discount_amount.trim() || '0',
    total_amount: d.total_amount.trim(),
    lines: d.lines.map(linePayload),
  }
}

/** Only what changed, so the audit trail records real corrections; "no PO" is an explicit null. */
export function patchPayload(before: InvoiceDraft, after: InvoiceDraft): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  const text = ['invoice_number', 'tax_amount', 'shipping_amount', 'discount_amount', 'total_amount'] as const
  for (const k of text) if (after[k].trim() !== before[k].trim()) out[k] = after[k].trim()
  const refs = ['vendor_id', 'purchase_order_id', 'invoice_date', 'due_date'] as const
  for (const k of refs) if (after[k] !== before[k]) out[k] = after[k] || null
  if (out.vendor_id === null) delete out.vendor_id // a recognised vendor is corrected, never cleared
  if (JSON.stringify(after.lines.map(linePayload)) !== JSON.stringify(before.lines.map(linePayload))) {
    out.lines = after.lines.map(linePayload)
  }
  return out
}

const str = (v: unknown) => (v === null || v === undefined ? '' : String(v))

/**
 * Pre-fill a manual invoice from a document's extraction (values are untrusted suggestions the
 * user checks). Vendor and PO are never guessed from printed text; the caller shows them as hints.
 */
export function draftFromExtraction(data: Record<string, unknown> | null | undefined): InvoiceDraft {
  if (!data) return { ...EMPTY_INVOICE, lines: [{ ...EMPTY_INVOICE_LINE }] }
  const items = Array.isArray(data.line_items) ? (data.line_items as Record<string, unknown>[]) : []
  return {
    ...EMPTY_INVOICE,
    invoice_number: str(data.invoice_number),
    invoice_date: /^\d{4}-\d{2}-\d{2}$/.test(str(data.invoice_date)) ? str(data.invoice_date) : '',
    due_date: /^\d{4}-\d{2}-\d{2}$/.test(str(data.due_date)) ? str(data.due_date) : '',
    tax_amount: str(data.tax_amount) || '0.00',
    shipping_amount: str(data.shipping_amount) || '0.00',
    discount_amount: str(data.discount_amount) || '0.00',
    total_amount: str(data.total_amount),
    lines: items.length
      ? items.map((li) => ({
          description: str(li.description),
          quantity: str(li.quantity),
          unit_of_measure: str(li.unit_of_measure),
          unit_price: str(li.unit_price),
          purchase_order_line_id: '',
        }))
      : [{ ...EMPTY_INVOICE_LINE }],
  }
}
