import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Camera, CheckCircle2, ChevronRight, FileCheck2, Loader2, PackageCheck, Plus, Truck, Undo2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { Field } from '../../components/forms'
import { CONTROL_CLASS } from '../../components/formLogic'
import {
  HIDE_SM,
  HIDE_MD,
  HIDE_LG,
  LINK_CLASS,
  ListToolbar,
  TABLE_CLASS,
  TABLE_SURFACE,
  TBODY_CLASS,
  TD_CLASS,
  TH_CLASS,
  THEAD_CLASS,
  TableSkeleton,
} from '../../components/ResourceListPage'
import { BackLink, Button, ButtonLink, Card, Empty, ErrorState, Loading, PageHeader, Pagination, Skeleton, StatusBadge, TableScroll } from '../../components/ui'
import { useToast } from '../../components/toastContext'
import { useConfirm } from '../../components/confirmContext'
import { ApiError, api } from '../../lib/api/client'
import type { Delivery, DeliveryDetail, Page, PODetail, POSummary } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, qty } from '../../lib/formatting/format'
import { Callout, DocumentHeader, Meter } from '../purchase-orders/widgets'
import { type LineEntry, EMPTY_ENTRY as EMPTY, defaultAccepted, validateEntry } from './receivingLogic'

/** Mobile-first receiving: pick a PO, then enter what arrived per line. */
export function ReceivePage() {
  const [params, setParams] = useSearchParams()
  const poId = params.get('po')
  return poId ? <ReceiveForm poId={poId} /> : <PickPO onPick={(id) => setParams({ po: id })} />
}

