import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { Button, Card, DefinitionList, Empty, ErrorState, Loading, PageHeader, Pagination, StatusBadge } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { Delivery, Page, PODetail, POSummary } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize, qty } from '../../lib/formatting/format'
import { ApprovalPanel } from '../approvals/ApprovalPanel'
import { POEditor } from './POEditor'
import { EMPTY_LINE, type PODraft, draftFromPO, payloadFromDraft } from './poDraft'
import { Timeline } from '../audit/AuditPages'

const STATUSES = ['draft', 'pending_approval', 'approved', 'sent', 'acknowledged', 'partially_received', 'fully_received', 'closed', 'cancelled']

export function PurchaseOrdersPage() {
  const canManage = usePermission('purchase_orders:manage')
  const [status, setStatus] = useState('')
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const params = new URLSearchParams({ limit: '25', offset: String(offset) })
  if (status) params.set('status', status)
  if (q.trim()) params.set('q', q.trim())
  const list = useQuery({
    queryKey: ['purchase-orders', 'list', params.toString()],
    queryFn: () => api.get<Page<POSummary>>(`/purchase-orders?${params}`),
  })
  return (
    <section>
      <PageHeader
        title="Purchase orders"
        actions={
          canManage ? (
            <Link to="/purchase-orders/new" className="rounded bg-blue-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-800">
              New purchase order
            </Link>
          ) : null
        }
      />
      <div className="mb-3 flex flex-wrap items-end gap-3">
      <label className="text-sm">
        <span className="block font-medium text-slate-700">Search PO number</span>
        <input type="search" className="mt-1 w-56 rounded border border-slate-300 px-2 py-1.5" value={q} onChange={(e) => { setQ(e.target.value); setOffset(0) }} />
      </label>
      <label className="block text-sm">
        <span className="block font-medium text-slate-700">Status</span>
        <select
          className="mt-1 rounded border border-slate-300 px-2 py-1.5"
          value={status}
          onChange={(e) => {
            setStatus(e.target.value)
            setOffset(0)
          }}
        >
          <option value="">All</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {humanize(s)}
            </option>
          ))}
        </select>
      </label>
      </div>
      {list.isPending && <Loading />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && <Empty>No purchase orders.</Empty>}
      {list.data && list.data.items.length > 0 && (
        <>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  {['PO', 'Status', 'Project', 'Vendor', 'Total', 'Ordered'].map((h) => (
                    <th key={h} scope="col" className={`px-4 py-2 font-medium ${h === 'Total' ? 'text-right' : ''}`}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((po) => (
                  <tr key={po.id} className="border-t border-slate-100">
                    <td className="px-4 py-2">
                      <Link to={`/purchase-orders/${po.id}`} className="text-blue-800 underline">
                        {po.po_number}
                      </Link>
                      {po.revision > 1 && <span className="ml-1 text-xs text-slate-500">rev {po.revision}</span>}
                    </td>
                    <td className="px-4 py-2">
                      <StatusBadge status={po.status} />
                    </td>
                    <td className="px-4 py-2">{po.project.label}</td>
                    <td className="px-4 py-2">{po.vendor.label}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{formatMoney(po.total_amount, po.currency)}</td>
                    <td className="px-4 py-2">{formatDate(po.order_date)}</td>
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

export function NewPurchaseOrderPage() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [idempotencyKey] = useState(() => `po-${crypto.randomUUID()}`)
  const create = useMutation({
    // The key makes a retried/double-clicked submit return the same PO.
    mutationFn: (d: PODraft) =>
      api.post<PODetail>('/purchase-orders', payloadFromDraft(d, 'create'), { 'Idempotency-Key': idempotencyKey }),
    onSuccess: (po) => {
      void qc.invalidateQueries({ queryKey: ['purchase-orders'] })
      navigate(`/purchase-orders/${po.id}`)
    },
  })
  const initial: PODraft = {
    project_id: '',
    vendor_id: '',
    expected_delivery_date: '',
    delivery_address: '',
    payment_terms: '',
    tax_amount: '0.00',
    shipping_amount: '0.00',
    notes: '',
    reason: '',
    lines: [{ ...EMPTY_LINE }],
  }
  return (
    <section>
      <PageHeader title="New purchase order" />
      <Card title="Draft">
        <POEditor
          initial={initial}
          mode="create"
          pending={create.isPending}
          error={create.error}
          submitLabel="Save draft"
          onSubmit={(d) => create.mutate(d)}
          onCancel={() => navigate('/purchase-orders')}
        />
      </Card>
    </section>
  )
}

type Action = { path: string; body?: Record<string, unknown>; confirm?: string }

export function PurchaseOrderDetailPage() {
  const { id = '' } = useParams()
  const qc = useQueryClient()
  const canManage = usePermission('purchase_orders:manage')
  const canReceive = usePermission('receiving:create')
  const [editing, setEditing] = useState<'edit' | 'revise' | null>(null)
  const [reason, setReason] = useState('')
  const key = ['purchase-orders', 'detail', id]
  const po = useQuery({ queryKey: key, queryFn: () => api.get<PODetail>(`/purchase-orders/${id}`) })
  const deliveries = useQuery({
    queryKey: ['deliveries', 'for-po', id],
    queryFn: () => api.get<Page<Delivery>>(`/deliveries?purchase_order_id=${id}&limit=100`),
  })
  const onDone = (updated: PODetail) => {
    qc.setQueryData(key, updated)
    setEditing(null)
    setReason('')
    return qc.invalidateQueries({ queryKey: ['purchase-orders', 'list'] })
  }
  const act = useMutation({
    mutationFn: (a: Action) => api.post<PODetail>(`/purchase-orders/${id}/${a.path}`, { version: po.data?.version, ...a.body }),
    onSuccess: onDone,
  })
  const save = useMutation({
    mutationFn: ({ d, mode }: { d: PODraft; mode: 'edit' | 'revise' }) =>
      mode === 'edit'
        ? api.patch<PODetail>(`/purchase-orders/${id}`, { version: po.data?.version, ...payloadFromDraft(d, 'edit') })
        : api.post<PODetail>(`/purchase-orders/${id}/revise`, { version: po.data?.version, ...payloadFromDraft(d, 'revise') }),
    onSuccess: onDone,
  })

  if (po.isPending) return <Loading />
  if (po.isError) return <ErrorState error={po.error} onRetry={() => po.refetch()} />
  const p = po.data
  const run = (a: Action) => {
    if (a.confirm && !window.confirm(a.confirm)) return
    act.mutate(a)
  }
  const needsReason = (path: string, label: string) => {
    if (reason.trim().length < 3) {
      window.alert(`Enter a reason (at least 3 characters) to ${label}.`)
      return
    }
    run({ path, body: { reason }, confirm: `${label}?` })
  }
  const s = p.status
  const revisable = ['approved', 'sent', 'acknowledged', 'partially_received', 'fully_received'].includes(s)

  return (
    <div className="space-y-4">
      <Link to="/purchase-orders" className="text-sm text-blue-800 underline">
        ← Purchase orders
      </Link>
      <PageHeader
        title={`${p.po_number}${p.revision > 1 ? ` (rev ${p.revision})` : ''}`}
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            <span data-testid="po-status"><StatusBadge status={s} /></span> {p.vendor.label} · {p.project.label}
          </span>
        }
        actions={
          canReceive && p.can_receive ? (
            <Link to={`/receiving/new?po=${p.id}`} className="rounded bg-blue-700 px-3 py-1.5 text-sm font-medium text-white">
              Record delivery
            </Link>
          ) : null
        }
      />
      {p.status_reason && <p className="rounded border border-slate-200 bg-white p-3 text-sm">Note: {p.status_reason}</p>}
      {act.isError && <ErrorState error={act.error} />}

      {editing ? (
        <Card title={editing === 'edit' ? 'Edit draft' : 'Change order'}>
          <POEditor
            initial={draftFromPO(p)}
            mode={editing}
            pending={save.isPending}
            error={save.error}
            submitLabel={editing === 'edit' ? 'Save draft' : 'Submit change order for approval'}
            onSubmit={(d) => save.mutate({ d, mode: editing })}
            onCancel={() => setEditing(null)}
          />
        </Card>
      ) : (
        <Card title="Actions">
          <div className="flex flex-wrap items-end gap-2">
            {canManage && s === 'draft' && (
              <>
                <Button variant="secondary" onClick={() => setEditing('edit')}>Edit draft</Button>
                <Button onClick={() => run({ path: 'submit', confirm: 'Submit this purchase order for approval?' })}>Submit for approval</Button>
              </>
            )}
            {canManage && s === 'approved' && (
              <Button onClick={() => run({ path: 'send', confirm: 'Mark this purchase order as sent to the vendor?' })}>Mark as sent</Button>
            )}
            {canManage && s === 'sent' && (
              <Button variant="secondary" onClick={() => run({ path: 'acknowledge' })}>Vendor acknowledged</Button>
            )}
            {canManage && revisable && (
              <Button variant="secondary" onClick={() => setEditing('revise')}>Change order…</Button>
            )}
            {canManage && !['closed', 'cancelled', 'partially_received', 'fully_received'].includes(s) && (
              <Button variant="secondary" onClick={() => needsReason('cancel', 'Cancel this purchase order')}>Cancel PO</Button>
            )}
            {canManage && ['sent', 'acknowledged', 'partially_received', 'fully_received'].includes(s) && (
              <Button variant="secondary" onClick={() => needsReason('close', 'Close this purchase order')}>Close PO</Button>
            )}
            {canManage && !['closed', 'cancelled', 'pending_approval'].includes(s) && (
              <label className="text-sm">
                <span className="block text-slate-700">Reason (cancel / close)</span>
                <input className="mt-1 w-64 rounded border border-slate-300 px-2 py-1.5" value={reason} onChange={(e) => setReason(e.target.value)} />
              </label>
            )}
          </div>
        </Card>
      )}

      {p.approval_state.approval_request_id && (
        <ApprovalPanel key={`${p.approval_state.approval_request_id}-${p.version}`} requestId={p.approval_state.approval_request_id} onChanged={() => void qc.invalidateQueries({ queryKey: key })} />
      )}

      <Card title="Lines and receiving">
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="text-slate-600">
              <tr>
                {['#', 'Description', 'Ordered', 'Unit', 'Unit price', 'Line total', 'Accepted', 'Damaged / rejected', 'Remaining'].map((h) => (
                  <th key={h} scope="col" className="py-1 pr-3 font-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {p.lines.map((l) => (
                <tr key={l.id} className="border-t border-slate-100">
                  <td className="py-1 pr-3">{l.line_number}</td>
                  <td className="py-1 pr-3">{l.description}</td>
                  <td className="py-1 pr-3 tabular-nums">{qty(l.quantity_ordered)}</td>
                  <td className="py-1 pr-3">{l.unit_of_measure}</td>
                  <td className="py-1 pr-3 tabular-nums">{formatMoney(l.unit_price)}</td>
                  <td className="py-1 pr-3 tabular-nums">{formatMoney(l.line_total)}</td>
                  <td className="py-1 pr-3 tabular-nums" data-testid={`accepted-${l.line_number}`}>{qty(l.quantity_accepted)}</td>
                  <td className="py-1 pr-3 tabular-nums">{qty(l.quantity_damaged)} / {qty(l.quantity_rejected)}</td>
                  <td className="py-1 pr-3 font-medium tabular-nums" data-testid={`remaining-${l.line_number}`}>{qty(l.quantity_remaining)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="mt-3">
          <DefinitionList
            items={[
              ['Subtotal', formatMoney(p.subtotal)],
              ['Tax', formatMoney(p.tax_amount)],
              ['Shipping', formatMoney(p.shipping_amount)],
              ['Total', <strong key="t">{formatMoney(p.total_amount, p.currency)}</strong>],
              ['Payment terms', p.payment_terms],
              ['Expected delivery', formatDate(p.expected_delivery_date)],
              ['Vendor reference', p.vendor_reference],
              ['Last sent revision', p.sent_revision],
            ]}
          />
        </div>
      </Card>

      <Card title="Deliveries">
        {deliveries.isPending && <Loading />}
        {deliveries.data && deliveries.data.items.length === 0 && <Empty>No deliveries recorded.</Empty>}
        {deliveries.data && deliveries.data.items.length > 0 && (
          <ul className="divide-y divide-slate-100 text-sm">
            {deliveries.data.items.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center gap-2 py-2">
                <Link to={`/deliveries/${d.id}`} className="text-blue-800 underline">{d.delivery_number}</Link>
                <StatusBadge status={d.status} />
                <span className="text-slate-600">
                  {formatDate(d.received_at)} · received by {d.received_by_name}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Approval history">
        {p.approvals.length === 0 ? (
          <Empty>No approval decisions yet.</Empty>
        ) : (
          <ul className="text-sm">
            {p.approvals.map((a) => (
              <li key={a.id} className="py-1">
                Rev {a.revision}: <strong>{humanize(a.decision)}</strong> by {a.approver_name} ({humanize(a.approver_role)}) on{' '}
                {formatDate(a.created_at)} at {formatMoney(a.amount_at_decision)}
                {a.comment && <span className="text-slate-600"> · “{a.comment}”</span>}
              </li>
            ))}
          </ul>
        )}
      </Card>

      {p.versions.length > 0 && (
        <Card title="Revision history">
          <ul className="text-sm">
            {p.versions.map((v) => (
              <li key={v.revision} className="py-1">
                Revision {v.revision} (total {formatMoney(v.snapshot_json.total_amount)}) superseded on {formatDate(v.created_at)}: {v.change_reason}
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Timeline path={`/purchase-orders/${id}/timeline`} />
    </div>
  )
}
