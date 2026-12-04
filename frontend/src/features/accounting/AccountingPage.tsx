import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Download, GitCompareArrows, History, Landmark, Loader2, Plug } from 'lucide-react'
import { Link } from 'react-router'

import { Button, Card, Empty, ErrorState, Loading, PageHeader, Pagination, StatusBadge, TableScroll } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api, apiBlob } from '../../lib/api/client'
import type { AccountingMappings, AccountingStatus, Page, SyncEvent } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDateTime, formatMoney, humanize, providerLabel } from '../../lib/formatting/format'
import { Callout, FilterChips, inputCls } from '../invoices/kit'

const REF_PATTERN = /^[A-Za-z0-9._:/-]{1,100}$/
const SYNC_STATUSES = ['pending', 'sending', 'unknown', 'confirmed', 'failed']

export function AccountingPage() {
  const canMap = usePermission('accounting:mappings_manage')
  const canExport = usePermission('accounting:export')
  return (
    <section className="space-y-6">
      <PageHeader title="Accounting" eyebrow="Accounts payable" icon={Landmark} subtitle="Export approved bills to the accounting system. No payments are made from here." />
      <StatusCard canMap={canMap} canExport={canExport} />
      <ExportsCard />
      <MappingsCard canMap={canMap} />
    </section>
  )
}

