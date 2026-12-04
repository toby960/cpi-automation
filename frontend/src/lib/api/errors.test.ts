import { describe, expect, it } from 'vitest'

import { ApiError } from './client'
import { OUTAGE_MESSAGE, errorMessage, isOutage, isRetryable, shouldRetryQuery } from './errors'

const err = (status: number, message = 'x') => new ApiError(status, 'c', message, null)

describe('retry policy (UI-12)', () => {
  it('never retries permanent client errors, retries transient ones at most twice', () => {
    for (const s of [400, 401, 403, 404, 409, 422]) expect(shouldRetryQuery(0, err(s))).toBe(false)
    for (const s of [0, 408, 429, 500, 502, 503]) expect(shouldRetryQuery(0, err(s))).toBe(true)
    expect(shouldRetryQuery(2, err(503))).toBe(false)
    expect(isRetryable(new Error('boom'))).toBe(true)
  })

  it('describes outages in plain language and keeps 4xx messages', () => {
    expect(isOutage(err(502))).toBe(true)
    expect(errorMessage(err(502, 'Request failed (502)'))).toBe(OUTAGE_MESSAGE)
    expect(errorMessage(err(0))).toBe(OUTAGE_MESSAGE)
    expect(errorMessage(err(404, 'Invoice not found'))).toBe('Invoice not found')
    expect(errorMessage(err(500, 'Traceback...'))).not.toContain('Traceback')
  })
})
