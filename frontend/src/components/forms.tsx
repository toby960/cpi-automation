import { type FormEvent, useRef, useState } from 'react'

import { ApiError } from '../lib/api/client'
import { type FieldSpec, type FormValues, serverFieldErrors, validate } from './formLogic'
import { Button } from './ui'

export type { FieldSpec, FormValues }

export function EntityForm({
  fields,
  initial,
  submitLabel,
  pending,
  error,
  onSubmit,
  onCancel,
}: {
  fields: FieldSpec[]
  initial: FormValues
  submitLabel: string
  pending: boolean
  error: unknown
  onSubmit: (values: FormValues) => void
  onCancel?: () => void
}) {
  const [values, setValues] = useState<FormValues>(initial)
  const [clientErrors, setClientErrors] = useState<Record<string, string>>({})
  // Server errors belong to the submission that produced them: once a field is edited,
  // its stale server message disappears (UI-04).
  const [editedSinceError, setEditedSinceError] = useState<Set<string>>(new Set())
  const [seenError, setSeenError] = useState<unknown>(error)
  if (error !== seenError) {
    setSeenError(error)
    setEditedSinceError(new Set())
  }
  const form = useRef<HTMLFormElement>(null)
  const serverErrors = Object.fromEntries(
    Object.entries(serverFieldErrors(error, fields)).filter(([name]) => !editedSinceError.has(name)),
  )
  const errors = { ...serverErrors, ...clientErrors }
  const generalError =
    error instanceof ApiError && Object.keys(serverFieldErrors(error)).length === 0 ? error.message : null

  function submit(event: FormEvent) {
    event.preventDefault()
    const found = validate(fields, values)
    setClientErrors(found)
    if (Object.keys(found).length === 0) {
      onSubmit(values)
      return
    }
    // Move focus to the first invalid field so keyboard and screen-reader users land on it.
    const first = fields.find((f) => found[f.name])
    if (first) form.current?.querySelector<HTMLElement>(`#field-${first.name}`)?.focus()
  }

  return (
    <form ref={form} onSubmit={submit} noValidate className="space-y-3">
      <p className="text-xs text-slate-500">Fields marked * are required.</p>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {fields.map((f) => {
          const id = `field-${f.name}`
          const err = errors[f.name]
          const common = {
            id,
            name: f.name,
            'aria-invalid': err ? true : undefined,
            'aria-describedby': err ? `${id}-error` : f.help ? `${id}-help` : undefined,
            'aria-required': f.required ? true : undefined,
            className: 'mt-1 min-h-11 w-full min-w-0 rounded border border-slate-300 px-2 py-1.5 aria-[invalid]:border-red-500 md:min-h-0',
          }
          const value = values[f.name]
          const set = (v: string | boolean) => {
            setValues((prev) => ({ ...prev, [f.name]: v }))
            setEditedSinceError((prev) => (prev.has(f.name) ? prev : new Set(prev).add(f.name)))
            setClientErrors((prev) => {
              if (!(f.name in prev)) return prev
              const next = { ...prev }
              delete next[f.name]
              return next
            })
          }
          return (
            <div key={f.name} className={`min-w-0 ${f.type === 'textarea' ? 'sm:col-span-2' : ''}`}>
              {f.type === 'checkbox' ? (
                <label htmlFor={id} className="flex items-center gap-2 pt-6 text-sm">
                  <input id={id} type="checkbox" checked={value === true} onChange={(e) => set(e.target.checked)} />
                  {f.label}
                </label>
              ) : (
                <>
                  <label htmlFor={id} className="block text-sm font-medium text-slate-700">
                    {f.label}
                    {f.required && <span aria-hidden="true"> *</span>}
                  </label>
                  {f.type === 'select' ? (
                    <select {...common} value={String(value ?? '')} onChange={(e) => set(e.target.value)}>
                      {f.required ? <option value="" disabled>Select…</option> : <option value="">—</option>}
                      {f.options?.map((o) => (
                        <option key={o.value} value={o.value}>
                          {o.label}
                        </option>
                      ))}
                    </select>
                  ) : f.type === 'textarea' ? (
                    <textarea {...common} rows={3} value={String(value ?? '')} onChange={(e) => set(e.target.value)} />
                  ) : (
                    <input
                      {...common}
                      type={f.type === 'money' ? 'text' : (f.type ?? 'text')}
                      inputMode={f.type === 'money' ? 'decimal' : undefined}
                      value={String(value ?? '')}
                      onChange={(e) => set(e.target.value)}
                    />
                  )}
                </>
              )}
              {f.help && !err && <p id={`${id}-help`} className="mt-1 text-xs text-slate-500">{f.help}</p>}
              {err && (
                <p id={`${id}-error`} className="mt-1 text-sm text-red-700 break-words">
                  {err}
                </p>
              )}
            </div>
          )
        })}
      </div>
      {generalError && (
        <p role="alert" className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
          {generalError}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={pending}>
          {pending ? 'Saving…' : submitLabel}
        </Button>
        {onCancel && (
          <Button variant="secondary" onClick={onCancel} disabled={pending}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  )
}
