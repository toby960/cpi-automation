import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { Card, Empty, ErrorState, Loading, PageHeader, Pagination, TableScroll } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { AuditEntry, Page } from '../../lib/api/types'
import { formatDateTime, humanize } from '../../lib/formatting/format'

function actor(e: AuditEntry): string {
  return e.actor_name ?? (e.actor_type === 'integration' ? 'Accounting integration' : humanize(e.actor_type))
}

function Changes({ e }: { e: AuditEntry }) {
  if (!e.before && !e.after && !e.reason) return null
  return (
    <details className="text-xs">
      <summary className="cursor-pointer text-slate-600">Details</summary>
      {e.reason && <p className="mt-1">Reason: {e.reason}</p>}
      {e.before && <pre className="mt-1 overflow-x-auto rounded bg-slate-50 p-2">Before: {JSON.stringify(e.before, null, 1)}</pre>}
      {e.after && <pre className="mt-1 overflow-x-auto rounded bg-slate-50 p-2">After: {JSON.stringify(e.after, null, 1)}</pre>}
    </details>
  )
}

/** History of one record and its related records, oldest first. */
export function Timeline({ path }: { path: string }) {
  const q = useQuery({ queryKey: ['timeline', path], queryFn: () => api.get<AuditEntry[]>(path) })
  return (
    <Card title="Audit timeline">
      {q.isPending && <Loading />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.length === 0 && <Empty>No recorded events.</Empty>}
      {q.data && q.data.length > 0 && (
        <ol className="space-y-2 border-l border-slate-200 pl-4 text-sm">
          {q.data.map((e) => (
            <li key={e.id} data-testid="timeline-entry">
              <span className="text-slate-500 tabular-nums">{formatDateTime(e.created_at)}</span>{' '}
              <strong>{humanize(e.action.replace(/\./g, ' '))}</strong>{' '}
              <span className="text-slate-600">by {actor(e)}</span>
              <Changes e={e} />
            </li>
          ))}
        </ol>
      )}
    </Card>
  )
}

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
function RecordCell({ e }: { e: AuditEntry }) {
  const base = RECORD_ROUTES[e.entity_type]
  const label = humanize(e.entity_type)
  if (!base || !e.entity_id) return <>{label}</>
  return <Link to={`${base}/${e.entity_id}`} className="text-blue-800 underline">{label}</Link>
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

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
  if (UUID_RE.test(entityId.trim())) params.set('entity_id', entityId.trim())
  if (since) params.set('since', `${since}T00:00:00`)
  // "To date" includes that whole day (the API's `until` is exclusive).
  if (until) params.set('until', `${until}T23:59:59.999`)
  const reset = (fn: (v: string) => void) => (v: string) => {
    fn(v)
    setOffset(0)
  }
  const field = 'mt-1 min-h-11 w-full rounded border border-slate-300 px-2 py-1.5 md:min-h-0'
  const q = useQuery({
    queryKey: ['audit-logs', params.toString()],
    queryFn: () => api.get<Page<AuditEntry>>(`/audit-logs?${params}`),
  })
  return (
    <section className="space-y-3">
      <PageHeader title="Audit log" subtitle="Append-only record of who did what, and when. Sensitive fields are redacted when recorded." />
      <div className="grid grid-cols-1 items-end gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <label className="min-w-0 text-sm">
          <span className="block font-medium text-slate-700">Action starts with</span>
          <input className={field} placeholder="e.g. invoice." value={action} onChange={(e) => reset(setAction)(e.target.value)} />
        </label>
        <label className="min-w-0 text-sm">
          <span className="block font-medium text-slate-700">Record type</span>
          <select className={field} value={entityType} onChange={(e) => reset(setEntityType)(e.target.value)}>
            <option value="">All</option>
            {['invoice', 'purchase_order', 'delivery', 'requisition', 'exception', 'vendor', 'cost_code', 'project', 'document', 'user', 'report'].map((t) => <option key={t} value={t}>{humanize(t)}</option>)}
          </select>
        </label>
        <label className="min-w-0 text-sm">
          <span className="block font-medium text-slate-700">Record ID</span>
          <input className={field} placeholder="paste an ID" value={entityId} aria-invalid={entityId.trim() !== '' && !UUID_RE.test(entityId.trim()) ? true : undefined} onChange={(e) => reset(setEntityId)(e.target.value)} />
        </label>
        <label className="min-w-0 text-sm">
          <span className="block font-medium text-slate-700">From date</span>
          <input type="date" className={field} value={since} onChange={(e) => reset(setSince)(e.target.value)} />
        </label>
        <label className="min-w-0 text-sm">
          <span className="block font-medium text-slate-700">To date</span>
          <input type="date" className={field} value={until} onChange={(e) => reset(setUntil)(e.target.value)} />
        </label>
      </div>
      {q.isPending && <Loading />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <Empty>No matching events.</Empty>}
      {q.data && q.data.items.length > 0 && (
        <>
          <TableScroll label="Audit events table" className="rounded-lg border border-slate-200 bg-white">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-slate-600">
                <tr>{['When', 'Action', 'Record', 'By', 'Details'].map((h) => <th key={h} scope="col" className="px-3 py-2 font-medium">{h}</th>)}</tr>
              </thead>
              <tbody>
                {q.data.items.map((e) => (
                  <tr key={e.id} className="border-t border-slate-100 align-top" data-testid="audit-row">
                    <td className="px-3 py-1.5 whitespace-nowrap tabular-nums">{formatDateTime(e.created_at)}</td>
                    <td className="px-3 py-1.5"><span className="block">{humanize(e.action.replace(/\./g, ' '))}</span><span className="font-mono text-xs text-slate-500">{e.action}</span></td>
                    <td className="px-3 py-1.5"><RecordCell e={e} /></td>
                    <td className="px-3 py-1.5">{actor(e)}</td>
                    <td className="px-3 py-1.5"><Changes e={e} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
          <Pagination total={q.data.total} limit={q.data.limit} offset={q.data.offset} onChange={setOffset} />
        </>
      )}
    </section>
  )
}
