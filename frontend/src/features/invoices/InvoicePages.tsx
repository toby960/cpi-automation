import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router'

import { Button, Card, DefinitionList, Empty, ErrorState, Loading, PageHeader, Pagination, StatusBadge } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { InvoiceDetail, InvoiceSummary, Page, POSummary, Vendor } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize, qty } from '../../lib/formatting/format'
import { ExportCard } from '../accounting/ExportCard'
import { ApprovalPanel } from '../approvals/ApprovalPanel'
import { Timeline } from '../audit/AuditPages'
import { ExceptionCard } from '../exceptions/ExceptionCard'

const STATUSES = ['exception', 'pending_approval', 'approved', 'ready_for_export', 'exported', 'rejected']
const EDITABLE = new Set(['received', 'needs_review', 'matching', 'exception', 'pending_approval'])

export function InvoicesPage() {
  const [status, setStatus] = useState('')
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const params = new URLSearchParams({ limit: '25', offset: String(offset) })
  if (status) params.set('status', status)
  if (q.trim()) params.set('q', q.trim())
  const list = useQuery({
    queryKey: ['invoices', 'list', params.toString()],
    queryFn: () => api.get<Page<InvoiceSummary>>(`/invoices?${params}`),
  })
  return (
    <section>
      <PageHeader title="Invoices" subtitle="Create invoices from reviewed documents (Documents page)." />
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <label className="text-sm">
          <span className="block font-medium text-slate-700">Search number or vendor</span>
          <input type="search" className="mt-1 w-64 rounded border border-slate-300 px-2 py-1.5" value={q} onChange={(e) => { setQ(e.target.value); setOffset(0) }} />
        </label>
        <label className="text-sm">
          <span className="block font-medium text-slate-700">Status</span>
          <select className="mt-1 rounded border border-slate-300 px-2 py-1.5" value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0) }}>
            <option value="">All</option>
            {STATUSES.map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
          </select>
        </label>
      </div>
      {list.isPending && <Loading />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && <Empty>No invoices.</Empty>}
      {list.data && list.data.items.length > 0 && (
        <>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-slate-600">
                <tr>{['Invoice', 'Status', 'Vendor', 'PO', 'Total', 'Open exceptions', 'Due'].map((h) => <th key={h} scope="col" className="px-4 py-2 font-medium">{h}</th>)}</tr>
              </thead>
              <tbody>
                {list.data.items.map((i) => (
                  <tr key={i.id} className="border-t border-slate-100">
                    <td className="px-4 py-2"><Link to={`/invoices/${i.id}`} className="text-blue-800 underline">{i.invoice_number}</Link></td>
                    <td className="px-4 py-2"><StatusBadge status={i.status} /></td>
                    <td className="px-4 py-2">{i.vendor_name ?? '—'}{!i.vendor_id && <span className="text-xs text-red-700"> (unrecognised)</span>}</td>
                    <td className="px-4 py-2">{i.po_number ?? '—'}</td>
                    <td className="px-4 py-2 tabular-nums">{formatMoney(i.total_amount, i.currency)}</td>
                    <td className="px-4 py-2">{i.open_exceptions || '—'}</td>
                    <td className="px-4 py-2">{formatDate(i.due_date)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination total={list.data.total} limit={list.data.limit} offset={list.data.offset} onChange={setOffset} />
        </>
      )}
    </section>
  )
}

export function InvoiceDetailPage() {
  const { id = '' } = useParams()
  const qc = useQueryClient()
  const canManage = usePermission('invoices:manage')
  const canSeeExport = usePermission('accounting:read')
  const key = ['invoices', 'detail', id]
  const inv = useQuery({ queryKey: key, queryFn: () => api.get<InvoiceDetail>(`/invoices/${id}`) })
  const [reason, setReason] = useState('')
  const onDone = (d: InvoiceDetail) => {
    qc.setQueryData(key, d)
    return qc.invalidateQueries({ predicate: (q) => q.queryKey[0] === 'exceptions' || (q.queryKey[0] === 'invoices' && q.queryKey[1] === 'list') })
  }
  const rematch = useMutation({ mutationFn: () => api.post<InvoiceDetail>(`/invoices/${id}/match`, { version: inv.data?.version }), onSuccess: onDone })
  const reject = useMutation({ mutationFn: () => api.post<InvoiceDetail>(`/invoices/${id}/reject`, { version: inv.data?.version, reason }), onSuccess: onDone })
  const patch = useMutation({ mutationFn: (body: Record<string, unknown>) => api.patch<InvoiceDetail>(`/invoices/${id}`, { version: inv.data?.version, ...body }), onSuccess: onDone })

  if (inv.isPending) return <Loading />
  if (inv.isError) return <ErrorState error={inv.error} onRetry={() => inv.refetch()} />
  const d = inv.data
  const editable = canManage && EDITABLE.has(d.status)
  const results = new Map(d.match?.line_results.map((r) => [r.invoice_line_id, r]))
  const openExc = d.exceptions.filter((e) => ['open', 'assigned', 'waiting_external'].includes(e.status))
  const closedExc = d.exceptions.filter((e) => !openExc.includes(e))
  const needsVendor = openExc.some((e) => e.exception_type === 'unknown_vendor' || e.exception_type === 'vendor_mismatch')
  const needsPO = openExc.some((e) => ['missing_po', 'po_not_found'].includes(e.exception_type))

  return (
    <div className="space-y-4">
      <Link to="/invoices" className="text-sm text-blue-800 underline">← Invoices</Link>
      <PageHeader
        title={`Invoice ${d.invoice_number}`}
        subtitle={<span className="flex flex-wrap items-center gap-2"><span data-testid="invoice-status"><StatusBadge status={d.status} /></span>{d.vendor_name ?? 'Unknown vendor'} · {formatMoney(d.total_amount, d.currency)}</span>}
      />
      {d.status === 'pending_approval' && (
        <p className="rounded border border-green-300 bg-green-50 p-3 text-sm">
          Matching passed{d.match?.status === 'manually_approved' ? ' with exceptions accepted by finance' : ''}. Awaiting approval.
        </p>
      )}
      {d.approval && (
        <ApprovalPanel key={`${d.approval.id}-${d.version}`} requestId={d.approval.id} onChanged={() => void qc.invalidateQueries({ queryKey: key })} />
      )}
      {canSeeExport && ['approved', 'ready_for_export', 'exported'].includes(d.status) && (
        <ExportCard invoiceId={d.id} invoiceVersion={d.version} invoiceStatus={d.status} onChanged={() => void qc.invalidateQueries({ queryKey: key })} />
      )}
      {d.status_reason && <p className="rounded border border-slate-200 bg-white p-3 text-sm">{d.status_reason}</p>}

      {openExc.length > 0 && (
        <section aria-label="Open exceptions" className="space-y-3">
          <h2 className="text-lg font-semibold">Open exceptions ({openExc.length})</h2>
          {openExc.map((e) => <ExceptionCard key={e.id} exc={e} />)}
        </section>
      )}

      {editable && (needsVendor || needsPO) && <FixReferences inv={d} pending={patch.isPending} error={patch.error} onSave={(b) => patch.mutate(b)} />}

      <Card title="Invoice details">
        <DefinitionList items={[
          ['Vendor (as printed)', d.vendor_name_extracted],
          ['Purchase order', d.purchase_order_id ? <Link key="po" to={`/purchase-orders/${d.purchase_order_id}`} className="text-blue-800 underline">{d.po_number}</Link> : d.non_po_confirmed ? 'Non-PO (confirmed by finance)' : '—'],
          ['PO number printed', d.purchase_order_number_extracted],
          ['Project', d.project_label],
          ['Invoice date', formatDate(d.invoice_date)],
          ['Due date', formatDate(d.due_date)],
          ['Subtotal', formatMoney(d.subtotal)],
          ['Tax / shipping / discount', `${formatMoney(d.tax_amount)} / ${formatMoney(d.shipping_amount)} / ${formatMoney(d.discount_amount)}`],
          ['Total', <strong key="t">{formatMoney(d.total_amount, d.currency)}</strong>],
          ['Source document', d.source_document_id ? <Link key="doc" to={`/documents/${d.source_document_id}`} className="text-blue-800 underline">View original</Link> : 'Entered manually'],
        ]} />
      </Card>

      <Card title="Match evidence (calculated by the system, not the AI)">
        {!d.match ? <Empty>Not matched yet.</Empty> : (
          <>
            <p className="mb-2 text-sm text-slate-600">
              {humanize(d.match.match_type)} match · {humanize(d.match.status)} · policy {d.match.tolerance_policy_version} · evaluated {formatDate(d.match.evaluated_at)}
            </p>
            <div className="overflow-x-auto">
              <table className="min-w-full text-left text-sm">
                <thead className="text-slate-600">
                  <tr>{['Line', 'Description', 'PO line', 'Ordered', 'Accepted', 'Billed before', 'Billed now', 'Over', 'PO price', 'Invoice price', 'Price Δ'].map((h) => <th key={h} scope="col" className="py-1 pr-3 font-medium">{h}</th>)}</tr>
                </thead>
                <tbody>
                  {d.lines.map((l) => {
                    const r = results.get(l.id)
                    return (
                      <tr key={l.id} className={`border-t border-slate-100 ${r && !r.ok ? 'bg-red-50' : ''}`}>
                        <td className="py-1 pr-3">{l.line_number}{r && !r.ok && <span className="sr-only"> (issue)</span>}</td>
                        <td className="py-1 pr-3">{l.description}</td>
                        <td className="py-1 pr-3">
                          {editable && d.po_lines.length > 0 ? (
                            <select
                              aria-label={`Line ${l.line_number} PO line`}
                              className="rounded border border-slate-300 px-1 py-0.5"
                              value={l.purchase_order_line_id ?? ''}
                              onChange={(e) => patch.mutate({ lines: d.lines.map((x) => ({ description: x.description, quantity: x.quantity, unit_price: x.unit_price, unit_of_measure: x.unit_of_measure, line_total: x.line_total, purchase_order_line_id: x.id === l.id ? e.target.value || null : x.purchase_order_line_id })) })}
                            >
                              <option value="">Unmatched</option>
                              {d.po_lines.map((p) => <option key={p.id} value={p.id}>#{p.line_number} {p.description}</option>)}
                            </select>
                          ) : (l.po_line_number ?? '—')}
                        </td>
                        <td className="py-1 pr-3 tabular-nums">{r?.ordered ? qty(r.ordered) : '—'}</td>
                        <td className="py-1 pr-3 tabular-nums">{r?.accepted ? qty(r.accepted) : '—'}</td>
                        <td className="py-1 pr-3 tabular-nums">{r?.previously_billed ? qty(r.previously_billed) : '—'}</td>
                        <td className="py-1 pr-3 tabular-nums">{qty(l.quantity)}</td>
                        <td className="py-1 pr-3 tabular-nums" data-testid={`over-${l.line_number}`}>{r?.quantity_variance && Number(r.quantity_variance) > 0 ? qty(r.quantity_variance) : '0'}</td>
                        <td className="py-1 pr-3 tabular-nums">{r?.po_unit_price ? formatMoney(r.po_unit_price) : '—'}</td>
                        <td className="py-1 pr-3 tabular-nums">{formatMoney(l.unit_price)}</td>
                        <td className="py-1 pr-3 tabular-nums">{r?.price_variance_pct ? `+${r.price_variance_pct}%` : '—'}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
        {patch.isError && <ErrorState error={patch.error} />}
      </Card>

      {canManage && EDITABLE.has(d.status) && (
        <Card title="Actions">
          <div className="flex flex-wrap items-end gap-2">
            <Button variant="secondary" disabled={rematch.isPending} onClick={() => rematch.mutate()}>Re-run matching</Button>
            <label className="text-sm">
              <span className="block text-slate-700">Rejection reason</span>
              <input className="mt-1 w-72 rounded border border-slate-300 px-2 py-1.5" value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
            <Button variant="secondary" disabled={reason.trim().length < 3 || reject.isPending} onClick={() => window.confirm('Reject this invoice?') && reject.mutate()}>Reject invoice</Button>
          </div>
          {(rematch.isError || reject.isError) && <ErrorState error={rematch.error ?? reject.error} />}
        </Card>
      )}

      {closedExc.length > 0 && (
        <details className="rounded-lg border border-slate-200 bg-white p-4">
          <summary className="cursor-pointer font-medium">Closed exceptions ({closedExc.length})</summary>
          <div className="mt-3 space-y-3">{closedExc.map((e) => <ExceptionCard key={e.id} exc={e} />)}</div>
        </details>
      )}

      <Timeline path={`/invoices/${d.id}/timeline`} />
    </div>
  )
}

function FixReferences({ inv, pending, error, onSave }: { inv: InvoiceDetail; pending: boolean; error: unknown; onSave: (b: Record<string, unknown>) => void }) {
  const [vendorId, setVendorId] = useState(inv.vendor_id ?? '')
  const [poId, setPoId] = useState(inv.purchase_order_id ?? '')
  const vendors = useQuery({ queryKey: ['vendors', 'options', 'active'], queryFn: () => api.get<Page<Vendor>>('/vendors?status=active&limit=200') })
  const pos = useQuery({
    queryKey: ['purchase-orders', 'for-vendor', vendorId],
    queryFn: () => api.get<Page<POSummary>>(`/purchase-orders?limit=100${vendorId ? `&vendor_id=${vendorId}` : ''}`),
  })
  return (
    <Card title="Fix vendor / purchase order">
      <p className="mb-2 text-sm text-slate-600">Corrections are audited and re-run the matching rules. Nothing is guessed automatically.</p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm">
          <span className="block text-slate-700">Vendor</span>
          <select className="mt-1 rounded border border-slate-300 px-2 py-1.5" value={vendorId} onChange={(e) => setVendorId(e.target.value)}>
            <option value="">Select…</option>
            {vendors.data?.items.map((v) => <option key={v.id} value={v.id}>{v.display_name}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="block text-slate-700">Purchase order</span>
          <select className="mt-1 rounded border border-slate-300 px-2 py-1.5" value={poId} onChange={(e) => setPoId(e.target.value)}>
            <option value="">None</option>
            {pos.data?.items.map((p) => <option key={p.id} value={p.id}>{p.po_number} · {p.vendor.label} · {formatMoney(p.total_amount)}</option>)}
          </select>
        </label>
        <Button disabled={pending || (!vendorId && !poId)} onClick={() => onSave({ ...(vendorId ? { vendor_id: vendorId } : {}), ...(poId ? { purchase_order_id: poId } : {}) })}>
          Save and re-match
        </Button>
      </div>
      {error ? <ErrorState error={error} /> : null}
    </Card>
  )
}