function StatusCard({ canMap, canExport }: { canMap: boolean; canExport: boolean }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const q = useQuery({ queryKey: ['accounting', 'status'], queryFn: () => api.get<AccountingStatus>('/accounting/status') })
  const setProvider = useMutation({
    mutationFn: (provider: string) => api.put<AccountingStatus>('/accounting/connection', { provider }),
    onSuccess: (s) => {
      qc.setQueryData(['accounting', 'status'], s)
      toast(`Export method switched to ${providerLabel(s.connection.provider)}.`)
      void qc.invalidateQueries({ queryKey: ['accounting', 'preview'] })
    },
  })
  const [csvNote, setCsvNote] = useState<string | null>(null)
  const download = useMutation({
    mutationFn: () => apiBlob('/accounting/exports.csv'),
    onSuccess: (blob) => {
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = 'bills-ready-for-export.csv'
      a.click()
      URL.revokeObjectURL(url)
      setCsvNote('Downloaded. Nothing is marked exported until you record each bill’s reference on its invoice.')
    },
  })
  if (q.isPending) return <Loading />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const s = q.data
  const c = s.connection
  const ok = c.health_ok
  return (
    <Card title="Connection" icon={Plug}>
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <div className="min-w-0">
          <div className="flex items-start gap-3" data-testid="accounting-connection">
            <span className={`relative flex size-12 shrink-0 items-center justify-center rounded-xl ${ok ? 'bg-green-50 text-green-700' : 'bg-red-50 text-red-700'}`}>
              <Landmark className="size-6" aria-hidden="true" />
              <span aria-hidden="true" className="absolute -top-0.5 -right-0.5 flex size-3.5">
                {ok && <span className="absolute inline-flex size-full animate-ping rounded-full bg-green-400 opacity-60 motion-reduce:hidden" />}
                <span className={`relative inline-flex size-3.5 rounded-full ring-2 ring-surface ${ok ? 'bg-green-500' : 'bg-red-500'}`} />
              </span>
            </span>
            <div className="min-w-0">
              <p className="flex flex-wrap items-center gap-2">
                <strong className="text-lg text-slate-900">{providerLabel(c.provider)}</strong>
                <StatusBadge status={c.status} />
              </p>
              <p className="mt-0.5 text-sm text-slate-600">
                <span className={`font-medium ${ok ? 'text-green-700' : 'text-red-700'}`}>{ok ? 'Healthy' : 'Needs attention'}</span> · {c.health_detail}
              </p>
              <p className="mt-0.5 text-xs text-slate-500">Last successful sync: {c.last_sync_at ? formatDateTime(c.last_sync_at) : 'never'}</p>
            </div>
          </div>
          {c.is_mock && (
            <Callout tone="warning" className="mt-4">
              Demo mode: bills go to a built-in mock, not to QuickBooks or any real ledger.
            </Callout>
          )}
          {c.last_error_safe && <Callout tone="danger" className="mt-3">Last error: {c.last_error_safe}</Callout>}
          <div className="mt-4 flex flex-wrap items-end gap-3">
            {canMap && (
              <label className="min-w-0 text-sm">
                <span className="block font-medium text-slate-700">Export method</span>
                <select
                  className={inputCls}
                  value={c.provider}
                  disabled={setProvider.isPending}
                  onChange={async (e) => {
                    const next = e.target.value
                    const ok = await confirm({ title: `Switch export method to ${providerLabel(next)}?`, body: 'Bills prepared from now on use the new method. Exports already sent are not changed.', confirmLabel: 'Switch export method' })
                    if (ok) setProvider.mutate(next)
                  }}
                >
                  {s.available_providers.map((p) => <option key={p} value={p}>{p === 'mock' ? 'Mock push (demo)' : 'CSV + manual confirmation'}</option>)}
                </select>
              </label>
            )}
            {canExport && c.manual_confirmation && (
              <Button variant="secondary" icon={Download} disabled={download.isPending} onClick={() => download.mutate()}>
                Download CSV of ready bills
              </Button>
            )}
          </div>
          {csvNote && <p className="mt-2 text-sm text-slate-700" role="status">{csvNote}</p>}
          {(setProvider.error ?? download.error) ? <div className="mt-2"><ErrorState error={setProvider.error ?? download.error} /></div> : null}
        </div>
        <div className="min-w-0">
          <div className="grid grid-cols-2 gap-3">
            <div className="rounded-xl bg-brand-50 p-4 dark:bg-brand-950">
              <p className="text-xs font-medium tracking-wide text-brand-700 uppercase dark:text-brand-300">Ready for export</p>
              <p className="mt-1 text-3xl font-semibold text-brand-900 tabular-nums dark:text-white">{s.ready_for_export}</p>
            </div>
            <div className="rounded-xl bg-slate-50 p-4">
              <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">Approved, not yet prepared</p>
              <p className="mt-1 text-3xl font-semibold text-slate-900 tabular-nums">{s.approved_not_prepared}</p>
            </div>
          </div>
          <p className="mt-4 mb-2 text-xs font-medium tracking-wide text-slate-500 uppercase">Export attempts by status</p>
          <ul className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            {SYNC_STATUSES.map((k) => {
              const n = s.events_by_status[k as keyof typeof s.events_by_status] ?? 0
              return (
                <li key={k} className="rounded-lg border border-slate-200 px-3 py-2">
                  <p className="text-lg font-semibold text-slate-900 tabular-nums">{n}</p>
                  <p className="flex items-center gap-1.5 text-xs text-slate-600"><span aria-hidden="true" className={`size-1.5 rounded-full ${DOT[k]}`} />{humanize(k)}</p>
                </li>
              )
            })}
          </ul>
        </div>
      </div>
    </Card>
  )
}

const DOT: Record<string, string> = { pending: 'bg-amber-500', sending: 'bg-amber-500', unknown: 'bg-amber-500', confirmed: 'bg-green-500', failed: 'bg-red-500' }

