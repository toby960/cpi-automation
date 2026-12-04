/**
 * Small presentational helpers shared by the AP screens (invoices, documents, exceptions,
 * approvals, accounting). Local to these features; candidates for src/components later.
 */
import { AlertOctagon, AlertTriangle, CheckCircle2, Info, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import { initials } from './kitUtils'

/** Text inputs and selects: 44 px on phones, 36 px from md, theme-aware surface. */
export const inputCls =
  'mt-1 block min-h-11 w-full min-w-0 rounded-lg border border-slate-300 bg-surface px-3 py-1.5 text-sm text-slate-900 shadow-xs transition-colors placeholder:text-slate-400 hover:border-slate-400 aria-[invalid=true]:border-red-500 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-500 md:min-h-9'

export const labelCls = 'block text-sm font-medium text-slate-700'
export const eyebrowCls = 'text-xs font-medium tracking-wide text-slate-500 uppercase'

type CalloutTone = 'info' | 'success' | 'warning' | 'danger' | 'neutral'
const CALLOUT: Record<CalloutTone, { box: string; icon: string; Icon: LucideIcon }> = {
  info: { box: 'border-blue-200 bg-blue-50 text-blue-950', icon: 'text-blue-600', Icon: Info },
  success: { box: 'border-green-200 bg-green-50 text-green-950', icon: 'text-green-600', Icon: CheckCircle2 },
  warning: { box: 'border-amber-200 bg-amber-50 text-amber-950', icon: 'text-amber-600', Icon: AlertTriangle },
  danger: { box: 'border-red-200 bg-red-50 text-red-950', icon: 'text-red-600', Icon: AlertOctagon },
  neutral: { box: 'border-slate-200 bg-surface text-slate-800 shadow-card', icon: 'text-slate-500', Icon: Info },
}

/** Inline message with an icon. The tone is reinforced by the icon and the wording, never colour alone. */
export function Callout({
  tone = 'info',
  title,
  children,
  icon,
  className = '',
  role,
  testId,
  action,
}: {
  tone?: CalloutTone
  title?: ReactNode
  children?: ReactNode
  icon?: LucideIcon
  className?: string
  role?: 'status' | 'alert'
  testId?: string
  action?: ReactNode
}) {
  const t = CALLOUT[tone]
  const Icon = icon ?? t.Icon
  return (
    <div role={role} data-testid={testId} className={`flex min-w-0 gap-3 rounded-xl border p-3.5 text-sm animate-fade-in ${t.box} ${className}`}>
      <Icon className={`mt-0.5 size-4 shrink-0 ${t.icon}`} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className={title ? 'mt-0.5' : ''}>{children}</div>}
      </div>
      {action && <div className="shrink-0 self-center">{action}</div>}
    </div>
  )
}

const AVATAR_TONES = [
  'bg-brand-100 text-brand-800 dark:bg-brand-900 dark:text-brand-200',
  'bg-violet-100 text-violet-800',
  'bg-green-100 text-green-800',
  'bg-amber-100 text-amber-800',
  'bg-blue-100 text-blue-800',
]

/** Initials avatar; decorative (the name is always printed next to it). */
export function Avatar({ name, size = 'md' }: { name: string | null | undefined; size?: 'sm' | 'md' }) {
  const hash = [...(name ?? '')].reduce((a, c) => a + c.charCodeAt(0), 0)
  const dims = size === 'sm' ? 'size-6 text-[10px]' : 'size-8 text-xs'
  return (
    <span aria-hidden="true" className={`inline-flex shrink-0 items-center justify-center rounded-full font-semibold ring-2 ring-surface ${dims} ${name ? AVATAR_TONES[hash % AVATAR_TONES.length] : 'bg-slate-100 text-slate-500'}`}>
      {initials(name)}
    </span>
  )
}

/** Toggle chips for a single-choice filter (aria-pressed buttons in a labelled group). */
export function FilterChips<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: { value: T; label: string; count?: number }[]
  onChange: (v: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-1.5">
      {options.map((o) => {
        const on = o.value === value
        return (
          <button
            key={o.value || 'all'}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(o.value)}
            className={`inline-flex min-h-11 items-center gap-1.5 rounded-full border px-3 text-sm font-medium transition-colors md:min-h-8 ${
              on
                ? 'border-brand-600 bg-brand-600 text-white shadow-sm'
                : 'border-slate-200 bg-surface text-slate-700 hover:border-slate-300 hover:bg-slate-50'
            }`}
          >
            {o.label}
            {o.count !== undefined && (
              <span className={`rounded-full px-1.5 text-xs tabular-nums ${on ? 'bg-white/20 text-white' : 'bg-slate-100 text-slate-600'}`}>{o.count}</span>
            )}
          </button>
        )
      })}
    </div>
  )
}

/** Label + big number tile used in record headers. */
export function Stat({ label, value, hint, tone = 'default' }: { label: string; value: ReactNode; hint?: ReactNode; tone?: 'default' | 'danger' | 'warning' | 'success' }) {
  const toneCls = tone === 'danger' ? 'text-red-700' : tone === 'warning' ? 'text-amber-700' : tone === 'success' ? 'text-green-700' : 'text-slate-900'
  return (
    <div className="min-w-0">
      <p className={eyebrowCls}>{label}</p>
      <p className={`mt-1 truncate text-lg font-semibold tabular-nums ${toneCls}`}>{value}</p>
      {hint && <p className="mt-0.5 truncate text-xs text-slate-500">{hint}</p>}
    </div>
  )
}
