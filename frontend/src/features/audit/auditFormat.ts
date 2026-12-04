/** Pure helpers for audit history presentation (kept apart from components for fast refresh). */
import type { IconType } from '../../components/ui'
import type { AuditEntry } from '../../lib/api/types'
import { formatDateTime, humanize } from '../../lib/formatting/format'
import { BadgeCheck, Building2, ChartColumn, ClipboardList, FileText, Hash, HardHat, KeyRound, Landmark, Package, Receipt, Scale, ShieldCheck, ShoppingCart, Store, TriangleAlert, Truck, Users } from 'lucide-react'

export function actorName(e: AuditEntry): string {
  return e.actor_name ?? (e.actor_type === 'integration' ? 'Accounting integration' : humanize(e.actor_type))
}

export function initials(name: string): string {
  const parts = name.replace(/\(.*?\)/g, '').trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) return '?'
  const first = parts[0]!.charAt(0)
  const last = parts.length > 1 ? parts[parts.length - 1]!.charAt(0) : ''
  return (first + last).toUpperCase()
}


export type ActionTone = 'green' | 'red' | 'amber' | 'brand' | 'slate'

const CATEGORY_ICONS: [RegExp, IconType, string][] = [
  [/^invoice/, Receipt, 'Invoice'],
  [/^purchase_order|^po\./, ShoppingCart, 'Purchase order'],
  [/^delivery|^receiving/, Truck, 'Receiving'],
  [/^requisition/, ClipboardList, 'Requisition'],
  [/^rfq|^quotation/, Scale, 'Sourcing'],
  [/^approval/, ShieldCheck, 'Approval'],
  [/^exception/, TriangleAlert, 'Exception'],
  [/^member|^seed\.membership/, Users, 'Member'],
  [/^auth/, KeyRound, 'Sign-in'],
  [/^document/, FileText, 'Document'],
  [/^vendor/, Store, 'Vendor'],
  [/^project/, HardHat, 'Project'],
  [/^material/, Package, 'Material'],
  [/^cost_code/, Hash, 'Cost code'],
  [/^accounting/, Landmark, 'Accounting'],
  [/^report/, ChartColumn, 'Report'],
  [/^organization|^seed/, Building2, 'Organization'],
]

const GOOD = /(approved|exported|resolved|matched|accepted|confirmed|cleared|reactivated|ready_for_export|invite_accepted)$/
const BAD = /(rejected|denied|failed|disputed|reversed|cancelled|deactivated|abandoned|payment_details_changed)$/
const WARN = /(exception\.created|unknown|override|duplicate|waiting_external|information_requested|rematched)/
const NEUTRAL = /(updated|changed|switched|logout|login_via_invite|mapped|downloaded)$/

export function actionMeta(action: string): { icon: IconType; category: string; tone: ActionTone } {
  const found = CATEGORY_ICONS.find(([re]) => re.test(action))
  const icon = found?.[1] ?? BadgeCheck
  const category = found?.[2] ?? 'Activity'
  const tone: ActionTone = BAD.test(action) ? 'red' : WARN.test(action) ? 'amber' : GOOD.test(action) ? 'green' : NEUTRAL.test(action) ? 'slate' : 'brand'
  return { icon, category, tone }
}

export const ACTION_TONE_CLASSES: Record<ActionTone, string> = {
  green: 'bg-green-50 text-green-700 ring-green-600/20',
  red: 'bg-red-50 text-red-700 ring-red-600/20',
  amber: 'bg-amber-50 text-amber-700 ring-amber-600/25',
  brand: 'bg-brand-50 text-brand-700 ring-brand-600/15 dark:bg-brand-950 dark:text-brand-300 dark:ring-brand-400/25',
  slate: 'bg-slate-100 text-slate-600 ring-slate-500/15',
}

/** "invoice.exported" -> "Invoice exported" (the readable label tests and people rely on). */
export function actionLabel(action: string): string {
  return humanize(action.replace(/\./g, ' '))
}


export function relativeTime(value: string, now = Date.now()): string {
  const t = new Date(value).getTime()
  if (Number.isNaN(t)) return value
  const s = Math.round((now - t) / 1000)
  if (s < 0) return formatDateTime(value)
  if (s < 45) return 'just now'
  const m = Math.round(s / 60)
  if (m < 60) return `${m} min ago`
  const h = Math.round(m / 60)
  if (h < 24) return `${h} h ago`
  const d = Math.round(h / 24)
  if (d === 1) return 'yesterday'
  if (d < 7) return `${d} days ago`
  return new Date(value).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: d > 300 ? 'numeric' : undefined })
}


export interface FieldChange {
  field: string
  before: string | null
  after: string | null
  kind: 'changed' | 'added' | 'removed'
}

function flatten(value: unknown, prefix = '', out: Record<string, unknown> = {}, depth = 0): Record<string, unknown> {
  if (value && typeof value === 'object' && !Array.isArray(value) && depth < 2) {
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) flatten(v, prefix ? `${prefix}.${k}` : k, out, depth + 1)
  } else if (prefix) {
    out[prefix] = value
  }
  return out
}

function display(v: unknown): string | null {
  if (v === null || v === undefined || v === '') return null
  if (typeof v === 'string') return v
  if (typeof v === 'number' || typeof v === 'boolean') return String(v)
  return JSON.stringify(v)
}

/** Field-level differences between the redacted before/after snapshots. */
export function computeChanges(before: AuditEntry['before'], after: AuditEntry['after']): FieldChange[] {
  const b = flatten(before ?? {})
  const a = flatten(after ?? {})
  const keys = Array.from(new Set([...Object.keys(b), ...Object.keys(a)]))
  const out: FieldChange[] = []
  for (const key of keys) {
    const bv = display(b[key])
    const av = display(a[key])
    const inB = key in b
    const inA = key in a
    if (before && after && inB && inA && bv === av) continue
    out.push({ field: key, before: bv, after: av, kind: !inB || bv === null ? 'added' : !inA || av === null ? 'removed' : 'changed' })
  }
  return out
}

export function fieldLabel(field: string): string {
  return field
    .split('.')
    .map((p) => humanize(p.replace(/_id$/, '').replace(/_json$/, '')))
    .join(' › ')
}


export function hasDetails(e: AuditEntry): boolean {
  return Boolean(e.before || e.after || e.reason)
}
