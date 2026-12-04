import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { Empty, ErrorState, Loading, PageHeader, Pagination } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { Page, WorkException } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { humanize } from '../../lib/formatting/format'
import { ExceptionCard } from './ExceptionCard'

const TYPES = ['quantity_variance', 'missing_delivery', 'price_variance', 'duplicate_invoice', 'missing_po', 'po_not_found', 'unknown_vendor', 'vendor_mismatch', 'total_mismatch', 'line_arithmetic', 'unmatched_line', 'uom_mismatch', 'currency_mismatch', 'po_invalid']

export function ExceptionsPage() {
  const canReadVendors = usePermission('vendors:read')
  const [filters, setFilters] = useState({ state: 'open', exception_type: '', severity: '', assigned_to: '', min_amount: '', project_id: '', vendor_id: '', older_than_days: '' })
  const projects = useQuery({ queryKey: ['projects', 'options'], queryFn: () => api.get<Page<{ id: string; project_code: string; name: string }>>('/projects?limit=200') })
  const vendors = useQuery({ queryKey: ['vendors', 'options', 'all'], queryFn: () => api.get<Page<{ id: string; vendor_code: string; display_name: string }>>('/vendors?limit=200'), enabled: canReadVendors })
  const [offset, setOffset] = useState(0)
  const params = new URLSearchParams({ limit: '25', offset: String(offset), sort: '-amount_at_risk' })
  const amountValid = filters.min_amount === '' || /^\d+(\.\d{1,2})?$/.test(filters.min_amount)
  for (const [k, v] of Object.entries(filters)) if (v && (k !== 'min_amount' || amountValid)) params.set(k, v)
  const list = useQuery({
    queryKey: ['exceptions', 'list', params.toString()],
    queryFn: () => api.get<Page<WorkException>>(`/exceptions?${params}`),
  })
  const set = (k: keyof typeof filters, v: string) => {
    setFilters((f) => ({ ...f, [k]: v }))
    setOffset(0)
  }
  const select = (label: string, key: keyof typeof filters, options: [string, string][]) => (
    <label className="min-w-0 max-w-full text-sm">
      <span className="block font-medium text-slate-700">{label}</span>
      <select className="mt-1 min-h-11 w-full max-w-full rounded border border-slate-300 px-2 py-1.5 sm:w-auto sm:max-w-64 md:min-h-0" value={filters[key]} onChange={(e) => set(key, e.target.value)}>
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </label>
  )
  return (
    <section>
      <PageHeader title="Exceptions" subtitle="Discrepancies found by the matching rules, largest amount at risk first." />
      <div className="mb-4 grid grid-cols-2 items-end gap-3 sm:flex sm:flex-wrap">
        {select('State', 'state', [['open', 'Open'], ['closed', 'Closed'], ['all', 'All']])}
        {select('Type', 'exception_type', [['', 'All'], ...TYPES.map((t): [string, string] => [t, humanize(t)])])}
        {select('Severity', 'severity', [['', 'All'], ['critical', 'Critical'], ['high', 'High'], ['medium', 'Medium'], ['low', 'Low']])}
        {select('Assigned', 'assigned_to', [['', 'Anyone'], ['me', 'Me'], ['unassigned', 'Unassigned']])}
        {select('Project', 'project_id', [['', 'All'], ...(projects.data?.items ?? []).map((p): [string, string] => [p.id, `${p.project_code} ${p.name}`])])}
        {canReadVendors && select('Vendor', 'vendor_id', [['', 'All'], ...(vendors.data?.items ?? []).map((v): [string, string] => [v.id, v.display_name])])}
        {select('Age', 'older_than_days', [['', 'Any age'], ['1', 'Older than 1 day'], ['3', 'Older than 3 days'], ['7', 'Older than 7 days'], ['30', 'Older than 30 days']])}
        <label className="text-sm">
          <span className="block font-medium text-slate-700">Min. amount at risk</span>
          <input inputMode="decimal" className="mt-1 min-h-11 w-full rounded border border-slate-300 px-2 py-1.5 aria-[invalid]:border-red-500 sm:w-32 md:min-h-0" value={filters.min_amount} aria-invalid={amountValid ? undefined : true} aria-describedby={amountValid ? undefined : 'min-amount-error'} onChange={(e) => set('min_amount', e.target.value.replace(/[^\d.]/g, ''))} />
          {!amountValid && <span id="min-amount-error" className="mt-1 block text-xs text-red-700">Enter an amount like 500 or 1250.50 (ignored until valid)</span>}
        </label>
      </div>
      {list.isPending && <Loading />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && <Empty>No exceptions match these filters.</Empty>}
      <div className="space-y-3">
        {list.data?.items.map((e) => <ExceptionCard key={e.id} exc={e} showEntity />)}
      </div>
      {list.data && <Pagination total={list.data.total} limit={list.data.limit} offset={list.data.offset} onChange={setOffset} />}
    </section>
  )
}