function PickPO({ onPick }: { onPick: (id: string) => void }) {
  const list = useQuery({
    queryKey: ['purchase-orders', 'receivable'],
    queryFn: () => api.get<Page<POSummary>>('/purchase-orders?receivable=true&limit=100'),
  })
  return (
    <section className="mx-auto max-w-2xl">
      <PageHeader title="Record a delivery" eyebrow="Receiving" icon={Truck} subtitle="Choose the purchase order the goods arrived against." />
      {list.isPending && (
        <div className="space-y-3" role="status">
          <span className="sr-only">Loading purchase orders…</span>
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-24 w-full rounded-xl" />
          ))}
        </div>
      )}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && (
        <Empty art="inbox" title="Nothing to receive">
          No purchase orders are open for receiving on your projects.
        </Empty>
      )}
      {list.data && list.data.items.length > 0 && (
        <>
          <p className="mb-3 text-sm text-slate-600">
            {list.data.items.length} open {list.data.items.length === 1 ? 'order' : 'orders'} on your projects
          </p>
          <ul className="space-y-3">
            {list.data.items.map((po) => (
              <li key={po.id}>
                <button
                  type="button"
                  onClick={() => onPick(po.id)}
                  className="group flex min-h-20 w-full items-center gap-4 rounded-xl border border-slate-200 bg-surface p-4 text-left shadow-card transition-[box-shadow,border-color] duration-150 hover:border-brand-300 hover:shadow-raised active:bg-slate-50 dark:hover:border-brand-700"
                >
                  <span className="flex size-12 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300">
                    <Truck className="size-6" aria-hidden="true" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-base font-semibold text-slate-900">
                      <span className="tabular-nums">{po.po_number}</span> · {po.vendor.label}
                    </span>
                    <span className="mt-0.5 block truncate text-sm text-slate-600">{po.project.label}</span>
                    <span className="mt-1.5 flex flex-wrap items-center gap-2">
                      <StatusBadge status={po.status} />
                      {po.expected_delivery_date && <span className="text-xs text-slate-500">expected {formatDate(po.expected_delivery_date)}</span>}
                    </span>
                  </span>
                  <ChevronRight className="size-5 shrink-0 text-slate-400 transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

function ReceiveForm({ poId }: { poId: string }) {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const canOverride = usePermission('receiving:override')
  const [idempotencyKey] = useState(() => `dlv-${crypto.randomUUID()}`)
  const po = useQuery({ queryKey: ['purchase-orders', 'detail', poId], queryFn: () => api.get<PODetail>(`/purchase-orders/${poId}`) })
  const [entries, setEntries] = useState<Record<string, LineEntry>>({})
  const [carrier, setCarrier] = useState('')
  const [notes, setNotes] = useState('')
  const [overReason, setOverReason] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [lineErrors, setLineErrors] = useState<Record<string, { field: keyof LineEntry; message: string }>>({})
  const [ticket, setTicket] = useState<{ id: string; name: string; duplicate: boolean } | null>(null)
  const uploadTicket = useMutation({
    mutationFn: (file: File) => {
      const form = new FormData()
      form.append('file', file)
      form.append('document_type', 'delivery_ticket')
      form.append('process', 'false') // evidence only: no AI extraction
      return api.upload<{ document: { id: string; original_filename: string }; duplicate: boolean }>('/documents', form)
    },
    onSuccess: (r) => setTicket({ id: r.document.id, name: r.document.original_filename, duplicate: r.duplicate }),
  })

  const record = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.post<DeliveryDetail>('/deliveries', body, { 'Idempotency-Key': idempotencyKey }),
    onSuccess: (d) => {
      void qc.invalidateQueries({ queryKey: ['purchase-orders'] })
      void qc.invalidateQueries({ queryKey: ['deliveries'] })
      toast(`Delivery ${d.delivery_number} recorded.`)
      navigate(`/deliveries/${d.id}`)
    },
  })

  if (po.isPending) return <Loading />
  if (po.isError) return <ErrorState error={po.error} />
  const p = po.data
  const overReceipt = record.error instanceof ApiError && record.error.code === 'over_receipt'
  const entered = p.lines.filter((l) => (entries[l.id]?.delivered ?? '').trim() !== '').length

  function focusField(lineId: string, field: keyof LineEntry) {
    // Show the faulty line on a phone: scroll to it and put the cursor in the field (UI-09).
    requestAnimationFrame(() => {
      const el = document.getElementById(`recv-${lineId}-${field}`)
      el?.scrollIntoView?.({ block: 'center' })
      el?.focus({ preventScroll: true })
    })
  }

  function submit() {
    setFormError(null)
    setLineErrors({})
    const lines = []
    const found: Record<string, { field: keyof LineEntry; message: string }> = {}
    for (const l of p.lines) {
      const e = entries[l.id]
      if (!e || !e.delivered.trim()) continue
      const problem = validateEntry(e)
      if (problem) {
        found[l.id] = problem
        continue
      }
      const accepted = e.accepted.trim() || defaultAccepted(e) || '0'
      lines.push({
        purchase_order_line_id: l.id,
        quantity_delivered: e.delivered.trim(),
        quantity_accepted: accepted,
        quantity_damaged: e.damaged.trim() || '0',
        quantity_rejected: e.rejected.trim() || '0',
        condition_notes: e.notes.trim() || null,
      })
    }
    const firstBad = p.lines.find((l) => found[l.id])
    if (firstBad) {
      setLineErrors(found)
      setFormError(`Check line ${firstBad.line_number}: ${found[firstBad.id]!.message}`)
      focusField(firstBad.id, found[firstBad.id]!.field)
      return
    }
    if (lines.length === 0) {
      setFormError('Enter the delivered quantity for at least one line')
      const first = p.lines[0]
      if (first) focusField(first.id, 'delivered')
      return
    }
    record.mutate({
      purchase_order_id: p.id,
      carrier_reference: carrier.trim() || null,
      notes: notes.trim() || null,
      source_document_id: ticket?.id ?? null,
      lines,
      ...(overReceipt && overReason.trim() ? { over_receipt_reason: overReason.trim() } : {}),
    })
  }

  const set = (id: string, patch: Partial<LineEntry>) => {
    setEntries((x) => ({ ...x, [id]: { ...EMPTY, ...x[id], ...patch } }))
    if (lineErrors[id]) setLineErrors(({ [id]: _drop, ...rest }) => rest)
  }
  const numeric = `${CONTROL_CLASS} text-right tabular-nums`

  return (
    <section className="mx-auto max-w-2xl">
      <BackLink to={`/purchase-orders/${p.id}`}>{p.po_number}</BackLink>
      <PageHeader title="Record a delivery" eyebrow="Receiving" icon={Truck} subtitle={`${p.po_number} · ${p.vendor.label}`} />
      <p className="-mt-3 mb-5 text-sm text-slate-600">
        {p.project.label}
        {p.expected_delivery_date && <> · expected {formatDate(p.expected_delivery_date)}</>}
      </p>

      <div className="space-y-4">
        {p.lines.map((l) => {
          const e = entries[l.id] ?? EMPTY
          const err = lineErrors[l.id]
          const auto = defaultAccepted(e)
          const ordered = Number(l.quantity_ordered) - Number(l.quantity_cancelled)
          const remaining = Number(l.quantity_remaining)
          const inv = (f: keyof LineEntry) => ({
            id: `recv-${l.id}-${f}`,
            'aria-invalid': err?.field === f ? true : undefined,
            'aria-describedby': err ? `recv-${l.id}-error` : undefined,
          })
          return (
            <section
              key={l.id}
              aria-label={`Line ${l.line_number}: ${l.description}`}
              className={`rounded-2xl border bg-surface p-4 shadow-card animate-fade-in sm:p-5 ${err ? 'border-red-300 ring-2 ring-red-500/15' : e.delivered.trim() ? 'border-brand-300 dark:border-brand-700' : 'border-slate-200'}`}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">Line {l.line_number}</p>
                  <h2 className="text-base font-semibold text-slate-900">{l.description}</h2>
                </div>
                {remaining <= 0 ? (
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-green-50 px-2.5 py-0.5 text-xs font-medium text-green-800 ring-1 ring-green-600/20 ring-inset">
                    <CheckCircle2 className="size-3.5" aria-hidden="true" /> Complete
                  </span>
                ) : (
                  <span className="shrink-0 rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">{l.unit_of_measure}</span>
                )}
              </div>

              <dl className="mt-3 grid grid-cols-3 gap-2 text-center">
                <div className="rounded-lg bg-slate-50 px-2 py-2">
                  <dt className="text-[11px] font-medium tracking-wide text-slate-500 uppercase">Ordered</dt>
                  <dd className="text-lg font-semibold text-slate-900 tabular-nums">{qty(l.quantity_ordered)}</dd>
                </div>
                <div className="rounded-lg bg-slate-50 px-2 py-2">
                  <dt className="text-[11px] font-medium tracking-wide text-slate-500 uppercase">Accepted</dt>
                  <dd className="text-lg font-semibold text-slate-900 tabular-nums">{qty(l.quantity_accepted)}</dd>
                </div>
                <div className={`rounded-lg px-2 py-2 ${remaining > 0 ? 'bg-brand-50 dark:bg-brand-950/60' : 'bg-green-50'}`}>
                  <dt className={`text-[11px] font-medium tracking-wide uppercase ${remaining > 0 ? 'text-brand-700 dark:text-brand-300' : 'text-green-700'}`}>Remaining</dt>
                  <dd className={`text-lg font-semibold tabular-nums ${remaining > 0 ? 'text-brand-800 dark:text-brand-200' : 'text-green-800'}`}>{qty(l.quantity_remaining)}</dd>
                </div>
              </dl>
              <Meter
                className="mt-3 h-1.5"
                max={ordered}
                segments={[
                  { value: Number(l.quantity_accepted), tone: remaining <= 0 ? 'green' : 'brand' },
                  { value: Number(e.delivered) || 0, tone: 'violet' },
                ]}
              />

              <div className="mt-4">
                <div className="flex items-end justify-between gap-2">
                  <label htmlFor={`recv-${l.id}-delivered`} className="text-sm font-medium text-slate-700">
                    Delivered ({l.unit_of_measure})
                  </label>
                  {remaining > 0 && e.delivered.trim() !== qty(l.quantity_remaining) && (
                    <button
                      type="button"
                      onClick={() => set(l.id, { delivered: qty(l.quantity_remaining) })}
                      className="inline-flex min-h-11 items-center gap-1 rounded-lg px-2 text-sm font-medium text-brand-700 hover:bg-brand-50 md:min-h-8 dark:text-brand-300 dark:hover:bg-brand-950"
                    >
                      <Plus className="size-3.5" aria-hidden="true" />
                      All remaining ({qty(l.quantity_remaining)})
                    </button>
                  )}
                </div>
                <input
                  {...inv('delivered')}
                  inputMode="decimal"
                  className={`${numeric} mt-1.5 min-h-14 text-xl font-semibold md:min-h-12 md:text-lg`}
                  value={e.delivered}
                  placeholder="0"
                  onChange={(x) => set(l.id, { delivered: x.target.value })}
                  aria-label={`Line ${l.line_number} delivered`}
                />
              </div>
              <div className="mt-3 grid grid-cols-3 gap-2">
                <label className="min-w-0 text-sm font-medium text-slate-700">
                  Accepted
                  <input {...inv('accepted')} inputMode="decimal" className={`${numeric} mt-1.5`} value={e.accepted} placeholder={auto ?? 'auto'} onChange={(x) => set(l.id, { accepted: x.target.value })} aria-label={`Line ${l.line_number} accepted`} />
                </label>
                <label className="min-w-0 text-sm font-medium text-slate-700">
                  Damaged
                  <input {...inv('damaged')} inputMode="decimal" className={`${numeric} mt-1.5`} value={e.damaged} placeholder="0" onChange={(x) => set(l.id, { damaged: x.target.value })} aria-label={`Line ${l.line_number} damaged`} />
                </label>
                <label className="min-w-0 text-sm font-medium text-slate-700">
                  Rejected
                  <input {...inv('rejected')} inputMode="decimal" className={`${numeric} mt-1.5`} value={e.rejected} placeholder="0" onChange={(x) => set(l.id, { rejected: x.target.value })} aria-label={`Line ${l.line_number} rejected`} />
                </label>
              </div>
              {e.delivered.trim() && !e.accepted.trim() && auto !== null && (
                <p className="mt-2 flex items-start gap-1.5 text-xs text-slate-600">
                  <CheckCircle2 className="mt-px size-3.5 shrink-0 text-green-600" aria-hidden="true" />
                  Accepted will be recorded as {qty(auto)} (delivered − damaged − rejected) unless you enter a number.
                </p>
              )}
              <label className="mt-3 block text-sm font-medium text-slate-700">
                Condition notes
                <input className={`${CONTROL_CLASS} mt-1.5`} value={e.notes} placeholder="Optional: bent, wet, wrong size…" onChange={(x) => set(l.id, { notes: x.target.value })} />
              </label>
              {err && (
                <p id={`recv-${l.id}-error`} role="alert" className="mt-3 flex items-start gap-1.5 rounded-lg bg-red-50 px-3 py-2 text-sm font-medium text-red-800">
                  <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                  Line {l.line_number}: {err.message}
                </p>
              )}
            </section>
          )
        })}

        <Card title="Delivery details" icon={FileCheck2}>
          <div className="space-y-4">
            <Field label="Carrier / bill of lading" htmlFor="recv-carrier">
              <input id="recv-carrier" className={CONTROL_CLASS} value={carrier} onChange={(e) => setCarrier(e.target.value)} />
            </Field>
            <Field label="Notes" htmlFor="recv-notes">
              <textarea id="recv-notes" className={`${CONTROL_CLASS} resize-y`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
            </Field>
            <div>
              <label
                className={`relative flex min-h-32 cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed px-4 py-6 text-center transition-colors has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-brand-500 ${
                  ticket ? 'border-green-400 bg-green-50/60' : 'border-slate-300 bg-slate-50/60 hover:border-brand-400 hover:bg-brand-50/40 dark:hover:border-brand-600 dark:hover:bg-brand-950/30'
                }`}
              >
                <span className={`flex size-12 items-center justify-center rounded-full ${ticket ? 'bg-green-100 text-green-700' : 'bg-surface text-brand-700 shadow-card dark:text-brand-300'}`}>
                  {uploadTicket.isPending ? <Loader2 className="size-6 animate-spin" aria-hidden="true" /> : ticket ? <CheckCircle2 className="size-6" aria-hidden="true" /> : <Camera className="size-6" aria-hidden="true" />}
                </span>
                <span className="text-sm font-semibold text-slate-900">Delivery ticket or photo (PDF, JPG or PNG; optional)</span>
                <span className="text-xs text-slate-500">{ticket ? 'Tap to replace the attachment' : 'Tap to take a photo or choose a file, or drop it here'}</span>
                <input
                  type="file"
                  accept="application/pdf,image/jpeg,image/png"
                  className="absolute inset-0 h-full w-full cursor-pointer opacity-0 disabled:cursor-wait"
                  disabled={uploadTicket.isPending}
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) uploadTicket.mutate(f)
                  }}
                />
              </label>
              {uploadTicket.isPending && (
                <p className="mt-2 text-sm text-slate-600" role="status">
                  Uploading…
                </p>
              )}
              {ticket && (
                <p className="mt-2 flex items-center gap-1.5 text-sm font-medium text-green-800" role="status" data-testid="ticket-attached">
                  <CheckCircle2 className="size-4 shrink-0" aria-hidden="true" />
                  Attached: {ticket.name}
                  {ticket.duplicate ? ' (this file was already uploaded; the existing copy is linked)' : ''}
                </p>
              )}
              {uploadTicket.isError && (
                <div className="mt-2">
                  <ErrorState error={uploadTicket.error} />
                </div>
              )}
              <p className="mt-2 text-xs text-slate-500">A photo is evidence only: the quantities you enter above are what count as received.</p>
            </div>
          </div>
        </Card>

        {formError && Object.keys(lineErrors).length === 0 && (
          <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm font-medium text-red-800">
            {formError}
          </p>
        )}
        {formError && Object.keys(lineErrors).length > 0 && <p className="text-sm font-medium text-red-700">{formError}</p>}
        {record.isError && (
          <div role="alert" className="flex gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
            <AlertTriangle className="mt-0.5 size-5 shrink-0" aria-hidden="true" />
            <div>
              <p className="font-medium">{record.error instanceof ApiError ? record.error.message : 'Could not record the delivery.'}</p>
              {overReceipt && !canOverride && <p className="mt-1">Ask procurement or finance to record the extra quantity.</p>}
            </div>
          </div>
        )}
        {overReceipt && canOverride && (
          <Field label="Over-receipt reason (required to accept more than ordered)" htmlFor="recv-over-reason">
            <input id="recv-over-reason" className={CONTROL_CLASS} value={overReason} onChange={(e) => setOverReason(e.target.value)} />
          </Field>
        )}
      </div>

      {/* Sticky on phones: the confirm action stays within thumb reach while scrolling lines. */}
      <div className="sticky bottom-0 z-10 -mx-4 mt-5 border-t border-slate-200 bg-surface/95 px-4 py-3 shadow-[0_-8px_24px_-12px_rgb(15_23_42/0.25)] backdrop-blur-md sm:static sm:mx-0 sm:rounded-xl sm:border sm:px-4 sm:shadow-card">
        <div className="flex items-center gap-3">
          <p className="min-w-0 flex-1 text-sm text-slate-600">
            <span className="font-semibold text-slate-900 tabular-nums">{entered}</span> of {p.lines.length} {p.lines.length === 1 ? 'line' : 'lines'} entered
          </p>
          <Button className="min-h-12 px-5 text-base sm:min-h-10 sm:text-sm" icon={PackageCheck} loading={record.isPending} onClick={submit}>
            {record.isPending ? 'Saving…' : 'Confirm delivery'}
          </Button>
        </div>
      </div>
    </section>
  )
}

export function DeliveriesPage() {
  const [offset, setOffset] = useState(0)
  const canCreate = usePermission('receiving:create')
  const list = useQuery({
    queryKey: ['deliveries', 'list', offset],
    queryFn: () => api.get<Page<Delivery>>(`/deliveries?limit=25&offset=${offset}`),
  })
  return (
    <section>
      <PageHeader
        title="Deliveries"
        eyebrow="Procurement"
        icon={Truck}
        subtitle="Goods received on site against purchase orders. Corrections are recorded, never overwritten."
        actions={
          canCreate ? (
            <ButtonLink to="/receiving/new" icon={Plus}>
              Record delivery
            </ButtonLink>
          ) : null
        }
      />
      {list.data && list.data.total > 0 && (
        <ListToolbar summary={`${list.data.total} ${list.data.total === 1 ? 'delivery' : 'deliveries'}`}>
          <p className="text-sm text-slate-600">Newest first. Open a delivery to see quantities per line, the ticket and corrections.</p>
        </ListToolbar>
      )}
      {list.isPending && <TableSkeleton />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && (
        <Empty art="inbox" title="No deliveries yet" action={canCreate ? <ButtonLink to="/receiving/new" icon={Plus}>Record delivery</ButtonLink> : null}>
          When goods arrive on site, record what was delivered, accepted, damaged or rejected.
        </Empty>
      )}
      {list.data && list.data.items.length > 0 && (
        <>
          <div className={TABLE_SURFACE}>
            <TableScroll label="Deliveries table">
              <table className={TABLE_CLASS}>
                <thead className={THEAD_CLASS}>
                  <tr>
                    <th scope="col" className={TH_CLASS}>Delivery</th>
                    <th scope="col" className={TH_CLASS}>Status</th>
                    <th scope="col" className={`${TH_CLASS} ${HIDE_SM}`}>PO</th>
                    <th scope="col" className={`${TH_CLASS} ${HIDE_MD}`}>Vendor</th>
                    <th scope="col" className={`${TH_CLASS} ${HIDE_SM}`}>Received</th>
                    <th scope="col" className={`${TH_CLASS} ${HIDE_LG}`}>Received by</th>
                  </tr>
                </thead>
                <tbody className={TBODY_CLASS}>
                  {list.data.items.map((d) => (
                    <tr key={d.id}>
                      <td className={`${TD_CLASS} whitespace-nowrap`}>
                        <Link to={`/deliveries/${d.id}`} className={`${LINK_CLASS} tabular-nums`}>
                          {d.delivery_number}
                        </Link>
                        <span className="block text-xs text-slate-500 sm:hidden">
                          {d.po_number} · {formatDate(d.received_at)}
                        </span>
                      </td>
                      <td className={`${TD_CLASS} whitespace-nowrap`}>
                        <StatusBadge status={d.status} />
                      </td>
                      <td className={`${TD_CLASS} whitespace-nowrap text-slate-700 tabular-nums ${HIDE_SM}`}>{d.po_number}</td>
                      <td className={`${TD_CLASS} text-slate-700 ${HIDE_MD}`}>{d.vendor_name}</td>
                      <td className={`${TD_CLASS} whitespace-nowrap text-slate-600 tabular-nums ${HIDE_SM}`}>{formatDate(d.received_at)}</td>
                      <td className={`${TD_CLASS} text-slate-600 ${HIDE_LG}`}>{d.received_by_name}</td>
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

export function DeliveryDetailPage() {
  const { id = '' } = useParams()
  const qc = useQueryClient()
  const canReverse = usePermission('receiving:reverse')
  const canDispute = usePermission('receiving:create')
  const confirm = useConfirm()
  const toast = useToast()
  const [reason, setReason] = useState('')
  const [reasonHint, setReasonHint] = useState(false)
  const key = ['deliveries', 'detail', id]
  const delivery = useQuery({ queryKey: key, queryFn: () => api.get<DeliveryDetail>(`/deliveries/${id}`) })
  const act = useMutation({
    mutationFn: (path: 'reverse' | 'dispute') => api.post<DeliveryDetail>(`/deliveries/${id}/${path}`, { reason }),
    onSuccess: (d, path) => {
      qc.setQueryData(key, d)
      setReason('')
      toast(path === 'reverse' ? `Delivery ${d.delivery_number} reversed. It stays on record.` : `Delivery ${d.delivery_number} disputed.`)
      return qc.invalidateQueries({ queryKey: ['purchase-orders'] })
    },
  })
  if (delivery.isPending) return <Loading />
  if (delivery.isError) return <ErrorState error={delivery.error} onRetry={() => delivery.refetch()} />
  const d = delivery.data
  const open = d.status === 'confirmed' || d.status === 'disputed'
  const go = async (path: 'reverse' | 'dispute', label: string) => {
    if (reason.trim().length < 3) {
      setReasonHint(true)
      document.getElementById('delivery-reason')?.focus()
      return
    }
    setReasonHint(false)
    const ok = await confirm({
      title: `${label} ${d.delivery_number}?`,
      body:
        path === 'reverse'
          ? 'The delivery no longer counts as received; it is kept on record. Open invoices on this PO are re-checked.'
          : 'The delivery is marked as disputed with your reason.',
      confirmLabel: `${label} delivery`,
      destructive: path === 'reverse',
    })
    if (ok) act.mutate(path)
  }
  const totalDelivered = d.lines.reduce((n, l) => n + Number(l.quantity_delivered), 0)
  const totalAccepted = d.lines.reduce((n, l) => n + Number(l.quantity_accepted), 0)
  return (
    <div className="space-y-6">
      <BackLink to={`/purchase-orders/${d.purchase_order_id}`}>{d.po_number}</BackLink>
      <DocumentHeader
        icon={Truck}
        eyebrow="Delivery"
        title={d.delivery_number}
        status={<StatusBadge status={d.status} />}
        subtitle={
          <>
            <span className="font-medium text-slate-900">{d.vendor_name}</span> · against {d.po_number}
          </>
        }
        facts={[
          ['Received', formatDate(d.received_at)],
          ['Received by', d.received_by_name],
          ['Carrier / BOL', d.carrier_reference ?? '—'],
          ['Location', d.delivery_location ?? '—'],
          ['Lines', String(d.lines.length)],
          [
            'Delivery ticket',
            d.source_document_id ? (
              <Link key="t" to={`/documents/${d.source_document_id}`} className={LINK_CLASS}>
                View attachment
              </Link>
            ) : (
              'None attached'
            ),
          ],
        ]}
      />
      {d.status_reason && (
        <Callout tone={d.status === 'reversed' ? 'danger' : 'warning'} icon={AlertTriangle} title="Status reason">
          {d.status_reason}
        </Callout>
      )}
      {d.notes && (
        <Callout tone="info" icon={FileCheck2} title="Notes">
          {d.notes}
        </Callout>
      )}
      <Card title="Lines" icon={PackageCheck} description={totalDelivered > 0 ? `${Math.round((totalAccepted / totalDelivered) * 100)}% of the delivered quantity was accepted.` : undefined}>
        <div className="-mx-5 border-y border-slate-200">
          <TableScroll label="Delivery lines">
            <table className={TABLE_CLASS}>
              <thead className={THEAD_CLASS}>
                <tr>
                  <th scope="col" className={`${TH_CLASS} w-16`}>PO line</th>
                  <th scope="col" className={TH_CLASS}>Description</th>
                  <th scope="col" className={`${TH_CLASS} text-right`}>Delivered</th>
                  <th scope="col" className={`${TH_CLASS} text-right`}>Accepted</th>
                  <th scope="col" className={`${TH_CLASS} text-right`}>Damaged</th>
                  <th scope="col" className={`${TH_CLASS} text-right`}>Rejected</th>
                  <th scope="col" className={TH_CLASS}>Notes</th>
                </tr>
              </thead>
              <tbody className={TBODY_CLASS}>
                {d.lines.map((l) => {
                  const bad = Number(l.quantity_damaged) + Number(l.quantity_rejected)
                  return (
                    <tr key={l.id}>
                      <td className={`${TD_CLASS} text-slate-500 tabular-nums`}>{l.po_line_number}</td>
                      <td className={`${TD_CLASS} min-w-44`}>
                        <p className="font-medium text-slate-900">{l.description}</p>
                        <Meter
                          className="mt-1.5 h-1.5 max-w-48"
                          max={Number(l.quantity_delivered)}
                          segments={[
                            { value: Number(l.quantity_accepted), tone: 'green' },
                            { value: bad, tone: 'amber' },
                          ]}
                        />
                      </td>
                      <td className={`${TD_CLASS} text-right whitespace-nowrap tabular-nums`}>
                        {qty(l.quantity_delivered)} <span className="text-slate-500">{l.unit_of_measure}</span>
                      </td>
                      <td className={`${TD_CLASS} text-right font-medium text-green-700 tabular-nums`}>{qty(l.quantity_accepted)}</td>
                      <td className={`${TD_CLASS} text-right tabular-nums ${Number(l.quantity_damaged) > 0 ? 'text-amber-800' : 'text-slate-500'}`}>{qty(l.quantity_damaged)}</td>
                      <td className={`${TD_CLASS} text-right tabular-nums ${Number(l.quantity_rejected) > 0 ? 'text-red-700' : 'text-slate-500'}`}>{qty(l.quantity_rejected)}</td>
                      <td className={`${TD_CLASS} text-slate-600`}>{[l.condition_notes, l.over_receipt_reason && `Over-receipt: ${l.over_receipt_reason}`].filter(Boolean).join(' · ') || '—'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </TableScroll>
        </div>
      </Card>
      {open && (canReverse || canDispute) && (
        <Card title="Corrections" icon={Undo2} description="Receiving history is never edited. A reversal removes this delivery from received quantities but keeps it on record.">
          <Field label="Reason (required, at least 3 characters)" htmlFor="delivery-reason" className="max-w-xl">
            <input
              id="delivery-reason"
              className={CONTROL_CLASS}
              value={reason}
              aria-invalid={reasonHint && reason.trim().length < 3 ? true : undefined}
              onChange={(e) => setReason(e.target.value)}
            />
          </Field>
          {reasonHint && reason.trim().length < 3 && (
            <p role="alert" className="mt-1.5 text-sm font-medium text-red-700">
              Enter a reason (at least 3 characters) first.
            </p>
          )}
          <div className="mt-3 flex flex-wrap gap-2">
            {canDispute && d.status === 'confirmed' && (
              <Button variant="secondary" icon={AlertTriangle} onClick={() => go('dispute', 'Dispute')}>
                Dispute
              </Button>
            )}
            {canReverse && (
              <Button variant="secondary" icon={Undo2} onClick={() => go('reverse', 'Reverse')}>
                Reverse delivery
              </Button>
            )}
          </div>
          {act.isError && (
            <div className="mt-3">
              <ErrorState error={act.error} />
            </div>
          )}
        </Card>
      )}
    </div>
  )
}
