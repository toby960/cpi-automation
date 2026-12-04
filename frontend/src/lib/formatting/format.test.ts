import { describe, expect, it } from 'vitest'

import { formatDate, formatMoney, formatUnitPrice, humanize, prettyText } from './format'

describe('formatMoney', () => {
  it.each([
    ['12000.00', '$12,000.00'],
    ['255000.5', '$255,000.50'],
    ['0', '$0.00'],
    ['-1234567.89', '-$1,234,567.89'],
    ['90071992547409931.23', '$90,071,992,547,409,931.23'], // beyond float precision, still exact
  ])('%s -> %s', (input, expected) => {
    expect(formatMoney(input)).toBe(expected)
  })

  it('handles empty and other currencies', () => {
    expect(formatMoney(null)).toBe('—')
    expect(formatMoney('10.00', 'CAD')).toBe('CAD 10.00')
  })
})

describe('formatDate', () => {
  it('does not shift date-only values across timezones', () => {
    expect(formatDate('2026-03-01')).toBe('Mar 1, 2026')
    expect(formatDate(null)).toBe('—')
  })
})

it('humanize', () => {
  expect(humanize('on_hold')).toBe('On hold')
})

describe('prettyText', () => {
  it('formats amounts and trims 4-decimal quantities in server sentences', () => {
    expect(prettyText('Approval needed: Invoice for USD 9000.00')).toBe('Approval needed: Invoice for $9,000.00')
    expect(prettyText('Billed 100.0000 ea but accepted 75.5000 ea')).toBe('Billed 100 ea but accepted 75.5 ea')
    expect(prettyText('Unit price 126.00 vs 120.00 (5%)')).toBe('Unit price 126.00 vs 120.00 (5%)')
  })
})

describe('formatUnitPrice', () => {
  it('keeps meaningful sub-cent digits and at least two decimals', () => {
    expect(formatUnitPrice('0.3350')).toBe('$0.335')
    expect(formatUnitPrice('120.0000')).toBe('$120.00')
    expect(formatUnitPrice('1250.5')).toBe('$1,250.50')
    expect(formatUnitPrice(null)).toBe('—')
  })
})
