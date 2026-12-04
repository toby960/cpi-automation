import { describe, expect, it, vi } from 'vitest'

import { jsonResponse, mockFetch } from '../../test/utils'
import { ApiError, CSRF_HEADER, api } from './client'

describe('apiFetch', () => {
  it('echoes the CSRF cookie on unsafe methods only', async () => {
    document.cookie = 'cpa_csrf=token-123; path=/'
    const fetchMock = mockFetch(jsonResponse(200, { ok: 1 }), jsonResponse(200, { ok: 2 }))

    await api.get('/users/me')
    await api.post('/auth/logout')

    const getHeaders = new Headers(fetchMock.mock.calls[0]?.[1]?.headers)
    const postHeaders = new Headers(fetchMock.mock.calls[1]?.[1]?.headers)
    expect(getHeaders.get(CSRF_HEADER)).toBeNull()
    expect(postHeaders.get(CSRF_HEADER)).toBe('token-123')
    expect(fetchMock.mock.calls[1]?.[0]).toBe('/api/v1/auth/logout')
  })

  it('turns the error envelope into an ApiError', async () => {
    mockFetch(
      jsonResponse(403, {
        error: { code: 'permission_denied', message: 'Nope', request_id: 'req-1' },
      }),
    )
    const error = await api.get('/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 403, code: 'permission_denied', message: 'Nope', requestId: 'req-1' })
  })

  it('reports network failures without leaking internals', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(api.get('/x')).rejects.toMatchObject({ code: 'network_error', status: 0 })
  })

  it('handles non-JSON error bodies', async () => {
    mockFetch(new Response('<html>Bad gateway</html>', { status: 502 }))
    await expect(api.get('/x')).rejects.toMatchObject({ status: 502, code: 'http_error' })
  })

  it('turns a malformed id in a GET path into a plain "not found" (UI-12)', async () => {
    mockFetch(
      jsonResponse(422, {
        error: { code: 'validation_error', message: 'Request validation failed', details: [{ loc: ['path', 'vendor_id'], msg: 'Input should be a valid UUID' }] },
      }),
      jsonResponse(422, {
        error: { code: 'validation_error', message: 'Request validation failed', details: [{ loc: ['body', 'name'], msg: 'Field required' }] },
      }),
    )
    await expect(api.get('/vendors/not-a-uuid')).rejects.toMatchObject({ status: 404, code: 'not_found' })
    await expect(api.post('/vendors', {})).rejects.toMatchObject({ status: 422 })
  })
})
