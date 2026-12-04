/**
 * Display building blocks for procurement screens (purchase orders, requisitions, receiving,
 * projects): document-style header, workflow stepper, quantity meters and stat tiles.
 * Purely presentational: every number shown is computed by the server or by decimal-safe helpers.
 */
import { Ban, Check, Minus } from 'lucide-react'
import type { ReactNode } from 'react'

import { BlueprintGrid } from '../../components/illustrations'
import type { IconType } from '../../components/ui'
import { usePageTitle } from '../../components/usePageTitle'

/* ---------------------------------------------------------------- document header */

/**
 * Header for a workflow record (PO, requisition, delivery): icon, record number as the page H1,
 * status, a key amount and actions, a facts strip and an optional stepper footer.
 */
export function DocumentHeader({
  icon: Icon,
  eyebrow,
  title,
  status,
  subtitle,
  amount,
  actions,
  facts,
  footer,
}: {
  icon: IconType
  eyebrow: string
  title: string
  status?: ReactNode
  subtitle?: ReactNode
  amount?: { label: string; value: ReactNode } | null
  actions?: ReactNode
  facts?: [string, ReactNode][]
  footer?: ReactNode
}) {
  usePageTitle(title)
  return (
    <header className="relative overflow-hidden rounded-2xl border border-slate-200 bg-surface shadow-card animate-fade-in">
      <div className="relative">
        <div className="pointer-events-none absolute inset-0 bg-linear-to-br from-brand-50/80 via-transparent to-transparent dark:from-brand-950/50" aria-hidden="true" />
        <BlueprintGrid className="[mask-image:linear-gradient(to_right,black,transparent_70%)]" />
        <div className="relative flex flex-col gap-5 p-5 sm:p-6 lg:flex-row lg:items-start lg:justify-between">
          <div className="flex min-w-0 items-start gap-4">
            <span className="hidden size-12 shrink-0 items-center justify-center rounded-xl bg-brand-600 text-white shadow-raised ring-1 ring-brand-700/30 sm:flex">
              <Icon className="size-6" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <p className="text-xs font-semibold tracking-wider text-brand-600 uppercase dark:text-brand-300">{eyebrow}</p>
              <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1.5">
                <h1 className="text-2xl font-semibold tracking-tight break-words text-slate-900 sm:text-[1.75rem]">{title}</h1>
                {status}
              </div>
              {subtitle && <div className="mt-1.5 text-sm text-slate-600">{subtitle}</div>}
            </div>
          </div>
          {(amount || actions) && (
            <div className="flex flex-col gap-3 lg:items-end">
              {amount && (
                <div className="lg:text-right">
                  <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">{amount.label}</p>
                  <p className="text-2xl font-semibold tracking-tight text-slate-900 tabular-nums sm:text-3xl">{amount.value}</p>
                </div>
              )}
              {actions && <div className="flex flex-wrap gap-2 lg:justify-end">{actions}</div>}
            </div>
          )}
        </div>
      </div>
      {facts && facts.length > 0 && (
        <dl className="grid grid-cols-2 gap-px border-t border-slate-200 bg-slate-200 sm:grid-cols-3 xl:grid-cols-6">
          {facts.map(([label, value]) => (
            <div key={label} className="min-w-0 bg-surface px-5 py-3">
              <dt className="text-[11px] font-medium tracking-wide text-slate-500 uppercase">{label}</dt>
              <dd className="mt-0.5 truncate text-sm font-medium text-slate-900" title={typeof value === 'string' ? value : undefined}>
                {value ?? '—'}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {footer && <div className="border-t border-slate-200 bg-slate-50/70 px-5 py-4 sm:px-6">{footer}</div>}
    </header>
  )
}

/* ---------------------------------------------------------------- stepper */

export type StepState = 'done' | 'current' | 'upcoming' | 'blocked' | 'skipped'
export interface Step {
  label: string
  state: StepState
  detail?: string | null
}

const STATE_TEXT: Record<StepState, string> = {
  done: 'Completed',
  current: 'Current step',
  upcoming: 'Not started',
  blocked: 'Stopped',
  skipped: 'Not recorded',
}

function StepDot({ state, n }: { state: StepState; n: number }) {
  const base = 'relative z-10 flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold transition-colors'
  if (state === 'done')
    return (
      <span className={`${base} bg-brand-600 text-white shadow-sm`}>
        <Check className="size-4" aria-hidden="true" />
      </span>
    )
  if (state === 'current')
    return (
      <span className={`${base} border-2 border-brand-600 bg-surface text-brand-700 ring-4 ring-brand-500/15 dark:border-brand-400 dark:text-brand-300`}>
        <span className="size-2.5 rounded-full bg-brand-600 dark:bg-brand-400" aria-hidden="true" />
      </span>
    )
  if (state === 'blocked')
    return (
      <span className={`${base} bg-red-600 text-white`}>
        <Ban className="size-4" aria-hidden="true" />
      </span>
    )
  if (state === 'skipped')
    return (
      <span className={`${base} border-2 border-dashed border-slate-300 bg-surface text-slate-400`}>
        <Minus className="size-4" aria-hidden="true" />
      </span>
    )
  return <span className={`${base} border-2 border-slate-300 bg-surface text-slate-500`}>{n}</span>
}

/** Workflow progress. Full stepper from `sm`; a compact segmented bar with text on phones. */
export function Stepper({ steps, label = 'Workflow progress' }: { steps: Step[]; label?: string }) {
  const currentIndex = Math.max(
    steps.findIndex((s) => s.state === 'current' || s.state === 'blocked'),
    steps.findLastIndex((s) => s.state === 'done'),
  )
  const current = steps[currentIndex] ?? steps[0]!
  return (
    <div>
      <div className="sm:hidden">
        <p className="text-sm text-slate-600">
          <span className="font-medium text-slate-900">
            Step {currentIndex + 1} of {steps.length}: {current.label}
          </span>
          {current.detail && <span> · {current.detail}</span>}
        </p>
        <div className="mt-2 flex gap-1" aria-hidden="true">
          {steps.map((s, i) => (
            <span
              key={s.label}
              className={`h-1.5 flex-1 rounded-full ${
                s.state === 'done'
                  ? 'bg-brand-600 dark:bg-brand-400'
                  : s.state === 'blocked'
                    ? 'bg-red-500'
                    : s.state === 'current'
                      ? 'bg-brand-300 dark:bg-brand-700'
                      : i <= currentIndex
                        ? 'bg-slate-300'
                        : 'bg-slate-200'
              }`}
            />
          ))}
        </div>
      </div>
      <ol aria-label={label} className="hidden items-start sm:flex">
        {steps.map((s, i) => {
          const last = i === steps.length - 1
          return (
            <li key={s.label} aria-current={s.state === 'current' ? 'step' : undefined} className={`min-w-0 ${last ? 'flex-none' : 'flex-1'}`}>
              <div className="flex items-center">
                <StepDot state={s.state} n={i + 1} />
                {!last && (
                  <span
                    aria-hidden="true"
                    className={`mx-2 h-0.5 flex-1 rounded-full ${s.state === 'done' ? 'bg-brand-600 dark:bg-brand-400' : 'bg-slate-200'}`}
                  />
                )}
              </div>
              <p className={`mt-2 pr-3 text-xs font-semibold ${s.state === 'upcoming' ? 'text-slate-500' : s.state === 'blocked' ? 'text-red-700' : 'text-slate-900'}`}>
                <span className="sr-only">{STATE_TEXT[s.state]}: </span>
                {s.label}
              </p>
              {s.detail && <p className="pr-3 text-[11px] text-slate-500 tabular-nums">{s.detail}</p>}
            </li>
          )
        })}
      </ol>
    </div>
  )
}

/* ---------------------------------------------------------------- meters and tiles */

export type MeterTone = 'brand' | 'green' | 'amber' | 'red' | 'violet' | 'slate'
const METER_TONES: Record<MeterTone, string> = {
  brand: 'bg-brand-600 dark:bg-brand-400',
  green: 'bg-green-500',
  amber: 'bg-amber-500',
  red: 'bg-red-500',
  violet: 'bg-violet-500',
  slate: 'bg-slate-400',
}

/**
 * Horizontal stacked bar (decorative: the numbers are always printed next to it).
 * Values are display-only proportions, never used for money arithmetic.
 */
export function Meter({
  segments,
  max,
  className = 'h-2',
}: {
  segments: { value: number; tone: MeterTone }[]
  max: number
  className?: string
}) {
  const safeMax = max > 0 ? max : 1
  const widths: number[] = []
  let used = 0
  for (const s of segments) {
    const pct = Math.min(Math.max(0, 100 - used), (Math.max(0, s.value) / safeMax) * 100)
    widths.push(pct)
    used += pct
  }
  return (
    <div aria-hidden="true" className={`flex w-full overflow-hidden rounded-full bg-slate-200/80 ${className}`}>
      {segments.map((s, i) =>
        widths[i]! > 0 ? <span key={i} className={`h-full ${METER_TONES[s.tone]} transition-[width] duration-500`} style={{ width: `${widths[i]}%` }} /> : null,
      )}
    </div>
  )
}

/** Compact KPI tile: label, large tabular value, optional context line and icon. */
export function StatTile({
  label,
  value,
  hint,
  icon: Icon,
  tone = 'brand',
  children,
}: {
  label: string
  value: ReactNode
  hint?: ReactNode
  icon?: IconType
  tone?: 'brand' | 'green' | 'amber' | 'red' | 'slate'
  children?: ReactNode
}) {
  const tones = {
    brand: 'bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300',
    green: 'bg-green-50 text-green-700',
    amber: 'bg-amber-50 text-amber-700',
    red: 'bg-red-50 text-red-700',
    slate: 'bg-slate-100 text-slate-600',
  }
  return (
    <div className="min-w-0 rounded-xl border border-slate-200 bg-surface p-4 shadow-card animate-fade-in">
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">{label}</p>
        {Icon && (
          <span className={`flex size-8 shrink-0 items-center justify-center rounded-lg ${tones[tone]}`}>
            <Icon className="size-4" aria-hidden="true" />
          </span>
        )}
      </div>
      <p className="mt-1 text-xl font-semibold tracking-tight text-slate-900 tabular-nums sm:text-2xl">{value}</p>
      {hint && <p className="mt-0.5 text-xs text-slate-500">{hint}</p>}
      {children}
    </div>
  )
}

/** Coloured note (information, warning, success) with an icon. */
export function Callout({
  tone = 'info',
  icon: Icon,
  title,
  children,
  role,
}: {
  tone?: 'info' | 'warning' | 'success' | 'danger'
  icon?: IconType
  title?: ReactNode
  children: ReactNode
  role?: 'alert' | 'status'
}) {
  const tones = {
    info: 'border-blue-200 bg-blue-50 text-blue-900',
    warning: 'border-amber-300 bg-amber-50 text-amber-900',
    success: 'border-green-200 bg-green-50 text-green-900',
    danger: 'border-red-200 bg-red-50 text-red-900',
  }
  const iconTones = { info: 'text-blue-700', warning: 'text-amber-700', success: 'text-green-700', danger: 'text-red-700' }
  return (
    <div role={role} className={`flex gap-3 rounded-xl border p-4 text-sm animate-fade-in ${tones[tone]}`}>
      {Icon && <Icon className={`mt-0.5 size-5 shrink-0 ${iconTones[tone]}`} aria-hidden="true" />}
      <div className="min-w-0">
        {title && <p className="font-semibold">{title}</p>}
        <div className={title ? 'mt-0.5' : ''}>{children}</div>
      </div>
    </div>
  )
}

/** Initials avatar for people lists. */
export function Avatar({ name, className = 'size-9' }: { name: string; className?: string }) {
  const initials = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]!.toUpperCase())
    .join('')
  return (
    <span aria-hidden="true" className={`flex shrink-0 items-center justify-center rounded-full bg-brand-100 text-xs font-semibold text-brand-800 dark:bg-brand-900 dark:text-brand-200 ${className}`}>
      {initials}
    </span>
  )
}
