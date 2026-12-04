/**
 * Shared presentation helpers for audit history (Audit log page and record timelines):
 * actor avatars, an icon and tone per action category, relative time with the exact time
 * available, and a readable before → after change list instead of raw JSON.
 */
import { Sparkles } from 'lucide-react'

import type { AuditEntry } from '../../lib/api/types'
import { formatDateTime } from '../../lib/formatting/format'
import { ACTION_TONE_CLASSES, actionMeta, computeChanges, fieldLabel, initials, relativeTime } from './auditFormat'

/* ------------------------------------------------------------------ actors */

/** Six calm avatar hues; the same name always gets the same colour. Works in both themes (mirrored palettes). */
const AVATAR_TONES = [
  'bg-blue-100 text-blue-800',
  'bg-violet-100 text-violet-800',
  'bg-teal-100 text-teal-800',
  'bg-amber-100 text-amber-800',
  'bg-rose-100 text-rose-800',
  'bg-green-100 text-green-800',
]

function hash(text: string): number {
  let h = 0
  for (let i = 0; i < text.length; i++) h = (h * 31 + text.charCodeAt(i)) | 0
  return Math.abs(h)
}

/** Decorative initials avatar; the name is always rendered as text next to it. */
export function Avatar({ name, kind = 'user', size = 'md' }: { name: string; kind?: string; size?: 'sm' | 'md' | 'lg' }) {
  const dims = size === 'sm' ? 'size-7 text-[11px]' : size === 'lg' ? 'size-10 text-sm' : 'size-8 text-xs'
  if (kind === 'system' || kind === 'integration') {
    return (
      <span aria-hidden="true" className={`flex shrink-0 items-center justify-center rounded-full bg-ink-800 text-white ring-2 ring-surface ${dims}`}>
        <Sparkles className="size-3.5 text-accent-400" aria-hidden="true" />
      </span>
    )
  }
  return (
    <span aria-hidden="true" className={`flex shrink-0 items-center justify-center rounded-full font-semibold ring-2 ring-surface ${AVATAR_TONES[hash(name) % AVATAR_TONES.length]} ${dims}`}>
      {initials(name)}
    </span>
  )
}

/* ------------------------------------------------------------------ actions */

export function ActionIcon({ action, size = 'md' }: { action: string; size?: 'sm' | 'md' }) {
  const { icon: Icon, tone } = actionMeta(action)
  const dims = size === 'sm' ? 'size-7' : 'size-9'
  return (
    <span aria-hidden="true" className={`relative z-[1] flex shrink-0 items-center justify-center rounded-full ring-1 ring-inset ${ACTION_TONE_CLASSES[tone]} ${dims}`}>
      <Icon className={size === 'sm' ? 'size-3.5' : 'size-4'} aria-hidden="true" />
    </span>
  )
}

/* ------------------------------------------------------------------ time */

/** Relative time with the exact timestamp as tooltip and machine-readable value. */
export function RelativeTime({ value, className = '' }: { value: string; className?: string }) {
  const exact = formatDateTime(value)
  return (
    <time dateTime={value} title={exact} className={`tabular-nums ${className}`}>
      {relativeTime(value)}
      <span className="sr-only"> ({exact})</span>
    </time>
  )
}

/* ------------------------------------------------------------------ changes */

function Value({ v, tone }: { v: string | null; tone: 'old' | 'new' }) {
  if (v === null) return <span className="text-slate-400 italic">empty</span>
  return (
    <span
      className={`rounded px-1.5 py-0.5 font-mono text-[12px] break-all ${tone === 'old' ? 'bg-red-50 text-red-800 line-through decoration-red-400/60' : 'bg-green-50 text-green-800'}`}
    >
      {v.length > 160 ? `${v.slice(0, 157)}…` : v}
    </span>
  )
}

/** Clean change list (field: old → new); raw JSON remains available in a nested details element. */
export function ChangeList({ entry, compact = false }: { entry: AuditEntry; compact?: boolean }) {
  const changes = computeChanges(entry.before, entry.after)
  const shown = compact ? changes.slice(0, 6) : changes
  return (
    <div className="space-y-2">
      {entry.reason && (
        <p className="text-xs text-slate-700">
          <span className="font-semibold text-slate-900">Reason:</span> {entry.reason}
        </p>
      )}
      {shown.length > 0 && (
        <dl className="@container divide-y divide-slate-100 overflow-hidden rounded-lg border border-slate-200 bg-slate-50/60 text-xs">
          {shown.map((c) => (
            <div key={c.field} className="grid gap-1 px-3 py-2 @md:grid-cols-[minmax(8rem,14rem)_1fr] @md:gap-3">
              <dt className="font-medium break-words text-slate-600">{fieldLabel(c.field)}</dt>
              <dd className="flex min-w-0 flex-wrap items-center gap-1.5 text-slate-800">
                {c.kind === 'changed' && (
                  <>
                    <Value v={c.before} tone="old" />
                    <span aria-label="changed to" className="text-slate-400">→</span>
                    <Value v={c.after} tone="new" />
                  </>
                )}
                {c.kind === 'added' && (c.after === null ? <Value v={null} tone="new" /> : <Value v={c.after} tone="new" />)}
                {c.kind === 'removed' && (
                  <>
                    <Value v={c.before} tone="old" />
                    <span className="text-slate-500">removed</span>
                  </>
                )}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {compact && changes.length > shown.length && <p className="text-xs text-slate-500">+ {changes.length - shown.length} more fields</p>}
      {(entry.before || entry.after) && (
        <details className="group/raw text-xs">
          <summary className="w-fit cursor-pointer rounded text-slate-500 hover:text-slate-800">Raw JSON</summary>
          <div className="@container mt-1.5"><div className="grid gap-2 @xl:grid-cols-2">
            {entry.before && (
              <pre className="max-h-64 overflow-auto rounded-lg bg-slate-100 p-2.5 font-mono text-[11px] leading-relaxed text-slate-700">Before: {JSON.stringify(entry.before, null, 1)}</pre>
            )}
            {entry.after && (
              <pre className="max-h-64 overflow-auto rounded-lg bg-slate-100 p-2.5 font-mono text-[11px] leading-relaxed text-slate-700">After: {JSON.stringify(entry.after, null, 1)}</pre>
            )}
          </div></div>
        </details>
      )}
    </div>
  )
}

