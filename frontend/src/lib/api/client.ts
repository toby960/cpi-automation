/**
 * Thin fetch wrapper for /api/v1.
 * - Sends cookies (same origin via the dev proxy / reverse proxy in production).
 * - Echoes the CSRF token on unsafe methods (the server enforces it).
 * - Normalises the server error envelope into ApiError.
 */

export const API_BASE = '/api/v1'
export const CSRF_COOKIE = 'cpa_csrf'
export const CSRF_HEADER = 'X-CSRF-Token'

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS'])

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly requestId: string | null
  readonly details: unknown

  constructor(status: number, code: string, message: string, requestId: string | null, details?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.requestId = requestId
    this.details = details
  }
}

export function readCookie(name: string): string | null {
  const prefix = `${name}=`
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim()
    if (trimmed.startsWith(prefix)) return decodeURIComponent(trimmed.slice(prefix.length))
  }
  return null
}

interface ErrorEnvelope {
  error?: { code?: string; message?: string; request_id?: string | null; details?: unknown }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? 'GET').toUpperCase()
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')
  // FormData sets its own multipart boundary header.
  if (init.body !== undefined && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (!SAFE_METHODS.has(method)) {
    const csrf = readCookie(CSRF_COOKIE)
    if (csrf) headers.set(CSRF_HEADER, csrf)
  }

  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { ...init, method, headers, credentials: 'same-origin' })
  } catch {
    throw new ApiError(0, 'network_error', 'Unable to reach the server. Check your connection and retry.', null)
  }

  const requestId = response.headers.get('X-Request-ID')
  const text = await response.text()
  const data: unknown = text ? safeJson(text) : null

  if (!response.ok) {
    const envelope = (data ?? {}) as ErrorEnvelope
    if (method === 'GET' && response.status === 422 && isPathError(envelope.error?.details)) {
      // A malformed id in the URL (stale bookmark, typo) is a "not found" for the user.
      throw new ApiError(404, 'not_found', 'Not found. The link may be incorrect or out of date.', envelope.error?.request_id ?? requestId)
    }
    throw new ApiError(
      response.status,
      envelope.error?.code ?? 'http_error',
      envelope.error?.message ?? `Request failed (${response.status})`,
      envelope.error?.request_id ?? requestId,
      envelope.error?.details,
    )
  }
  return data as T
}

function isPathError(details: unknown): boolean {
  return Array.isArray(details) && details.some((d) => Array.isArray((d as { loc?: unknown[] })?.loc) && (d as { loc: unknown[] }).loc[0] === 'path')
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

export const api = {
  get: <T>(path: string) => apiFetch<T>(path),
  post: <T>(path: string, body?: unknown, headers?: Record<string, string>) =>
    apiFetch<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body), headers }),
  patch: <T>(path: string, body: unknown) => apiFetch<T>(path, { method: 'PATCH', body: JSON.stringify(body) }),
  put: <T>(path: string, body: unknown) => apiFetch<T>(path, { method: 'PUT', body: JSON.stringify(body) }),
  delete: (path: string) => apiFetch<null>(path, { method: 'DELETE' }),
  upload: <T>(path: string, form: FormData) => apiFetch<T>(path, { method: 'POST', body: form }),
}

/** Fetch a binary resource (e.g. an uploaded document) as a Blob. */
export async function apiBlob(path: string): Promise<Blob> {
  const response = await fetch(`${API_BASE}${path}`, { credentials: 'same-origin' })
  if (!response.ok) {
    throw new ApiError(response.status, 'http_error', `Could not load file (${response.status})`, response.headers.get('X-Request-ID'))
  }
  return response.blob()
}
