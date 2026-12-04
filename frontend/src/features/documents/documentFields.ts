import type { DocumentType } from '../../lib/api/types'

export type FieldKind = 'text' | 'date' | 'money' | 'currency' | 'int'

export interface HeaderField {
  name: string
  label: string
  kind: FieldKind
  critical?: boolean
}

export interface LineColumn {
  name: string
  label: string
  kind: FieldKind
}

export const DOCUMENT_TYPE_LABELS: Record<DocumentType, string> = {
  invoice: 'Invoice',
  purchase_order: 'Purchase order',
  quotation: 'Quotation',
  delivery_ticket: 'Delivery ticket',
  receipt: 'Receipt',
  credit_note: 'Credit note',
  other: 'Other',
}

// Mirrors backend/app/ai/schemas/extraction.py (v1 schemas). `critical` matches CRITICAL_FIELDS.
export const HEADER_FIELDS: Partial<Record<DocumentType, HeaderField[]>> = {
  invoice: [
    { name: 'vendor_name', label: 'Vendor', kind: 'text', critical: true },
    { name: 'invoice_number', label: 'Invoice number', kind: 'text', critical: true },
    { name: 'invoice_date', label: 'Invoice date', kind: 'date', critical: true },
    { name: 'due_date', label: 'Due date', kind: 'date' },
    { name: 'purchase_order_number', label: 'PO number', kind: 'text' },
    { name: 'currency', label: 'Currency', kind: 'currency', critical: true },
    { name: 'subtotal', label: 'Subtotal', kind: 'money' },
    { name: 'tax_amount', label: 'Tax', kind: 'money' },
    { name: 'shipping_amount', label: 'Shipping', kind: 'money' },
    { name: 'discount_amount', label: 'Discount', kind: 'money' },
    { name: 'total_amount', label: 'Total', kind: 'money', critical: true },
    { name: 'vendor_address', label: 'Vendor address', kind: 'text' },
  ],
  quotation: [
    { name: 'vendor_name', label: 'Vendor', kind: 'text', critical: true },
    { name: 'quote_number', label: 'Quote number', kind: 'text', critical: true },
    { name: 'quote_date', label: 'Quote date', kind: 'date' },
    { name: 'valid_until', label: 'Valid until', kind: 'date' },
    { name: 'delivery_days', label: 'Delivery days', kind: 'int' },
    { name: 'payment_terms', label: 'Payment terms', kind: 'text' },
    { name: 'currency', label: 'Currency', kind: 'currency', critical: true },
    { name: 'subtotal', label: 'Subtotal', kind: 'money' },
    { name: 'tax_amount', label: 'Tax', kind: 'money' },
    { name: 'shipping_amount', label: 'Shipping', kind: 'money' },
    { name: 'total_amount', label: 'Total', kind: 'money', critical: true },
  ],
  purchase_order: [
    { name: 'vendor_name', label: 'Vendor', kind: 'text', critical: true },
    { name: 'po_number', label: 'PO number', kind: 'text', critical: true },
    { name: 'order_date', label: 'Order date', kind: 'date' },
    { name: 'expected_delivery_date', label: 'Expected delivery', kind: 'date' },
    { name: 'currency', label: 'Currency', kind: 'currency', critical: true },
    { name: 'subtotal', label: 'Subtotal', kind: 'money' },
    { name: 'tax_amount', label: 'Tax', kind: 'money' },
    { name: 'shipping_amount', label: 'Shipping', kind: 'money' },
    { name: 'total_amount', label: 'Total', kind: 'money', critical: true },
  ],
  delivery_ticket: [
    { name: 'vendor_name', label: 'Vendor', kind: 'text', critical: true },
    { name: 'delivery_number', label: 'Delivery number', kind: 'text' },
    { name: 'purchase_order_number', label: 'PO number', kind: 'text', critical: true },
    { name: 'delivery_date', label: 'Delivery date', kind: 'date', critical: true },
  ],
}

const PRICED_LINES: LineColumn[] = [
  { name: 'description', label: 'Description', kind: 'text' },
  { name: 'quantity', label: 'Qty', kind: 'money' },
  { name: 'unit_of_measure', label: 'Unit', kind: 'text' },
  { name: 'unit_price', label: 'Unit price', kind: 'money' },
  { name: 'line_total', label: 'Line total', kind: 'money' },
]

export const LINE_COLUMNS: Partial<Record<DocumentType, LineColumn[]>> = {
  invoice: PRICED_LINES,
  purchase_order: PRICED_LINES,
  quotation: [...PRICED_LINES, { name: 'lead_time', label: 'Lead time', kind: 'text' }],
  delivery_ticket: [
    { name: 'description', label: 'Description', kind: 'text' },
    { name: 'quantity_delivered', label: 'Qty delivered', kind: 'money' },
    { name: 'unit_of_measure', label: 'Unit', kind: 'text' },
    { name: 'condition_notes', label: 'Condition', kind: 'text' },
  ],
}

export const CONFIDENCE_THRESHOLD = 0.9

const DECIMAL_RE = /^-?\d{1,16}(\.\d{1,6})?$/

/** Client-side check mirroring the server's decimal-string contract. */
export function fieldError(kind: FieldKind, value: string): string | null {
  const v = value.trim()
  if (!v) return null
  if (kind === 'money' && !DECIMAL_RE.test(v)) return 'Use a plain number, e.g. 1250.00'
  if (kind === 'int' && !/^\d+$/.test(v)) return 'Whole number'
  if (kind === 'currency' && !/^[A-Z]{3}$/.test(v)) return '3-letter code, e.g. USD'
  if (kind === 'date' && !/^\d{4}-\d{2}-\d{2}$/.test(v)) return 'Date as YYYY-MM-DD'
  return null
}

/** Convert edited string values back to the API shape (empty -> null, int -> number). */
export function toApiValue(kind: FieldKind, value: string): string | number | null {
  const v = value.trim()
  if (!v) return null
  return kind === 'int' ? Number.parseInt(v, 10) : v
}

/** What an invoice extraction lacks to become an invoice (INV-04): a number and at least one line. */
export function invoiceGaps(data: Record<string, unknown> | null | undefined): string[] {
  const gaps: string[] = []
  const number = data?.invoice_number
  if (typeof number !== 'string' || !number.trim()) gaps.push('an invoice number')
  const total = data?.total_amount
  if (total === null || total === undefined || String(total).trim() === '') gaps.push('a total')
  const lines = data?.line_items
  if (!Array.isArray(lines) || lines.length === 0) gaps.push('at least one line item')
  else if ((lines as Record<string, unknown>[]).some((l) => !String(l.quantity ?? '').trim() || !String(l.unit_price ?? '').trim()))
    gaps.push('a quantity and unit price on every line')
  return gaps
}
