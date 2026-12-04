import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { BackLink, Button, Card, DefinitionList, Empty, ErrorState, Loading, PageHeader, Pagination, StatusBadge, TableScroll } from '../../components/ui'
import { useToast } from '../../components/toastContext'
import { useConfirm } from '../../components/confirmContext'
import { ApiError, api } from '../../lib/api/client'
import type { Delivery, DeliveryDetail, Page, PODetail, POSummary } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, qty } from '../../lib/formatting/format'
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
    <section className="max-w-xl">
      <PageHeader title="Record a delivery" subtitle="Choose the purchase order the goods arrived against." />
      {list.isPending && <Loading />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && <Empty>No purchase orders are open for receiving on your projects.</Empty>}
      <ul className="space-y-2">
        {list.data?.items.map((po) => (
          <li key={po.id}>
            <button
              type="button"
              onClick={() => onPick(po.id)}
              className="min-h-11 w-full rounded-lg border border-slate-200 bg-white p-4 text-left hover:bg-slate-50"
            >
              <span className="block font-medium">{po.po_number} · {po.vendor.label}</span>
              <span className="block text-sm text-slate-600">{po.project.label}</span>
              <StatusBadge status={po.status} />
            </button>
          </li>
        ))}
      </ul>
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
    mutationFn: (body: Record<string, unknown>) =>
      api.post<DeliveryDetail>('/deliveries', body, { 'Idempotency-Key': idempotencyKey }),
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
  const field = 'mt-1 min-h-11 w-full rounded border border-slate-300 px-2 py-2 text-base aria-[invalid]:border-red-500'

  return (
    <section className="max-w-xl space-y-4">
      <BackLink to={`/purchase-orders/${p.id}`}>{p.po_number}</BackLink>
      <PageHeader title="Record a delivery" subtitle={`${p.po_number} · ${p.vendor.label}`} />
      {p.lines.map((l) => {
        const e = entries[l.id] ?? EMPTY
        const err = lineErrors[l.id]
        const auto = defaultAccepted(e)
        const inv = (f: keyof LineEntry) => ({
          id: `recv-${l.id}-${f}`,
          'aria-invalid': err?.field === f ? true : undefined,
          'aria-describedby': err ? `recv-${l.id}-error` : undefined,
        })
        return (
          <Card key={l.id} title={`Line ${l.line_number}: ${l.description}`}>
            <p className="mb-2 text-sm text-slate-600">
              Ordered {qty(l.quantity_ordered)} {l.unit_of_measure} · accepted so far {qty(l.quantity_accepted)} ·{' '}
              <strong>remaining {qty(l.quantity_remaining)}</strong>
            </p>
            <div className="grid grid-cols-2 gap-3">
              <label className="text-sm">Delivered ({l.unit_of_measure})
                <input {...inv('delivered')} inputMode="decimal" className={field} value={e.delivered} onChange={(x) => set(l.id, { delivered: x.target.value })} aria-label={`Line ${l.line_number} delivered`} />
              </label>
              <label className="text-sm">Accepted
                <input {...inv('accepted')} inputMode="decimal" className={field} value={e.accepted} placeholder={auto ?? 'auto'} onChange={(x) => set(l.id, { accepted: x.target.value })} aria-label={`Line ${l.line_number} accepted`} />
              </label>
              <label className="text-sm">Damaged
                <input {...inv('damaged')} inputMode="decimal" className={field} value={e.damaged} placeholder="0" onChange={(x) => set(l.id, { damaged: x.target.value })} aria-label={`Line ${l.line_number} damaged`} />
              </label>
              <label className="text-sm">Rejected
                <input {...inv('rejected')} inputMode="decimal" className={field} value={e.rejected} placeholder="0" onChange={(x) => set(l.id, { rejected: x.target.value })} aria-label={`Line ${l.line_number} rejected`} />
              </label>
            </div>
            {e.delivered.trim() && !e.accepted.trim() && auto !== null && (
              <p className="mt-1 text-xs text-slate-600">Accepted will be recorded as {qty(auto)} (delivered − damaged − rejected) unless you enter a number.</p>
            )}
            <label className="mt-2 block text-sm">Condition notes
              <input className={field} value={e.notes} onChange={(x) => set(l.id, { notes: x.target.value })} />
            </label>
            {err && <p id={`recv-${l.id}-error`} role="alert" className="mt-2 text-sm font-medium text-red-700">Line {l.line_number}: {err.message}</p>}
          </Card>
        )
      })}
      <Card title="Delivery details">
        <label className="block text-sm">Carrier / bill of lading
          <input className={field} value={carrier} onChange={(e) => setCarrier(e.target.value)} />
        </label>
        <label className="mt-2 block text-sm">Notes
          <textarea className={field} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </label>
        <label className="mt-2 block text-sm">Delivery ticket or photo (PDF, JPG or PNG; optional)
          <input
            type="file"
            accept="application/pdf,image/jpeg,image/png"
            className="mt-1 block min-h-11 w-full text-sm file:mr-3 file:min-h-11 file:rounded file:border file:border-slate-300 file:bg-white file:px-3 file:font-medium"
            disabled={uploadTicket.isPending}
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) uploadTicket.mutate(f)
            }}
          />
        </label>
        {uploadTicket.isPending && <p className="text-sm text-slate-600" role="status">Uploading…</p>}
        {ticket && <p className="text-sm text-green-800" role="status" data-testid="ticket-attached">Attached: {ticket.name}{ticket.duplicate ? ' (this file was already uploaded; the existing copy is linked)' : ''}</p>}
        {uploadTicket.isError && <ErrorState error={uploadTicket.error} />}
        <p className="mt-1 text-xs text-slate-500">A photo is evidence only: the quantities you enter above are what count as received.</p>
      </Card>
      {formError && Object.keys(lineErrors).length === 0 && <p role="alert" className="text-sm text-red-700">{formError}</p>}
      {formError && Object.keys(lineErrors).length > 0 && <p className="text-sm text-red-700">{formError}</p>}
      {record.isError && (
        <div role="alert" className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          <p>{record.error instanceof ApiError ? record.error.message : 'Could not record the delivery.'}</p>
          {overReceipt && !canOverride && <p className="mt-1">Ask procurement or finance to record the extra quantity.</p>}
        </div>
      )}
      {overReceipt && canOverride && (
        <label className="block text-sm">Over-receipt reason (required to accept more than ordered)
          <input className={field} value={overReason} onChange={(e) => setOverReason(e.target.value)} />
        </label>
      )}
      <Button className="w-full py-3 text-base" disabled={record.isPending} onClick={submit}>
        {record.isPending ? 'Saving…' : 'Confirm delivery'}
      </Button>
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
        actions={canCreate ? <Link to="/receiving/new" className="inline-flex min-h-11 items-center rounded bg-blue-700 px-3 py-1.5 text-sm font-medium text-white sm:min-h-0">Record delivery</Link> : null}
      />
      {list.isPending && <Loading />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && <Empty>No deliveries yet.</Empty>}
      {list.data && list.data.items.length > 0 && (
        <>
          <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white">
            {list.data.items.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center gap-2 px-4 py-3 text-sm">
                <Link to={`/deliveries/${d.id}`} className="font-medium text-blue-800 underline">{d.delivery_number}</Link>
                <StatusBadge status={d.status} />
                <span>{d.po_number} · {d.vendor_name}</span>
                <span className="text-slate-600">{formatDate(d.received_at)} · {d.received_by_name}</span>
              </li>
            ))}
          </ul>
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
  return (
    <div className="space-y-4">
      <BackLink to={`/purchase-orders/${d.purchase_order_id}`}>{d.po_number}</BackLink>
      <PageHeader title={d.delivery_number} subtitle={<span className="flex items-center gap-2"><StatusBadge status={d.status} /> {d.vendor_name}</span>} />
      <Card title="Details">
        <DefinitionList
          items={[
            ['Received', `${formatDate(d.received_at)} by ${d.received_by_name}`],
            ['Carrier / BOL', d.carrier_reference],
            ['Location', d.delivery_location],
            ['Notes', d.notes],
            ['Status reason', d.status_reason],
            ['Delivery ticket', d.source_document_id ? <Link key="t" to={`/documents/${d.source_document_id}`} className="text-blue-800 underline">View attachment</Link> : 'None attached'],
          ]}
        />
      </Card>
      <Card title="Lines">
        <TableScroll label="Delivery lines">
        <table className="min-w-full text-left text-sm">
          <thead className="text-slate-600">
            <tr>{['PO line', 'Description', 'Delivered', 'Accepted', 'Damaged', 'Rejected', 'Notes'].map((h) => <th key={h} scope="col" className="py-1 pr-3 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody>
            {d.lines.map((l) => (
              <tr key={l.id} className="border-t border-slate-100">
                <td className="py-1 pr-3">{l.po_line_number}</td>
                <td className="py-1 pr-3">{l.description}</td>
                <td className="py-1 pr-3 tabular-nums">{qty(l.quantity_delivered)} {l.unit_of_measure}</td>
                <td className="py-1 pr-3 tabular-nums">{qty(l.quantity_accepted)}</td>
                <td className="py-1 pr-3 tabular-nums">{qty(l.quantity_damaged)}</td>
                <td className="py-1 pr-3 tabular-nums">{qty(l.quantity_rejected)}</td>
                <td className="py-1 pr-3">{[l.condition_notes, l.over_receipt_reason && `Over-receipt: ${l.over_receipt_reason}`].filter(Boolean).join(' · ') || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </TableScroll>
      </Card>
      {open && (canReverse || canDispute) && (
        <Card title="Corrections">
          <p className="mb-2 text-sm text-slate-600">Receiving history is never edited. A reversal removes this delivery from received quantities but keeps it on record.</p>
          <label className="block text-sm">Reason (required, at least 3 characters)
            <input id="delivery-reason" className="mt-1 min-h-11 w-full rounded border border-slate-300 px-2 py-1.5 md:min-h-0" value={reason} aria-invalid={reasonHint && reason.trim().length < 3 ? true : undefined} onChange={(e) => setReason(e.target.value)} />
          </label>
          {reasonHint && reason.trim().length < 3 && <p role="alert" className="mt-1 text-sm text-red-700">Enter a reason (at least 3 characters) first.</p>}
          <div className="mt-2 flex flex-wrap gap-2">
            {canDispute && d.status === 'confirmed' && <Button variant="secondary" onClick={() => go('dispute', 'Dispute')}>Dispute</Button>}
            {canReverse && <Button variant="secondary" onClick={() => go('reverse', 'Reverse')}>Reverse delivery</Button>}
          </div>
          {act.isError && <ErrorState error={act.error} />}
        </Card>
      )}
    </div>
  )
}
