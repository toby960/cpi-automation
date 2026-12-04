import { useQuery } from '@tanstack/react-query'
import { CalendarRange, ChevronDown, ScrollText, Search, ShieldCheck, X } from 'lucide-react'
import { useId, useState } from 'react'
import { Link } from 'react-router'

import { Button, Card, Empty, ErrorState, Loading, PageHeader, Pagination } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { AuditEntry, Page } from '../../lib/api/types'
import { formatDateTime, humanize } from '../../lib/formatting/format'
import { actionLabel, actionMeta, actorName, computeChanges, hasDetails } from './auditFormat'
import { ActionIcon, Avatar, ChangeList, RelativeTime } from './auditPresentation'

/* ------------------------------------------------------------------ timeline */

function TimelineItem({ e, last }: { e: AuditEntry; last: boolean }) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const details = hasDetails(e)
  const changeCount = computeChanges(e.before, e.after).length
  const actor = actorName(e)
  return (
    <li data-testid="timeline-entry" className="relative flex gap-3 pb-5 last:pb-0">
      {!last && <span aria-hidden="true" className="absolute top-8 bottom-0 left-[13.5px] w-px bg-slate-200" />}
      <ActionIcon action={e.action} size="sm" />
      <div className="min-w-0 flex-1 pt-0.5">
        <p className="text-sm leading-snug">
          <strong className="font-semibold text-slate-900">{actionLabel(e.action)}</strong>
        </p>
        <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-xs text-slate-500">
          <span className="text-slate-600">by {actor}</span>
          <span aria-hidden="true">·</span>
          <RelativeTime value={e.created_at} />
        </p>
        {details && (
          <>
            <button
              type="button"
              aria-expanded={open}
              aria-controls={panelId}
              onClick={() => setOpen((v) => !v)}
              className="mt-1 -ml-1 inline-flex min-h-11 items-center gap-1 rounded px-1 text-xs font-medium text-brand-700 hover:text-brand-800 md:min-h-7 dark:text-brand-300 dark:hover:text-brand-200"
            >
              <ChevronDown className={`size-3.5 transition-transform duration-150 ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
              {open ? 'Hide details' : changeCount > 0 ? `${changeCount} ${changeCount === 1 ? 'change' : 'changes'}` : 'Details'}
            </button>
            {open && (
              <div id={panelId} className="mt-1.5 animate-fade-in">
                <ChangeList entry={e} compact />
              </div>
            )}
          </>
        )}
      </div>
    </li>
  )
}

/** History of one record and its related records, oldest first. */
export function Timeline({ path }: { path: string }) {
  const q = useQuery({ queryKey: ['timeline', path], queryFn: () => api.get<AuditEntry[]>(path) })
  return (
    <Card
      title="Audit timeline"
      icon={ScrollText}
      description={q.data && q.data.length > 0 ? `${q.data.length} recorded ${q.data.length === 1 ? 'event' : 'events'}, oldest first` : undefined}
    >
      {q.isPending && <Loading />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.length === 0 && <Empty art="inbox">No recorded events.</Empty>}
      {q.data && q.data.length > 0 && (
        <ol className="text-sm">
          {q.data.map((e, i) => (
            <TimelineItem key={e.id} e={e} last={i === q.data.length - 1} />
          ))}
        </ol>
      )}
    </Card>
  )
}

/* ------------------------------------------------------------------ audit log */

const RECORD_ROUTES: Record<string, string> = {
  invoice: '/invoices',
  purchase_order: '/purchase-orders',
  delivery: '/deliveries',
  requisition: '/requisitions',
  vendor: '/vendors',
  project: '/projects',
  cost_code: '/cost-codes',
  material: '/materials',
  document: '/documents',
}

/** Link to the record when it has a page (REP-08). */
function RecordRef({ e }: { e: AuditEntry }) {
  const base = RECORD_ROUTES[e.entity_type]
  const label = humanize(e.entity_type)
  const short = e.entity_id ? e.entity_id.slice(0, 8) : null
  const inner = (
    <>
      {label}
      {short && <span className="ml-1 font-mono text-[11px] text-slate-500">#{short}</span>}
    </>
  )
  if (!base || !e.entity_id)
    return <span className="inline-flex items-center rounded-md bg-slate-100 px-1.5 py-0.5 text-xs font-medium text-slate-700">{inner}</span>
  return (
    <Link
      to={`${base}/${e.entity_id}`}
      className="inline-flex items-center rounded-md bg-brand-50 px-1.5 py-0.5 text-xs font-medium text-brand-700 underline-offset-2 hover:underline dark:bg-brand-950 dark:text-brand-300"
    >
      {inner}
    </Link>
  )
}

function dayKey(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toDateString()
}

function dayLabel(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const today = new Date()
  const yesterday = new Date(today)
  yesterday.setDate(today.getDate() - 1)
  if (d.toDateString() === today.toDateString()) return 'Today'
  if (d.toDateString() === yesterday.toDateString()) return 'Yesterday'
  return d.toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })
}

function AuditRow({ e }: { e: AuditEntry }) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const details = hasDetails(e)
  const changes = computeChanges(e.before, e.after).length
  const actor = actorName(e)
  const { category } = actionMeta(e.action)
  return (
    <li data-testid="audit-row" className="group px-4 py-3 transition-colors hover:bg-slate-50/70 sm:px-5">
      <div className="flex gap-3">
        <ActionIcon action={e.action} />
        <div className="grid min-w-0 flex-1 gap-x-4 gap-y-1.5 md:grid-cols-[minmax(0,1fr)_12rem_9rem_auto] md:items-center">
          <div className="min-w-0">
            <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="font-semibold text-slate-900">{actionLabel(e.action)}</span>
              <RecordRef e={e} />
            </p>
            <p className="mt-0.5 truncate font-mono text-[11px] text-slate-500" title={e.action}>
              <span className="sr-only">Category {category}, action code </span>
              {e.action}
            </p>
          </div>
          <div className="flex min-w-0 items-center gap-2 text-sm">
            <Avatar name={actor} kind={e.actor_type} size="sm" />
            <span className="truncate text-slate-700">
              <span className="sr-only">By </span>
              {actor}
            </span>
          </div>
          <div className="text-xs text-slate-500 md:text-right">
            <RelativeTime value={e.created_at} className="font-medium text-slate-700" />
            <span className="hidden md:block" aria-hidden="true">
              {new Date(e.created_at).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })}
            </span>
          </div>
          <div className="md:w-28 md:text-right">
            {details ? (
              <button
                type="button"
                aria-expanded={open}
                aria-controls={panelId}
                onClick={() => setOpen((v) => !v)}
                className="-ml-1 inline-flex min-h-11 items-center gap-1 rounded-md px-1.5 text-xs font-medium text-brand-700 hover:bg-brand-50 md:ml-0 md:min-h-8 dark:text-brand-300 dark:hover:bg-brand-950"
              >
                {open ? 'Hide' : changes > 0 ? `${changes} ${changes === 1 ? 'change' : 'changes'}` : 'Details'}
                <ChevronDown className={`size-3.5 transition-transform duration-150 ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
              </button>
            ) : (
              <span className="hidden text-xs text-slate-400 md:inline">No field changes</span>
            )}
          </div>
        </div>
      </div>
      {open && (
        <div id={panelId} className="mt-3 animate-fade-in md:ml-12">
          <ChangeList entry={e} />
          {e.request_id && <p className="mt-2 text-[11px] text-slate-500">Request <span className="font-mono">{e.request_id}</span> · {formatDateTime(e.created_at)}</p>}
        </div>
      )}
    </li>
  )
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const RECORD_TYPES = ['invoice', 'purchase_order', 'delivery', 'requisition', 'exception', 'vendor', 'cost_code', 'project', 'document', 'user', 'report']
const QUICK_ACTIONS: [string, string][] = [
  ['invoice.', 'Invoices'],
  ['approval.', 'Approvals'],
  ['exception.', 'Exceptions'],
  ['member.', 'Members'],
  ['accounting.', 'Accounting'],
]

export function AuditLogPage() {
  const [action, setAction] = useState('')
  const [entityType, setEntityType] = useState('')
  const [entityId, setEntityId] = useState('')
  const [since, setSince] = useState('')
  const [until, setUntil] = useState('')
  const [offset, setOffset] = useState(0)
  const params = new URLSearchParams({ limit: '50', offset: String(offset) })
  if (action.trim()) params.set('action', action.trim())
  if (entityType) params.set('entity_type', entityType)
  const idInvalid = entityId.trim() !== '' && !UUID_RE.test(entityId.trim())
  if (UUID_RE.test(entityId.trim())) params.set('entity_id', entityId.trim())
  if (since) params.set('since', `${since}T00:00:00`)
  // "To date" includes that whole day (the API's `until` is exclusive).
  if (until) params.set('until', `${until}T23:59:59.999`)
  const reset = (fn: (v: string) => void) => (v: string) => {
    fn(v)
    setOffset(0)
  }
  const filtered = Boolean(action || entityType || entityId || since || until)
  const clear = () => {
    setAction('')
    setEntityType('')
    setEntityId('')
    setSince('')
    setUntil('')
    setOffset(0)
  }
  const field =
    'mt-1.5 block min-h-11 w-full rounded-lg border border-slate-300 bg-surface px-3 py-2 text-sm text-slate-900 shadow-sm transition-colors placeholder:text-slate-400 hover:border-slate-400 focus:border-brand-500 focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-0 md:min-h-10'
  const labelText = 'block text-xs font-medium tracking-wide text-slate-500 uppercase'
  const q = useQuery({
    queryKey: ['audit-logs', params.toString()],
    queryFn: () => api.get<Page<AuditEntry>>(`/audit-logs?${params}`),
  })

  const groups: { key: string; label: string; items: AuditEntry[] }[] = []
  for (const e of q.data?.items ?? []) {
    const key = dayKey(e.created_at)
    const last = groups[groups.length - 1]
    if (last && last.key === key) last.items.push(e)
    else groups.push({ key, label: dayLabel(e.created_at), items: [e] })
  }

  return (
    <section className="space-y-5">
      <PageHeader
        title="Audit log"
        icon={ScrollText}
        eyebrow="Governance"
        subtitle="Append-only record of who did what, and when. Sensitive fields are redacted when recorded."
        actions={
          <span className="inline-flex items-center gap-1.5 rounded-full bg-green-50 px-3 py-1 text-xs font-medium text-green-800 ring-1 ring-green-600/20 ring-inset">
            <ShieldCheck className="size-3.5" aria-hidden="true" />
            Append-only · tamper-evident
          </span>
        }
      />

      <div role="search" aria-label="Filter audit events" className="rounded-xl border border-slate-200 bg-surface p-4 shadow-card sm:p-5">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,0.9fr)_minmax(0,0.9fr)]">
          <label className="min-w-0">
            <span className={labelText}>Action starts with</span>
            <span className="relative block">
              <Search className="pointer-events-none absolute top-1/2 left-3 mt-[3px] size-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
              <input className={`${field} pl-9`} placeholder="e.g. invoice." value={action} onChange={(e) => reset(setAction)(e.target.value)} />
            </span>
          </label>
          <label className="min-w-0">
            <span className={labelText}>Record type</span>
            <select className={field} value={entityType} onChange={(e) => reset(setEntityType)(e.target.value)}>
              <option value="">All</option>
              {RECORD_TYPES.map((t) => (
                <option key={t} value={t}>
                  {humanize(t)}
                </option>
              ))}
            </select>
          </label>
          <label className="min-w-0">
            <span className={labelText}>Record ID</span>
            <input
              className={`${field} font-mono ${idInvalid ? 'border-red-400 hover:border-red-500' : ''}`}
              placeholder="paste an ID"
              value={entityId}
              aria-invalid={idInvalid ? true : undefined}
              aria-describedby={idInvalid ? 'audit-id-help' : undefined}
              onChange={(e) => reset(setEntityId)(e.target.value)}
            />
            {idInvalid && (
              <span id="audit-id-help" className="mt-1 block text-xs text-red-700">
                Paste a full record ID to filter by it.
              </span>
            )}
          </label>
          <label className="min-w-0">
            <span className={labelText}>From date</span>
            <input type="date" className={field} value={since} onChange={(e) => reset(setSince)(e.target.value)} />
          </label>
          <label className="min-w-0">
            <span className={labelText}>To date</span>
            <input type="date" className={field} value={until} onChange={(e) => reset(setUntil)(e.target.value)} />
          </label>
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
          <span className="mr-1 text-xs font-medium text-slate-500">Quick filters</span>
          {QUICK_ACTIONS.map(([prefix, label]) => {
            const active = action === prefix
            return (
              <button
                key={prefix}
                type="button"
                aria-pressed={active}
                onClick={() => reset(setAction)(active ? '' : prefix)}
                className={`inline-flex min-h-9 items-center rounded-full px-3 text-xs font-medium ring-1 transition-colors ring-inset md:min-h-7 ${
                  active
                    ? 'bg-brand-600 text-white ring-brand-600'
                    : 'bg-surface text-slate-700 ring-slate-300 hover:bg-slate-50 hover:ring-slate-400'
                }`}
              >
                {label}
              </button>
            )
          })}
          {filtered && (
            <Button variant="ghost" size="sm" icon={X} onClick={clear} className="ml-auto">
              Clear filters
            </Button>
          )}
        </div>
      </div>

      {q.isPending && <Loading label="Loading audit events…" />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && (
        <Empty art="search" title="No matching events" action={filtered ? <Button variant="secondary" size="sm" onClick={clear}>Clear filters</Button> : undefined}>
          No matching events.
        </Empty>
      )}
      {q.data && q.data.items.length > 0 && (
        <>
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-card">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/70 px-4 py-2.5 sm:px-5">
              <p className="text-sm text-slate-600">
                <strong className="font-semibold text-slate-900 tabular-nums">{q.data.total}</strong> {q.data.total === 1 ? 'event' : 'events'}
                {filtered ? ' match your filters' : ' recorded'}
              </p>
              <p className="hidden items-center gap-1.5 text-xs text-slate-500 sm:flex">
                <CalendarRange className="size-3.5" aria-hidden="true" />
                Newest first · times in your browser's timezone
              </p>
            </div>
            {groups.map((g) => (
              <section key={g.key} aria-label={g.label}>
                <h2 className="border-b border-slate-100 bg-slate-50/40 px-4 py-1.5 text-xs font-semibold tracking-wide text-slate-500 uppercase sm:px-5">
                  {g.label}
                </h2>
                <ul className="divide-y divide-slate-100">
                  {g.items.map((e) => (
                    <AuditRow key={e.id} e={e} />
                  ))}
                </ul>
              </section>
            ))}
          </div>
          <Pagination total={q.data.total} limit={q.data.limit} offset={q.data.offset} onChange={setOffset} />
        </>
      )}
    </section>
  )
}
