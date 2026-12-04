import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { Button, Card, Empty, ErrorState, Loading, PageHeader, Pagination, StatusBadge, TableScroll } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api, apiBlob } from '../../lib/api/client'
import type { AccountingMappings, AccountingStatus, Page, SyncEvent } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDateTime, formatMoney, humanize, providerLabel } from '../../lib/formatting/format'

const REF_PATTERN = /^[A-Za-z0-9._:/-]{1,100}$/
const SYNC_STATUSES = ['pending', 'sending', 'unknown', 'confirmed', 'failed']

export function AccountingPage() {
  const canMap = usePermission('accounting:mappings_manage')
  const canExport = usePermission('accounting:export')
  return (
    <section className="space-y-4">
      <PageHeader title="Accounting" subtitle="Export approved bills to the accounting system. No payments are made from here." />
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
  return (
    <Card title="Connection">
      <p className="flex flex-wrap items-center gap-2 text-sm" data-testid="accounting-connection">
        <strong>{providerLabel(c.provider)}</strong>
        <StatusBadge status={c.status} />
        <span className="text-slate-600">{c.health_detail}</span>
      </p>
      {c.is_mock && (
        <p className="mt-2 rounded border border-amber-300 bg-amber-50 p-2 text-sm">
          Demo mode: bills go to a built-in mock, not to QuickBooks or any real ledger.
        </p>
      )}
      {c.last_error_safe && <p className="mt-2 text-sm text-red-800">Last error: {c.last_error_safe}</p>}
      <p className="mt-2 text-sm">
        Last successful sync: {c.last_sync_at ? formatDateTime(c.last_sync_at) : 'never'} · <strong>{s.ready_for_export}</strong> ready for export ·{' '}
        <strong>{s.approved_not_prepared}</strong> approved, not yet prepared ·{' '}
        {SYNC_STATUSES.map((k) => `${humanize(k)} ${s.events_by_status[k as keyof typeof s.events_by_status] ?? 0}`).join(' · ')}
      </p>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        {canMap && (
          <label className="text-sm">
            <span className="block text-slate-700">Export method</span>
            <select
              className="mt-1 rounded border border-slate-300 px-2 py-1.5"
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
          <Button variant="secondary" disabled={download.isPending} onClick={() => download.mutate()}>
            Download CSV of ready bills
          </Button>
        )}
      </div>
      {csvNote && <p className="mt-2 text-sm" role="status">{csvNote}</p>}
      {(setProvider.error ?? download.error) ? <ErrorState error={setProvider.error ?? download.error} /> : null}
    </Card>
  )
}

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
    <Card title="Export history">
      <label className="mb-3 block text-sm">
        <span className="block text-slate-700">Status</span>
        <select className="mt-1 rounded border border-slate-300 px-2 py-1.5" value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0) }}>
          <option value="">All</option>
          {SYNC_STATUSES.map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
        </select>
      </label>
      {q.isPending && <Loading />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <Empty>No exports yet. Prepare an approved invoice to begin.</Empty>}
      {q.data && q.data.items.length > 0 && (
        <>
          <TableScroll label="Export history table">
            <table className="min-w-full text-left text-sm">
              <thead className="text-slate-600">
                <tr>{['Invoice', 'Vendor', 'Total', 'Status', 'Attempts', 'Accounting reference', 'Last error'].map((h) => <th key={h} scope="col" className="py-1 pr-3 font-medium">{h}</th>)}</tr>
              </thead>
              <tbody>
                {q.data.items.map((e) => (
                  <tr key={e.id} className="border-t border-slate-100">
                    <td className="py-1 pr-3"><Link to={`/invoices/${e.invoice_id}`} className="text-blue-800 underline">{e.invoice_number ?? 'Invoice'}</Link></td>
                    <td className="py-1 pr-3">{e.vendor_name ?? '—'}</td>
                    <td className="py-1 pr-3 tabular-nums">{e.total_amount ? formatMoney(e.total_amount) : '—'}</td>
                    <td className="py-1 pr-3"><StatusBadge status={e.status} />{e.in_progress && <span className="ml-1 text-xs">(in progress)</span>}{e.retryable && <span className="ml-1 text-xs text-red-800">(retry from the invoice)</span>}</td>
                    <td className="py-1 pr-3">{e.attempt_count}</td>
                    <td className="py-1 pr-3">{e.external_id ?? '—'}{e.reconciled && <span className="text-xs text-slate-600"> (reconciled)</span>}</td>
                    <td className="py-1 pr-3 text-red-800">{e.last_error_safe ?? ''}</td>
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
  return (
    <Card title="Mappings">
      <p className="mb-3 text-sm text-slate-600">
        {m.unmapped_vendors} active vendor(s) and {m.unmapped_cost_codes} active cost code(s) are unmapped. An invoice that uses them cannot be exported.
        {!canMap && ' Only finance can change mappings.'}
      </p>
      <div className="grid gap-6 lg:grid-cols-2">
        <MappingTable
          title="Vendors → accounting vendor ID"
          rows={m.vendors.map((v) => ({ id: v.id, label: `${v.vendor_code} · ${v.display_name}`, value: v.external_accounting_id, note: v.status !== 'active' ? v.status : null }))}
          path={(id) => `/accounting/mappings/vendors/${id}`}
          field="external_accounting_id"
          canMap={canMap}
        />
        <MappingTable
          title="Cost codes → GL account"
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

function MappingTable({ title, rows, path, field, canMap }: { title: string; rows: Row[]; path: (id: string) => string; field: string; canMap: boolean }) {
  return (
    <div>
      <h3 className="mb-2 font-medium">{title}</h3>
      <TableScroll label={title}>
        <table className="min-w-full text-left text-sm">
          <tbody>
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
    <tr className="border-t border-slate-100">
      <td className="py-1 pr-3">{row.label}{row.note && <span className="text-xs text-slate-500"> ({row.note})</span>}</td>
      <td className="py-1 pr-3">
        {canMap ? (
          <span className="flex items-center gap-2">
            <input
              aria-label={`Mapping for ${row.label}`}
              className="w-36 rounded border border-slate-300 px-2 py-1"
              value={value}
              aria-invalid={!valid}
              onChange={(e) => setValue(e.target.value)}
            />
            <Button variant="secondary" disabled={!dirty || !valid || save.isPending} onClick={() => save.mutate()}>Save</Button>
            {save.isSuccess && !dirty && <span className="text-xs text-green-800" role="status">Saved</span>}
            {save.isError && <span className="text-xs text-red-800" role="alert">Not saved</span>}
          </span>
        ) : (row.value ?? <span className="text-red-800">unmapped</span>)}
      </td>
    </tr>
  )
}
