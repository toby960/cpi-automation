import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { Button } from '../../components/ui'
import { ApiError, api } from '../../lib/api/client'
import type { CostCode, Material, Page, Project, Vendor } from '../../lib/api/types'
import { lineTotal, sumAmounts } from '../../lib/formatting/decimal'
import { formatMoney } from '../../lib/formatting/format'
import { EMPTY_LINE, type LineDraft, type PODraft, draftErrors } from './poDraft'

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
  const input = 'mt-1 min-h-11 w-full min-w-0 rounded border border-slate-300 px-2 py-1.5 md:min-h-0'
  const serverDetails =
    error instanceof ApiError && Array.isArray(error.details) ? (error.details as { msg?: string; loc?: unknown[] }[]) : []

  return (
    <form
      noValidate
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault()
        setShowErrors(true)
        if (errors.length === 0) onSubmit(d)
      }}
    >
      {mode === 'revise' && (
        <p className="rounded border border-amber-300 bg-amber-50 p-3 text-sm">
          A change order creates a new revision, keeps the current one in history and sends the purchase order back
          for approval. Quantities cannot go below what has already been accepted.
        </p>
      )}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {mode !== 'revise' && (
          <>
            <label className="min-w-0 text-sm">
              <span className="font-medium text-slate-700">Project *</span>
              <select className={input} value={d.project_id} onChange={(e) => setD({ ...d, project_id: e.target.value })}>
                <option value="">Select…</option>
                {projects.data?.items.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.project_code} · {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="min-w-0 text-sm">
              <span className="font-medium text-slate-700">Vendor * (active, approved)</span>
              <select className={input} value={d.vendor_id} onChange={(e) => setD({ ...d, vendor_id: e.target.value })}>
                <option value="">Select…</option>
                {vendors.data?.items.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.display_name}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}
        <label className="min-w-0 text-sm">
          <span className="font-medium text-slate-700">Expected delivery</span>
          <input type="date" className={input} value={d.expected_delivery_date} onChange={(e) => setD({ ...d, expected_delivery_date: e.target.value })} />
        </label>
        <label className="min-w-0 text-sm">
          <span className="font-medium text-slate-700">Payment terms</span>
          <input className={input} value={d.payment_terms} placeholder="Vendor default" onChange={(e) => setD({ ...d, payment_terms: e.target.value })} />
        </label>
        <label className="min-w-0 text-sm sm:col-span-2">
          <span className="font-medium text-slate-700">Delivery address</span>
          <input className={input} value={d.delivery_address} onChange={(e) => setD({ ...d, delivery_address: e.target.value })} />
        </label>
      </div>

      <fieldset className="min-w-0 space-y-2">
        <legend className="mb-1 font-medium">Lines</legend>
        {d.lines.map((l, i) => (
          <div key={l.id ?? `new-${i}`} className="grid grid-cols-2 gap-2 rounded border border-slate-200 p-2 sm:grid-cols-6 lg:grid-cols-12" data-testid="po-line">
            <label className="col-span-2 min-w-0 text-sm sm:col-span-2 lg:col-span-2">
              <span className="text-slate-700">Material</span>
              <select
                aria-label={`Line ${i + 1} material`}
                className={input}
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
              </select>
            </label>
            <label className="col-span-2 min-w-0 text-sm sm:col-span-4 lg:col-span-3">
              <span className="text-slate-700">Description *</span>
              <input aria-label={`Line ${i + 1} description`} className={input} value={l.description} onChange={(e) => setLine(i, { description: e.target.value })} />
            </label>
            <label className="min-w-0 text-sm lg:col-span-1">
              <span className="text-slate-700">Qty *</span>
              <input aria-label={`Line ${i + 1} quantity`} inputMode="decimal" className={input} value={l.quantity_ordered} onChange={(e) => setLine(i, { quantity_ordered: e.target.value })} />
            </label>
            <label className="min-w-0 text-sm lg:col-span-1">
              <span className="text-slate-700">Unit *</span>
              <input aria-label={`Line ${i + 1} unit`} className={input} value={l.unit_of_measure} onChange={(e) => setLine(i, { unit_of_measure: e.target.value })} />
            </label>
            <label className="min-w-0 text-sm lg:col-span-1">
              <span className="text-slate-700">Unit price *</span>
              <input aria-label={`Line ${i + 1} unit price`} inputMode="decimal" className={input} value={l.unit_price} onChange={(e) => setLine(i, { unit_price: e.target.value })} />
            </label>
            <label className="col-span-1 min-w-0 text-sm sm:col-span-2 lg:col-span-2">
              <span className="text-slate-700">Cost code</span>
              <select aria-label={`Line ${i + 1} cost code`} className={input} value={l.cost_code_id} onChange={(e) => setLine(i, { cost_code_id: e.target.value })}>
                <option value="">—</option>
                {codes.data?.items.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.code} · {c.name}
                  </option>
                ))}
              </select>
            </label>
            <div className="min-w-0 text-sm lg:col-span-1">
              <span className="text-slate-700">Line total</span>
              <p className="mt-1 py-1.5 tabular-nums">{formatMoney(totals[i])}</p>
            </div>
            <div className="flex items-end lg:col-span-1">
              <Button variant="secondary" aria-label={`Remove line ${i + 1}`} disabled={d.lines.length === 1} onClick={() => setD({ ...d, lines: d.lines.filter((_, j) => j !== i) })}>
                Remove
              </Button>
            </div>
          </div>
        ))}
        <Button variant="secondary" onClick={() => setD({ ...d, lines: [...d.lines, { ...EMPTY_LINE }] })}>
          Add line
        </Button>
      </fieldset>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <label className="min-w-0 text-sm">
          <span className="font-medium text-slate-700">Tax</span>
          <input inputMode="decimal" className={input} value={d.tax_amount} onChange={(e) => setD({ ...d, tax_amount: e.target.value })} />
        </label>
        <label className="min-w-0 text-sm">
          <span className="font-medium text-slate-700">Shipping</span>
          <input inputMode="decimal" className={input} value={d.shipping_amount} onChange={(e) => setD({ ...d, shipping_amount: e.target.value })} />
        </label>
        <div className="text-sm">
          <span className="font-medium text-slate-700">Total (preview)</span>
          <p className="mt-1 text-lg font-semibold tabular-nums" data-testid="po-total-preview">
            {formatMoney(total)}
          </p>
          <p className="text-xs text-slate-500">Subtotal {formatMoney(subtotal)}. The server recalculates on save.</p>
        </div>
      </div>
      <label className="block text-sm">
        <span className="font-medium text-slate-700">{mode === 'revise' ? 'Reason for change *' : 'Notes'}</span>
        <textarea
          rows={2}
          className={input}
          value={mode === 'revise' ? d.reason : d.notes}
          onChange={(e) => setD(mode === 'revise' ? { ...d, reason: e.target.value } : { ...d, notes: e.target.value })}
        />
      </label>

      {showErrors && errors.length > 0 && (
        <ul role="alert" className="ml-5 list-disc text-sm text-red-700">
          {errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      )}
      {error instanceof ApiError && (
        <div role="alert" className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          <p>{error.message}</p>
          {serverDetails.map((x, i) => (
            <p key={i}>{x.msg}</p>
          ))}
        </div>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={pending}>
          {pending ? 'Saving…' : submitLabel}
        </Button>
        <Button variant="secondary" onClick={onCancel} disabled={pending}>
          Cancel
        </Button>
      </div>
    </form>
  )
}
