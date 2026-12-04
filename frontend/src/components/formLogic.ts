import { ApiError } from '../lib/api/client'

export interface FieldSpec {
  name: string
  label: string
  type?: 'text' | 'email' | 'date' | 'select' | 'checkbox' | 'textarea' | 'money'
  required?: boolean
  maxLength?: number
  options?: { value: string; label: string }[]
  help?: string
  /** Optional section heading; consecutive fields with the same section are grouped in a fieldset. */
  section?: string
  /** Optional placeholder text (never a substitute for the label). */
  placeholder?: string
}

/**
 * Shared control styling (design system: labels above fields, 44 px controls on phones,
 * 16 px text on phones so iOS does not zoom, brand focus ring, red border when invalid).
 */
export const CONTROL_CLASS =
  'block min-h-11 w-full min-w-0 rounded-lg border border-slate-300 bg-surface px-3 py-2 text-base text-slate-900 shadow-sm transition-[border-color,box-shadow] duration-150 placeholder:text-slate-400 hover:border-slate-400 focus:border-brand-500 focus:ring-4 focus:ring-brand-500/20 focus:outline-none focus-visible:outline-none disabled:cursor-not-allowed disabled:bg-slate-50 disabled:opacity-70 aria-[invalid=true]:border-red-500 aria-[invalid=true]:ring-red-500/15 sm:text-sm md:min-h-10'

export const LABEL_CLASS = 'block text-sm font-medium text-slate-700'

/** Group consecutive fields by their `section` (fields without one share an untitled group). */
export function groupSections(fields: FieldSpec[]): { title: string | null; fields: FieldSpec[] }[] {
  const out: { title: string | null; fields: FieldSpec[] }[] = []
  for (const f of fields) {
    const title = f.section ?? null
    const last = out[out.length - 1]
    if (last && last.title === title) last.fields.push(f)
    else out.push({ title, fields: [f] })
  }
  return out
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
