import { Loader2 } from 'lucide-react'
import { type ComponentType, type ReactNode, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { ApiError } from '../lib/api/client'
import { errorMessage, isRetryable } from '../lib/api/errors'
import { humanize } from '../lib/formatting/format'
import { EmptyArt } from './illustrations'
import { usePageTitle } from './usePageTitle'

export type IconType = ComponentType<{ className?: string; 'aria-hidden'?: boolean | 'true' }>

/** Page title block: optional icon tile and eyebrow (section name) above the H1. */
export function PageHeader({
  title,
  actions,
  subtitle,
  icon: Icon,
  eyebrow,
}: {
  title: string
  subtitle?: ReactNode
  actions?: ReactNode
  icon?: IconType
  eyebrow?: string
}) {
  usePageTitle(title)
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-4 animate-fade-in">
      <div className="flex min-w-0 items-start gap-3">
        {Icon && (
          <span className="mt-0.5 hidden size-11 shrink-0 items-center justify-center rounded-xl bg-brand-600 text-white shadow-raised ring-1 ring-brand-700/30 sm:flex">
            <Icon className="size-5" aria-hidden="true" />
          </span>
        )}
        <div className="min-w-0">
          {eyebrow && <p className="text-xs font-semibold tracking-wider text-brand-600 uppercase dark:text-brand-300">{eyebrow}</p>}
          <h1 className="text-2xl font-semibold tracking-tight break-words text-slate-900 sm:text-[1.75rem]">{title}</h1>
          {subtitle && <div className="mt-1 text-sm text-slate-600">{subtitle}</div>}
        </div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

/** "← Back" link with a touch-sized hit area. */
export function BackLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link
      to={to}
      className="mb-2 inline-flex min-h-11 items-center gap-1 rounded text-sm font-medium text-slate-600 hover:text-brand-700 md:min-h-0 dark:hover:text-brand-300"
    >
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

/** Shimmer placeholder blocks while data loads. */
export function Skeleton({ className = 'h-4 w-full' }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={`block rounded-md bg-[linear-gradient(90deg,var(--color-slate-100)_25%,var(--color-slate-200)_37%,var(--color-slate-100)_63%)] bg-[length:400%_100%] animate-shimmer ${className}`}
    />
  )
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <div role="status" className="space-y-3 rounded-xl border border-slate-200 bg-surface p-5 shadow-card">
      <span className="sr-only">{label}</span>
      <Skeleton className="h-5 w-1/3" />
      <Skeleton className="h-4 w-full" />
      <Skeleton className="h-4 w-5/6" />
      <Skeleton className="h-4 w-2/3" />
    </div>
  )
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = errorMessage(error)
  const requestId = error instanceof ApiError ? error.requestId : null
  // Retrying a permanent error (not found, forbidden, invalid) cannot help, so no button then.
  const retry = onRetry && isRetryable(error)
  return (
    <div role="alert" className="flex gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800 animate-fade-in">
      <span aria-hidden="true" className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-red-100 font-bold text-red-700">
        !
      </span>
      <div className="min-w-0">
        <p className="font-medium">{message}</p>
        {requestId && <p className="mt-1 text-xs text-red-700">Reference: {requestId}</p>}
        {retry && (
          <Button variant="secondary" size="sm" className="mt-2" onClick={onRetry}>
            Try again
          </Button>
        )}
      </div>
    </div>
  )
}

/** Friendly empty state with an illustration; children may be plain text or a sentence with a link. */
export function Empty({
  children,
  title,
  art = 'clipboard',
  action,
}: {
  children: ReactNode
  title?: string
  art?: 'clipboard' | 'search' | 'inbox' | 'none'
  action?: ReactNode
}) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-slate-300 bg-surface px-6 py-10 text-center animate-fade-in">
      {art !== 'none' && <EmptyArt kind={art} className="mb-1 h-16 w-16" />}
      {title && <p className="font-semibold text-slate-900">{title}</p>}
      <div className="max-w-md text-sm text-slate-600">{children}</div>
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}

type Tone = 'green' | 'amber' | 'red' | 'blue' | 'slate' | 'violet'
const TONE_CLASSES: Record<Tone, string> = {
  green: 'bg-green-50 text-green-800 ring-green-600/20',
  amber: 'bg-amber-50 text-amber-800 ring-amber-600/25',
  red: 'bg-red-50 text-red-800 ring-red-600/20',
  blue: 'bg-blue-50 text-blue-800 ring-blue-600/20',
  violet: 'bg-violet-50 text-violet-800 ring-violet-600/20',
  slate: 'bg-slate-100 text-slate-700 ring-slate-500/20',
}
const DOT_CLASSES: Record<Tone, string> = {
  green: 'bg-green-500',
  amber: 'bg-amber-500',
  red: 'bg-red-500',
  blue: 'bg-blue-500',
  violet: 'bg-violet-500',
  slate: 'bg-slate-400',
}
const STATUS_TONES: Record<string, Tone> = {
  active: 'green', approved: 'green', exported: 'green', confirmed: 'green', completed: 'green', fully_received: 'green',
  matched: 'green', resolved: 'green', accepted: 'green', sent: 'blue', acknowledged: 'blue', ready_for_export: 'blue',
  converted: 'blue', sourcing: 'blue', submitted: 'blue', partially_received: 'violet', received: 'violet', extracted: 'violet',
  pending: 'amber', pending_approval: 'amber', on_hold: 'amber', needs_review: 'amber', needs_information: 'amber',
  unknown: 'amber', sending: 'amber', waiting_external: 'amber', assigned: 'amber', invited: 'amber', queued: 'amber',
  processing: 'amber', matching: 'amber', manually_approved: 'green',
  open: 'red', exception: 'red', suspended: 'red', failed: 'red', error: 'red', rejected: 'red', disputed: 'red',
  cancelled: 'slate', closed: 'slate', draft: 'slate', archived: 'slate', inactive: 'slate', dismissed: 'slate',
  disabled: 'slate', reversed: 'slate', void: 'slate', expired: 'slate', skipped: 'slate', reassigned: 'slate', superseded: 'slate',
}

