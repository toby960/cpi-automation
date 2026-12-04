import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { BackLink, Button, Card, DefinitionList, Empty, ErrorState, Loading, PageHeader, StatusBadge, TableScroll } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { ApiError, api } from '../../lib/api/client'
import type { CostCode, DocumentSummary, Material, Page, Project, RequisitionDetail, RequisitionSummary, Vendor } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { isDecimal } from '../../lib/formatting/decimal'
import { formatDate, formatMoney, humanize, qty } from '../../lib/formatting/format'
import { ApprovalPanel } from '../approvals/ApprovalPanel'

export function RequisitionsPage() {
  const canCreate = usePermission('requisitions:create')
  const [status, setStatus] = useState('')
  const q = useQuery({
    queryKey: ['requisitions', 'list', status],
    queryFn: () => api.get<Page<RequisitionSummary>>(`/requisitions?limit=50${status ? `&status=${status}` : ''}`),
  })
  return (
    <section>
      <PageHeader
        title="Requisitions"
        subtitle="Material requests from site and project teams."
        actions={canCreate ? <Link to="/requisitions/new" className="inline-flex min-h-11 items-center rounded bg-blue-700 px-3 md:min-h-0 py-1.5 text-sm font-medium text-white">Request materials</Link> : null}
      />
      <label className="mb-3 block text-sm">
        <span className="block font-medium text-slate-700">Status</span>
        <select className="mt-1 min-h-11 rounded border border-slate-300 px-2 py-1.5 md:min-h-0" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All</option>
          {['draft', 'needs_information', 'pending_approval', 'approved', 'sourcing', 'converted', 'rejected', 'cancelled'].map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
        </select>
      </label>
      {q.isPending && <Loading />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <Empty>No requisitions.</Empty>}
      <ul className="space-y-2">
        {q.data?.items.map((r) => (
          <li key={r.id} className="rounded-lg border border-slate-200 bg-white p-4 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <Link to={`/requisitions/${r.id}`} className="font-medium text-blue-800 underline">{r.requisition_number}</Link>
              <StatusBadge status={r.status} />
              <span>{r.project.label}</span>
            </div>
            <p className="text-slate-600">Requested by {r.requested_by} · needed by {formatDate(r.needed_by_date)}{r.estimated_total !== null && <> · est. {formatMoney(r.estimated_total)}</>}</p>
          </li>
        ))}
      </ul>
    </section>
  )
}

interface LineDraft {
  material_id: string
  description: string
  quantity: string
  unit_of_measure: string
  estimated_unit_price: string
  cost_code_id: string
  spec: string
}

const EMPTY: LineDraft = { material_id: '', description: '', quantity: '', unit_of_measure: '', estimated_unit_price: '', cost_code_id: '', spec: '' }

/** Phone-first request form. */
export function NewRequisitionPage() {
  const navigate = useNavigate()
  const [projectId, setProjectId] = useState('')
  const [neededBy, setNeededBy] = useState('')
  const [location, setLocation] = useState('')
  const [justification, setJustification] = useState('')
  const [lines, setLines] = useState<LineDraft[]>([{ ...EMPTY }])
  const [errors, setErrors] = useState<Record<string, string>>({})
  const toast = useToast()
  const projects = useQuery({ queryKey: ['projects', 'options'], queryFn: () => api.get<Page<Project>>('/projects?status=active&limit=200') })
  const materials = useQuery({ queryKey: ['materials', 'options'], queryFn: () => api.get<Page<Material>>('/materials?active=true&limit=200') })
  const codes = useQuery({ queryKey: ['cost-codes', 'active-options'], queryFn: () => api.get<Page<CostCode>>('/cost-codes?active=true&limit=200') })
  const create = useMutation({
    mutationFn: () =>
      api.post<RequisitionDetail>('/requisitions', {
        project_id: projectId,
        needed_by_date: neededBy || null,
        delivery_location: location.trim() || null,
        justification: justification.trim() || null,
        lines: lines.map((l) => ({
          description: l.description.trim(),
          quantity: l.quantity.trim(),
          unit_of_measure: l.unit_of_measure.trim(),
          material_id: l.material_id || null,
          estimated_unit_price: l.estimated_unit_price.trim() || null,
          cost_code_id: l.cost_code_id || null,
          specifications: l.spec.trim() ? { details: l.spec.trim() } : null,
        })),
      }),
    onSuccess: (r) => {
      toast(`Request ${r.requisition_number} saved as a draft.`)
      navigate(`/requisitions/${r.id}`)
    },
  })
  const clear = (key: string) => setErrors((x) => {
    if (!(key in x)) return x
    const next = { ...x }
    delete next[key]
    return next
  })
  const set = (i: number, p: Partial<LineDraft>) => {
    setLines((x) => x.map((l, j) => (j === i ? { ...l, ...p } : l)))
    for (const k of Object.keys(p)) clear(`${i}.${k}`)
  }
  const field = 'mt-1 min-h-11 w-full min-w-0 rounded border border-slate-300 px-2 py-2 text-base aria-[invalid]:border-red-500'
  // Per-field validation (UI-13): message under the field, aria-invalid, focus the first problem.
  const fieldProps = (key: string, id: string) => ({
    id,
    'aria-invalid': errors[key] ? true : undefined,
    'aria-describedby': errors[key] ? `${id}-error` : undefined,
  })
  const fieldError = (key: string, id: string) =>
    errors[key] ? <span id={`${id}-error`} className="mt-1 block text-sm text-red-700">{errors[key]}</span> : null

  function save() {
    const e: Record<string, string> = {}
    if (!projectId) e.project = 'Choose a project'
    lines.forEach((l, i) => {
      if (!l.description.trim()) e[`${i}.description`] = 'Describe the item'
      if (!isDecimal(l.quantity, 4) || Number(l.quantity) <= 0) e[`${i}.quantity`] = 'Enter a positive number'
      if (!l.unit_of_measure.trim()) e[`${i}.unit_of_measure`] = 'Unit is required (e.g. ea, m, t)'
      if (l.estimated_unit_price.trim() && !isDecimal(l.estimated_unit_price, 4)) e[`${i}.estimated_unit_price`] = 'Enter a number'
    })
    setErrors(e)
    if (Object.keys(e).length === 0) {
      create.mutate()
      return
    }
    requestAnimationFrame(() => document.querySelector<HTMLElement>('[data-req-form] [aria-invalid="true"]')?.focus())
  }

  return (
    <section className="max-w-xl space-y-4" data-req-form>
      <PageHeader title="Request materials" subtitle="Saved as a draft; you can submit it from the next screen." />
      <p className="text-xs text-slate-500">Fields marked * are required.</p>
      <Card title="Where and when">
        <label className="block text-sm">Project<span aria-hidden="true"> *</span>
          <select {...fieldProps('project', 'req-project')} aria-required="true" className={field} value={projectId} onChange={(e) => { setProjectId(e.target.value); clear('project') }}>
            <option value="">Select…</option>
            {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{p.project_code} · {p.name}</option>)}
          </select>
          {fieldError('project', 'req-project')}
        </label>
        <label className="mt-2 block text-sm">Needed by<input type="date" className={field} value={neededBy} onChange={(e) => setNeededBy(e.target.value)} /></label>
        <label className="mt-2 block text-sm">Deliver to (gate, floor, laydown area)<input className={field} value={location} onChange={(e) => setLocation(e.target.value)} /></label>
        <label className="mt-2 block text-sm">Why is it needed?<textarea rows={2} className={field} value={justification} onChange={(e) => setJustification(e.target.value)} /></label>
      </Card>
      {lines.map((l, i) => (
        <Card key={i} title={`Item ${i + 1}`}>
          <label className="block text-sm">Catalogue material (optional)
            <select className={field} value={l.material_id} onChange={(e) => {
              const m = materials.data?.items.find((x) => x.id === e.target.value)
              set(i, m ? { material_id: m.id, description: m.name, unit_of_measure: m.default_unit } : { material_id: '' })
            }}>
              <option value="">—</option>
              {materials.data?.items.map((m) => <option key={m.id} value={m.id}>{m.sku_or_code} · {m.name}</option>)}
            </select>
          </label>
          <label className="mt-2 block text-sm">Description<span aria-hidden="true"> *</span><input {...fieldProps(`${i}.description`, `req-${i}-description`)} aria-required="true" aria-label={`Item ${i + 1} description`} className={field} value={l.description} onChange={(e) => set(i, { description: e.target.value })} />{fieldError(`${i}.description`, `req-${i}-description`)}</label>
          <div className="mt-2 grid grid-cols-2 gap-2">
            <label className="min-w-0 text-sm">Quantity<span aria-hidden="true"> *</span><input {...fieldProps(`${i}.quantity`, `req-${i}-quantity`)} aria-required="true" aria-label={`Item ${i + 1} quantity`} inputMode="decimal" className={field} value={l.quantity} onChange={(e) => set(i, { quantity: e.target.value })} />{fieldError(`${i}.quantity`, `req-${i}-quantity`)}</label>
            <label className="min-w-0 text-sm">Unit<span aria-hidden="true"> *</span><input {...fieldProps(`${i}.unit_of_measure`, `req-${i}-unit`)} aria-required="true" aria-label={`Item ${i + 1} unit`} className={field} value={l.unit_of_measure} onChange={(e) => set(i, { unit_of_measure: e.target.value })} />{fieldError(`${i}.unit_of_measure`, `req-${i}-unit`)}</label>
            <label className="min-w-0 text-sm">Est. unit price<input {...fieldProps(`${i}.estimated_unit_price`, `req-${i}-price`)} inputMode="decimal" className={field} value={l.estimated_unit_price} onChange={(e) => set(i, { estimated_unit_price: e.target.value })} />{fieldError(`${i}.estimated_unit_price`, `req-${i}-price`)}</label>
            <label className="min-w-0 text-sm">Cost code
              <select className={field} value={l.cost_code_id} onChange={(e) => set(i, { cost_code_id: e.target.value })}>
                <option value="">—</option>
                {codes.data?.items.map((c) => <option key={c.id} value={c.id}>{c.code}</option>)}
              </select>
            </label>
          </div>
          <label className="mt-2 block text-sm">Specifications (grade, size, length)<input className={field} value={l.spec} onChange={(e) => set(i, { spec: e.target.value })} /></label>
          {lines.length > 1 && <Button variant="secondary" className="mt-2" onClick={() => setLines((x) => x.filter((_, j) => j !== i))}>Remove item</Button>}
        </Card>
      ))}
      <Button variant="secondary" onClick={() => setLines((x) => [...x, { ...EMPTY }])}>Add item</Button>
      {Object.keys(errors).length > 0 && <p role="alert" className="text-sm text-red-700">Some fields need attention: {Object.keys(errors).length} problem(s), marked in red above.</p>}
      {create.isError && <ErrorState error={create.error} />}
      <Button className="w-full py-3 text-base" disabled={create.isPending} onClick={save}>{create.isPending ? 'Saving…' : 'Save request'}</Button>
    </section>
  )
}

