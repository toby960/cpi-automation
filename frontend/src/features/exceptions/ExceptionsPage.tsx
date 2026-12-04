import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { ShieldAlert, SlidersHorizontal, X } from 'lucide-react'

import { Button, Empty, ErrorState, Loading, PageHeader, Pagination } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { Page, WorkException } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { sumAmounts } from '../../lib/formatting/decimal'
import { formatMoney, humanize } from '../../lib/formatting/format'
import { FilterChips, inputCls } from '../invoices/kit'
import { ExceptionCard } from './ExceptionCard'

const TYPES = ['quantity_variance', 'missing_delivery', 'price_variance', 'duplicate_invoice', 'missing_po', 'po_not_found', 'unknown_vendor', 'vendor_mismatch', 'total_mismatch', 'line_arithmetic', 'unmatched_line', 'uom_mismatch', 'currency_mismatch', 'po_invalid']

const EMPTY_FILTERS = { state: 'open', exception_type: '', severity: '', assigned_to: '', min_amount: '', project_id: '', vendor_id: '', older_than_days: '' }

export function ExceptionsPage() {
  const canReadVendors = usePermission('vendors:read')
  const [filters, setFilters] = useState(EMPTY_FILTERS)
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
    <label className="min-w-0 text-sm">
      <span className="block text-xs font-medium text-slate-600">{label}</span>
      <select className={inputCls} value={filters[key]} onChange={(e) => set(key, e.target.value)}>
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </label>
  )
  const active = Object.entries(filters).filter(([k, v]) => k !== 'state' && v).length
  const items = list.data?.items ?? []
  const atRisk = sumAmounts(items.filter((e) => ['open', 'assigned', 'waiting_external'].includes(e.status)).map((e) => e.amount_at_risk))
  const bySeverity = (sev: string[]) => items.filter((e) => sev.includes(e.severity)).length
  return (
    <section>
      <PageHeader
        title="Exceptions"
        eyebrow="Accounts payable"
        icon={ShieldAlert}
        subtitle="Discrepancies found by the matching rules, largest amount at risk first."
      />
      <div className="mb-4 rounded-xl border border-slate-200 bg-surface shadow-card">
        <div className="flex flex-col gap-3 border-b border-slate-100 p-3 sm:flex-row sm:items-center sm:justify-between">
          <FilterChips
            label="State"
            value={filters.state}
            onChange={(v) => set('state', v)}
            options={[{ value: 'open', label: 'Open' }, { value: 'closed', label: 'Closed' }, { value: 'all', label: 'All' }]}
          />
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <SlidersHorizontal className="size-4 text-slate-400" aria-hidden="true" />
            <span className="text-slate-600">{active ? `${active} filter${active === 1 ? '' : 's'} applied` : 'No extra filters'}</span>
            {active > 0 && (
              <Button variant="ghost" size="sm" icon={X} onClick={() => { setFilters((f) => ({ ...EMPTY_FILTERS, state: f.state })); setOffset(0) }}>
                Clear filters
              </Button>
            )}
          </div>
        </div>
        <div className="grid grid-cols-1 gap-3 p-3 min-[420px]:grid-cols-2 md:grid-cols-4 xl:grid-cols-7">
          {select('Type', 'exception_type', [['', 'All'], ...TYPES.map((t): [string, string] => [t, humanize(t)])])}
          {select('Severity', 'severity', [['', 'All'], ['critical', 'Critical'], ['high', 'High'], ['medium', 'Medium'], ['low', 'Low']])}
          {select('Assigned', 'assigned_to', [['', 'Anyone'], ['me', 'Me'], ['unassigned', 'Unassigned']])}
          {select('Project', 'project_id', [['', 'All'], ...(projects.data?.items ?? []).map((p): [string, string] => [p.id, `${p.project_code} ${p.name}`])])}
          {canReadVendors && select('Vendor', 'vendor_id', [['', 'All'], ...(vendors.data?.items ?? []).map((v): [string, string] => [v.id, v.display_name])])}
          {select('Age', 'older_than_days', [['', 'Any age'], ['1', 'Older than 1 day'], ['3', 'Older than 3 days'], ['7', 'Older than 7 days'], ['30', 'Older than 30 days']])}
          <label className="min-w-0 text-sm">
            <span className="block text-xs font-medium text-slate-600">Min. amount at risk</span>
            <span className="relative block">
              <span aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 mt-0.5 -translate-y-1/2 text-sm text-slate-400">$</span>
              <input inputMode="decimal" className={`${inputCls} pl-6 tabular-nums`} value={filters.min_amount} aria-invalid={amountValid ? undefined : true} aria-describedby={amountValid ? undefined : 'min-amount-error'} onChange={(e) => set('min_amount', e.target.value.replace(/[^\d.]/g, ''))} />
            </span>
            {!amountValid && <span id="min-amount-error" className="mt-1 block text-xs text-red-700">Enter an amount like 500 or 1250.50 (ignored until valid)</span>}
          </label>
        </div>
      </div>
      {list.data && list.data.items.length > 0 && (
        <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-sm text-slate-600" aria-live="polite">
          <span><strong className="text-slate-900 tabular-nums">{list.data.total}</strong> exception{list.data.total === 1 ? '' : 's'}</span>
          {atRisk !== '0.00' && <span><strong className="text-slate-900 tabular-nums">{formatMoney(atRisk)}</strong> at risk on this page</span>}
          <span className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="size-2 rounded-full bg-red-500" />{bySeverity(['critical', 'high'])} high or critical</span>
          <span className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="size-2 rounded-full bg-amber-500" />{bySeverity(['medium'])} medium</span>
          <span className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="size-2 rounded-full bg-slate-400" />{bySeverity(['low', 'info'])} low</span>
        </div>
      )}
      {list.isPending && <Loading />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && (
        <Empty art={filters.state === 'open' && active === 0 ? 'clipboard' : 'search'} title={filters.state === 'open' && active === 0 ? 'No open exceptions' : 'Nothing matches'}>
          No exceptions match these filters.
        </Empty>
      )}
      <div className="space-y-3">
        {list.data?.items.map((e) => <ExceptionCard key={e.id} exc={e} showEntity />)}
      </div>
      {list.data && <Pagination total={list.data.total} limit={list.data.limit} offset={list.data.offset} onChange={setOffset} />}
    </section>
  )
}
