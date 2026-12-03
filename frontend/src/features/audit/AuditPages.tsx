import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { Card, Empty, ErrorState, Loading, PageHeader, Pagination } from '../../components/ui'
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

export function AuditLogPage() {
  const [action, setAction] = useState('')
  const [entityType, setEntityType] = useState('')
  const [offset, setOffset] = useState(0)
  const params = new URLSearchParams({ limit: '50', offset: String(offset) })
  if (action.trim()) params.set('action', action.trim())
  if (entityType) params.set('entity_type', entityType)
  const q = useQuery({
    queryKey: ['audit-logs', params.toString()],
    queryFn: () => api.get<Page<AuditEntry>>(`/audit-logs?${params}`),
  })
  return (
    <section className="space-y-3">
      <PageHeader title="Audit log" subtitle="Append-only record of who did what, and when. Sensitive fields are redacted when recorded." />
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm">
          <span className="block font-medium text-slate-700">Action starts with</span>
          <input className="mt-1 w-56 rounded border border-slate-300 px-2 py-1.5" placeholder="e.g. invoice." value={action} onChange={(e) => { setAction(e.target.value); setOffset(0) }} />
        </label>
        <label className="text-sm">
          <span className="block font-medium text-slate-700">Record type</span>
          <select className="mt-1 rounded border border-slate-300 px-2 py-1.5" value={entityType} onChange={(e) => { setEntityType(e.target.value); setOffset(0) }}>
            <option value="">All</option>
            {['invoice', 'purchase_order', 'delivery', 'requisition', 'exception', 'vendor', 'cost_code', 'project', 'document', 'user', 'report'].map((t) => <option key={t} value={t}>{humanize(t)}</option>)}
          </select>
        </label>
      </div>
      {q.isPending && <Loading />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <Empty>No matching events.</Empty>}
      {q.data && q.data.items.length > 0 && (
        <>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-slate-600">
                <tr>{['When', 'Action', 'Record', 'By', 'Details'].map((h) => <th key={h} scope="col" className="px-3 py-2 font-medium">{h}</th>)}</tr>
              </thead>
              <tbody>
                {q.data.items.map((e) => (
                  <tr key={e.id} className="border-t border-slate-100 align-top" data-testid="audit-row">
                    <td className="px-3 py-1.5 tabular-nums">{formatDateTime(e.created_at)}</td>
                    <td className="px-3 py-1.5 font-mono text-xs">{e.action}</td>
                    <td className="px-3 py-1.5">{humanize(e.entity_type)}</td>
                    <td className="px-3 py-1.5">{actor(e)}</td>
                    <td className="px-3 py-1.5"><Changes e={e} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination total={q.data.total} limit={q.data.limit} offset={q.data.offset} onChange={setOffset} />
        </>
      )}
    </section>
  )
}
