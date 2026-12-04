import { ChevronDown } from 'lucide-react'
import { type FormEvent, type ReactNode, type SelectHTMLAttributes, useRef, useState } from 'react'

import { ApiError } from '../lib/api/client'
import { CONTROL_CLASS, type FieldSpec, type FormValues, LABEL_CLASS, groupSections, serverFieldErrors, validate } from './formLogic'
import { Button } from './ui'

export type { FieldSpec, FormValues }

/** Native select with the shared control styling and a chevron that follows the theme. */
export function Select({ className = '', children, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <span className={`relative block min-w-0 ${className}`}>
      <select {...props} className={`${CONTROL_CLASS} cursor-pointer appearance-none pr-9`}>
        {children}
      </select>
      <ChevronDown className="pointer-events-none absolute top-1/2 right-3 size-4 -translate-y-1/2 text-slate-500" aria-hidden="true" />
    </span>
  )
}

/**
 * Label above the control, help text below, error next to the field. The control itself is
 * passed as children (give it `id={htmlFor}` and the matching aria attributes).
 */
export function Field({
  label,
  htmlFor,
  required,
  help,
  error,
  className = '',
  children,
}: {
  label: ReactNode
  htmlFor: string
  required?: boolean
  help?: ReactNode
  error?: string | null
  className?: string
  children: ReactNode
}) {
  return (
    <div className={`min-w-0 ${className}`}>
      <label htmlFor={htmlFor} className={`${LABEL_CLASS} mb-1.5`}>
        {label}
        {required && (
          <span aria-hidden="true" className="text-red-600">
            {' '}
            *
          </span>
        )}
      </label>
      {children}
      {help && !error && (
        <p id={`${htmlFor}-help`} className="mt-1.5 text-xs text-slate-500">
          {help}
        </p>
      )}
      {error && (
        <p id={`${htmlFor}-error`} className="mt-1.5 text-sm font-medium break-words text-red-700">
          {error}
        </p>
      )}
    </div>
  )
}

/** A titled group of fields (fieldset + legend) inside a form. */
export function FormSection({
  title,
  description,
  children,
  className = '',
}: {
  title: string
  description?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <fieldset className={`min-w-0 border-t border-slate-200 pt-5 first:border-t-0 first:pt-0 ${className}`}>
      <legend className="float-left mb-4 w-full">
        <span className="block text-sm font-semibold text-slate-900">{title}</span>
        {description && <span className="mt-0.5 block text-sm font-normal text-slate-500">{description}</span>}
      </legend>
      <div className="clear-left">{children}</div>
    </fieldset>
  )
}

/** Primary action at the end; on phones the buttons stack full width with the primary on top. */
export function FormActions({ children, note }: { children: ReactNode; note?: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 border-t border-slate-200 pt-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="text-xs text-slate-500">{note}</div>
      <div className="flex flex-col-reverse gap-2 sm:flex-row [&>*]:w-full sm:[&>*]:w-auto">{children}</div>
    </div>
  )
}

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

  function renderField(f: FieldSpec) {
    const id = `field-${f.name}`
    const err = errors[f.name]
    const common = {
      id,
      name: f.name,
      placeholder: f.placeholder,
      'aria-invalid': err ? true : undefined,
      'aria-describedby': err ? `${id}-error` : f.help ? `${id}-help` : undefined,
      'aria-required': f.required ? true : undefined,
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
    if (f.type === 'checkbox') {
      return (
        <div key={f.name} className="min-w-0 sm:self-end">
          <label
            htmlFor={id}
            className="flex min-h-11 cursor-pointer items-center gap-3 rounded-lg border border-slate-200 bg-surface px-3 py-2 text-sm font-medium text-slate-800 transition-colors hover:border-slate-300 hover:bg-slate-50 has-[:checked]:border-brand-300 has-[:checked]:bg-brand-50/60 md:min-h-10 dark:has-[:checked]:border-brand-700 dark:has-[:checked]:bg-brand-950/40"
          >
            <input
              id={id}
              type="checkbox"
              className="size-4 shrink-0 cursor-pointer accent-brand-600"
              checked={value === true}
              aria-describedby={f.help ? `${id}-help` : undefined}
              onChange={(e) => set(e.target.checked)}
            />
            {f.label}
          </label>
          {f.help && (
            <p id={`${id}-help`} className="mt-1.5 text-xs text-slate-500">
              {f.help}
            </p>
          )}
        </div>
      )
    }
    return (
      <Field
        key={f.name}
        label={f.label}
        htmlFor={id}
        required={f.required}
        help={f.help}
        error={err}
        className={f.type === 'textarea' ? 'sm:col-span-2' : ''}
      >
        {f.type === 'select' ? (
          <Select {...common} value={String(value ?? '')} onChange={(e) => set(e.target.value)}>
            {f.required ? (
              <option value="" disabled>
                Select…
              </option>
            ) : (
              <option value="">—</option>
            )}
            {f.options?.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </Select>
        ) : f.type === 'textarea' ? (
          <textarea {...common} className={`${CONTROL_CLASS} resize-y`} rows={3} value={String(value ?? '')} onChange={(e) => set(e.target.value)} />
        ) : (
          <input
            {...common}
            className={`${CONTROL_CLASS} ${f.type === 'money' ? 'tabular-nums' : ''}`}
            type={f.type === 'money' ? 'text' : (f.type ?? 'text')}
            inputMode={f.type === 'money' ? 'decimal' : undefined}
            value={String(value ?? '')}
            onChange={(e) => set(e.target.value)}
          />
        )}
      </Field>
    )
  }

  const grid = 'grid grid-cols-1 gap-x-5 gap-y-5 sm:grid-cols-2'
  return (
    <form ref={form} onSubmit={submit} noValidate className="space-y-6">
      {groupSections(fields).map((section, i) =>
        section.title ? (
          <FormSection key={`${section.title}-${i}`} title={section.title}>
            <div className={grid}>{section.fields.map(renderField)}</div>
          </FormSection>
        ) : (
          <div key={`untitled-${i}`} className={grid}>
            {section.fields.map(renderField)}
          </div>
        ),
      )}
      {generalError && (
        <p role="alert" className="flex gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-800">
          <span aria-hidden="true" className="font-bold">
            !
          </span>
          {generalError}
        </p>
      )}
      <FormActions note="Fields marked * are required.">
        {onCancel && (
          <Button variant="secondary" onClick={onCancel} disabled={pending}>
            Cancel
          </Button>
        )}
        <Button type="submit" disabled={pending} loading={pending}>
          {pending ? 'Saving…' : submitLabel}
        </Button>
      </FormActions>
    </form>
  )
}
