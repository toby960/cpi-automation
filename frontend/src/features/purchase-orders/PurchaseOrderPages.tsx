import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { BackLink, Button, Card, DefinitionList, Empty, ErrorState, Loading, PageHeader, Pagination, StatusBadge, TableScroll } from '../../components/ui'
import { type ConfirmOptions, useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api } from '../../lib/api/client'
import type { Delivery, Page, PODetail, POSummary } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, formatUnitPrice, humanize, qty } from '../../lib/formatting/format'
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
  // Roles without access to prices get null amounts from the API (SEC-06): hide the column.
  const showPrices = list.data?.items.some((po) => po.total_amount !== null) ?? true
  return (
    <section>
      <PageHeader
        title="Purchase orders"
        actions={
          canManage ? (
            <Link to="/purchase-orders/new" className="inline-flex min-h-11 items-center rounded bg-blue-700 px-3 md:min-h-0 py-1.5 text-sm font-medium text-white hover:bg-blue-800">
              New purchase order
            </Link>
          ) : null
        }
      />
      <div className="mb-3 flex flex-wrap items-end gap-3">
      <label className="w-full text-sm sm:w-auto">
        <span className="block font-medium text-slate-700">Search PO number</span>
        <input type="search" className="mt-1 min-h-11 w-full rounded sm:w-56 md:min-h-0 border border-slate-300 px-2 py-1.5" value={q} onChange={(e) => { setQ(e.target.value); setOffset(0) }} />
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
          <TableScroll label="Purchase orders table" className="rounded-lg border border-slate-200 bg-white">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  {['PO', 'Status', 'Project', 'Vendor', ...(showPrices ? ['Total'] : []), 'Ordered'].map((h) => (
                    <th key={h} scope="col" className={`px-4 py-2 font-medium whitespace-nowrap ${h === 'Total' ? 'text-right' : ''}`}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((po) => (
                  <tr key={po.id} className="border-t border-slate-100">
                    <td className="px-4 py-2 whitespace-nowrap">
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
                    {showPrices && <td className="px-4 py-2 text-right whitespace-nowrap tabular-nums">{formatMoney(po.total_amount, po.currency)}</td>}
                    <td className="px-4 py-2 whitespace-nowrap">{formatDate(po.order_date)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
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
  const toast = useToast()
  const create = useMutation({
    // The key makes a retried/double-clicked submit return the same PO.
    mutationFn: (d: PODraft) =>
      api.post<PODetail>('/purchase-orders', payloadFromDraft(d, 'create'), { 'Idempotency-Key': idempotencyKey }),
    onSuccess: (po) => {
      void qc.invalidateQueries({ queryKey: ['purchase-orders'] })
      toast(`Draft ${po.po_number} saved.`)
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

type Action = { path: string; body?: Record<string, unknown>; confirm?: ConfirmOptions; done: string }

export function PurchaseOrderDetailPage() {
  const { id = '' } = useParams()
  const qc = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const canManage = usePermission('purchase_orders:manage')
  const canReceive = usePermission('receiving:create')
  const [editing, setEditing] = useState<'edit' | 'revise' | null>(null)
  const [reason, setReason] = useState('')
  const [reasonHint, setReasonHint] = useState<string | null>(null)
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
    void qc.invalidateQueries({ queryKey: ['timeline'] })
    return qc.invalidateQueries({ queryKey: ['purchase-orders', 'list'] })
  }
  const act = useMutation({
    mutationFn: (a: Action) => api.post<PODetail>(`/purchase-orders/${id}/${a.path}`, { version: po.data?.version, ...a.body }),
    onSuccess: (updated, a) => {
      toast(a.done)
      return onDone(updated)
    },
  })
  const save = useMutation({
    mutationFn: ({ d, mode }: { d: PODraft; mode: 'edit' | 'revise' }) =>
      mode === 'edit'
        ? api.patch<PODetail>(`/purchase-orders/${id}`, { version: po.data?.version, ...payloadFromDraft(d, 'edit') })
        : api.post<PODetail>(`/purchase-orders/${id}/revise`, { version: po.data?.version, ...payloadFromDraft(d, 'revise') }),
    onSuccess: (updated, v) => {
      toast(v.mode === 'edit' ? 'Draft saved.' : 'Change order submitted for approval.')
      return onDone(updated)
    },
  })

  if (po.isPending) return <Loading />
  if (po.isError) return <ErrorState error={po.error} onRetry={() => po.refetch()} />
  const p = po.data
  const total = formatMoney(p.total_amount, p.currency)
  const run = async (a: Action) => {
    if (a.confirm && !(await confirm(a.confirm))) return
    act.mutate(a)
  }
  const needsReason = (path: 'cancel' | 'close', label: string) => {
    if (reason.trim().length < 3) {
      setReasonHint(`Enter a reason (at least 3 characters) to ${label.toLowerCase()}.`)
      document.getElementById('po-reason')?.focus()
      return
    }
    setReasonHint(null)
    void run({
      path,
      body: { reason },
      done: path === 'cancel' ? `${p.po_number} cancelled.` : `${p.po_number} closed.`,
      confirm: {
        title: `${label} ${p.po_number}?`,
        body: path === 'cancel' ? `The order (${total}) is cancelled and can no longer be sent, received or billed. Reason: “${reason.trim()}”.` : `No further deliveries can be recorded against it. Reason: “${reason.trim()}”.`,
        confirmLabel: `${label} ${p.po_number}`,
        destructive: path === 'cancel',
      },
    })
  }
  const showPrices = p.lines.some((l) => l.unit_price !== null)
  const s = p.status
  // PROC-01/10/13: button availability mirrors the server rules.
  const received = p.lines.some((l) => Number(l.quantity_delivered) > 0)
  const acknowledgeable =
    ['sent', 'partially_received', 'fully_received'].includes(s) && p.sent_at !== null && (p.acknowledged_at === null || p.acknowledged_at < p.sent_at)
  const revisable = ['approved', 'sent', 'acknowledged', 'partially_received', 'fully_received'].includes(s)

  return (
    <div className="space-y-4">
      <BackLink to="/purchase-orders">Purchase orders</BackLink>
      <PageHeader
        title={`${p.po_number}${p.revision > 1 ? ` (rev ${p.revision})` : ''}`}
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            <span data-testid="po-status"><StatusBadge status={s} /></span> {p.vendor.label} · {p.project.label}
          </span>
        }
        actions={
          canReceive && p.can_receive ? (
            <Link to={`/receiving/new?po=${p.id}`} className="inline-flex min-h-11 items-center rounded bg-blue-700 px-3 md:min-h-0 py-1.5 text-sm font-medium text-white">
              Record delivery
            </Link>
          ) : null
        }
      />
      {p.status_reason && <p className="rounded border border-slate-200 bg-white p-3 text-sm">Reason: {p.status_reason}</p>}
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
                {p.sent_revision === null && <Button onClick={() => void run({ path: 'submit', done: `${p.po_number} submitted for approval.`, confirm: { title: `Submit ${p.po_number} for approval?`, body: `${p.vendor.label} · ${total}. It is routed to the approvers required by your approval policy.`, confirmLabel: 'Submit for approval' } })}>Submit for approval</Button>}
              </>
            )}
            {canManage && s === 'approved' && (
              <Button onClick={() => void run({ path: 'send', done: `${p.po_number} marked as sent.`, confirm: { title: `Mark ${p.po_number} as sent to ${p.vendor.label}?`, body: `This records that the approved order (${total}) was sent to the vendor; it becomes a commitment.`, confirmLabel: 'Mark as sent' } })}>Mark as sent</Button>
            )}
            {canManage && acknowledgeable && (
              <Button variant="secondary" onClick={() => void run({ path: 'acknowledge', done: `${p.po_number} acknowledged by the vendor.` })}>Vendor acknowledged</Button>
            )}
            {canManage && revisable && (
              <Button variant="secondary" onClick={() => setEditing('revise')}>Change order…</Button>
            )}
            {canManage && !['closed', 'cancelled', 'partially_received', 'fully_received'].includes(s) && !received && (
              <Button variant="secondary" onClick={() => needsReason('cancel', 'Cancel')}>Cancel PO</Button>
            )}
            {canManage && !['closed', 'cancelled'].includes(s) && received && s !== 'pending_approval' && (
              <p className="w-full text-xs text-slate-600">Goods have been received, so this purchase order cannot be cancelled; close it instead.</p>
            )}
            {canManage && ['sent', 'acknowledged', 'partially_received', 'fully_received'].includes(s) && (
              <Button variant="secondary" onClick={() => needsReason('close', 'Close')}>Close PO</Button>
            )}
            {canManage && !['closed', 'cancelled', 'pending_approval'].includes(s) && (
              <label className="w-full text-sm sm:w-auto">
                <span className="block text-slate-700">Reason (cancel / close)</span>
                <input id="po-reason" className="mt-1 min-h-11 w-full rounded border border-slate-300 px-2 py-1.5 sm:w-64 md:min-h-0" value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={reasonHint && reason.trim().length < 3 ? true : undefined} />
              </label>
            )}
          </div>
          {reasonHint && reason.trim().length < 3 && <p role="alert" className="mt-2 text-sm text-red-700">{reasonHint}</p>}
        </Card>
      )}

      {p.approval_state.approval_request_id && (
        <ApprovalPanel key={`${p.approval_state.approval_request_id}-${p.version}`} requestId={p.approval_state.approval_request_id} onChanged={() => void qc.invalidateQueries({ queryKey: key })} />
      )}

      <Card title="Lines and receiving">
        <TableScroll label="Purchase order lines">
          <table className="min-w-full text-left text-sm">
            <thead className="text-slate-600">
              <tr>
                {['#', 'Description', 'Ordered', 'Unit', ...(showPrices ? ['Unit price', 'Line total'] : []), 'Accepted', 'Damaged / rejected', 'Remaining'].map((h) => (
                  <th key={h} scope="col" className="py-1 pr-3 font-medium whitespace-nowrap">{h}</th>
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
                  {showPrices && <td className="py-1 pr-3 tabular-nums">{formatUnitPrice(l.unit_price)}</td>}
                  {showPrices && <td className="py-1 pr-3 tabular-nums">{formatMoney(l.line_total)}</td>}
                  <td className="py-1 pr-3 tabular-nums" data-testid={`accepted-${l.line_number}`}>{qty(l.quantity_accepted)}</td>
                  <td className="py-1 pr-3 tabular-nums">{qty(l.quantity_damaged)} / {qty(l.quantity_rejected)}</td>
                  <td className="py-1 pr-3 font-medium tabular-nums" data-testid={`remaining-${l.line_number}`}>{qty(l.quantity_remaining)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
        <div className="mt-3">
          <DefinitionList
            items={[
              ...(showPrices
                ? ([
                    ['Subtotal', formatMoney(p.subtotal)],
                    ['Tax', formatMoney(p.tax_amount)],
                    ['Shipping', formatMoney(p.shipping_amount)],
                    ['Total', <strong key="t">{formatMoney(p.total_amount, p.currency)}</strong>],
                  ] as [string, React.ReactNode][])
                : []),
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
                {formatDate(a.created_at)}{a.amount_at_decision !== null && <> at {formatMoney(a.amount_at_decision)}</>}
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
                Revision {v.revision}{v.snapshot_json.total_amount ? ` (total ${formatMoney(v.snapshot_json.total_amount)})` : ""} superseded on {formatDate(v.created_at)}: {v.change_reason}
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Timeline path={`/purchase-orders/${id}/timeline`} />
    </div>
  )
}
