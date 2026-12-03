import { describe, expect, it } from 'vitest'

import { formatDate, formatMoney, humanize } from './format'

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
