import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, ListPlus, Package, Plus, Receipt, Trash2 } from 'lucide-react'
import { useState } from 'react'

import { FormSection, Select } from '../../components/forms'
import { CONTROL_CLASS, LABEL_CLASS } from '../../components/formLogic'
import { Button } from '../../components/ui'
import { ApiError, api } from '../../lib/api/client'
import type { CostCode, Material, Page, Project, Vendor } from '../../lib/api/types'
import { lineTotal, sumAmounts } from '../../lib/formatting/decimal'
import { formatMoney } from '../../lib/formatting/format'
import { EMPTY_LINE, type LineDraft, type PODraft, draftErrors } from './poDraft'
import { Callout } from './widgets'

const CARD = 'min-w-0 rounded-xl border border-slate-200 bg-surface p-5 shadow-card animate-fade-in'
/* Desktop line grid: material, description, qty, unit, unit price, cost code, line total, remove. */
const LINE_GRID = 'lg:grid-cols-[8.5rem_minmax(10rem,1fr)_5.5rem_4.5rem_7rem_11rem_7rem_2.75rem]'

export function POEditor({
  initial,
  mode,
  pending,
  error,
  submitLabel,
  onSubmit,
  onCancel,
}: {
  initial: PODraft
  mode: 'create' | 'edit' | 'revise'
  pending: boolean
  error: unknown
  submitLabel: string
  onSubmit: (d: PODraft) => void
  onCancel: () => void
}) {
  const [d, setD] = useState<PODraft>(initial)
  const [showErrors, setShowErrors] = useState(false)
  const projects = useQuery({
    queryKey: ['projects', 'options'],
    queryFn: () => api.get<Page<Project>>('/projects?status=active&limit=200'),
  })
  const vendors = useQuery({
    queryKey: ['vendors', 'options', 'approved'],
    queryFn: () => api.get<Page<Vendor>>('/vendors?status=active&approved=true&limit=200'),
  })
  const materials = useQuery({
    queryKey: ['materials', 'options'],
    queryFn: () => api.get<Page<Material>>('/materials?active=true&limit=200'),
  })
  const codes = useQuery({
    queryKey: ['cost-codes', 'active-options'],
    queryFn: () => api.get<Page<CostCode>>('/cost-codes?active=true&limit=200'),
  })

  const errors = draftErrors(d, mode)
  const totals = d.lines.map((l) => lineTotal(l.quantity_ordered, l.unit_price))
  const subtotal = sumAmounts(totals)
  const total = sumAmounts([subtotal, d.tax_amount || '0', d.shipping_amount || '0'])
  const setLine = (i: number, patch: Partial<LineDraft>) =>
    setD((x) => ({ ...x, lines: x.lines.map((l, j) => (j === i ? { ...l, ...patch } : l)) }))
  const input = CONTROL_CLASS
  const serverDetails =
    error instanceof ApiError && Array.isArray(error.details) ? (error.details as { msg?: string; loc?: unknown[] }[]) : []
  const missingProject = showErrors && mode !== 'revise' && !d.project_id
  const missingVendor = showErrors && mode !== 'revise' && !d.vendor_id
  /* Visible field captions on phones/tablets; on desktop the column header row labels the grid. */
  const caption = 'mb-1 block text-xs font-medium text-slate-600 lg:sr-only'

  return (
    <form
      noValidate
      className="space-y-6"
      onSubmit={(e) => {
        e.preventDefault()
        setShowErrors(true)
        if (errors.length === 0) onSubmit(d)
      }}
    >
      {mode === 'revise' && (
        <Callout tone="warning" icon={AlertTriangle} title="Change order">
          A change order creates a new revision, keeps the current one in history and sends the purchase order back for
          approval. Quantities cannot go below what has already been accepted.
        </Callout>
      )}

      <section className={CARD} aria-label="Order details">
        <FormSection title="Order details" description="Who supplies it, where it goes and when it is needed.">
          <div className="grid grid-cols-1 gap-x-5 gap-y-5 sm:grid-cols-2">
            {mode !== 'revise' && (
              <>
                <label className="min-w-0">
                  <span className={`${LABEL_CLASS} mb-1.5`}>
                    Project <span className="text-red-600">*</span>
                  </span>
                  <Select aria-invalid={missingProject || undefined} value={d.project_id} onChange={(e) => setD({ ...d, project_id: e.target.value })}>
                    <option value="">Select…</option>
                    {projects.data?.items.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.project_code} · {p.name}
                      </option>
                    ))}
                  </Select>
                  {missingProject && <span className="mt-1.5 block text-sm font-medium text-red-700">Choose a project</span>}
                </label>
                <label className="min-w-0">
                  <span className={`${LABEL_CLASS} mb-1.5`}>
                    Vendor <span className="text-red-600">*</span> <span className="font-normal text-slate-500">(active, approved)</span>
                  </span>
                  <Select aria-invalid={missingVendor || undefined} value={d.vendor_id} onChange={(e) => setD({ ...d, vendor_id: e.target.value })}>
                    <option value="">Select…</option>
                    {vendors.data?.items.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.display_name}
                      </option>
                    ))}
                  </Select>
                  {missingVendor && <span className="mt-1.5 block text-sm font-medium text-red-700">Choose a vendor</span>}
                </label>
              </>
            )}
            <label className="min-w-0">
              <span className={`${LABEL_CLASS} mb-1.5`}>Expected delivery</span>
              <input type="date" className={input} value={d.expected_delivery_date} onChange={(e) => setD({ ...d, expected_delivery_date: e.target.value })} />
            </label>
            <label className="min-w-0">
              <span className={`${LABEL_CLASS} mb-1.5`}>Payment terms</span>
              <input className={input} value={d.payment_terms} placeholder="Vendor default" onChange={(e) => setD({ ...d, payment_terms: e.target.value })} />
            </label>
            <label className="min-w-0 sm:col-span-2">
              <span className={`${LABEL_CLASS} mb-1.5`}>Delivery address</span>
              <input className={input} value={d.delivery_address} placeholder="Site address, gate or laydown area" onChange={(e) => setD({ ...d, delivery_address: e.target.value })} />
            </label>
          </div>
        </FormSection>
      </section>

      <section className={CARD} aria-label="Line items">
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300">
              <Package className="size-4" aria-hidden="true" />
            </span>
            <div>
              <h2 className="text-base font-semibold text-slate-900">Line items</h2>
              <p className="mt-0.5 text-sm text-slate-500">
                {d.lines.length} {d.lines.length === 1 ? 'line' : 'lines'} · picking a material fills the description and unit.
              </p>
            </div>
          </div>
        </div>
        <fieldset className="min-w-0">
          <legend className="sr-only">Lines</legend>
          <div className={`hidden gap-3 border-b border-slate-200 px-3 pb-2 text-xs font-semibold tracking-wide text-slate-500 uppercase lg:grid ${LINE_GRID}`} aria-hidden="true">
            <span>Material</span>
            <span>Description *</span>
            <span className="text-right">Qty *</span>
            <span>Unit *</span>
            <span className="text-right">Unit price *</span>
            <span>Cost code</span>
            <span className="text-right">Line total</span>
            <span />
          </div>
          <ol className="space-y-3 lg:space-y-0 lg:divide-y lg:divide-slate-100">
            {d.lines.map((l, i) => (
              <li
                key={l.id ?? `new-${i}`}
                className={`grid grid-cols-2 gap-3 rounded-xl border border-slate-200 bg-slate-50/50 p-3 sm:grid-cols-4 lg:items-center lg:rounded-none lg:border-0 lg:bg-transparent lg:px-3 lg:py-2.5 ${LINE_GRID}`}
                data-testid="po-line"
              >
                <div className="col-span-2 flex items-center justify-between sm:col-span-4 lg:hidden">
                  <span className="text-sm font-semibold text-slate-900">Line {i + 1}</span>
                  <span className="text-sm font-semibold text-slate-900 tabular-nums">{formatMoney(totals[i])}</span>
                </div>
                <label className="col-span-2 min-w-0 sm:col-span-2 lg:col-span-1">
                  <span className={caption}>Material</span>
                  <Select
                    aria-label={`Line ${i + 1} material`}
                    value={l.material_id}
                    onChange={(e) => {
                      const m = materials.data?.items.find((x) => x.id === e.target.value)
                      setLine(i, m ? { material_id: m.id, description: m.name, unit_of_measure: m.default_unit } : { material_id: '' })
                    }}
                  >
                    <option value="">—</option>
                    {materials.data?.items.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.sku_or_code}
                      </option>
                    ))}
                  </Select>
                </label>
                <label className="col-span-2 min-w-0 sm:col-span-2 lg:col-span-1">
                  <span className={caption}>Description *</span>
                  <input aria-label={`Line ${i + 1} description`} className={input} value={l.description} onChange={(e) => setLine(i, { description: e.target.value })} />
                </label>
                <label className="min-w-0">
                  <span className={caption}>Qty *</span>
                  <input aria-label={`Line ${i + 1} quantity`} inputMode="decimal" className={`${input} text-right tabular-nums`} value={l.quantity_ordered} onChange={(e) => setLine(i, { quantity_ordered: e.target.value })} />
                </label>
                <label className="min-w-0">
                  <span className={caption}>Unit *</span>
                  <input aria-label={`Line ${i + 1} unit`} className={input} value={l.unit_of_measure} onChange={(e) => setLine(i, { unit_of_measure: e.target.value })} />
                </label>
                <label className="min-w-0">
                  <span className={caption}>Unit price *</span>
                  <input aria-label={`Line ${i + 1} unit price`} inputMode="decimal" className={`${input} text-right tabular-nums`} value={l.unit_price} onChange={(e) => setLine(i, { unit_price: e.target.value })} />
                </label>
                <label className="min-w-0">
                  <span className={caption}>Cost code</span>
                  <Select aria-label={`Line ${i + 1} cost code`} value={l.cost_code_id} onChange={(e) => setLine(i, { cost_code_id: e.target.value })}>
                    <option value="">—</option>
                    {codes.data?.items.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.code} · {c.name}
                      </option>
                    ))}
                  </Select>
                </label>
                <p className="hidden text-right text-sm font-medium text-slate-900 tabular-nums lg:block">{formatMoney(totals[i])}</p>
                <div className="col-span-2 flex justify-end sm:col-span-4 lg:col-span-1">
                  <button
                    type="button"
                    aria-label={`Remove line ${i + 1}`}
                    title={d.lines.length === 1 ? 'A purchase order needs at least one line' : `Remove line ${i + 1}`}
                    disabled={d.lines.length === 1}
                    onClick={() => setD({ ...d, lines: d.lines.filter((_, j) => j !== i) })}
                    className="inline-flex min-h-11 items-center gap-1.5 rounded-lg px-3 text-sm font-medium text-slate-600 transition-colors hover:bg-red-50 hover:text-red-700 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent disabled:hover:text-slate-600 lg:size-10 lg:min-h-0 lg:justify-center lg:px-0"
                  >
                    <Trash2 className="size-4" aria-hidden="true" />
                    <span className="lg:sr-only">Remove</span>
                  </button>
                </div>
              </li>
            ))}
          </ol>
          <Button variant="secondary" icon={Plus} className="mt-4 w-full border-dashed sm:w-auto" onClick={() => setD({ ...d, lines: [...d.lines, { ...EMPTY_LINE }] })}>
            Add line
          </Button>
        </fieldset>
      </section>

      <section className={CARD} aria-label="Totals">
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
          <label className="block min-w-0">
            <span className={`${LABEL_CLASS} mb-1.5`}>{mode === 'revise' ? 'Reason for change *' : 'Notes'}</span>
            <textarea
              rows={4}
              className={`${input} resize-y`}
              placeholder={mode === 'revise' ? 'What changed and why (shown to approvers)' : 'Instructions for the vendor or the site team (optional)'}
              value={mode === 'revise' ? d.reason : d.notes}
              onChange={(e) => setD(mode === 'revise' ? { ...d, reason: e.target.value } : { ...d, notes: e.target.value })}
            />
          </label>
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
            <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900">
              <Receipt className="size-4 text-slate-500" aria-hidden="true" /> Summary
            </div>
            <dl className="space-y-2 text-sm">
              <div className="flex items-center justify-between gap-3">
                <dt className="text-slate-600">Subtotal</dt>
                <dd className="font-medium text-slate-900 tabular-nums">{formatMoney(subtotal)}</dd>
              </div>
              <div className="flex items-center justify-between gap-3">
                <dt>
                  <label htmlFor="po-tax" className="text-slate-600">
                    Tax
                  </label>
                </dt>
                <dd className="w-32">
                  <input id="po-tax" inputMode="decimal" className={`${input} text-right tabular-nums`} value={d.tax_amount} onChange={(e) => setD({ ...d, tax_amount: e.target.value })} />
                </dd>
              </div>
              <div className="flex items-center justify-between gap-3">
                <dt>
                  <label htmlFor="po-shipping" className="text-slate-600">
                    Shipping
                  </label>
                </dt>
                <dd className="w-32">
                  <input id="po-shipping" inputMode="decimal" className={`${input} text-right tabular-nums`} value={d.shipping_amount} onChange={(e) => setD({ ...d, shipping_amount: e.target.value })} />
                </dd>
              </div>
              <div className="flex items-baseline justify-between gap-3 border-t border-slate-200 pt-3">
                <dt className="font-semibold text-slate-900">Total (preview)</dt>
                <dd className="text-xl font-semibold text-slate-900 tabular-nums" data-testid="po-total-preview">
                  {formatMoney(total)}
                </dd>
              </div>
            </dl>
            <p className="mt-2 text-xs text-slate-500">Calculated exactly in the browser; the server recalculates on save.</p>
          </div>
        </div>
      </section>

      {showErrors && errors.length > 0 && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
          <p className="font-semibold">Fix {errors.length === 1 ? 'this' : `these ${errors.length} problems`} before saving:</p>
          <ul className="mt-1 ml-5 list-disc">
            {errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </div>
      )}
      {error instanceof ApiError && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
          <p className="font-semibold">{error.message}</p>
          {serverDetails.map((x, i) => (
            <p key={i}>{x.msg}</p>
          ))}
        </div>
      )}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button variant="secondary" onClick={onCancel} disabled={pending}>
          Cancel
        </Button>
        <Button type="submit" icon={ListPlus} disabled={pending} loading={pending}>
          {pending ? 'Saving…' : submitLabel}
        </Button>
      </div>
    </form>
  )
}
