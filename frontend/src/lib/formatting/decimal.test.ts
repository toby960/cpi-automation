import { describe, expect, it } from 'vitest'

import { isDecimal, lineTotal, sumAmounts } from './decimal'

describe('decimal preview math', () => {
  it('matches the server rounding (half up at line level)', () => {
    expect(lineTotal('100', '120.00')).toBe('12000.00')
    expect(lineTotal('3', '33.3333')).toBe('100.00')
    expect(lineTotal('200', '0.3333')).toBe('66.66')
    expect(lineTotal('1', '0.005')).toBe('0.01')
    expect(lineTotal('abc', '1')).toBeNull()
  })

  it('never uses floating point', () => {
    expect(lineTotal('0.1', '0.2')).toBe('0.02')
    expect(sumAmounts(['0.10', '0.20'])).toBe('0.30') // 0.1 + 0.2 !== 0.3 in floats
    expect(sumAmounts(['90071992547409931.23', '1.00'])).toBe('90071992547409932.23')
  })

  it('validates scale', () => {
    expect(isDecimal('1.25', 2)).toBe(true)
    expect(isDecimal('1.255', 2)).toBe(false)
    expect(isDecimal('1e5', 2)).toBe(false)
  })
})
