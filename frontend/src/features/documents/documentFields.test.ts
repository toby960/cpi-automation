import { describe, expect, it } from 'vitest'

import { invoiceGaps } from './documentFields'

describe('invoiceGaps (INV-04)', () => {
  it('names what an invoice extraction lacks to become an invoice', () => {
    expect(invoiceGaps({ invoice_number: 'INV-1', total_amount: '10.00', line_items: [{ quantity: '1', unit_price: '10' }] })).toEqual([])
    expect(invoiceGaps({ invoice_number: ' ', total_amount: '', line_items: [] })).toEqual(['an invoice number', 'a total', 'at least one line item'])
    expect(invoiceGaps({ invoice_number: 'X', total_amount: '1', line_items: [{ quantity: '', unit_price: '1' }] })).toEqual(['a quantity and unit price on every line'])
    expect(invoiceGaps(null)).toHaveLength(3)
  })
})