export function RequisitionDetailPage() {
  const { id = '' } = useParams()
  const qc = useQueryClient()
  const canSource = usePermission('sourcing:manage')
  const canReview = usePermission('requisitions:review')
  const canCreate = usePermission('requisitions:create')
  const key = ['requisitions', 'detail', id]
  const q = useQuery({ queryKey: key, queryFn: () => api.get<RequisitionDetail>(`/requisitions/${id}`) })
  const confirm = useConfirm()
  const toast = useToast()
  const [message, setMessage] = useState('')
  const onDone = (r: RequisitionDetail) => {
    qc.setQueryData(key, r)
    setMessage('')
    return qc.invalidateQueries({ queryKey: ['requisitions', 'list'] })
  }
  const act = useMutation({
    mutationFn: ({ path, body }: { path: string; body?: Record<string, unknown> }) =>
      api.post<RequisitionDetail & { created_purchase_order_id?: string }>(`/requisitions/${id}/${path}`, { version: q.data?.version, ...body }),
    onSuccess: (r, { path }) => {
      const done: Record<string, string> = {
        submit: `${r.requisition_number} submitted: ${humanize(r.status)}.`,
        'request-information': 'Question sent to the requester.',
        cancel: `${r.requisition_number} cancelled.`,
        convert: 'Draft purchase order created. It still needs PO approval.',
      }
      if (done[path]) toast(done[path])
      return onDone(r)
    },
  })
  if (q.isPending) return <Loading />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const r = q.data
  const s = r.status
  const sourceable = canSource && (s === 'approved' || s === 'sourcing')
  // Site supervisors receive no prices (SEC-06): hide the column instead of showing dashes.
  const showPrices = r.estimated_total !== null
  const submitErr = act.error instanceof ApiError && act.error.code === 'requisition_incomplete'
    ? (act.error.details as { questions: string[] }).questions : null

  return (
    <div className="space-y-4">
      <BackLink to="/requisitions">Requisitions</BackLink>
      <PageHeader title={r.requisition_number} subtitle={<span className="flex flex-wrap items-center gap-2"><span data-testid="req-status"><StatusBadge status={s} /></span>{r.project.label}</span>} />
      {r.information_request && s === 'needs_information' && (
        <p role="alert" className="rounded border border-amber-300 bg-amber-50 p-3 text-sm"><strong>Procurement asks:</strong> {r.information_request}</p>
      )}
      {r.status_reason && <p className="rounded border border-slate-200 bg-white p-3 text-sm">{r.status_reason}</p>}
      {r.purchase_order_id && <p className="rounded border border-green-300 bg-green-50 p-3 text-sm">Converted to a draft <Link to={`/purchase-orders/${r.purchase_order_id}`} className="underline">purchase order</Link>. It still needs PO approval before anything is ordered.</p>}

      <Card title="Request">
        <DefinitionList items={[
          ['Requested by', r.requested_by], ['Needed by', formatDate(r.needed_by_date)],
          ['Deliver to', r.delivery_location], ...(r.estimated_total !== null ? [['Estimated value', formatMoney(r.estimated_total)] as [string, string]] : []),
          ['Justification', r.justification],
        ]} />
        <TableScroll label="Requested items" className="mt-3">
        <table className="min-w-full text-left text-sm">
          <thead className="text-slate-600"><tr>{['#', 'Item', 'Qty', ...(showPrices ? ['Est. price'] : []), 'Specs'].map((h) => <th key={h} scope="col" className="py-1 pr-3 font-medium whitespace-nowrap">{h}</th>)}</tr></thead>
          <tbody>{r.lines.map((l) => (
            <tr key={l.id} className="border-t border-slate-100">
              <td className="py-1 pr-3">{l.line_number}</td><td className="min-w-40 py-1 pr-3">{l.description}</td>
              <td className="py-1 pr-3 whitespace-nowrap">{qty(l.quantity)} {l.unit_of_measure}</td>
              {showPrices && <td className="py-1 pr-3 whitespace-nowrap">{l.estimated_unit_price ? formatMoney(l.estimated_unit_price) : '—'}</td>}
              <td className="py-1 pr-3">{Object.values(l.specifications).join('; ') || '—'}</td>
            </tr>
          ))}</tbody>
        </table>
        </TableScroll>
        {(r.completeness.blocking.length > 0 || r.completeness.suggestions.length > 0) && ['draft', 'needs_information'].includes(s) && (
          <div className="mt-3 rounded border border-slate-200 p-3 text-sm">
            {r.completeness.blocking.length > 0 && <><p className="font-medium">Needed before submitting:</p><ul className="ml-5 list-disc">{r.completeness.blocking.map((x) => <li key={x}>{x}</li>)}</ul></>}
            {r.completeness.suggestions.length > 0 && <><p className="mt-1 font-medium">Suggestions:</p><ul className="ml-5 list-disc text-slate-700">{r.completeness.suggestions.map((x) => <li key={x}>{x}</li>)}</ul></>}
            <p className="mt-1 text-xs text-slate-500">These checks are rule-based (no AI).</p>
          </div>
        )}
        <div className="mt-3 flex flex-wrap items-end gap-2">
          {canCreate && ['draft', 'needs_information'].includes(s) && (
            <Button onClick={() => act.mutate({ path: 'submit' })}>Submit for approval</Button>
          )}
          {canReview && ['submitted', 'pending_approval'].includes(s) && (
            <Button variant="secondary" disabled={message.trim().length < 3} onClick={() => act.mutate({ path: 'request-information', body: { message } })}>Ask for more information</Button>
          )}
          {!['converted', 'cancelled', 'rejected'].includes(s) && (canCreate || canReview) && (
            <Button variant="secondary" disabled={message.trim().length < 3} onClick={async () => {
              if (await confirm({ title: `Cancel ${r.requisition_number}?`, body: `The request is closed and no RFQ or purchase order can be created from it. Reason: “${message.trim()}”.`, confirmLabel: 'Cancel request', cancelLabel: 'Keep request', destructive: true }))
                act.mutate({ path: 'cancel', body: { reason: message } })
            }}>Cancel request</Button>
          )}
          {(canReview || canCreate) && !['converted', 'cancelled', 'rejected'].includes(s) && (
            <label className="w-full text-sm sm:w-auto">Message / reason (at least 3 characters)<input className="mt-1 block min-h-11 w-full rounded border border-slate-300 px-2 py-1.5 sm:w-72 md:min-h-0" value={message} onChange={(e) => setMessage(e.target.value)} /></label>
          )}
        </div>
        {submitErr && <ul role="alert" className="mt-2 ml-5 list-disc text-sm text-red-700">{submitErr.map((x) => <li key={x}>{x}</li>)}</ul>}
        {act.isError && !submitErr && <ErrorState error={act.error} />}
      </Card>

      {r.approval_request_id && <ApprovalPanel key={`${r.approval_request_id}-${r.version}`} requestId={r.approval_request_id} onChanged={() => void qc.invalidateQueries({ queryKey: key })} />}
      {sourceable && <RFQSection req={r} onDone={onDone} />}
      {r.rfqs.length > 0 && (
        <Card title="RFQs">
          {r.rfqs.map((x) => (
            <div key={x.id} className="text-sm">
              <p><strong>{x.rfq_number}</strong> <StatusBadge status={x.status} /> {x.sent_at ? `sent ${formatDate(x.sent_at)}` : ''}</p>
              <ul className="ml-5 list-disc">{x.recipients.map((p) => <li key={p.vendor_id}>{p.vendor_name} ({p.contact_email}): {p.status}</li>)}</ul>
              {x.status === 'draft' && canSource && <SendRFQ rfqId={x.id} onDone={onDone} preview={x.message_body} recipients={x.recipients.map((p) => p.vendor_name ?? p.contact_email ?? "vendor")} />}
            </div>
          ))}
        </Card>
      )}
      {sourceable && <QuoteEntry req={r} onDone={onDone} />}
      {r.comparison && <Comparison req={r} canSelect={sourceable} onDone={onDone} convert={() => act.mutate({ path: 'convert' })} converting={act.isPending} />}
    </div>
  )
}