function ExportsCard() {
  const [status, setStatus] = useState('')
  const [offset, setOffset] = useState(0)
  const params = new URLSearchParams({ limit: '20', offset: String(offset) })
  if (status) params.set('status', status)
  const q = useQuery({
    queryKey: ['accounting', 'exports', params.toString()],
    queryFn: () => api.get<Page<SyncEvent>>(`/accounting/exports?${params}`),
    refetchInterval: (query) => (query.state.data?.items.some((e) => e.in_progress) ? 2000 : false),
  })
  return (
    <Card title="Export history" icon={History} actions={
      <FilterChips label="Status" value={status} onChange={(v) => { setStatus(v); setOffset(0) }} options={[{ value: '', label: 'All' }, ...SYNC_STATUSES.map((s) => ({ value: s, label: humanize(s) }))]} />
    }>
      {q.isPending && <Loading />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <Empty art="inbox">No exports yet. Prepare an approved invoice to begin.</Empty>}
      {q.data && q.data.items.length > 0 && (
        <>
          <TableScroll label="Export history table" className="-mx-5 border-y border-slate-200">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50">
                <tr className="[&>th]:px-3 [&>th]:py-2.5">
                  <th scope="col" className="pl-5">Invoice</th>
                  <th scope="col">Vendor</th>
                  <th scope="col" className="text-right">Total</th>
                  <th scope="col">Status</th>
                  <th scope="col" className="text-right">Attempts</th>
                  <th scope="col">Accounting reference</th>
                  <th scope="col" className="pr-5">Last error</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {q.data.items.map((e) => (
                  <tr key={e.id}>
                    <td className="py-3 pr-3 pl-5 whitespace-nowrap"><Link to={`/invoices/${e.invoice_id}`} className="font-semibold text-brand-700 hover:underline dark:text-brand-300">{e.invoice_number ?? 'Invoice'}</Link></td>
                    <td className="px-3 py-3 text-slate-800">{e.vendor_name ?? '—'}</td>
                    <td className="px-3 py-3 text-right font-medium whitespace-nowrap text-slate-900 tabular-nums">{e.total_amount ? formatMoney(e.total_amount) : '—'}</td>
                    <td className="px-3 py-3 whitespace-nowrap">
                      <span className="inline-flex flex-wrap items-center gap-1.5">
                        {e.in_progress && <Loader2 className="size-3.5 animate-spin text-amber-600" aria-hidden="true" />}
                        <StatusBadge status={e.status} />
                        {e.in_progress && <span className="text-xs text-slate-600">(in progress)</span>}
                        {e.retryable && <span className="text-xs text-red-800">(retry from the invoice)</span>}
                      </span>
                    </td>
                    <td className="px-3 py-3 text-right text-slate-700 tabular-nums">{e.attempt_count}</td>
                    <td className="px-3 py-3 whitespace-nowrap">{e.external_id ? <span className="font-mono text-xs text-slate-800">{e.external_id}</span> : '—'}{e.reconciled && <span className="text-xs text-slate-600"> (reconciled)</span>}</td>
                    <td className="py-3 pr-5 pl-3 text-red-800">{e.last_error_safe ?? ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
          <Pagination total={q.data.total} limit={q.data.limit} offset={q.data.offset} onChange={setOffset} />
        </>
      )}
    </Card>
  )
}

function MappingsCard({ canMap }: { canMap: boolean }) {
  const q = useQuery({ queryKey: ['accounting', 'mappings'], queryFn: () => api.get<AccountingMappings>('/accounting/mappings') })
  if (q.isPending) return <Loading />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const m = q.data
  const mappedV = m.vendors.length - m.unmapped_vendors
  const mappedC = m.cost_codes.length - m.unmapped_cost_codes
  return (
    <Card title="Mappings" icon={GitCompareArrows} description="How vendors and cost codes appear in the accounting system.">
      <p className="mb-4 text-sm text-slate-600">
        {m.unmapped_vendors} active vendor(s) and {m.unmapped_cost_codes} active cost code(s) are unmapped. An invoice that uses them cannot be exported.
        {!canMap && ' Only finance can change mappings.'}
      </p>
      <div className="grid gap-6 lg:grid-cols-2">
        <MappingTable
          title="Vendors → accounting vendor ID"
          progress={[mappedV, m.vendors.length]}
          rows={m.vendors.map((v) => ({ id: v.id, label: `${v.vendor_code} · ${v.display_name}`, value: v.external_accounting_id, note: v.status !== 'active' ? v.status : null }))}
          path={(id) => `/accounting/mappings/vendors/${id}`}
          field="external_accounting_id"
          canMap={canMap}
        />
        <MappingTable
          title="Cost codes → GL account"
          progress={[mappedC, m.cost_codes.length]}
          rows={m.cost_codes.map((c) => ({ id: c.id, label: `${c.code} · ${c.name}`, value: c.gl_account, note: c.active ? null : 'inactive' }))}
          path={(id) => `/accounting/mappings/cost-codes/${id}`}
          field="gl_account"
          canMap={canMap}
        />
      </div>
    </Card>
  )
}

interface Row { id: string; label: string; value: string | null; note: string | null }

function MappingTable({ title, rows, path, field, canMap, progress }: { title: string; rows: Row[]; path: (id: string) => string; field: string; canMap: boolean; progress: [number, number] }) {
  const [done, total] = progress
  const pct = total ? Math.round((Math.max(0, done) / total) * 100) : 0
  return (
    <div className="min-w-0 rounded-xl border border-slate-200">
      <div className="border-b border-slate-200 px-4 py-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
          <span className="text-xs text-slate-500 tabular-nums">{Math.max(0, done)} of {total} mapped</span>
        </div>
        <span aria-hidden="true" className="mt-2 block h-1.5 overflow-hidden rounded-full bg-slate-100">
          <span className={`block h-full rounded-full ${pct === 100 ? 'bg-green-500' : 'bg-brand-500'}`} style={{ width: `${pct}%` }} />
        </span>
      </div>
      <TableScroll label={title}>
        <table className="min-w-full text-left text-sm">
          <tbody className="divide-y divide-slate-100">
            {rows.map((r) => <MappingRow key={r.id} row={r} path={path(r.id)} field={field} canMap={canMap} />)}
          </tbody>
        </table>
      </TableScroll>
    </div>
  )
}

function MappingRow({ row, path, field, canMap }: { row: Row; path: string; field: string; canMap: boolean }) {
  const qc = useQueryClient()
  const [value, setValue] = useState(row.value ?? '')
  const save = useMutation({
    mutationFn: () => api.put(path, { [field]: value.trim() || null }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['accounting'] }),
  })
  const valid = value.trim() === '' || REF_PATTERN.test(value.trim())
  const dirty = value.trim() !== (row.value ?? '')
  return (
    <tr>
      <td className="py-2 pr-3 pl-4">
        <span className="text-slate-900">{row.label}</span>
        {row.note && <span className="ml-1.5 rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">{row.note}</span>}
        {!row.value && canMap && <span className="ml-1.5 rounded bg-amber-50 px-1.5 py-0.5 text-xs font-medium text-amber-800 ring-1 ring-amber-600/20 ring-inset">Unmapped</span>}
      </td>
      <td className="py-2 pr-4 pl-3 text-right">
        {canMap ? (
          <span className="flex items-center justify-end gap-2">
            <input
              aria-label={`Mapping for ${row.label}`}
              className="min-h-11 w-32 rounded-md border border-slate-300 bg-surface px-2 py-1 font-mono text-xs aria-[invalid=true]:border-red-500 md:min-h-8"
              value={value}
              aria-invalid={!valid}
              onChange={(e) => setValue(e.target.value)}
            />
            <Button variant={dirty ? 'primary' : 'secondary'} size="sm" disabled={!dirty || !valid || save.isPending} onClick={() => save.mutate()}>Save</Button>
            {save.isSuccess && !dirty && <span className="text-xs text-green-800" role="status">Saved</span>}
            {save.isError && <span className="text-xs text-red-800" role="alert">Not saved</span>}
          </span>
        ) : (row.value ? <span className="font-mono text-xs text-slate-800">{row.value}</span> : <span className="text-red-800">unmapped</span>)}
      </td>
    </tr>
  )
}
