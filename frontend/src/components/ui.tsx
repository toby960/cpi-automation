import { type ReactNode, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { ApiError } from '../lib/api/client'
import { humanize } from '../lib/formatting/format'
import { errorMessage, isRetryable } from '../lib/api/errors'
import { usePageTitle } from './usePageTitle'

export function PageHeader({ title, actions, subtitle }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  usePageTitle(title)
  return (
    <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold break-words">{title}</h1>
        {subtitle && <div className="mt-1 text-slate-600">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  )
}

/** "← Back" link with a touch-sized hit area. */
export function BackLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className="inline-flex min-h-11 items-center text-sm text-blue-800 underline md:min-h-0">
      ← {children}
    </Link>
  )
}

/**
 * Horizontal scroll container for wide tables (UI-02/UI-11): the page itself never scrolls
 * sideways; the table does, is keyboard-scrollable, and a hint appears when columns are hidden.
 */
export function TableScroll({ children, label, className = '' }: { children: ReactNode; label: string; className?: string }) {
  const ref = useRef<HTMLDivElement>(null)
  const [overflowing, setOverflowing] = useState(false)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const check = () => setOverflowing(el.scrollWidth > el.clientWidth + 1)
    check()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(check)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return (
    <div className={`min-w-0 ${className}`}>
      <div ref={ref} role="group" aria-label={label} tabIndex={overflowing ? 0 : undefined} className="relative max-w-full overflow-x-auto">
        {children}
      </div>
      {overflowing && <p className="mt-1 text-xs text-slate-500">Scroll sideways to see all columns →</p>}
    </div>
  )
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <p role="status" className="py-4 text-slate-600">
      {label}
    </p>
  )
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = errorMessage(error)
  const requestId = error instanceof ApiError ? error.requestId : null
  // Retrying a permanent error (not found, forbidden, invalid) cannot help, so no button then.
  const retry = onRetry && isRetryable(error)
  return (
    <div role="alert" className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">
      <p>{message}</p>
      {requestId && <p className="mt-1 text-xs text-red-700">Reference: {requestId}</p>}
      {retry && (
        <Button variant="secondary" className="mt-2" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded border border-dashed border-slate-300 bg-white p-6 text-slate-600">{children}</p>
}

const BADGE_TONES: Record<string, string> = {
  active: 'bg-green-100 text-green-900',
  approved: 'bg-green-100 text-green-900',
  draft: 'bg-slate-100 text-slate-800',
  pending: 'bg-amber-100 text-amber-900',
  on_hold: 'bg-amber-100 text-amber-900',
  suspended: 'bg-red-100 text-red-900',
  completed: 'bg-blue-100 text-blue-900',
  archived: 'bg-slate-200 text-slate-700',
  inactive: 'bg-slate-200 text-slate-700',
  ready_for_export: 'bg-blue-100 text-blue-900',
  exported: 'bg-green-100 text-green-900',
  confirmed: 'bg-green-100 text-green-900',
  unknown: 'bg-amber-100 text-amber-900',
  sending: 'bg-amber-100 text-amber-900',
  failed: 'bg-red-100 text-red-900',
  error: 'bg-red-100 text-red-900',
}

/** Status is always shown as text; colour is supplementary (CLAUDE.md §8.6). */
export function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${BADGE_TONES[status] ?? 'bg-slate-100'}`}>
      {humanize(status)}
    </span>
  )
}

export function Button({
  children,
  variant = 'primary',
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' }) {
  const styles =
    variant === 'primary'
      ? 'bg-blue-700 text-white hover:bg-blue-800'
      : 'border border-slate-300 bg-white text-slate-800 hover:bg-slate-100'
  return (
    <button
      type="button"
      {...props}
      className={`min-h-11 rounded px-3 py-1.5 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-60 md:min-h-0 ${styles} ${props.className ?? ''}`}
    >
      {children}
    </button>
  )
}

export function Pagination({
  total,
  limit,
  offset,
  onChange,
}: {
  total: number
  limit: number
  offset: number
  onChange: (offset: number) => void
}) {
  if (total <= limit) return null
  const page = Math.floor(offset / limit) + 1
  const pages = Math.ceil(total / limit)
  return (
    <nav aria-label="Pagination" className="mt-3 flex items-center gap-3 text-sm">
      <Button variant="secondary" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
        Previous
      </Button>
      <span>
        Page {page} of {pages} ({total} total)
      </span>
      <Button variant="secondary" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>
        Next
      </Button>
    </nav>
  )
}

export function DefinitionList({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt>
          <dd className="mt-0.5">{value ?? '—'}</dd>
        </div>
      ))}
    </dl>
  )
}

export function Card({ title, children, actions }: { title: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4" aria-label={title}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  )
}