function RFQSection({ req, onDone }: { req: RequisitionDetail; onDone: (r: RequisitionDetail) => void }) {
  const [selected, setSelected] = useState<string[]>([])
  const [note, setNote] = useState('')
  const vendors = useQuery({ queryKey: ['vendors', 'options', 'approved'], queryFn: () => api.get<Page<Vendor>>('/vendors?status=active&approved=true&limit=200') })
  const create = useMutation({
    mutationFn: () => api.post<RequisitionDetail>(`/requisitions/${req.id}/rfqs`, { vendor_ids: selected, message: note.trim() || null }),
    onSuccess: (r) => { setSelected([]); onDone(r) },
  })
  if (req.rfqs.some((r) => r.status === 'draft')) return null
  return (
    <Card title="Request quotations">
      <p className="mb-2 text-sm text-slate-600">Only active, approved vendors can receive RFQs.</p>
      <div className="flex flex-wrap gap-3 text-sm">
        {vendors.data?.items.map((v) => (
          <label key={v.id} className="inline-flex items-center gap-1">
            <input type="checkbox" checked={selected.includes(v.id)} onChange={(e) => setSelected((x) => e.target.checked ? [...x, v.id] : x.filter((y) => y !== v.id))} />
            {v.display_name}{!v.contact_email && <span className="text-xs text-red-700"> (no email)</span>}
          </label>
        ))}
      </div>
      <label className="mt-2 block text-sm">Additional note to suppliers<input className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5" value={note} onChange={(e) => setNote(e.target.value)} /></label>
      <Button className="mt-2" disabled={selected.length === 0 || create.isPending} onClick={() => create.mutate()}>Draft RFQ</Button>
      {create.isError && <ErrorState error={create.error} />}
    </Card>
  )
}

