import { ApiError } from '../lib/api/client'

export interface FieldSpec {
  name: string
  label: string
  type?: 'text' | 'email' | 'date' | 'select' | 'checkbox' | 'textarea' | 'money'
  required?: boolean
  maxLength?: number
  options?: { value: string; label: string }[]
  help?: string
}

export type FormValues = Record<string, string | boolean>

/** Map the server's 422 `details` (loc/msg) onto field names. */
export function serverFieldErrors(error: unknown): Record<string, string> {
  if (!(error instanceof ApiError) || !Array.isArray(error.details)) return {}
  const out: Record<string, string> = {}
  for (const d of error.details as { loc?: unknown[]; msg?: string }[]) {
    const field = d.loc?.[d.loc.length - 1]
    if (typeof field === 'string' && d.msg) out[field] ??= d.msg
  }
  return out
}

const MONEY_RE = /^\d{1,16}(\.\d{1,2})?$/

export function validate(fields: FieldSpec[], values: FormValues): Record<string, string> {
  const errors: Record<string, string> = {}
  for (const f of fields) {
    const v = values[f.name]
    if (typeof v !== 'string') continue
    const trimmed = v.trim()
    if (f.required && !trimmed) errors[f.name] = `${f.label} is required`
    else if (f.maxLength && trimmed.length > f.maxLength) errors[f.name] = `Max ${f.maxLength} characters`
    else if (f.type === 'money' && trimmed && !MONEY_RE.test(trimmed))
      errors[f.name] = 'Enter an amount like 1250.00'
    else if (f.type === 'email' && trimmed && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(trimmed))
      errors[f.name] = 'Enter a valid email'
  }
  return errors
}

/** Build a JSON payload: empty optional strings are omitted (create) or sent as null (edit). */
export function toPayload(fields: FieldSpec[], values: FormValues, mode: 'create' | 'edit'): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const f of fields) {
    const v = values[f.name]
    if (typeof v === 'boolean') out[f.name] = v
    else if (v === undefined) continue
    else if (v.trim() === '') {
      if (mode === 'edit' && !f.required) out[f.name] = null
    } else out[f.name] = v.trim()
  }
  return out
}
