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

/** Map the server's 422 `details` (loc/msg) onto field names, in plain language when fields are known. */
export function serverFieldErrors(error: unknown, fields: FieldSpec[] = []): Record<string, string> {
  if (!(error instanceof ApiError) || !Array.isArray(error.details)) return {}
  const labels = new Map(fields.map((f) => [f.name, f.label]))
  const out: Record<string, string> = {}
  for (const d of error.details as { loc?: unknown[]; msg?: string }[]) {
    const field = d.loc?.[d.loc.length - 1]
    if (typeof field === 'string' && d.msg) out[field] ??= friendlyMessage(d.msg, labels.get(field) ?? humanizeField(field))
  }
  return out
}

function humanizeField(name: string): string {
  const text = name.replace(/_/g, ' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** Translate common Pydantic messages ("Field required", ...) into form wording (UI-04). */
export function friendlyMessage(msg: string, label: string): string {
  if (/^field required$/i.test(msg)) return `${label} is required`
  const max = /at most (\d+) characters?/i.exec(msg)
  if (max) return `Max ${max[1]} characters`
  const min = /at least (\d+) characters?/i.exec(msg)
  if (min) return min[1] === '1' ? `${label} is required` : `At least ${min[1]} characters`
  if (/valid decimal|valid number/i.test(msg)) return 'Enter a number'
  if (/valid date/i.test(msg)) return 'Enter a date (YYYY-MM-DD)'
  if (/^value error, /i.test(msg)) return msg.replace(/^value error, /i, '')
  return msg
}

const MONEY_RE = /^\d{1,16}(\.\d{1,2})?$/

export function validate(fields: FieldSpec[], values: FormValues): Record<string, string> {
  const errors: Record<string, string> = {}
  for (const f of fields) {
    const v = values[f.name]
    if (typeof v === 'boolean' || f.type === 'checkbox') continue
    // Untouched fields may be undefined: they are empty, not exempt from the required check.
    const trimmed = (v ?? '').trim()
    if (f.required && !trimmed) errors[f.name] = `${f.label} is required`
    else if (f.maxLength && trimmed.length > f.maxLength)
      errors[f.name] = `Max ${f.maxLength} characters (currently ${trimmed.length})`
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
