import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  Award,
  CalendarClock,
  CalendarDays,
  CheckCircle2,
  ClipboardList,
  ClipboardPlus,
  Clock,
  FileInput,
  Handshake,
  Mail,
  MessageSquareText,
  Package,
  Pencil,
  Plus,
  Scale,
  Send,
  ShoppingCart,
  Sparkles,
  Trash2,
  UserRound,
  XCircle,
} from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { Field, Select } from '../../components/forms'
import { CONTROL_CLASS, LABEL_CLASS } from '../../components/formLogic'
import { FilterSelect, ListToolbar, TABLE_CLASS, TBODY_CLASS, TD_CLASS, TH_CLASS, THEAD_CLASS } from '../../components/ResourceListPage'
import { BackLink, Button, ButtonLink, Card, Empty, ErrorState, Loading, PageHeader, StatusBadge, TableScroll } from '../../components/ui'
import { QuoteLineSuggestions, RequisitionCheck } from '../ai/AiPanels'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { ApiError, api } from '../../lib/api/client'
import type { CostCode, DocumentSummary, Material, Page, Project, QuoteEvaluation, RequisitionDetail, RequisitionSummary, Vendor } from '../../lib/api/types'
import { useMe, usePermission } from '../../lib/auth/session'
import { isDecimal } from '../../lib/formatting/decimal'
import { formatDate, formatMoney, humanize, qty } from '../../lib/formatting/format'
import { ApprovalPanel } from '../approvals/ApprovalPanel'
import { Callout, DocumentHeader, type Step, Stepper } from '../purchase-orders/widgets'

