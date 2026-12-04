import { describe, expect, it } from 'vitest'

import { EMPTY_INVOICE, type InvoiceDraft, computedTotal, createPayload, draftFromExtraction, hasErrors, patchPayload, validateInvoice } from './invoiceDraft'

const draft = (p: Partial<InvoiceDraft> = {}): InvoiceDraft => ({
  ...EMPTY_INVOICE,
  invoice_number: 'INV-1',
  vendor_id: 'v1',
  total_amount: '1260.00',
  tax_amount: '60.00',
  lines: [{ description: 'Beam', quantity: '10', unit_of_measure: 'ea', unit_price: '120', purchase_order_line_id: '' }],
  ...p,
})

describe('validateInvoice', () => {
  it('requires number, vendor (on create), total and complete lines', () => {
    const e = validateInvoice({ ...EMPTY_INVOICE }, 'create')
    expect(e.invoice_number).toBe('Invoice number is required')
    expect(e.vendor_id).toBe('Choose the vendor')
    expect(e.total_amount).toBe('Total is required')
    expect(e.lines?.[0]?.description).toBe('Description is required')
    expect(hasErrors(validateInvoice(draft(), 'create'))).toBe(false)
  })
  it('rejects negative or malformed money and a due date before the invoice date', () => {
    const e = validateInvoice(draft({ tax_amount: '-1', total_amount: '1e3', invoice_date: '2026-12-05', due_date: '2026-12-01' }), 'edit')
    expect(e.tax_amount).toBeDefined()
    expect(e.total_amount).toBeDefined()
    expect(e.due_date).toBe('Due date is before the invoice date')
  })
})

describe('computedTotal', () => {
  it('adds lines, tax and shipping and subtracts the discount exactly', () => {
    expect(computedTotal(draft({ shipping_amount: '15.50', discount_amount: '10.00' }))).toBe('1265.50')
    expect(computedTotal(draft({ lines: [{ description: 'x', quantity: '', unit_of_measure: '', unit_price: '1', purchase_order_line_id: '' }] }))).toBeNull()
  })
})

describe('payloads', () => {
  it('create sends nulls for blank optionals', () => {
    const p = createPayload(draft())
    expect(p.purchase_order_id).toBeNull()
    expect(p.invoice_date).toBeNull()
    expect(p.lines).toEqual([{ description: 'Beam', quantity: '10', unit_price: '120', unit_of_measure: 'ea', purchase_order_line_id: null, material_id: null }])
  })
  it('patch sends only changes; clearing the PO is an explicit null; vendor is never cleared', () => {
    const before = draft({ purchase_order_id: 'po1' })
    expect(patchPayload(before, before)).toEqual({})
    expect(patchPayload(before, { ...before, purchase_order_id: '' })).toEqual({ purchase_order_id: null })
    expect(patchPayload(before, { ...before, vendor_id: '' })).toEqual({})
    const changedLine = { ...before, lines: [{ ...before.lines[0]!, quantity: '9' }] }
    expect(Object.keys(patchPayload(before, changedLine))).toEqual(['lines'])
  })
})

describe('draftFromExtraction', () => {
  it('pre-fills what was read, never the vendor or PO, and drops malformed dates', () => {
    const d = draftFromExtraction({ vendor_name: 'ABC Steel', purchase_order_number: 'PO-1', invoice_number: '', invoice_date: '12/01/2026', total_amount: '900.00', line_items: [{ description: 'Beam', quantity: '7.5', unit_price: '120' }] })
    expect(d.vendor_id).toBe('')
    expect(d.purchase_order_id).toBe('')
    expect(d.invoice_date).toBe('')
    expect(d.total_amount).toBe('900.00')
    expect(d.lines[0]).toMatchObject({ description: 'Beam', quantity: '7.5', unit_price: '120' })
    expect(draftFromExtraction(null).lines).toHaveLength(1)
  })
})
