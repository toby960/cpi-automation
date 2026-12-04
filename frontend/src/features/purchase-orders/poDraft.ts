import type { PODetail } from '../../lib/api/types'
import { isDecimal } from '../../lib/formatting/decimal'

export interface LineDraft {
  id?: string
  material_id: string
  description: string
  quantity_ordered: string
  unit_of_measure: string
  unit_price: string
  cost_code_id: string
}

export interface PODraft {
  project_id: string
  vendor_id: string
  expected_delivery_date: string
  delivery_address: string
  payment_terms: string
  tax_amount: string
  shipping_amount: string
  notes: string
  reason: string
  lines: LineDraft[]
}

export const EMPTY_LINE: LineDraft = {
  material_id: '',
  description: '',
  quantity_ordered: '',
  unit_of_measure: '',
  unit_price: '',
  cost_code_id: '',
}

export function draftFromPO(po: PODetail): PODraft {
  return {
    project_id: po.project.id,
    vendor_id: po.vendor.id,
    expected_delivery_date: po.expected_delivery_date ?? '',
    delivery_address: po.delivery_address ?? '',
    payment_terms: po.payment_terms ?? '',
    tax_amount: po.tax_amount ?? '0.00',
    shipping_amount: po.shipping_amount ?? '0.00',
    notes: po.notes ?? '',
    reason: '',
    lines: po.lines.map((l) => ({
      id: l.id,
      material_id: l.material_id ?? '',
      description: l.description,
      quantity_ordered: l.quantity_ordered,
      unit_of_measure: l.unit_of_measure,
      unit_price: l.unit_price ?? '',
      cost_code_id: l.cost_code_id ?? '',
    })),
  }
}

const blank = (v: string) => (v.trim() === '' ? null : v.trim())

export function payloadFromDraft(d: PODraft, mode: 'create' | 'edit' | 'revise'): Record<string, unknown> {
  const lines = d.lines.map((l) => ({
    ...(l.id ? { id: l.id } : {}),
    material_id: blank(l.material_id),
    description: l.description.trim(),
    quantity_ordered: l.quantity_ordered.trim(),
    unit_of_measure: l.unit_of_measure.trim(),
    unit_price: l.unit_price.trim(),
    cost_code_id: blank(l.cost_code_id),
  }))
  const header = {
    expected_delivery_date: blank(d.expected_delivery_date),
    delivery_address: blank(d.delivery_address),
    payment_terms: blank(d.payment_terms),
    tax_amount: blank(d.tax_amount) ?? '0',
    shipping_amount: blank(d.shipping_amount) ?? '0',
    notes: blank(d.notes),
  }
  if (mode === 'create') return { project_id: d.project_id, vendor_id: d.vendor_id, ...header, lines }
  if (mode === 'revise') return { ...header, reason: d.reason.trim(), lines }
  return { project_id: d.project_id, vendor_id: d.vendor_id, ...header, lines }
}

export function draftErrors(d: PODraft, mode: 'create' | 'edit' | 'revise'): string[] {
  const errors: string[] = []
  if (mode !== 'revise' && !d.project_id) errors.push('Choose a project')
  if (mode !== 'revise' && !d.vendor_id) errors.push('Choose a vendor')
  if (mode === 'revise' && d.reason.trim().length < 3) errors.push('Give a reason for the change order')
  if (d.lines.length === 0) errors.push('Add at least one line')
  d.lines.forEach((l, i) => {
    const n = i + 1
    if (!l.description.trim()) errors.push(`Line ${n}: description is required`)
    if (!isDecimal(l.quantity_ordered, 4) || Number(l.quantity_ordered) <= 0)
      errors.push(`Line ${n}: quantity must be a positive number (max 4 decimals)`)
    if (!l.unit_of_measure.trim()) errors.push(`Line ${n}: unit is required`)
    if (!isDecimal(l.unit_price, 4)) errors.push(`Line ${n}: unit price must be a number (max 4 decimals)`)
  })
  for (const [label, v] of [
    ['Tax', d.tax_amount],
    ['Shipping', d.shipping_amount],
  ] as const) {
    if (v.trim() && !isDecimal(v, 2)) errors.push(`${label} must be an amount like 120.00`)
  }
  return errors
}