function SendRFQ({ rfqId, onDone, preview, recipients }: { rfqId: string; onDone: (r: RequisitionDetail) => void; preview: string; recipients: string[] }) {
  const confirm = useConfirm()
  const toast = useToast()
  const discard = useMutation({
    mutationFn: () => api.post<RequisitionDetail>(`/rfqs/${rfqId}/cancel`),
    onSuccess: (r) => {
      toast('Draft RFQ discarded.')
      return onDone(r)
    },
  })
  const send = useMutation({
    mutationFn: () => api.post<RequisitionDetail>(`/rfqs/${rfqId}/send`),
    onSuccess: (r) => {
      toast('RFQ sent to the selected vendors.')
      return onDone(r)
    },
  })
  return (
    <div className="mt-2">
      <details className="text-xs"><summary className="cursor-pointer">Preview email</summary><pre className="whitespace-pre-wrap rounded bg-slate-50 p-2">{preview}</pre></details>
      <Button className="mt-2" disabled={send.isPending} onClick={async () => {
        if (await confirm({ title: 'Send this RFQ by email?', body: `To ${recipients.join(', ')}. Sending an RFQ does not commit to buy anything.`, confirmLabel: 'Send RFQ' })) send.mutate()
      }}>Send RFQ</Button>
      <Button variant="secondary" className="mt-2 ml-2" disabled={discard.isPending} onClick={async () => {
        if (await confirm({ title: 'Discard this draft RFQ?', body: 'Nothing has been sent. You can draft a new RFQ afterwards.', confirmLabel: 'Discard draft', destructive: true })) discard.mutate()
      }}>Discard draft</Button>
      {(send.isError || discard.isError) && <ErrorState error={send.error ?? discard.error} />}
    </div>
  )
}