/** Status is always shown as text; colour and the dot are supplementary (CLAUDE.md §8.6). */
export function StatusBadge({ status }: { status: string }) {
  const tone = STATUS_TONES[status] ?? 'slate'
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ring-1 ring-inset ${TONE_CLASSES[tone]}`}>
      <span aria-hidden="true" className={`size-1.5 rounded-full ${DOT_CLASSES[tone]}`} />
      {humanize(status)}
    </span>
  )
}

type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'danger-ghost'
const VARIANTS: Record<ButtonVariant, string> = {
  primary:
    'bg-brand-600 text-white shadow-sm hover:bg-brand-700 active:bg-brand-800 focus-visible:outline-brand-500',
  secondary:
    'border border-slate-300 bg-surface text-slate-800 shadow-sm hover:border-slate-400 hover:bg-slate-50 active:bg-slate-100',
  ghost: 'text-slate-700 hover:bg-slate-100 active:bg-slate-200',
  danger: 'bg-red-600 text-white shadow-sm hover:bg-red-700 active:bg-red-800 dark:bg-red-400 dark:hover:bg-red-300',
  'danger-ghost': 'text-red-700 hover:bg-red-50 active:bg-red-100',
}

export function Button({
  children,
  variant = 'primary',
  size = 'md',
  loading = false,
  icon: Icon,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant
  size?: 'sm' | 'md'
  loading?: boolean
  icon?: IconType
}) {
  const sizes = size === 'sm' ? 'px-2.5 py-1 text-xs md:min-h-0' : 'px-3.5 py-2 text-sm md:min-h-9'
  return (
    <button
      type="button"
      {...props}
      disabled={props.disabled || loading}
      aria-busy={loading || undefined}
      className={`inline-flex min-h-11 items-center justify-center gap-1.5 rounded-lg font-medium transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-55 ${sizes} ${VARIANTS[variant]} ${props.className ?? ''}`}
    >
      {loading ? <Loader2 className="size-4 animate-spin" aria-hidden="true" /> : Icon ? <Icon className="size-4" aria-hidden="true" /> : null}
      {children}
    </button>
  )
}

/** Link styled as a button (navigation actions such as "New purchase order"). */
export function ButtonLink({
  to,
  children,
  variant = 'primary',
  icon: Icon,
  className = '',
}: {
  to: string
  children: ReactNode
  variant?: ButtonVariant
  icon?: IconType
  className?: string
}) {
  return (
    <Link
      to={to}
      className={`inline-flex min-h-11 items-center justify-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium transition-colors md:min-h-9 ${VARIANTS[variant]} ${className}`}
    >
      {Icon && <Icon className="size-4" aria-hidden="true" />}
      {children}
    </Link>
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
    <nav aria-label="Pagination" className="mt-4 flex flex-wrap items-center justify-between gap-3 text-sm text-slate-600">
      <span>
        Page <strong className="text-slate-900">{page}</strong> of {pages} · {total} total
      </span>
      <span className="flex gap-2">
        <Button variant="secondary" size="sm" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
          Previous
        </Button>
        <Button variant="secondary" size="sm" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>
          Next
        </Button>
      </span>
    </nav>
  )
}

export function DefinitionList({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-8 gap-y-4 sm:grid-cols-2">
      {items.map(([label, value]) => (
        <div key={label} className="min-w-0">
          <dt className="text-xs font-medium tracking-wide text-slate-500 uppercase">{label}</dt>
          <dd className="mt-1 break-words text-slate-900">{value ?? '—'}</dd>
        </div>
      ))}
    </dl>
  )
}

export function Card({
  title,
  children,
  actions,
  icon: Icon,
  description,
  className = '',
}: {
  title: string
  children: ReactNode
  actions?: ReactNode
  icon?: IconType
  description?: ReactNode
  className?: string
}) {
  return (
    <section className={`min-w-0 rounded-xl border border-slate-200 bg-surface p-5 shadow-card animate-fade-in ${className}`} aria-label={title}>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 items-start gap-2.5">
          {Icon && (
            <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300">
              <Icon className="size-4" aria-hidden="true" />
            </span>
          )}
          <div className="min-w-0">
            <h2 className="text-base font-semibold text-slate-900">{title}</h2>
            {description && <p className="mt-0.5 text-sm text-slate-500">{description}</p>}
          </div>
        </div>
        {actions}
      </div>
      {children}
    </section>
  )
}
