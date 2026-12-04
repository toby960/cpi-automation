import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronRight,
  FilePlus2,
  FileText,
  History,
  Info,
  ListChecks,
  Package,
  Pencil,
  Plus,
  Send,
  Truck,
  XCircle,
} from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { CONTROL_CLASS } from '../../components/formLogic'
import {
  FilterSelect,
  HIDE_MD,
  HIDE_LG,
  LINK_CLASS,
  ListToolbar,
  SearchField,
  TABLE_CLASS,
  TABLE_SURFACE,
  TBODY_CLASS,
  TD_CLASS,
  TH_CLASS,
  THEAD_CLASS,
  TableSkeleton,
} from '../../components/ResourceListPage'
import { BackLink, Button, ButtonLink, Card, Empty, ErrorState, Loading, PageHeader, Pagination, StatusBadge, TableScroll } from '../../components/ui'
import { type ConfirmOptions, useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api } from '../../lib/api/client'
import type { Delivery, Page, PODetail, POSummary } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, formatUnitPrice, humanize, qty } from '../../lib/formatting/format'
import { ApprovalPanel } from '../approvals/ApprovalPanel'
import { Timeline } from '../audit/AuditPages'
import { POEditor } from './POEditor'
import { EMPTY_LINE, type PODraft, draftFromPO, payloadFromDraft } from './poDraft'
import { Callout, DocumentHeader, Meter, type Step, Stepper } from './widgets'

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
  const filtered = Boolean(status || q.trim())
  return (
    <section>
      <PageHeader
        title="Purchase orders"
        eyebrow="Procurement"
        icon={FileText}
        subtitle="Approved orders become commitments once they are sent to the vendor."
        actions={
          canManage ? (
            <ButtonLink to="/purchase-orders/new" icon={Plus}>
              New purchase order
            </ButtonLink>
          ) : null
        }
      />
      <ListToolbar summary={list.data ? `${list.data.total} ${list.data.total === 1 ? 'purchase order' : 'purchase orders'}` : null}>
        <SearchField
          label="Search PO number"
          placeholder="e.g. PO-2026-0001"
          value={q}
          onChange={(v) => {
            setQ(v)
            setOffset(0)
          }}
        />
        <FilterSelect
          label="Status"
          value={status}
          options={STATUSES.map((s) => ({ value: s, label: humanize(s) }))}
          onChange={(v) => {
            setStatus(v)
            setOffset(0)
          }}
        />
      </ListToolbar>
      {list.isPending && <TableSkeleton />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && (
        <Empty art={filtered ? 'search' : 'clipboard'} title={filtered ? 'No matching purchase orders' : 'No purchase orders yet'}>
          {filtered ? 'Try another PO number or status.' : 'Purchase orders created here or converted from requisitions appear in this list.'}
        </Empty>
      )}
      {list.data && list.data.items.length > 0 && (
        <>
          <div className={TABLE_SURFACE}>
            <TableScroll label="Purchase orders table">
              <table className={TABLE_CLASS}>
                <thead className={THEAD_CLASS}>
                  <tr>
                    <th scope="col" className={TH_CLASS}>PO</th>
                    <th scope="col" className={TH_CLASS}>Status</th>
                    <th scope="col" className={`${TH_CLASS} ${HIDE_MD}`}>Project</th>
                    <th scope="col" className={TH_CLASS}>Vendor</th>
                    {showPrices && <th scope="col" className={`${TH_CLASS} text-right`}>Total</th>}
                    <th scope="col" className={`${TH_CLASS} ${HIDE_LG}`}>Ordered</th>
                    <th scope="col" className={`${TH_CLASS} ${HIDE_LG}`}>Expected</th>
                  </tr>
                </thead>
                <tbody className={TBODY_CLASS}>
                  {list.data.items.map((po) => (
                    <tr key={po.id}>
                      <td className={`${TD_CLASS} whitespace-nowrap`}>
                        <Link to={`/purchase-orders/${po.id}`} className={`${LINK_CLASS} tabular-nums`}>
                          {po.po_number}
                        </Link>
                        {po.revision > 1 && (
                          <span className="ml-2 rounded-md bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">rev {po.revision}</span>
                        )}
                      </td>
                      <td className={`${TD_CLASS} whitespace-nowrap`}>
                        <StatusBadge status={po.status} />
                      </td>
                      <td className={`${TD_CLASS} text-slate-700 ${HIDE_MD}`}>{po.project.label}</td>
                      <td className={`${TD_CLASS} min-w-36 text-slate-700`}>{po.vendor.label}</td>
                      {showPrices && (
                        <td className={`${TD_CLASS} text-right font-medium whitespace-nowrap text-slate-900 tabular-nums`}>{formatMoney(po.total_amount, po.currency)}</td>
                      )}
                      <td className={`${TD_CLASS} whitespace-nowrap text-slate-600 tabular-nums ${HIDE_LG}`}>{formatDate(po.order_date)}</td>
                      <td className={`${TD_CLASS} whitespace-nowrap text-slate-600 tabular-nums ${HIDE_LG}`}>{formatDate(po.expected_delivery_date)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableScroll>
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
      <BackLink to="/purchase-orders">Purchase orders</BackLink>
      <PageHeader
        title="New purchase order"
        eyebrow="Procurement"
        icon={FilePlus2}
        subtitle="Saved as a draft. Nothing is ordered until it is approved and sent to the vendor."
      />
      <POEditor
        initial={initial}
        mode="create"
        pending={create.isPending}
        error={create.error}
        submitLabel="Save draft"
        onSubmit={(d) => create.mutate(d)}
        onCancel={() => navigate('/purchase-orders')}
      />
    </section>
  )
}

type Action = { path: string; body?: Record<string, unknown>; confirm?: ConfirmOptions; done: string }

const HIDE_2XL = 'hidden 2xl:table-cell'
const RECEIVED_STATES = ['partially_received', 'fully_received', 'closed']

/** Where the PO is in its lifecycle, from the status and the recorded timestamps. */
function poSteps(p: PODetail): Step[] {
  const s = p.status
  const after = (list: string[]) => list.includes(s)
  const anyReceived = p.lines.some((l) => Number(l.quantity_delivered) > 0)
  const acked = p.acknowledged_at !== null && (p.sent_at === null || p.acknowledged_at >= p.sent_at)
  const linesDone = p.lines.filter((l) => Number(l.quantity_remaining) <= 0).length
  const receivingDetail = anyReceived ? `${linesDone} of ${p.lines.length} ${p.lines.length === 1 ? 'line' : 'lines'} complete` : null
  if (s === 'cancelled') {
    return [
      { label: 'Draft', state: 'done', detail: formatDate(p.created_at) },
      { label: 'Approval', state: p.approved_at ? 'done' : 'skipped', detail: p.approved_at ? formatDate(p.approved_at) : null },
      { label: 'Sent', state: p.sent_at ? 'done' : 'skipped', detail: p.sent_at ? formatDate(p.sent_at) : null },
      { label: 'Cancelled', state: 'blocked', detail: p.status_reason },
    ]
  }
  const approvalDone = after(['approved', 'sent', 'acknowledged', ...RECEIVED_STATES])
  const sentDone = after(['sent', 'acknowledged', ...RECEIVED_STATES])
  const receiving: Step['state'] =
    s === 'fully_received' || (s === 'closed' && anyReceived) ? 'done' : s === 'closed' ? 'skipped' : after(['acknowledged', 'partially_received']) ? 'current' : 'upcoming'
  return [
    { label: 'Draft', state: s === 'draft' ? 'current' : 'done', detail: formatDate(p.created_at) },
    {
      label: 'Approval',
      state: s === 'pending_approval' ? 'current' : approvalDone ? 'done' : 'upcoming',
      detail: s === 'pending_approval' ? (p.submitted_at ? `Submitted ${formatDate(p.submitted_at)}` : 'In review') : approvalDone && p.approved_at ? formatDate(p.approved_at) : null,
    },
    { label: 'Sent', state: s === 'approved' ? 'current' : sentDone ? 'done' : 'upcoming', detail: sentDone && p.sent_at ? formatDate(p.sent_at) : s === 'approved' ? 'Ready to send' : null },
    {
      label: 'Acknowledged',
      state: acked && sentDone ? 'done' : s === 'sent' ? 'current' : after(['acknowledged', ...RECEIVED_STATES]) ? 'skipped' : 'upcoming',
      detail: acked && sentDone ? formatDate(p.acknowledged_at) : s === 'sent' ? 'Awaiting vendor' : null,
    },
    { label: 'Receiving', state: receiving, detail: receivingDetail },
    {
      label: s === 'closed' ? 'Closed' : 'Received',
      state: after(['fully_received', 'closed']) ? 'done' : 'upcoming',
      detail: s === 'fully_received' ? 'All quantities in' : null,
    },
  ]
}

const NEXT_STEP: Record<string, string> = {
  draft: 'Review the lines, then submit the purchase order for approval.',
  pending_approval: 'Waiting for the approvers required by your approval policy.',
  approved: 'Approved. Mark it as sent once the vendor has the order; it then becomes a commitment.',
  sent: 'With the vendor. Record their acknowledgement, or a delivery when goods arrive.',
  acknowledged: 'Confirmed by the vendor. Record deliveries as they arrive on site.',
  partially_received: 'Part of the order has arrived. Record further deliveries as they come in.',
  fully_received: 'Everything ordered has been received. Close the PO when invoicing is complete.',
  closed: 'This purchase order is closed. No further deliveries can be recorded.',
  cancelled: 'This purchase order was cancelled. It can no longer be sent, received or billed.',
}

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
  if (po.isError)
    return (
      <div className="space-y-3">
        <BackLink to="/purchase-orders">Purchase orders</BackLink>
        <ErrorState error={po.error} onRetry={() => po.refetch()} />
      </div>
    )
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
  const cancellable = canManage && !['closed', 'cancelled', 'partially_received', 'fully_received'].includes(s) && !received
  const closable = canManage && ['sent', 'acknowledged', 'partially_received', 'fully_received'].includes(s)
  const title = `${p.po_number}${p.revision > 1 ? ` (rev ${p.revision})` : ''}`

  const primaryActions: ReactNode[] = []
  if (canManage && s === 'draft') {
    if (p.sent_revision === null)
      primaryActions.push(
        <Button key="submit" icon={Send} onClick={() => void run({ path: 'submit', done: `${p.po_number} submitted for approval.`, confirm: { title: `Submit ${p.po_number} for approval?`, body: `${p.vendor.label} · ${total}. It is routed to the approvers required by your approval policy.`, confirmLabel: 'Submit for approval' } })}>
          Submit for approval
        </Button>,
      )
    primaryActions.push(
      <Button key="edit" variant="secondary" icon={Pencil} onClick={() => setEditing('edit')}>
        Edit draft
      </Button>,
    )
  }
  if (canManage && s === 'approved')
    primaryActions.push(
      <Button key="send" icon={Send} onClick={() => void run({ path: 'send', done: `${p.po_number} marked as sent.`, confirm: { title: `Mark ${p.po_number} as sent to ${p.vendor.label}?`, body: `This records that the approved order (${total}) was sent to the vendor; it becomes a commitment.`, confirmLabel: 'Mark as sent' } })}>
        Mark as sent
      </Button>,
    )
  if (canManage && acknowledgeable)
    primaryActions.push(
      <Button key="ack" variant="secondary" icon={CheckCircle2} onClick={() => void run({ path: 'acknowledge', done: `${p.po_number} acknowledged by the vendor.` })}>
        Vendor acknowledged
      </Button>,
    )
  if (canManage && revisable)
    primaryActions.push(
      <Button key="revise" variant="secondary" icon={Pencil} onClick={() => setEditing('revise')}>
        Change order…
      </Button>,
    )

  return (
    <div className="space-y-6">
      <BackLink to="/purchase-orders">Purchase orders</BackLink>
      <DocumentHeader
        icon={FileText}
        eyebrow="Purchase order"
        title={title}
        status={
          <span data-testid="po-status">
            <StatusBadge status={s} />
          </span>
        }
        subtitle={
          <>
            <span className="font-medium text-slate-900">{p.vendor.label}</span> · {p.project.label}
          </>
        }
        amount={showPrices ? { label: 'Order total', value: total } : null}
        actions={
          canReceive && p.can_receive ? (
            <ButtonLink to={`/receiving/new?po=${p.id}`} icon={Truck}>
              Record delivery
            </ButtonLink>
          ) : null
        }
        facts={[
          ['Vendor', p.vendor.label],
          ['Project', p.project.label],
          ['Ordered', formatDate(p.order_date)],
          ['Expected delivery', formatDate(p.expected_delivery_date)],
          ['Payment terms', p.payment_terms ?? '—'],
          ['Revision', p.sent_revision !== null ? `Rev ${p.revision} · sent rev ${p.sent_revision}` : `Rev ${p.revision}`],
        ]}
        footer={<Stepper steps={poSteps(p)} label="Purchase order progress" />}
      />
      {p.status_reason && (
        <Callout tone={s === 'cancelled' ? 'danger' : 'info'} icon={Info} title="Reason">
          {p.status_reason}
        </Callout>
      )}
      {act.isError && <ErrorState error={act.error} />}

      {editing ? (
        <section aria-label={editing === 'edit' ? 'Edit draft' : 'Change order'} className="space-y-4">
          <h2 className="flex items-center gap-2 text-lg font-semibold text-slate-900">
            <Pencil className="size-5 text-brand-600 dark:text-brand-300" aria-hidden="true" />
            {editing === 'edit' ? 'Edit draft' : 'Change order'}
          </h2>
          <POEditor
            initial={draftFromPO(p)}
            mode={editing}
            pending={save.isPending}
            error={save.error}
            submitLabel={editing === 'edit' ? 'Save draft' : 'Submit change order for approval'}
            onSubmit={(d) => save.mutate({ d, mode: editing })}
            onCancel={() => setEditing(null)}
          />
        </section>
      ) : (
        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem] lg:grid-rows-[auto_1fr]">
          {/* Next step first on phones; right-hand column on large screens. */}
          <div className="min-w-0 space-y-6 lg:col-start-2 lg:row-start-1">
            <Card title="Actions" icon={ListChecks} description={NEXT_STEP[s]}>
              {primaryActions.length > 0 && <div className="grid gap-2 [&>*]:w-full">{primaryActions}</div>}
              {canManage && !['closed', 'cancelled'].includes(s) && received && s !== 'pending_approval' && (
                <p className="mt-3 text-xs text-slate-600">Goods have been received, so this purchase order cannot be cancelled; close it instead.</p>
              )}
              {(cancellable || closable) && s !== 'pending_approval' && (
                <div className={primaryActions.length > 0 ? 'mt-4 border-t border-slate-200 pt-4' : ''}>
                  <label htmlFor="po-reason" className="mb-1.5 block text-sm font-medium text-slate-700">
                    Reason (cancel / close)
                  </label>
                  <input
                    id="po-reason"
                    className={CONTROL_CLASS}
                    value={reason}
                    placeholder="At least 3 characters"
                    onChange={(e) => setReason(e.target.value)}
                    aria-invalid={reasonHint && reason.trim().length < 3 ? true : undefined}
                    aria-describedby={reasonHint && reason.trim().length < 3 ? 'po-reason-error' : undefined}
                  />
                  {reasonHint && reason.trim().length < 3 && (
                    <p id="po-reason-error" role="alert" className="mt-1.5 text-sm font-medium text-red-700">
                      {reasonHint}
                    </p>
                  )}
                  <div className="mt-2 flex flex-wrap gap-2">
                    {cancellable && (
                      <Button variant="secondary" icon={XCircle} className="flex-1" onClick={() => needsReason('cancel', 'Cancel')}>
                        Cancel PO
                      </Button>
                    )}
                    {closable && (
                      <Button variant="secondary" icon={CheckCircle2} className="flex-1" onClick={() => needsReason('close', 'Close')}>
                        Close PO
                      </Button>
                    )}
                  </div>
                </div>
              )}
            </Card>
            {p.approval_state.approval_request_id && (
              <ApprovalPanel key={`${p.approval_state.approval_request_id}-${p.version}`} requestId={p.approval_state.approval_request_id} onChanged={() => void qc.invalidateQueries({ queryKey: key })} />
            )}
          </div>

          <div className="min-w-0 space-y-6 lg:col-start-1 lg:row-span-2 lg:row-start-1">
            <LinesCard p={p} showPrices={showPrices} />
            <Card title="Deliveries" icon={Truck} description="Each delivery is its own record; corrections never overwrite history.">
              {deliveries.isPending && <Loading />}
              {deliveries.isError && <ErrorState error={deliveries.error} onRetry={() => deliveries.refetch()} />}
              {deliveries.data && deliveries.data.items.length === 0 && (
                <Empty art="inbox" title="Nothing received yet">
                  Deliveries recorded on site appear here with their accepted, damaged and rejected quantities.
                </Empty>
              )}
              {deliveries.data && deliveries.data.items.length > 0 && (
                <ul className="-mx-2 divide-y divide-slate-100">
                  {deliveries.data.items.map((d) => (
                    <li key={d.id} className="flex items-center gap-3 rounded-lg px-2 py-3 transition-colors hover:bg-slate-50">
                      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600">
                        <Truck className="size-4" aria-hidden="true" />
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <Link to={`/deliveries/${d.id}`} className={`${LINK_CLASS} tabular-nums`}>
                            {d.delivery_number}
                          </Link>
                          <StatusBadge status={d.status} />
                        </div>
                        <p className="mt-0.5 text-sm text-slate-600">
                          {formatDate(d.received_at)} · received by {d.received_by_name}
                          {d.carrier_reference && <> · {d.carrier_reference}</>}
                        </p>
                      </div>
                      <ChevronRight className="size-4 shrink-0 text-slate-400" aria-hidden="true" />
                    </li>
                  ))}
                </ul>
              )}
            </Card>
            {p.versions.length > 0 && (
              <Card title="Revision history" icon={History}>
                <ol className="space-y-3 text-sm">
                  {p.versions.map((v) => (
                    <li key={v.revision} className="flex gap-3">
                      <span className="mt-0.5 flex h-6 shrink-0 items-center rounded-md bg-slate-100 px-2 text-xs font-semibold text-slate-700 tabular-nums">Rev {v.revision}</span>
                      <p className="min-w-0 text-slate-700">
                        Revision {v.revision}
                        {v.snapshot_json.total_amount ? ` (total ${formatMoney(v.snapshot_json.total_amount)})` : ''} superseded on {formatDate(v.created_at)}: {v.change_reason}
                      </p>
                    </li>
                  ))}
                </ol>
              </Card>
            )}
            <Timeline path={`/purchase-orders/${id}/timeline`} />
          </div>

          <div className="min-w-0 space-y-6 lg:col-start-2 lg:row-start-2">
            <Card title="Approval history" icon={CheckCircle2}>
              {p.approvals.length === 0 ? (
                <p className="text-sm text-slate-500">No approval decisions yet.</p>
              ) : (
                <ol className="space-y-3 text-sm">
                  {p.approvals.map((a) => (
                    <li key={a.id} className="flex gap-3">
                      {a.decision === 'approved' ? (
                        <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-green-600" aria-hidden="true" />
                      ) : (
                        <XCircle className="mt-0.5 size-5 shrink-0 text-red-600" aria-hidden="true" />
                      )}
                      <div className="min-w-0">
                        <p className="text-slate-900">
                          <strong>{humanize(a.decision)}</strong> by {a.approver_name}
                        </p>
                        <p className="text-xs text-slate-500">
                          Rev {a.revision} · {humanize(a.approver_role)} · {formatDate(a.created_at)}
                          {a.amount_at_decision !== null && <> · {formatMoney(a.amount_at_decision)}</>}
                        </p>
                        {a.comment && <p className="mt-1 text-slate-600">“{a.comment}”</p>}
                      </div>
                    </li>
                  ))}
                </ol>
              )}
            </Card>
            <Card title="Order details" icon={Info}>
              <dl className="space-y-3 text-sm">
                {(
                  [
                    ['Delivery address', p.delivery_address],
                    ['Payment terms', p.payment_terms],
                    ['Vendor reference', p.vendor_reference],
                    ['Last sent revision', p.sent_revision],
                    ['Notes', p.notes],
                  ] as [string, ReactNode][]
                ).map(([label, value]) => (
                  <div key={label} className="grid grid-cols-[8.5rem_minmax(0,1fr)] gap-2">
                    <dt className="text-slate-500">{label}</dt>
                    <dd className="break-words text-slate-900">{value ?? '—'}</dd>
                  </div>
                ))}
              </dl>
            </Card>
          </div>
        </div>
      )}
    </div>
  )
}

/** Ordered vs accepted vs remaining per line, with a stacked progress bar and document totals. */
function LinesCard({ p, showPrices }: { p: PODetail; showPrices: boolean }) {
  const TH = 'px-3 py-3 font-semibold whitespace-nowrap first:pl-5 last:pr-5'
  const TD = 'px-3 py-3 align-middle first:pl-5 last:pr-5'
  const shortfall = p.lines.some((l) => Number(l.quantity_damaged) + Number(l.quantity_rejected) > 0)
  return (
    <Card title="Lines and receiving" icon={Package} description="Accepted quantities come from confirmed deliveries; remaining is what is still to arrive.">
      <div className="-mx-5 border-y border-slate-200">
        <TableScroll label="Purchase order lines">
          <table className={TABLE_CLASS}>
            <thead className={THEAD_CLASS}>
              <tr>
                <th scope="col" className={`${TH} w-10`}>#</th>
                <th scope="col" className={TH}>Description</th>
                <th scope="col" className={`${TH} text-right`}>Ordered</th>
                {showPrices && <th scope="col" className={`${TH} text-right ${HIDE_2XL}`}>Unit price</th>}
                {showPrices && <th scope="col" className={`${TH} text-right`}>Line total</th>}
                <th scope="col" className={`${TH} min-w-32`}>Progress</th>
                <th scope="col" className={`${TH} text-right`}>Accepted</th>
                <th scope="col" className={`${TH} text-right ${HIDE_2XL}`}>Damaged / rejected</th>
                <th scope="col" className={`${TH} text-right`}>Remaining</th>
              </tr>
            </thead>
            <tbody className={TBODY_CLASS}>
              {p.lines.map((l) => {
                const ordered = Number(l.quantity_ordered) - Number(l.quantity_cancelled)
                const accepted = Number(l.quantity_accepted)
                const bad = Number(l.quantity_damaged) + Number(l.quantity_rejected)
                const pct = ordered > 0 ? Math.min(100, Math.round((accepted / ordered) * 100)) : 0
                const remaining = Number(l.quantity_remaining)
                return (
                  <tr key={l.id}>
                    <td className={`${TD} text-slate-500 tabular-nums`}>{l.line_number}</td>
                    <td className={`${TD} min-w-36`}>
                      <p className="font-medium text-slate-900">{l.description}</p>
                      {Number(l.quantity_cancelled) > 0 && <p className="text-xs text-slate-500">{qty(l.quantity_cancelled)} cancelled</p>}
                    </td>
                    <td className={`${TD} text-right whitespace-nowrap tabular-nums`}>
                      {qty(l.quantity_ordered)} <span className="text-slate-500">{l.unit_of_measure}</span>
                    </td>
                    {showPrices && <td className={`${TD} text-right whitespace-nowrap tabular-nums ${HIDE_2XL}`}>{formatUnitPrice(l.unit_price)}</td>}
                    {showPrices && (
                      <td className={`${TD} text-right whitespace-nowrap tabular-nums`}>
                        <span className="font-medium text-slate-900">{formatMoney(l.line_total)}</span>
                        <span className="block text-xs text-slate-500 2xl:hidden">
                          @ {formatUnitPrice(l.unit_price)}/{l.unit_of_measure}
                        </span>
                      </td>
                    )}
                    <td className={TD}>
                      <div className="flex items-center gap-2">
                        <Meter
                          max={ordered}
                          segments={[
                            { value: accepted, tone: remaining <= 0 ? 'green' : 'brand' },
                            { value: bad, tone: 'amber' },
                          ]}
                        />
                        <span className="w-9 shrink-0 text-right text-xs font-medium text-slate-600 tabular-nums">{pct}%</span>
                      </div>
                      {bad > 0 && (
                        <span className="mt-1 block text-xs text-amber-800 2xl:hidden">
                          {qty(l.quantity_damaged)} damaged · {qty(l.quantity_rejected)} rejected
                        </span>
                      )}
                    </td>
                    <td className={`${TD} text-right font-medium tabular-nums`} data-testid={`accepted-${l.line_number}`}>
                      {qty(l.quantity_accepted)}
                    </td>
                    <td className={`${TD} text-right whitespace-nowrap tabular-nums ${bad > 0 ? 'text-amber-800' : 'text-slate-500'} ${HIDE_2XL}`}>
                      {qty(l.quantity_damaged)} / {qty(l.quantity_rejected)}
                    </td>
                    <td className={`${TD} text-right font-semibold tabular-nums ${remaining > 0 ? 'text-slate-900' : 'text-green-700'}`} data-testid={`remaining-${l.line_number}`}>
                      {qty(l.quantity_remaining)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </TableScroll>
      </div>
      <div className="mt-4 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600" aria-label="Progress legend">
          <li className="flex items-center gap-1.5">
            <span className="size-2.5 rounded-full bg-brand-600 dark:bg-brand-400" aria-hidden="true" /> Accepted
          </li>
          <li className="flex items-center gap-1.5">
            <span className="size-2.5 rounded-full bg-green-500" aria-hidden="true" /> Line complete
          </li>
          {shortfall && (
            <li className="flex items-center gap-1.5">
              <span className="size-2.5 rounded-full bg-amber-500" aria-hidden="true" /> Damaged or rejected
            </li>
          )}
          <li className="flex items-center gap-1.5">
            <span className="size-2.5 rounded-full bg-slate-200" aria-hidden="true" /> Still to arrive
          </li>
        </ul>
        {showPrices && (
          <dl className="w-full space-y-1.5 text-sm sm:w-72">
            {(
              [
                ['Subtotal', p.subtotal],
                ['Tax', p.tax_amount],
                ['Shipping', p.shipping_amount],
              ] as [string, string | null][]
            ).map(([label, v]) => (
              <div key={label} className="flex justify-between gap-4">
                <dt className="text-slate-600">{label}</dt>
                <dd className="text-slate-900 tabular-nums">{formatMoney(v)}</dd>
              </div>
            ))}
            <div className="flex justify-between gap-4 border-t border-slate-200 pt-2 text-base font-semibold">
              <dt className="text-slate-900">Total</dt>
              <dd className="text-slate-900 tabular-nums">{formatMoney(p.total_amount, p.currency)}</dd>
            </div>
          </dl>
        )}
      </div>
      {!showPrices && (
        <p className="mt-3 flex items-center gap-1.5 text-xs text-slate-500">
          <AlertTriangle className="size-3.5" aria-hidden="true" /> Prices are hidden for your role.
        </p>
      )}
    </Card>
  )
}