/**
 * Manual quotation entry (PROC-09): one unit price per requested item, for quotes received by
 * phone, email text or paper. Quotes from PDFs use the document route below.
 */
function QuoteEntry({ req, onDone }: { req: RequisitionDetail; onDone: (r: RequisitionDetail) => void }) {
  const toast = useToast()
  const [vendorId, setVendorId] = useState('')
  const [prices, setPrices] = useState<Record<string, string>>({})
  const [days, setDays] = useState('')
  const [terms, setTerms] = useState('')
  const [number, setNumber] = useState('')
  const [validUntil, setValidUntil] = useState('')
  const [sourceDoc, setSourceDoc] = useState('')
  const [shown, setShown] = useState(false)
  // One key per entry: a double click or retry never records the same quote twice.
  const [idempotencyKey, setIdempotencyKey] = useState(() => `quote-${crypto.randomUUID()}`)
  const vendors = useQuery({ queryKey: ['vendors', 'options', 'active'], queryFn: () => api.get<Page<Vendor>>('/vendors?status=active&limit=200') })
  const docs = useQuery({
    queryKey: ['documents', 'list', 'quotations-ready'],
    queryFn: () => api.get<Page<DocumentSummary>>('/documents?document_type=quotation&limit=50'),
  })
  const used = new Set(req.quotations.map((q) => q.source_document_id))
  const linkable = docs.data?.items.filter((d) => !used.has(d.id) && d.processing_status !== 'failed') ?? []
  const single = req.lines.length === 1
  const priced = req.lines.filter((l) => (prices[l.id] ?? '').trim() !== '')
  const badPrice = req.lines.find((l) => (prices[l.id] ?? '').trim() !== '' && !isDecimal((prices[l.id] ?? '').trim(), 4))
  const problem = !vendorId ? 'Choose the vendor.' : priced.length === 0 ? 'Enter a unit price for at least one item.' : badPrice ? `Item ${badPrice.line_number}: the unit price must be a number.` : null
  const add = useMutation({
    mutationFn: () => api.post<RequisitionDetail>(`/requisitions/${req.id}/quotations`, {
      vendor_id: vendorId, quote_number: number.trim() || null, delivery_days: days ? Number(days) : null, payment_terms: terms.trim() || null,
      valid_until: validUntil || null,
      source_document_id: sourceDoc || null,
      lines: priced.map((l) => ({ description: l.description, quantity: l.quantity, unit_of_measure: l.unit_of_measure, unit_price: (prices[l.id] ?? '').trim(), requisition_line_item_id: l.id })),
    }, { 'Idempotency-Key': idempotencyKey }),
    onSuccess: (r) => {
      const vendor = vendors.data?.items.find((v) => v.id === vendorId)?.display_name ?? 'the vendor'
      setVendorId(''); setPrices({}); setDays(''); setTerms(''); setNumber(''); setValidUntil(''); setSourceDoc(''); setShown(false)
      setIdempotencyKey(`quote-${crypto.randomUUID()}`)
      toast(`Quotation from ${vendor} added to the comparison.`)
      onDone(r)
    },
  })
  const input = 'mt-1 block min-h-11 w-full min-w-0 rounded border border-slate-300 px-2 py-1.5 md:min-h-0'
  return (
    <Card title="Add a quotation">
      <p className="mb-2 text-sm text-slate-600">Enter a quote received by phone, email or on paper. Leave an item blank if the vendor did not quote it.</p>
      <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-3 lg:grid-cols-5">
        <label className="col-span-2 min-w-0 sm:col-span-1">Vendor<select aria-label="Quote vendor" className={input} value={vendorId} onChange={(e) => setVendorId(e.target.value)}><option value="">Select…</option>{vendors.data?.items.map((v) => <option key={v.id} value={v.id}>{v.display_name}</option>)}</select></label>
        <label className="min-w-0">Quote #<input className={input} value={number} onChange={(e) => setNumber(e.target.value)} /></label>
        <label className="min-w-0">Lead time (days)<input inputMode="numeric" className={input} value={days} onChange={(e) => setDays(e.target.value.replace(/\D/g, ''))} /></label>
        <label className="min-w-0">Terms<input className={input} value={terms} placeholder="e.g. Net 30" onChange={(e) => setTerms(e.target.value)} /></label>
        <label className="min-w-0">Valid until<input type="date" className={input} value={validUntil} onChange={(e) => setValidUntil(e.target.value)} /></label>
        {linkable.length > 0 && (
          <label className="col-span-2 min-w-0 sm:col-span-3 lg:col-span-5">Keyed in from document (optional; keeps the quote traceable to the file)
            <select className={input} value={sourceDoc} onChange={(e) => setSourceDoc(e.target.value)}>
              <option value="">None (phone, email text or paper)</option>
              {linkable.map((d) => <option key={d.id} value={d.id}>{d.original_filename}{d.processing_status === 'needs_review' ? ' (extraction needs review)' : ''}</option>)}
            </select>
          </label>
        )}
      </div>
      <div className="mt-3 space-y-2 text-sm">
        {req.lines.map((l) => (
          <label key={l.id} className="grid grid-cols-1 items-center gap-1 sm:grid-cols-[1fr_12rem]">
            <span>{single ? `Unit price (${l.unit_of_measure})` : <>Item {l.line_number} unit price ({l.unit_of_measure}) <span className="text-slate-600">· {qty(l.quantity)} × {l.description}</span></>}</span>
            <input inputMode="decimal" className={input} value={prices[l.id] ?? ''} aria-invalid={badPrice?.id === l.id ? true : undefined} onChange={(e) => setPrices((x) => ({ ...x, [l.id]: e.target.value }))} />
          </label>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button disabled={add.isPending} onClick={() => (problem ? setShown(true) : add.mutate())}>Add quote</Button>
        {shown && problem && <span role="alert" className="text-sm text-red-700">{problem}</span>}
      </div>
      {add.isError && <ErrorState error={add.error} />}
      <QuoteFromDocument req={req} onDone={onDone} embedded />
    </Card>
  )
}

/** Turn an uploaded, extracted quotation document into a quotation (traceable to the PDF). */
function QuoteFromDocument({ req, onDone, embedded = false }: { req: RequisitionDetail; onDone: (r: RequisitionDetail) => void; embedded?: boolean }) {
  const [docId, setDocId] = useState('')
  const [vendorId, setVendorId] = useState('')
  const docs = useQuery({
    queryKey: ['documents', 'list', 'quotations-ready'],
    queryFn: () => api.get<Page<DocumentSummary>>('/documents?document_type=quotation&limit=50'),
  })
  const vendors = useQuery({ queryKey: ['vendors', 'options', 'active'], queryFn: () => api.get<Page<Vendor>>('/vendors?status=active&limit=200') })
  const used = new Set(req.quotations.map((q) => q.source_document_id))
  const ready = docs.data?.items.filter((d) => ['extracted', 'completed'].includes(d.processing_status) && !used.has(d.id)) ?? []
  const waiting = docs.data?.items.filter((d) => ['needs_review', 'queued', 'processing'].includes(d.processing_status) && !used.has(d.id)) ?? []
  const toast = useToast()
  const add = useMutation({
    mutationFn: () => api.post<RequisitionDetail>(`/requisitions/${req.id}/quotations/from-document`, { document_id: docId, vendor_id: vendorId || null }),
    onSuccess: (r) => { setDocId(''); setVendorId(''); toast('Quotation added from the document.'); onDone(r) },
  })
  const body = (
    <div className="flex flex-wrap items-end gap-2 text-sm">
      <label className="min-w-0 max-w-full">Quotation document
        <select className="mt-1 block min-h-11 w-full max-w-full rounded border border-slate-300 px-2 py-1.5 md:min-h-0" value={docId} onChange={(e) => setDocId(e.target.value)}>
          <option value="">{ready.length ? 'Select…' : 'None ready (upload under Documents as “Quotation”)'}</option>
          {ready.map((d) => <option key={d.id} value={d.id}>{d.original_filename}</option>)}
        </select>
      </label>
      <label className="min-w-0 max-w-full">Vendor (only if not recognised)
        <select className="mt-1 block min-h-11 w-full max-w-full rounded border border-slate-300 px-2 py-1.5 md:min-h-0" value={vendorId} onChange={(e) => setVendorId(e.target.value)}>
          <option value="">Match by name on the document</option>
          {vendors.data?.items.map((v) => <option key={v.id} value={v.id}>{v.display_name}</option>)}
        </select>
      </label>
      <Button variant="secondary" disabled={!docId || add.isPending} onClick={() => add.mutate()}>Add from document</Button>
      {add.isError && <ErrorState error={add.error} />}
      {waiting.length > 0 && (
        <p className="w-full text-xs text-slate-600" data-testid="quotes-waiting">
          Not ready yet: {waiting.map((d) => d.original_filename).join(', ')}. A quotation whose extraction needs review must first be checked on its
          document page by someone allowed to review documents (AP, finance or an owner), or enter the prices above by hand.
        </p>
      )}
    </div>
  )
  return embedded ? <div className="mt-3 border-t border-slate-100 pt-3">{body}</div> : <Card title="Add a quotation">{body}</Card>
}

function Comparison({ req, canSelect, onDone, convert, converting }: { req: RequisitionDetail; canSelect: boolean; onDone: (r: RequisitionDetail) => void; convert: () => void; converting: boolean }) {
  const c = req.comparison!
  const confirm = useConfirm()
  const toast = useToast()
  const [reason, setReason] = useState('')
  const [reasonHint, setReasonHint] = useState<string | null>(null)
  const select = useMutation({
    mutationFn: (quotationId: string) => api.post<RequisitionDetail>(`/requisitions/${req.id}/select-quotation`, { quotation_id: quotationId, reason: reason.trim() || null }),
    onSuccess: (r) => {
      toast('Quotation selected. Nothing is ordered until a purchase order is approved and sent.')
      return onDone(r)
    },
  })
  const quotes = new Map(req.quotations.map((q) => [q.id, q]))
  return (
    <Card title="Quote comparison (calculated by the system)">
      <TableScroll label="Quote comparison table">
        <table className="min-w-full text-left text-sm">
          <thead className="text-slate-600"><tr>{['Vendor', 'Total for what we need', 'Delivery', 'On time?', 'Terms', 'Valid until', 'Issues', ''].map((h) => <th key={h} scope="col" className="py-1 pr-3 font-medium">{h}</th>)}</tr></thead>
          <tbody>
            {c.evaluations.map((e) => {
              const quote = quotes.get(e.quotation_id)
              const recommended = c.recommended_quotation_id === e.quotation_id
              return (
                <tr key={e.quotation_id} className={`border-t border-slate-100 ${recommended ? 'bg-green-50' : ''}`} data-testid="quote-row">
                  <td className="py-1 pr-3">{e.vendor_name}{recommended && <span className="ml-1 rounded bg-green-200 px-1 text-xs">Recommended</span>}{e.quantity_short && <span className="ml-1 rounded bg-amber-100 px-1 text-xs text-amber-900">Short quantity - not recommended</span>}{quote?.status === 'accepted' && <span className="ml-1 rounded bg-blue-100 px-1 text-xs">Selected</span>}</td>
                  <td className="py-1 pr-3 tabular-nums">{formatMoney(e.comparable_total)}</td>
                  <td className="py-1 pr-3">{e.estimated_delivery ? formatDate(e.estimated_delivery) : '—'}</td>
                  <td className="py-1 pr-3">{e.on_time === null ? '—' : e.on_time ? 'Yes' : 'No'}</td>
                  <td className="py-1 pr-3">{quote?.payment_terms ?? '—'}</td>
                  <td className="py-1 pr-3">{formatDate(quote?.valid_until)}</td>
                  <td className="py-1 pr-3 text-xs">{e.issues.join('; ') || '—'}</td>
                  <td className="py-1">{canSelect && e.eligible && quote?.status !== 'accepted' && (
                    <Button variant={recommended ? 'primary' : 'secondary'} disabled={select.isPending} onClick={async () => {
                      const switching = Boolean(req.selected_quotation_id)
                      const needsReason = switching || !recommended || e.quantity_short
                      if (needsReason && reason.trim().length < 3) {
                        setReasonHint(switching ? 'Changing the selection needs a reason (at least 3 characters).' : 'Selecting a quote other than the recommendation needs a reason (at least 3 characters).')
                        document.getElementById('quote-reason')?.focus()
                        return
                      }
                      setReasonHint(null)
                      const ok = await confirm({
                        title: switching ? `Change the selection to ${e.vendor_name}?` : `Select ${e.vendor_name}'s quotation?`,
                        body: <>{formatMoney(e.comparable_total)} for the requested items{recommended ? ' (the recommended quote)' : ''}{e.quantity_short ? '; this quote covers less than the requested quantity' : ''}. Selecting does not place an order.{needsReason ? ` Reason: “${reason.trim()}”.` : ''}</>,
                        confirmLabel: switching ? `Switch to ${e.vendor_name}` : `Select ${e.vendor_name}`,
                      })
                      if (ok) select.mutate(e.quotation_id)
                    }}>{req.selected_quotation_id ? 'Change selection to this' : 'Select'}</Button>
                  )}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </TableScroll>
      <ul className="mt-3 ml-5 list-disc text-sm text-slate-700" aria-label="Recommendation reasons">{c.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
      {canSelect && (
        <label className="mt-2 block text-sm">Reason (required to select a quote other than the recommendation, or to change the selection)
          <input id="quote-reason" className="mt-1 min-h-11 w-full rounded border border-slate-300 px-2 py-1.5 md:min-h-0" value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={reasonHint && reason.trim().length < 3 ? true : undefined} />
        </label>
      )}
      {reasonHint && reason.trim().length < 3 && <p role="alert" className="mt-1 text-sm text-red-700">{reasonHint}</p>}
      {select.isError && <ErrorState error={select.error} />}
      {canSelect && req.selected_quotation_id && (
        <Button className="mt-3" disabled={converting} onClick={async () => {
          if (await confirm({ title: 'Create a draft purchase order?', body: 'A draft PO is created from the selected quote, keeping links to the request and quotation. It still needs PO approval before anything is ordered.', confirmLabel: 'Create draft purchase order' })) convert()
        }}>Create draft purchase order</Button>
      )}
    </Card>
  )
}