const STATUSES = ['draft', 'needs_information', 'pending_approval', 'approved', 'sourcing', 'converted', 'rejected', 'cancelled']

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
        eyebrow="Procurement"
        icon={ClipboardList}
        subtitle="Material requests from site and project teams."
        actions={
          canCreate ? (
            <ButtonLink to="/requisitions/new" icon={Plus}>
              Request materials
            </ButtonLink>
          ) : null
        }
      />
      <ListToolbar summary={q.data ? `${q.data.total} ${q.data.total === 1 ? 'request' : 'requests'}` : null}>
        <FilterSelect label="Status" value={status} onChange={setStatus} options={STATUSES.map((s) => ({ value: s, label: humanize(s) }))} />
      </ListToolbar>
      {q.isPending && <Loading />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && (
        <Empty
          art={status ? 'search' : 'clipboard'}
          title={status ? 'No requests with this status' : 'No requisitions yet'}
          action={canCreate && !status ? <ButtonLink to="/requisitions/new" icon={Plus}>Request materials</ButtonLink> : null}
        >
          {status ? 'Choose another status to see more requests.' : 'Site and project teams request materials here; procurement sources and orders them.'}
        </Empty>
      )}
      {q.data && q.data.items.length > 0 && (
        <ul className="grid gap-3">
          {q.data.items.map((r) => (
            <li
              key={r.id}
              className="group relative flex flex-col gap-3 rounded-xl border border-slate-200 bg-surface p-4 shadow-card transition-[box-shadow,border-color] duration-150 hover:border-brand-300 hover:shadow-raised sm:flex-row sm:items-center sm:gap-4 sm:px-5 dark:hover:border-brand-700"
            >
              <span className="hidden size-10 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-700 sm:flex dark:bg-brand-950 dark:text-brand-300">
                <ClipboardList className="size-5" aria-hidden="true" />
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <Link
                    to={`/requisitions/${r.id}`}
                    className="font-semibold text-slate-900 tabular-nums group-hover:text-brand-700 after:absolute after:inset-0 after:rounded-xl dark:group-hover:text-brand-300"
                  >
                    {r.requisition_number}
                  </Link>
                  <StatusBadge status={r.status} />
                </div>
                <p className="mt-0.5 truncate text-sm font-medium text-slate-700">{r.project.label}</p>
                <p className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
                  <span className="inline-flex items-center gap-1">
                    <UserRound className="size-3.5" aria-hidden="true" />
                    Requested by {r.requested_by ?? '—'}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <CalendarDays className="size-3.5" aria-hidden="true" />
                    needed by {formatDate(r.needed_by_date)}
                  </span>
                </p>
              </div>
              {r.estimated_total !== null && (
                <div className="flex items-baseline justify-between gap-2 border-t border-slate-100 pt-2 sm:block sm:border-0 sm:pt-0 sm:text-right">
                  <p className="text-xs text-slate-500">Estimated</p>
                  <p className="font-semibold text-slate-900 tabular-nums">
                    <span className="sr-only">est. </span>
                    {formatMoney(r.estimated_total)}
                  </p>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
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
  /** Edit only: the stored specifications and line notes, sent back unchanged so an edit
   * does not flatten structured specs (grade, length…) or drop notes this form doesn't show. */
  original_specifications?: Record<string, string>
  notes?: string | null
}

const EMPTY: LineDraft = { material_id: '', description: '', quantity: '', unit_of_measure: '', estimated_unit_price: '', cost_code_id: '', spec: '' }

const specText = (s: Record<string, string>) => Object.values(s).join('; ')

function lineDraftFrom(l: RequisitionDetail['lines'][number]): LineDraft {
  return {
    material_id: l.material_id ?? '',
    description: l.description,
    quantity: l.quantity,
    unit_of_measure: l.unit_of_measure,
    estimated_unit_price: l.estimated_unit_price ?? '',
    cost_code_id: l.cost_code_id ?? '',
    spec: specText(l.specifications),
    original_specifications: l.specifications,
    notes: l.notes,
  }
}

function lineInput(l: LineDraft) {
  const spec = l.spec.trim()
  const keepSpecs = l.original_specifications && spec === specText(l.original_specifications).trim()
  return {
    description: l.description.trim(),
    quantity: l.quantity.trim(),
    unit_of_measure: l.unit_of_measure.trim(),
    material_id: l.material_id || null,
    estimated_unit_price: l.estimated_unit_price.trim() || null,
    cost_code_id: l.cost_code_id || null,
    specifications: keepSpecs ? l.original_specifications : spec ? { details: spec } : null,
    notes: l.notes ?? null,
  }
}

function validateLines(lines: LineDraft[], e: Record<string, string>) {
  lines.forEach((l, i) => {
    if (!l.description.trim()) e[`${i}.description`] = 'Describe the item'
    if (!isDecimal(l.quantity, 4) || Number(l.quantity) <= 0) e[`${i}.quantity`] = 'Enter a positive number'
    if (!l.unit_of_measure.trim()) e[`${i}.unit_of_measure`] = 'Unit is required (e.g. ea, m, t)'
    if (l.estimated_unit_price.trim() && !isDecimal(l.estimated_unit_price, 4)) e[`${i}.estimated_unit_price`] = 'Enter a number'
  })
}

// Per-field validation (UI-13): message under the field, aria-invalid, focus the first problem.
function fieldProps(errors: Record<string, string>, key: string, id: string) {
  return {
    id,
    'aria-invalid': errors[key] ? true : undefined,
    'aria-describedby': errors[key] ? `${id}-error` : undefined,
  }
}

function focusFirstProblem() {
  requestAnimationFrame(() => document.querySelector<HTMLElement>('[data-req-form] [aria-invalid="true"]')?.focus())
}

/** Item list shared by the new-request form and the edit form on the detail page. */
function LineItemsEditor({
  lines,
  setLines,
  errors,
  clearError,
}: {
  lines: LineDraft[]
  setLines: (update: (x: LineDraft[]) => LineDraft[]) => void
  errors: Record<string, string>
  clearError: (key: string) => void
}) {
  const materials = useQuery({ queryKey: ['materials', 'options'], queryFn: () => api.get<Page<Material>>('/materials?active=true&limit=200') })
  const codes = useQuery({ queryKey: ['cost-codes', 'active-options'], queryFn: () => api.get<Page<CostCode>>('/cost-codes?active=true&limit=200') })
  const set = (i: number, p: Partial<LineDraft>) => {
    setLines((x) => x.map((l, j) => (j === i ? { ...l, ...p } : l)))
    for (const k of Object.keys(p)) clearError(`${i}.${k}`)
  }
  const fp = (key: string, id: string) => fieldProps(errors, key, id)
  return (
    <>
      <ol className="space-y-4">
        {lines.map((l, i) => (
          <li key={i} className="rounded-xl border border-slate-200 bg-slate-50/60 p-4 animate-slide-up">
            <div className="mb-3 flex items-center justify-between gap-2">
              <p className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                <Package className="size-4 text-slate-500" aria-hidden="true" /> Item {i + 1}
              </p>
              {lines.length > 1 && (
                <button
                  type="button"
                  onClick={() => setLines((x) => x.filter((_, j) => j !== i))}
                  className="inline-flex min-h-11 items-center gap-1.5 rounded-lg px-3 text-sm font-medium text-slate-600 hover:bg-red-50 hover:text-red-700 md:min-h-9"
                >
                  <Trash2 className="size-4" aria-hidden="true" />
                  Remove item
                </button>
              )}
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Catalogue material (optional)" htmlFor={`req-${i}-material`} className="col-span-2">
                <Select
                  id={`req-${i}-material`}
                  value={l.material_id}
                  onChange={(e) => {
                    const m = materials.data?.items.find((x) => x.id === e.target.value)
                    set(i, m ? { material_id: m.id, description: m.name, unit_of_measure: m.default_unit } : { material_id: '' })
                  }}
                >
                  <option value="">—</option>
                  {materials.data?.items.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.sku_or_code} · {m.name}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Description" htmlFor={`req-${i}-description`} required error={errors[`${i}.description`]} className="col-span-2">
                <input
                  {...fp(`${i}.description`, `req-${i}-description`)}
                  aria-required="true"
                  aria-label={`Item ${i + 1} description`}
                  className={CONTROL_CLASS}
                  value={l.description}
                  onChange={(e) => set(i, { description: e.target.value })}
                />
              </Field>
              <Field label="Quantity" htmlFor={`req-${i}-quantity`} required error={errors[`${i}.quantity`]}>
                <input
                  {...fp(`${i}.quantity`, `req-${i}-quantity`)}
                  aria-required="true"
                  aria-label={`Item ${i + 1} quantity`}
                  inputMode="decimal"
                  className={`${CONTROL_CLASS} tabular-nums`}
                  value={l.quantity}
                  onChange={(e) => set(i, { quantity: e.target.value })}
                />
              </Field>
              <Field label="Unit" htmlFor={`req-${i}-unit`} required error={errors[`${i}.unit_of_measure`]}>
                <input
                  {...fp(`${i}.unit_of_measure`, `req-${i}-unit`)}
                  aria-required="true"
                  aria-label={`Item ${i + 1} unit`}
                  className={CONTROL_CLASS}
                  placeholder="ea, m, t"
                  value={l.unit_of_measure}
                  onChange={(e) => set(i, { unit_of_measure: e.target.value })}
                />
              </Field>
              <Field label="Est. unit price" htmlFor={`req-${i}-price`} error={errors[`${i}.estimated_unit_price`]}>
                <input
                  {...fp(`${i}.estimated_unit_price`, `req-${i}-price`)}
                  inputMode="decimal"
                  className={`${CONTROL_CLASS} tabular-nums`}
                  placeholder="Optional"
                  value={l.estimated_unit_price}
                  onChange={(e) => set(i, { estimated_unit_price: e.target.value })}
                />
              </Field>
              <Field label="Cost code" htmlFor={`req-${i}-code`}>
                <Select id={`req-${i}-code`} value={l.cost_code_id} onChange={(e) => set(i, { cost_code_id: e.target.value })}>
                  <option value="">—</option>
                  {codes.data?.items.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.code}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Specifications (grade, size, length)" htmlFor={`req-${i}-spec`} className="col-span-2">
                <input id={`req-${i}-spec`} className={CONTROL_CLASS} value={l.spec} onChange={(e) => set(i, { spec: e.target.value })} />
              </Field>
            </div>
          </li>
        ))}
      </ol>
      <button
        type="button"
        onClick={() => setLines((x) => [...x, { ...EMPTY }])}
        className="mt-4 flex min-h-12 w-full items-center justify-center gap-2 rounded-xl border-2 border-dashed border-slate-300 text-sm font-medium text-slate-700 transition-colors hover:border-brand-400 hover:bg-brand-50/50 hover:text-brand-700 dark:hover:border-brand-600 dark:hover:bg-brand-950/40 dark:hover:text-brand-300"
      >
        <Plus className="size-4" aria-hidden="true" /> Add item
      </button>
    </>
  )
}

function StepNumber({ n }: { n: number }) {
  return (
    <span aria-hidden="true" className="flex size-7 shrink-0 items-center justify-center rounded-full bg-brand-600 text-xs font-semibold text-white">
      {n}
    </span>
  )
}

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
  const create = useMutation({
    mutationFn: () =>
      api.post<RequisitionDetail>('/requisitions', {
        project_id: projectId,
        needed_by_date: neededBy || null,
        delivery_location: location.trim() || null,
        justification: justification.trim() || null,
        lines: lines.map(lineInput),
      }),
    onSuccess: (r) => {
      toast(`Request ${r.requisition_number} saved as a draft.`)
      navigate(`/requisitions/${r.id}`)
    },
  })
  const clear = (key: string) =>
    setErrors((x) => {
      if (!(key in x)) return x
      const next = { ...x }
      delete next[key]
      return next
    })
  function save() {
    const e: Record<string, string> = {}
    if (!projectId) e.project = 'Choose a project'
    validateLines(lines, e)
    setErrors(e)
    if (Object.keys(e).length === 0) {
      create.mutate()
      return
    }
    focusFirstProblem()
  }

  const card = 'rounded-xl border border-slate-200 bg-surface p-4 shadow-card sm:p-5'
  const problems = Object.keys(errors).length

  return (
    <section className="mx-auto max-w-2xl" data-req-form>
      <BackLink to="/requisitions">Requisitions</BackLink>
      <PageHeader title="Request materials" icon={ClipboardPlus} eyebrow="New request" subtitle="Saved as a draft; you can submit it from the next screen." />
      <div className="space-y-5">
        <section className={card} aria-labelledby="req-where">
          <div className="mb-4 flex items-center gap-3">
            <StepNumber n={1} />
            <div>
              <h2 id="req-where" className="text-base font-semibold text-slate-900">
                Where and when
              </h2>
              <p className="text-xs text-slate-500">Fields marked * are required.</p>
            </div>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Project" htmlFor="req-project" required error={errors.project} className="sm:col-span-2">
              <Select
                {...fieldProps(errors, 'project', 'req-project')}
                aria-required="true"
                value={projectId}
                onChange={(e) => {
                  setProjectId(e.target.value)
                  clear('project')
                }}
              >
                <option value="">Select…</option>
                {projects.data?.items.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.project_code} · {p.name}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Needed by" htmlFor="req-needed-by">
              <input id="req-needed-by" type="date" className={CONTROL_CLASS} value={neededBy} onChange={(e) => setNeededBy(e.target.value)} />
            </Field>
            <Field label="Deliver to (gate, floor, laydown area)" htmlFor="req-location">
              <input id="req-location" className={CONTROL_CLASS} value={location} placeholder="e.g. Gate 2 laydown yard" onChange={(e) => setLocation(e.target.value)} />
            </Field>
            <Field label="Why is it needed?" htmlFor="req-justification" className="sm:col-span-2">
              <textarea id="req-justification" rows={2} className={`${CONTROL_CLASS} resize-y`} value={justification} onChange={(e) => setJustification(e.target.value)} />
            </Field>
          </div>
        </section>

        <section className={card} aria-labelledby="req-items">
          <div className="mb-4 flex items-center gap-3">
            <StepNumber n={2} />
            <div>
              <h2 id="req-items" className="text-base font-semibold text-slate-900">
                Items
              </h2>
              <p className="text-xs text-slate-500">Pick a catalogue material to fill the description and unit, or type your own.</p>
            </div>
          </div>
          <LineItemsEditor lines={lines} setLines={setLines} errors={errors} clearError={clear} />
        </section>

        {problems > 0 && (
          <p role="alert" className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">
            <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            Some fields need attention: {problems} problem(s), marked in red above.
          </p>
        )}
        {create.isError && <ErrorState error={create.error} />}
      </div>
      {/* Sticky on phones so the main action is always within thumb reach. */}
      <div className="sticky bottom-0 z-10 -mx-4 mt-5 border-t border-slate-200 bg-surface/95 px-4 py-3 backdrop-blur-md sm:static sm:mx-0 sm:border-0 sm:bg-transparent sm:p-0 sm:backdrop-blur-none">
        <div className="flex items-center gap-3">
          <p className="hidden text-sm text-slate-600 sm:block">
            {lines.length} {lines.length === 1 ? 'item' : 'items'} · saved as a draft
          </p>
          <Button className="w-full py-3 text-base sm:ml-auto sm:w-auto sm:text-sm" icon={ClipboardPlus} loading={create.isPending} onClick={save}>
            {create.isPending ? 'Saving…' : 'Save request'}
          </Button>
        </div>
      </div>
    </section>
  )
}

/** Request → approval → RFQ → quotes → selection → purchase order, from status and records. */
function requisitionSteps(r: RequisitionDetail): Step[] {
  const labels = ['Request', 'Approval', 'RFQ', 'Quotes', 'Selection', 'Purchase order']
  const rfqSent = r.rfqs.some((x) => x.sent_at !== null)
  let idx: number
  if (r.status === 'converted') idx = 6
  else if (r.selected_quotation_id) idx = 5
  else if (r.quotations.length > 0) idx = 4
  else if (rfqSent) idx = 3
  else if (['approved', 'sourcing'].includes(r.status)) idx = 2
  else if (['submitted', 'pending_approval', 'rejected'].includes(r.status)) idx = 1
  else if (r.status === 'cancelled') idx = r.approval_request_id ? 1 : 0
  else idx = 0
  const stopped = r.status === 'rejected' || r.status === 'cancelled'
  const details: (string | null)[] = [
    r.status === 'needs_information' ? 'Information requested' : formatDate(r.created_at),
    null,
    rfqSent ? `${r.rfqs.length} sent` : null,
    r.quotations.length > 0 ? `${r.quotations.length} received` : null,
    r.selected_quotation_id ? 'Quote chosen' : null,
    r.status === 'converted' ? 'Draft PO created' : null,
  ]
  return labels.map((label, i) => ({
    label: stopped && i === idx ? humanize(r.status) : label,
    state: i < idx ? 'done' : i === idx ? (stopped ? 'blocked' : 'current') : 'upcoming',
    detail: details[i],
  }))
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
  const me = useMe().data
  const [message, setMessage] = useState('')
  const [editing, setEditing] = useState(false)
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
  if (q.isError)
    return (
      <div className="space-y-3">
        <BackLink to="/requisitions">Requisitions</BackLink>
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      </div>
    )
  const r = q.data
  const s = r.status
  const sourceable = canSource && (s === 'approved' || s === 'sourcing')
  // Site supervisors receive no prices (SEC-06): hide the column instead of showing dashes.
  const showPrices = r.estimated_total !== null
  const submitErr = act.error instanceof ApiError && act.error.code === 'requisition_incomplete' ? (act.error.details as { questions: string[] }).questions : null
  const open = !['converted', 'cancelled', 'rejected'].includes(s)
  const canSubmit = canCreate && ['draft', 'needs_information'].includes(s)
  const canAsk = canReview && ['submitted', 'pending_approval'].includes(s)
  const canCancel = open && (canCreate || canReview)
  // Mirrors the server: requisitions:create, an editable status, and the requester or procurement.
  const canEdit = canCreate && ['draft', 'needs_information'].includes(s) && (me?.user.id === r.requested_by_user_id || canReview)

  return (
    <div className="space-y-6">
      <BackLink to="/requisitions">Requisitions</BackLink>
      <DocumentHeader
        icon={ClipboardList}
        eyebrow="Requisition"
        title={r.requisition_number}
        status={
          <span data-testid="req-status">
            <StatusBadge status={s} />
          </span>
        }
        subtitle={
          <>
            <span className="font-medium text-slate-900">{r.project.label}</span>
            {r.requested_by && <> · requested by {r.requested_by}</>}
          </>
        }
        amount={showPrices ? { label: 'Estimated value', value: formatMoney(r.estimated_total) } : null}
        facts={[
          ['Needed by', formatDate(r.needed_by_date)],
          ['Deliver to', r.delivery_location ?? '—'],
          ['Items', String(r.lines.length)],
          ['RFQs', String(r.rfqs.length)],
          ['Quotes', String(r.quotations.length)],
          ['Created', formatDate(r.created_at)],
        ]}
        footer={<Stepper steps={requisitionSteps(r)} label="Requisition progress" />}
      />

      {r.information_request && s === 'needs_information' && (
        <Callout tone="warning" icon={MessageSquareText} role="alert" title="Procurement asks:">
          {r.information_request}
        </Callout>
      )}
      {r.status_reason && (
        <Callout tone={['rejected', 'cancelled'].includes(s) ? 'danger' : 'info'} icon={MessageSquareText}>
          {r.status_reason}
        </Callout>
      )}
      {r.purchase_order_id && (
        <Callout tone="success" icon={CheckCircle2} title="Converted">
          Converted to a draft{' '}
          <Link to={`/purchase-orders/${r.purchase_order_id}`} className="font-semibold underline underline-offset-2">
            purchase order
          </Link>
          . It still needs PO approval before anything is ordered.
        </Callout>
      )}

      {r.comparison && <Comparison req={r} canSelect={sourceable} onDone={onDone} convert={() => act.mutate({ path: 'convert' })} converting={act.isPending} />}

      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 space-y-6 lg:col-start-2 lg:row-start-1">
          {(canSubmit || canAsk || canCancel) && (
            <Card title="Actions" icon={Send} description={canSubmit ? 'Submit the request so it can be approved and sourced.' : 'A message or reason is needed to ask a question or cancel.'}>
              <div className="space-y-3">
                {canSubmit && (
                  <Button icon={Send} className="w-full" onClick={() => act.mutate({ path: 'submit' })} loading={act.isPending && act.variables?.path === 'submit'}>
                    Submit for approval
                  </Button>
                )}
                <div>
                  <label htmlFor="req-message" className={`${LABEL_CLASS} mb-1.5`}>
                    Message / reason (at least 3 characters)
                  </label>
                  <textarea id="req-message" rows={2} className={`${CONTROL_CLASS} resize-y`} value={message} onChange={(e) => setMessage(e.target.value)} />
                </div>
                <div className="flex flex-wrap gap-2 [&>*]:flex-1">
                  {canAsk && (
                    <Button variant="secondary" icon={MessageSquareText} disabled={message.trim().length < 3} onClick={() => act.mutate({ path: 'request-information', body: { message } })}>
                      Ask for more information
                    </Button>
                  )}
                  {canCancel && (
                    <Button
                      variant="secondary"
                      icon={XCircle}
                      disabled={message.trim().length < 3}
                      onClick={async () => {
                        if (await confirm({ title: `Cancel ${r.requisition_number}?`, body: `The request is closed and no RFQ or purchase order can be created from it. Reason: “${message.trim()}”.`, confirmLabel: 'Cancel request', cancelLabel: 'Keep request', destructive: true }))
                          act.mutate({ path: 'cancel', body: { reason: message } })
                      }}
                    >
                      Cancel request
                    </Button>
                  )}
                </div>
              </div>
              {submitErr && (
                <ul role="alert" className="mt-3 ml-5 list-disc text-sm text-red-700">
                  {submitErr.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
              )}
              {act.isError && !submitErr && (
                <div className="mt-3">
                  <ErrorState error={act.error} />
                </div>
              )}
            </Card>
          )}
          {r.questions.length > 0 && <QuestionHistory questions={r.questions} />}
          {r.approval_request_id && <ApprovalPanel key={`${r.approval_request_id}-${r.version}`} requestId={r.approval_request_id} onChanged={() => void qc.invalidateQueries({ queryKey: key })} />}
        </div>

        <div className="min-w-0 space-y-6 lg:col-start-1 lg:row-span-2 lg:row-start-1">
          {editing && canEdit ? (
            <EditRequisition
              key={r.version}
              req={r}
              onCancel={() => {
                setEditing(false)
                void q.refetch()
              }}
              onSaved={(updated) => {
                setEditing(false)
                void onDone(updated)
              }}
            />
          ) : (
          <Card
            title="Requested items"
            icon={Package}
            actions={
              canEdit ? (
                <Button variant="secondary" size="sm" icon={Pencil} onClick={() => setEditing(true)}>
                  Edit request
                </Button>
              ) : null
            }
          >
            <div className="-mx-5 border-y border-slate-200">
              <TableScroll label="Requested items">
                <table className={TABLE_CLASS}>
                  <thead className={THEAD_CLASS}>
                    <tr>
                      <th scope="col" className={`${TH_CLASS} w-10`}>#</th>
                      <th scope="col" className={TH_CLASS}>Item</th>
                      <th scope="col" className={`${TH_CLASS} text-right`}>Qty</th>
                      {showPrices && <th scope="col" className={`${TH_CLASS} text-right`}>Est. price</th>}
                      <th scope="col" className={TH_CLASS}>Specs</th>
                    </tr>
                  </thead>
                  <tbody className={TBODY_CLASS}>
                    {r.lines.map((l) => (
                      <tr key={l.id}>
                        <td className={`${TD_CLASS} text-slate-500 tabular-nums`}>{l.line_number}</td>
                        <td className={`${TD_CLASS} min-w-40 font-medium text-slate-900`}>{l.description}</td>
                        <td className={`${TD_CLASS} text-right whitespace-nowrap tabular-nums`}>
                          {qty(l.quantity)} <span className="text-slate-500">{l.unit_of_measure}</span>
                        </td>
                        {showPrices && <td className={`${TD_CLASS} text-right whitespace-nowrap tabular-nums`}>{l.estimated_unit_price ? formatMoney(l.estimated_unit_price) : '—'}</td>}
                        <td className={`${TD_CLASS} text-slate-600`}>{Object.values(l.specifications).join('; ') || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableScroll>
            </div>
            {(r.completeness.blocking.length > 0 || r.completeness.suggestions.length > 0) && ['draft', 'needs_information'].includes(s) && (
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                {r.completeness.blocking.length > 0 && (
                  <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
                    <p className="flex items-center gap-1.5 font-semibold">
                      <AlertTriangle className="size-4" aria-hidden="true" /> Needed before submitting:
                    </p>
                    <ul className="mt-1 ml-5 list-disc">
                      {r.completeness.blocking.map((x) => (
                        <li key={x}>{x}</li>
                      ))}
                    </ul>
                    {canEdit && <p className="mt-2 text-xs">Use <strong>Edit request</strong> to fill these in.</p>}
                  </div>
                )}
                {r.completeness.suggestions.length > 0 && (
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
                    <p className="font-semibold text-slate-900">Suggestions:</p>
                    <ul className="mt-1 ml-5 list-disc">
                      {r.completeness.suggestions.map((x) => (
                        <li key={x}>{x}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <p className="text-xs text-slate-500 sm:col-span-2">These checks are rule-based (no AI).</p>
              </div>
            )}
            {['draft', 'needs_information'].includes(s) && canEdit && <RequisitionCheck reqId={r.id} />}
            {r.justification && (
              <div className="mt-4 rounded-lg bg-slate-50 p-3 text-sm">
                <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">Justification</p>
                <p className="mt-1 text-slate-800">{r.justification}</p>
              </div>
            )}
            {r.notes && (
              <div className="mt-4 rounded-lg bg-slate-50 p-3 text-sm">
                <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">Notes</p>
                <p className="mt-1 whitespace-pre-line text-slate-800">{r.notes}</p>
              </div>
            )}
          </Card>
          )}
          {sourceable && <QuoteEntry req={r} onDone={onDone} />}
        </div>

        <div className="min-w-0 space-y-6 lg:col-start-2 lg:row-start-2">
          {sourceable && <RFQSection req={r} onDone={onDone} />}
          {r.rfqs.length > 0 && (
            <Card title="RFQs" icon={Mail}>
              <ul className="space-y-4">
                {r.rfqs.map((x) => (
                  <li key={x.id} className="text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <strong className="text-slate-900 tabular-nums">{x.rfq_number}</strong>
                      <StatusBadge status={x.status} />
                      {x.sent_at && <span className="text-xs text-slate-500">sent {formatDate(x.sent_at)}</span>}
                    </div>
                    <ul className="mt-2 space-y-1.5">
                      {x.recipients.map((p) => (
                        <li key={p.vendor_id} className="flex items-center justify-between gap-2 rounded-lg bg-slate-50 px-2.5 py-1.5">
                          <span className="min-w-0">
                            <span className="block truncate font-medium text-slate-800">{p.vendor_name}</span>
                            <span className="block truncate text-xs text-slate-500">{p.contact_email}</span>
                          </span>
                          <span className="shrink-0 text-xs font-medium text-slate-600">{humanize(p.status)}</span>
                        </li>
                      ))}
                    </ul>
                    {x.status === 'draft' && canSource && <SendRFQ rfqId={x.id} onDone={onDone} preview={x.message_body} recipients={x.recipients.map((p) => p.vendor_name ?? p.contact_email ?? 'vendor')} />}
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      </div>
    </div>
  )
}

/** Edit a draft / needs-information request (PATCH /requisitions/{id}). Line items are
 * editable only for roles that see prices: the server replaces all lines on save, and a role
 * that never receives estimated prices would otherwise erase them (SEC-06, TRIAGE F2→F5). */
function EditRequisition({ req, onSaved, onCancel }: { req: RequisitionDetail; onSaved: (r: RequisitionDetail) => void; onCancel: () => void }) {
  const toast = useToast()
  const canEditLines = req.estimated_total !== null
  const [neededBy, setNeededBy] = useState(req.needed_by_date ?? '')
  const [location, setLocation] = useState(req.delivery_location ?? '')
  const [justification, setJustification] = useState(req.justification ?? '')
  const [notes, setNotes] = useState(req.notes ?? '')
  const [initialLines] = useState(() => req.lines.map(lineDraftFrom))
  const [lines, setLines] = useState<LineDraft[]>(initialLines)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const clear = (key: string) =>
    setErrors((x) => {
      if (!(key in x)) return x
      const next = { ...x }
      delete next[key]
      return next
    })
  const save = useMutation({
    mutationFn: () => {
      const linesChanged = JSON.stringify(lines.map(lineInput)) !== JSON.stringify(initialLines.map(lineInput))
      return api.patch<RequisitionDetail>(`/requisitions/${req.id}`, {
        version: req.version,
        needed_by_date: neededBy || null,
        delivery_location: location.trim() || null,
        justification: justification.trim() || null,
        notes: notes.trim() || null,
        ...(canEditLines && linesChanged ? { lines: lines.map(lineInput) } : {}),
      })
    },
    onSuccess: (r) => {
      toast(`${r.requisition_number} updated.`)
      onSaved(r)
    },
  })
  const conflict = save.error instanceof ApiError && save.error.code === 'conflict'

  function submit() {
    const e: Record<string, string> = {}
    if (canEditLines) validateLines(lines, e)
    setErrors(e)
    if (Object.keys(e).length === 0) save.mutate()
    else focusFirstProblem()
  }

  return (
    <Card title="Edit request" icon={Pencil} description="Changes are saved to the draft and recorded in the audit history. Submit when the checklist is clear.">
      <div className="space-y-5" data-req-form>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Needed by" htmlFor="edit-needed-by">
            <input id="edit-needed-by" type="date" className={CONTROL_CLASS} value={neededBy} onChange={(e) => setNeededBy(e.target.value)} />
          </Field>
          <Field label="Deliver to (gate, floor, laydown area)" htmlFor="edit-location">
            <input id="edit-location" className={CONTROL_CLASS} value={location} placeholder="e.g. Gate 2 laydown yard" onChange={(e) => setLocation(e.target.value)} />
          </Field>
          <Field label="Why is it needed?" htmlFor="edit-justification" className="sm:col-span-2">
            <textarea id="edit-justification" rows={2} className={`${CONTROL_CLASS} resize-y`} value={justification} onChange={(e) => setJustification(e.target.value)} />
          </Field>
          <Field label="Notes" htmlFor="edit-notes" className="sm:col-span-2">
            <textarea id="edit-notes" rows={2} className={`${CONTROL_CLASS} resize-y`} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
        </div>
        {canEditLines ? (
          <div>
            <h3 className="mb-3 text-sm font-semibold text-slate-900">Items</h3>
            <LineItemsEditor lines={lines} setLines={setLines} errors={errors} clearError={clear} />
          </div>
        ) : (
          <p className="rounded-lg bg-slate-50 p-3 text-sm text-slate-600">
            Items can't be changed from your role because their estimated prices are hidden from you. Ask procurement to change items, or cancel this request and create a new one.
          </p>
        )}
        {Object.keys(errors).length > 0 && (
          <p role="alert" className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">
            <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            Some fields need attention: {Object.keys(errors).length} problem(s), marked in red above.
          </p>
        )}
        {conflict ? (
          <p role="alert" className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
            Someone else changed this request while you were editing. Cancel to load the latest version, then make your changes again.
          </p>
        ) : (
          save.isError && <ErrorState error={save.error} />
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="secondary" onClick={onCancel} disabled={save.isPending}>
            Cancel
          </Button>
          <Button icon={CheckCircle2} loading={save.isPending} onClick={submit}>
            {save.isPending ? 'Saving…' : 'Save changes'}
          </Button>
        </div>
      </div>
    </Card>
  )
}

const FIELD_LABELS: Record<string, string> = {
  needed_by_date: 'needed-by date',
  delivery_location: 'delivery location',
  justification: 'justification',
  notes: 'notes',
  lines: 'items',
}

/** Questions procurement asked and how each was answered, so approvers see why the request came back. */
function QuestionHistory({ questions }: { questions: RequisitionDetail['questions'] }) {
  return (
    <Card title="Questions" icon={MessageSquareText} description="Asked by procurement before approval. Answers are made by editing the request.">
      <ol className="space-y-4" aria-label="Question history">
        {questions.map((x, i) => {
          const changed = x.changed_fields.map((f) => FIELD_LABELS[f] ?? humanize(f))
          return (
            <li key={`${x.asked_at}-${i}`} className="text-sm" data-testid="question-entry">
              <p className="font-medium text-slate-900">“{x.question}”</p>
              <p className="mt-0.5 text-xs text-slate-500">
                {x.asked_by ?? 'Procurement'} · {formatDate(x.asked_at)}
              </p>
              <p className="mt-2 flex items-start gap-1.5 text-slate-700">
                {x.closed_at ? (
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-green-600 dark:text-green-400" aria-hidden="true" />
                ) : (
                  <Clock className="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden="true" />
                )}
                <span>
                  {x.closed_at
                    ? `${x.outcome === 'cancelled' ? 'Cancelled' : 'Resubmitted'} by ${x.closed_by ?? 'unknown'} on ${formatDate(x.closed_at)}`
                    : 'Waiting for the requester'}
                  {changed.length > 0 ? `; changed ${changed.join(', ')}.` : x.closed_at && x.outcome === 'resubmitted' ? '; resubmitted without changes.' : '.'}
                </span>
              </p>
            </li>
          )
        })}
      </ol>
    </Card>
  )
}

function RFQSection({ req, onDone }: { req: RequisitionDetail; onDone: (r: RequisitionDetail) => void }) {
  const [selected, setSelected] = useState<string[]>([])
  const [note, setNote] = useState('')
  const vendors = useQuery({ queryKey: ['vendors', 'options', 'approved'], queryFn: () => api.get<Page<Vendor>>('/vendors?status=active&approved=true&limit=200') })
  const create = useMutation({
    mutationFn: () => api.post<RequisitionDetail>(`/requisitions/${req.id}/rfqs`, { vendor_ids: selected, message: note.trim() || null }),
    onSuccess: (r) => {
      setSelected([])
      onDone(r)
    },
  })
  if (req.rfqs.some((r) => r.status === 'draft')) return null
  return (
    <Card title="Request quotations" icon={Mail} description="Only active, approved vendors can receive RFQs.">
      {vendors.isPending && <Loading label="Loading vendors…" />}
      <fieldset>
        <legend className="sr-only">Vendors to invite</legend>
        <div className="grid gap-2">
          {vendors.data?.items.map((v) => (
            <label
              key={v.id}
              className="flex min-h-11 cursor-pointer items-center gap-3 rounded-lg border border-slate-200 px-3 py-2 text-sm transition-colors hover:bg-slate-50 has-[:checked]:border-brand-400 has-[:checked]:bg-brand-50/60 dark:has-[:checked]:border-brand-600 dark:has-[:checked]:bg-brand-950/40"
            >
              <input
                type="checkbox"
                className="size-4 shrink-0 accent-brand-600"
                checked={selected.includes(v.id)}
                onChange={(e) => setSelected((x) => (e.target.checked ? [...x, v.id] : x.filter((y) => y !== v.id)))}
              />
              <span className="min-w-0 flex-1">
                <span className="block font-medium text-slate-900">{v.display_name}</span>
                {v.contact_email ? <span className="block truncate text-xs text-slate-500">{v.contact_email}</span> : <span className="block text-xs text-red-700"> (no email)</span>}
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      <Field label="Additional note to suppliers" htmlFor="rfq-note" className="mt-4">
        <input id="rfq-note" className={CONTROL_CLASS} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
      <Button className="mt-3 w-full" icon={Mail} disabled={selected.length === 0 || create.isPending} loading={create.isPending} onClick={() => create.mutate()}>
        Draft RFQ
      </Button>
      {selected.length > 0 && <p className="mt-2 text-center text-xs text-slate-500">{selected.length} selected · nothing is sent until you confirm</p>}
      {create.isError && (
        <div className="mt-3">
          <ErrorState error={create.error} />
        </div>
      )}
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
    <div className="mt-3">
      <details className="group rounded-lg border border-slate-200 text-xs">
        <summary className="flex min-h-10 cursor-pointer items-center px-3 font-medium text-slate-700">Preview email</summary>
        <pre className="max-h-64 overflow-auto border-t border-slate-200 bg-slate-50 p-3 font-sans whitespace-pre-wrap text-slate-700">{preview}</pre>
      </details>
      <div className="mt-2 flex flex-wrap gap-2 [&>*]:flex-1">
        <Button
          icon={Send}
          disabled={send.isPending}
          onClick={async () => {
            if (await confirm({ title: 'Send this RFQ by email?', body: `To ${recipients.join(', ')}. Sending an RFQ does not commit to buy anything.`, confirmLabel: 'Send RFQ' })) send.mutate()
          }}
        >
          Send RFQ
        </Button>
        <Button
          variant="secondary"
          disabled={discard.isPending}
          onClick={async () => {
            if (await confirm({ title: 'Discard this draft RFQ?', body: 'Nothing has been sent. You can draft a new RFQ afterwards.', confirmLabel: 'Discard draft', destructive: true })) discard.mutate()
          }}
        >
          Discard draft
        </Button>
      </div>
      {(send.isError || discard.isError) && (
        <div className="mt-2">
          <ErrorState error={send.error ?? discard.error} />
        </div>
      )}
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
    mutationFn: () =>
      api.post<RequisitionDetail>(
        `/requisitions/${req.id}/quotations`,
        {
          vendor_id: vendorId,
          quote_number: number.trim() || null,
          delivery_days: days ? Number(days) : null,
          payment_terms: terms.trim() || null,
          valid_until: validUntil || null,
          source_document_id: sourceDoc || null,
          lines: priced.map((l) => ({ description: l.description, quantity: l.quantity, unit_of_measure: l.unit_of_measure, unit_price: (prices[l.id] ?? '').trim(), requisition_line_item_id: l.id })),
        },
        { 'Idempotency-Key': idempotencyKey },
      ),
    onSuccess: (r) => {
      const vendor = vendors.data?.items.find((v) => v.id === vendorId)?.display_name ?? 'the vendor'
      setVendorId('')
      setPrices({})
      setDays('')
      setTerms('')
      setNumber('')
      setValidUntil('')
      setSourceDoc('')
      setShown(false)
      setIdempotencyKey(`quote-${crypto.randomUUID()}`)
      toast(`Quotation from ${vendor} added to the comparison.`)
      onDone(r)
    },
  })
  return (
    <Card title="Add a quotation" icon={FileInput} description="Enter a quote received by phone, email or on paper. Leave an item blank if the vendor did not quote it.">
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
        <Field label="Vendor" htmlFor="quote-vendor" className="col-span-2 sm:col-span-3">
          <Select id="quote-vendor" aria-label="Quote vendor" value={vendorId} onChange={(e) => setVendorId(e.target.value)}>
            <option value="">Select…</option>
            {vendors.data?.items.map((v) => (
              <option key={v.id} value={v.id}>
                {v.display_name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Quote #" htmlFor="quote-number">
          <input id="quote-number" className={CONTROL_CLASS} value={number} onChange={(e) => setNumber(e.target.value)} />
        </Field>
        <Field label="Lead time (days)" htmlFor="quote-days">
          <input id="quote-days" inputMode="numeric" className={`${CONTROL_CLASS} tabular-nums`} value={days} onChange={(e) => setDays(e.target.value.replace(/\D/g, ''))} />
        </Field>
        <Field label="Terms" htmlFor="quote-terms">
          <input id="quote-terms" className={CONTROL_CLASS} value={terms} placeholder="e.g. Net 30" onChange={(e) => setTerms(e.target.value)} />
        </Field>
        <Field label="Valid until" htmlFor="quote-valid">
          <input id="quote-valid" type="date" className={CONTROL_CLASS} value={validUntil} onChange={(e) => setValidUntil(e.target.value)} />
        </Field>
        {linkable.length > 0 && (
          <Field label="Keyed in from document (optional; keeps the quote traceable to the file)" htmlFor="quote-doc" className="col-span-2 sm:col-span-3">
            <Select id="quote-doc" value={sourceDoc} onChange={(e) => setSourceDoc(e.target.value)}>
              <option value="">None (phone, email text or paper)</option>
              {linkable.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.original_filename}
                  {d.processing_status === 'needs_review' ? ' (extraction needs review)' : ''}
                </option>
              ))}
            </Select>
          </Field>
        )}
      </div>
      <div className="mt-5 rounded-xl border border-slate-200">
        <p className="border-b border-slate-200 bg-slate-50/80 px-4 py-2 text-xs font-semibold tracking-wide text-slate-500 uppercase">Unit prices</p>
        <div className="divide-y divide-slate-100">
          {req.lines.map((l) => (
            <label key={l.id} className="grid grid-cols-1 items-center gap-2 px-4 py-3 text-sm sm:grid-cols-[minmax(0,1fr)_10rem]">
              <span className="min-w-0">
                {single ? (
                  `Unit price (${l.unit_of_measure})`
                ) : (
                  <>
                    Item {l.line_number} unit price ({l.unit_of_measure}) <span className="text-slate-600">· {qty(l.quantity)} × {l.description}</span>
                  </>
                )}
                {single && (
                  <span className="block text-xs text-slate-500">
                    {qty(l.quantity)} × {l.description}
                  </span>
                )}
              </span>
              <span className="relative">
                <span className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" aria-hidden="true">
                  $
                </span>
                <input
                  inputMode="decimal"
                  className={`${CONTROL_CLASS} pl-7 text-right tabular-nums`}
                  value={prices[l.id] ?? ''}
                  aria-invalid={badPrice?.id === l.id ? true : undefined}
                  onChange={(e) => setPrices((x) => ({ ...x, [l.id]: e.target.value }))}
                />
              </span>
            </label>
          ))}
        </div>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <Button icon={Plus} disabled={add.isPending} loading={add.isPending} onClick={() => (problem ? setShown(true) : add.mutate())}>
          Add quote
        </Button>
        {shown && problem && (
          <span role="alert" className="text-sm font-medium text-red-700">
            {problem}
          </span>
        )}
      </div>
      {add.isError && (
        <div className="mt-3">
          <ErrorState error={add.error} />
        </div>
      )}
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
    onSuccess: (r) => {
      setDocId('')
      setVendorId('')
      toast('Quotation added from the document.')
      onDone(r)
    },
  })
  const body = (
    <div>
      <p className="mb-3 text-sm font-semibold text-slate-900">Or add from an uploaded quotation document</p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Quotation document" htmlFor="quote-from-doc">
          <Select id="quote-from-doc" value={docId} onChange={(e) => setDocId(e.target.value)}>
            <option value="">{ready.length ? 'Select…' : 'None ready (upload under Documents as “Quotation”)'}</option>
            {ready.map((d) => (
              <option key={d.id} value={d.id}>
                {d.original_filename}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Vendor (only if not recognised)" htmlFor="quote-from-doc-vendor">
          <Select id="quote-from-doc-vendor" value={vendorId} onChange={(e) => setVendorId(e.target.value)}>
            <option value="">Match by name on the document</option>
            {vendors.data?.items.map((v) => (
              <option key={v.id} value={v.id}>
                {v.display_name}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <Button variant="secondary" icon={FileInput} className="mt-3" disabled={!docId || add.isPending} loading={add.isPending} onClick={() => add.mutate()}>
        Add from document
      </Button>
      {add.isError && (
        <div className="mt-3">
          <ErrorState error={add.error} />
        </div>
      )}
      {waiting.length > 0 && (
        <p className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-600" data-testid="quotes-waiting">
          Not ready yet: {waiting.map((d) => d.original_filename).join(', ')}. A quotation whose extraction needs review must first be checked on its document page by
          someone allowed to review documents (AP, finance or an owner), or enter the prices above by hand.
        </p>
      )}
    </div>
  )
  return embedded ? (
    <div className="mt-5 border-t border-slate-200 pt-5">{body}</div>
  ) : (
    <Card title="Add a quotation">{body}</Card>
  )
}

function QuoteFact({ icon: Icon, label, children }: { icon: typeof Clock; label: string; children: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 py-2">
      <dt className="flex items-center gap-1.5 text-slate-500">
        <Icon className="size-3.5" aria-hidden="true" />
        {label}
      </dt>
      <dd className="text-right font-medium text-slate-900">{children}</dd>
    </div>
  )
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
  const qc = useQueryClient()
  const cheapest = c.evaluations.reduce<QuoteEvaluation | null>((best, e) => (best === null || Number(e.comparable_total) < Number(best.comparable_total) ? e : best), null)

  async function choose(e: QuoteEvaluation, recommended: boolean) {
    const switching = Boolean(req.selected_quotation_id)
    const needsReason = switching || !recommended || Boolean(e.quantity_short)
    if (needsReason && reason.trim().length < 3) {
      setReasonHint(switching ? 'Changing the selection needs a reason (at least 3 characters).' : 'Selecting a quote other than the recommendation needs a reason (at least 3 characters).')
      document.getElementById('quote-reason')?.focus()
      return
    }
    setReasonHint(null)
    const ok = await confirm({
      title: switching ? `Change the selection to ${e.vendor_name}?` : `Select ${e.vendor_name}'s quotation?`,
      body: (
        <>
          {formatMoney(e.comparable_total)} for the requested items{recommended ? ' (the recommended quote)' : ''}
          {e.quantity_short ? '; this quote covers less than the requested quantity' : ''}. Selecting does not place an order.
          {needsReason ? ` Reason: “${reason.trim()}”.` : ''}
        </>
      ),
      confirmLabel: switching ? `Switch to ${e.vendor_name}` : `Select ${e.vendor_name}`,
    })
    if (ok) select.mutate(e.quotation_id)
  }

  return (
    <section aria-labelledby="quote-comparison-title" className="rounded-2xl border border-slate-200 bg-surface p-5 shadow-card animate-fade-in sm:p-6">
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300">
            <Scale className="size-5" aria-hidden="true" />
          </span>
          <div>
            <h2 id="quote-comparison-title" className="text-lg font-semibold text-slate-900">
              Quote comparison
            </h2>
            <p className="text-sm text-slate-500">Calculated by the system from the quoted prices, lead times and the needed-by date.</p>
          </div>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
          {c.evaluations.length} {c.evaluations.length === 1 ? 'quote' : 'quotes'}
        </span>
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {c.evaluations.map((e) => {
          const quote = quotes.get(e.quotation_id)
          const recommended = c.recommended_quotation_id === e.quotation_id
          const selected = quote?.status === 'accepted'
          return (
            <article
              key={e.quotation_id}
              data-testid="quote-row"
              aria-label={`Quote from ${e.vendor_name}`}
              className={`relative flex flex-col rounded-xl border bg-surface p-5 transition-shadow ${
                recommended ? 'border-brand-500 shadow-raised ring-2 ring-brand-500/30 dark:border-brand-400' : selected ? 'border-green-400' : 'border-slate-200'
              }`}
            >
              <div className="flex flex-wrap items-center gap-1.5">
                {recommended && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-brand-600 px-2.5 py-0.5 text-xs font-semibold text-white">
                    <Award className="size-3.5" aria-hidden="true" />
                    Recommended
                  </span>
                )}
                {selected && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-green-50 px-2.5 py-0.5 text-xs font-semibold text-green-800 ring-1 ring-green-600/20 ring-inset">
                    <CheckCircle2 className="size-3.5" aria-hidden="true" />
                    Selected
                  </span>
                )}
                {e.quantity_short && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-800 ring-1 ring-amber-600/25 ring-inset">
                    <AlertTriangle className="size-3.5" aria-hidden="true" />
                    Short quantity: not eligible for recommendation
                  </span>
                )}
                {cheapest?.quotation_id === e.quotation_id && c.evaluations.length > 1 && (
                  <span className="inline-flex items-center rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">Lowest price</span>
                )}
              </div>
              <h3 className="mt-3 text-base font-semibold text-slate-900">{e.vendor_name}</h3>
              {quote?.quote_number && <p className="text-xs text-slate-500">Quote {quote.quote_number}</p>}
              <p className="mt-3 text-xs font-medium tracking-wide text-slate-500 uppercase">Total for what we need</p>
              <p className="text-2xl font-semibold tracking-tight text-slate-900 tabular-nums">{formatMoney(e.comparable_total)}</p>
              <p className="text-xs text-slate-500 tabular-nums">
                Covers {e.covered_lines} of {e.required_lines} {e.required_lines === 1 ? 'item' : 'items'}
              </p>
              <dl className="mt-4 divide-y divide-slate-100 border-y border-slate-100 text-sm">
                <QuoteFact icon={CalendarDays} label="Delivery">
                  {e.estimated_delivery ? formatDate(e.estimated_delivery) : '—'}
                </QuoteFact>
                <QuoteFact icon={Clock} label="On time?">
                  {e.on_time === null ? (
                    '—'
                  ) : e.on_time ? (
                    <span className="inline-flex items-center gap-1 text-green-700">
                      <CheckCircle2 className="size-4" aria-hidden="true" />
                      Yes
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-red-700">
                      <XCircle className="size-4" aria-hidden="true" />
                      No
                    </span>
                  )}
                </QuoteFact>
                <QuoteFact icon={Handshake} label="Terms">
                  {quote?.payment_terms ?? '—'}
                </QuoteFact>
                <QuoteFact icon={CalendarClock} label="Valid until">
                  {formatDate(quote?.valid_until)}
                </QuoteFact>
              </dl>
              {e.issues.length > 0 && (
                <ul className="mt-3 space-y-1 text-xs text-amber-800">
                  {e.issues.map((x) => (
                    <li key={x} className="flex gap-1.5">
                      <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                      {x}
                    </li>
                  ))}
                </ul>
              )}
              {quote && <QuoteLineSuggestions quotation={quote} onChanged={() => qc.invalidateQueries({ queryKey: ['requisitions', 'detail', req.id] })} />}
              <div className="mt-auto pt-4">
                {canSelect && e.eligible && !selected && (
                  <Button variant={recommended ? 'primary' : 'secondary'} className="w-full" disabled={select.isPending} onClick={() => void choose(e, recommended)}>
                    {req.selected_quotation_id ? 'Change selection to this' : 'Select'}
                  </Button>
                )}
                {!e.eligible && <p className="text-xs text-slate-500">Not selectable: see the issues above.</p>}
              </div>
            </article>
          )
        })}
      </div>

      <div className="mt-5 rounded-xl border border-brand-200 bg-brand-50/60 p-4 dark:border-brand-800 dark:bg-brand-950/40">
        <p className="flex items-center gap-1.5 text-sm font-semibold text-brand-900 dark:text-brand-200">
          <Sparkles className="size-4" aria-hidden="true" />
          Why this recommendation
        </p>
        <ul className="mt-2 ml-5 list-disc space-y-0.5 text-sm text-slate-700" aria-label="Recommendation reasons">
          {c.reasons.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      </div>

      {canSelect && (
        <div className="mt-5 grid gap-4 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
          <Field label="Reason (required to select a quote other than the recommendation, or to change the selection)" htmlFor="quote-reason">
            <input
              id="quote-reason"
              className={CONTROL_CLASS}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              aria-invalid={reasonHint && reason.trim().length < 3 ? true : undefined}
            />
          </Field>
          {req.selected_quotation_id && (
            <Button
              icon={ShoppingCart}
              disabled={converting}
              loading={converting}
              onClick={async () => {
                if (await confirm({ title: 'Create a draft purchase order?', body: 'A draft PO is created from the selected quote, keeping links to the request and quotation. It still needs PO approval before anything is ordered.', confirmLabel: 'Create draft purchase order' })) convert()
              }}
            >
              Create draft purchase order
            </Button>
          )}
        </div>
      )}
      {reasonHint && reason.trim().length < 3 && (
        <p role="alert" className="mt-2 text-sm font-medium text-red-700">
          {reasonHint}
        </p>
      )}
      {select.isError && (
        <div className="mt-3">
          <ErrorState error={select.error} />
        </div>
      )}
    </section>
  )
}
