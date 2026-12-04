import { ApiError } from './client'

/** Network failure or a gateway/server that is down: the API could not be reached. */
export function isOutage(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 0 || error.status === 502 || error.status === 503 || error.status === 504)
}

/** Permanent client errors (not found, forbidden, invalid) never succeed on retry; 408/429 may. */
export function isRetryable(error: unknown): boolean {
  if (!(error instanceof ApiError)) return true
  if (error.status >= 400 && error.status < 500) return error.status === 408 || error.status === 429
  return true
}

/** TanStack Query retry policy (UI-12): at most 2 retries, and only for transient failures. */
export function shouldRetryQuery(failureCount: number, error: unknown): boolean {
  return failureCount < 2 && isRetryable(error)
}

export const OUTAGE_MESSAGE = "We can't reach the server right now. Check your connection and try again in a moment."

/** Plain-language text for an error shown to the user. */
export function errorMessage(error: unknown): string {
  if (isOutage(error)) return OUTAGE_MESSAGE
  if (error instanceof ApiError) {
    if (error.status >= 500) return 'Something went wrong on the server. Try again; if it keeps happening, quote the reference below.'
    return error.message
  }
  return 'Something went wrong.'
}
