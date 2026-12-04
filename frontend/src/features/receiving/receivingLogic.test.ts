import { describe, expect, it } from 'vitest'

import { EMPTY_ENTRY, defaultAccepted, validateEntry } from './receivingLogic'

const entry = (p: Partial<typeof EMPTY_ENTRY>) => ({ ...EMPTY_ENTRY, ...p })

describe('defaultAccepted (UI-09)', () => {
  it('is delivered minus damaged minus rejected, exactly', () => {
    expect(defaultAccepted(entry({ delivered: '10', damaged: '5' }))).toBe('5')
    expect(defaultAccepted(entry({ delivered: '10.5', damaged: '0.25', rejected: '0.0001' }))).toBe('10.2499')
    expect(defaultAccepted(entry({ delivered: '40' }))).toBe('40')
  })
  it('is null when nothing was delivered, the input is invalid or the result is negative', () => {
    expect(defaultAccepted(entry({}))).toBeNull()
    expect(defaultAccepted(entry({ delivered: 'ten' }))).toBeNull()
    expect(defaultAccepted(entry({ delivered: '2', damaged: '3' }))).toBeNull()
  })
})

describe('validateEntry', () => {
  it('names the field to fix', () => {
    expect(validateEntry(entry({ delivered: '10', damaged: '5' }))).toBeNull()
    expect(validateEntry(entry({ delivered: '10', damaged: '6', rejected: '5' }))?.field).toBe('damaged')
    expect(validateEntry(entry({ delivered: '10', accepted: '10', damaged: '5' }))?.field).toBe('accepted')
    expect(validateEntry(entry({ delivered: 'x' }))?.field).toBe('delivered')
    expect(validateEntry(entry({ delivered: '1', rejected: '-1' }))?.field).toBe('rejected')
  })
})
