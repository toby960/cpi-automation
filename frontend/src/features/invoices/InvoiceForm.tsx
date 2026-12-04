import { useQuery } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'
import { type FormEvent, useRef, useState } from 'react'

import { Button } from '../../components/ui'
import { ApiError, api } from '../../lib/api/client'
import type { Page, PODetail, POSummary, Vendor } from '../../lib/api/types'
import { lineTotal } from '../../lib/formatting/decimal'
import { formatMoney, formatUnitPrice } from '../../lib/formatting/format'
import {
  EMPTY_INVOICE_LINE,
  type InvoiceDraft,
  type InvoiceErrors,
  type InvoiceLineDraft,
  computedTotal,
  hasErrors,
  validateInvoice,
} from './invoiceDraft'
import { inputCls } from './kit'

const input = inputCls

/** Header + lines editor for manual invoice entry and corrections (INV-04, INV-08). */
export function InvoiceForm({
  initial,
  mode,
  currency,
  pending,
  error,
  submitLabel,
  onSubmit,
  onCancel,
  vendorLabel,
}: {
  initial: InvoiceDraft
  mode: 'create' | 'edit'
  currency: string
  pending: boolean
  error: unknown
  submitLabel: string
  onSubmit: (d: InvoiceDraft) => void
  onCancel: () => void
  /** Name shown when the current vendor is not in the active list (e.g. suspended). */
  vendorLabel?: string | null
}) {
  const [d, setD] = useState<InvoiceDraft>(initial)
  const [showErrors, setShowErrors] = useState(false)
  const form = useRef<HTMLFormElement>(null)
  const vendors = useQuery({ queryKey: ['vendors', 'options', 'active'], queryFn: () => api.get<Page<Vendor>>('/vendors?status=active&limit=200') })
  const pos = useQuery({
    queryKey: ['purchase-orders', 'for-vendor', d.vendor_id],
    queryFn: () => api.get<Page<POSummary>>(`/purchase-orders?limit=100&vendor_id=${d.vendor_id}`),
    enabled: Boolean(d.vendor_id),
  })
  const po = useQuery({
    queryKey: ['purchase-orders', 'detail', d.purchase_order_id],
    queryFn: () => api.get<PODetail>(`/purchase-orders/${d.purchase_order_id}`),
    enabled: Boolean(d.purchase_order_id),
  })

  const errors: InvoiceErrors = showErrors ? validateInvoice(d, mode) : {}
  const computed = computedTotal(d)
  const differs = computed !== null && d.total_amount.trim() !== '' && /^\d+(\.\d{1,2})?$/.test(d.total_amount.trim()) && computed !== normalise(d.total_amount)
  const serverDetails = error instanceof ApiError && Array.isArray(error.details) ? (error.details as { msg?: string; loc?: unknown[] }[]) : []
  const set = (patch: Partial<InvoiceDraft>) => setD((x) => ({ ...x, ...patch }))
  const setLine = (i: number, patch: Partial<InvoiceLineDraft>) => setD((x) => ({ ...x, lines: x.lines.map((l, j) => (j === i ? { ...l, ...patch } : l)) }))
  const err = (k: keyof Omit<InvoiceDraft, 'lines'>) => ({
    'aria-invalid': errors[k] ? true : undefined,
    'aria-describedby': errors[k] ? `inv-${k}-error` : undefined,
  })
  const msg = (k: keyof Omit<InvoiceDraft, 'lines'>) => errors[k] && <p id={`inv-${k}-error`} className="mt-1 text-sm text-red-700">{errors[k]}</p>

  function submit(e: FormEvent) {
    e.preventDefault()
    setShowErrors(true)
    const found = validateInvoice(d, mode)
    if (!hasErrors(found)) {
      onSubmit(d)
      return
    }
    requestAnimationFrame(() => form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus())
  }

  const vendorKnown = !d.vendor_id || vendors.data?.items.some((v) => v.id === d.vendor_id)

  return (
    <form ref={form} noValidate onSubmit={submit} className="space-y-6">
      <p className="text-xs text-slate-500">Fields marked * are required. Amounts in {currency}. Totals are recalculated and matched by the server on save.</p>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <label className="min-w-0 text-sm">
          <span className="font-medium text-slate-700">Invoice number *</span>
          <input className={input} value={d.invoice_number} onChange={(e) => set({ invoice_number: e.target.value })} {...err('invoice_number')} />
          {msg('invoice_number')}
        </label>
        <label className="min-w-0 text-sm">
          <span className="font-medium text-slate-700">Vendor{mode === 'create' ? ' *' : ''}</span>
          <select className={input} value={d.vendor_id} onChange={(e) => set({ vendor_id: e.target.value, purchase_order_id: '', lines: d.lines.map((l) => ({ ...l, purchase_order_line_id: '' })) })} {...err('vendor_id')}>
            <option value="" disabled={mode === 'edit' && Boolean(initial.vendor_id)}>Select…</option>
            {!vendorKnown && <option value={d.vendor_id}>{vendorLabel ?? 'Current vendor'}</option>}
            {vendors.data?.items.map((v) => <option key={v.id} value={v.id}>{v.display_name}</option>)}
          </select>
          {msg('vendor_id')}
        </label>
        <label className="min-w-0 text-sm">
          <span className="font-medium text-slate-700">Purchase order</span>
          <select
            className={input}
            value={d.purchase_order_id}
            disabled={!d.vendor_id}
            onChange={(e) => set({ purchase_order_id: e.target.value, lines: d.lines.map((l) => ({ ...l, purchase_order_line_id: '' })) })}
          >
            <option value="">No purchase order (non-PO invoice)</option>
            {d.purchase_order_id && !pos.data?.items.some((p) => p.id === d.purchase_order_id) && <option value={d.purchase_order_id}>{po.data?.po_number ?? 'Current purchase order'}</option>}
            {pos.data?.items.map((p) => <option key={p.id} value={p.id}>{p.po_number} · {p.project.label} · {formatMoney(p.total_amount, p.currency)}</option>)}
          </select>
          <span className="mt-1 block text-xs text-slate-500">Only this vendor's purchase orders are listed. Nothing is guessed automatically.</span>
        </label>
        <label className="min-w-0 text-sm">
          <span className="font-medium text-slate-700">Invoice date</span>
          <input type="date" className={input} value={d.invoice_date} onChange={(e) => set({ invoice_date: e.target.value })} {...err('invoice_date')} />
        </label>
        <label className="min-w-0 text-sm">
          <span className="font-medium text-slate-700">Due date</span>
          <input type="date" className={input} value={d.due_date} onChange={(e) => set({ due_date: e.target.value })} {...err('due_date')} />
          {msg('due_date')}
        </label>
      </div>

      <fieldset className="min-w-0 space-y-3">
        <legend className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-900">
          Lines <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600 tabular-nums">{d.lines.length}</span>
        </legend>
        {d.lines.map((l, i) => {
          const le = errors.lines?.[i] ?? {}
          const total = lineTotal(l.quantity, l.unit_price)
          return (
            <div key={i} className="relative grid grid-cols-2 gap-3 rounded-xl border border-slate-200 bg-slate-50/60 p-3 pl-11 sm:grid-cols-6" data-testid="invoice-line">
              <span aria-hidden="true" className="absolute top-3 left-3 flex size-6 items-center justify-center rounded-full bg-surface text-xs font-semibold text-slate-600 ring-1 ring-slate-200 tabular-nums">{i + 1}</span>
              <label className="col-span-2 min-w-0 text-sm sm:col-span-2">
                <span className="text-slate-700">Description *</span>
                <input aria-label={`Line ${i + 1} description`} className={input} value={l.description} aria-invalid={le.description ? true : undefined} onChange={(e) => setLine(i, { description: e.target.value })} />
                {le.description && <span className="mt-1 block text-sm text-red-700">{le.description}</span>}
              </label>
              <label className="min-w-0 text-sm">
                <span className="text-slate-700">Quantity *</span>
                <input aria-label={`Line ${i + 1} quantity`} inputMode="decimal" className={`${input} text-right tabular-nums`} value={l.quantity} aria-invalid={le.quantity ? true : undefined} onChange={(e) => setLine(i, { quantity: e.target.value })} />
                {le.quantity && <span className="mt-1 block text-sm text-red-700">{le.quantity}</span>}
              </label>
              <label className="min-w-0 text-sm">
                <span className="text-slate-700">Unit</span>
                <input aria-label={`Line ${i + 1} unit`} className={input} value={l.unit_of_measure} onChange={(e) => setLine(i, { unit_of_measure: e.target.value })} />
              </label>
              <label className="min-w-0 text-sm">
                <span className="text-slate-700">Unit price *</span>
                <input aria-label={`Line ${i + 1} unit price`} inputMode="decimal" className={`${input} text-right tabular-nums`} value={l.unit_price} aria-invalid={le.unit_price ? true : undefined} onChange={(e) => setLine(i, { unit_price: e.target.value })} />
                {le.unit_price && <span className="mt-1 block text-sm text-red-700">{le.unit_price}</span>}
              </label>
              <div className="min-w-0 text-sm sm:text-right">
                <span className="text-slate-700">Line total</span>
                <p className="mt-1 py-2 font-semibold text-slate-900 tabular-nums">{formatMoney(total, currency)}</p>
              </div>
              {po.data && (
                <label className="col-span-2 min-w-0 text-sm sm:col-span-4">
                  <span className="text-slate-700">PO line</span>
                  <select
                    aria-label={`Line ${i + 1} PO line`}
                    className={input}
                    value={l.purchase_order_line_id}
                    onChange={(e) => {
                      const pl = po.data.lines.find((x) => x.id === e.target.value)
                      setLine(i, {
                        purchase_order_line_id: e.target.value,
                        ...(pl && !l.description.trim() ? { description: pl.description } : {}),
                        ...(pl && !l.unit_of_measure.trim() ? { unit_of_measure: pl.unit_of_measure } : {}),
                        ...(pl && !l.unit_price.trim() && pl.unit_price ? { unit_price: pl.unit_price } : {}),
                      })
                    }}
                  >
                    <option value="">Match automatically by description</option>
                    {po.data.lines.map((pl) => <option key={pl.id} value={pl.id}>#{pl.line_number} {pl.description} ({formatUnitPrice(pl.unit_price, currency)} / {pl.unit_of_measure})</option>)}
                  </select>
                </label>
              )}
              <div className={`col-span-2 flex items-end ${po.data ? 'sm:col-span-2 sm:justify-end' : 'sm:col-span-6 sm:justify-end'}`}>
                <Button variant="ghost" size="sm" icon={Trash2} disabled={d.lines.length === 1} onClick={() => set({ lines: d.lines.filter((_, j) => j !== i) })}>
                  Remove line {i + 1}
                </Button>
              </div>
            </div>
          )
        })}
        <Button variant="secondary" icon={Plus} onClick={() => set({ lines: [...d.lines, { ...EMPTY_INVOICE_LINE }] })}>Add line</Button>
      </fieldset>

      <div className="grid gap-4 rounded-xl border border-slate-200 p-4 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {(['tax_amount', 'shipping_amount', 'discount_amount'] as const).map((k) => (
            <label key={k} className="min-w-0 text-sm">
              <span className="font-medium text-slate-700">{k === 'tax_amount' ? 'Tax' : k === 'shipping_amount' ? 'Shipping' : 'Discount'}</span>
              <input inputMode="decimal" className={`${input} text-right tabular-nums`} value={d[k]} onChange={(e) => set({ [k]: e.target.value })} {...err(k)} />
              {msg(k)}
            </label>
          ))}
          <label className="min-w-0 text-sm">
            <span className="font-medium text-slate-700">Total as printed *</span>
            <input inputMode="decimal" className={`${input} text-right font-semibold tabular-nums`} value={d.total_amount} onChange={(e) => set({ total_amount: e.target.value })} {...err('total_amount')} />
            {msg('total_amount')}
          </label>
        </div>
        <div className={`rounded-lg p-3 text-sm ${differs ? 'bg-amber-50 ring-1 ring-amber-300' : 'bg-slate-50'}`}>
          <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">Calculated total</p>
          <p className={`text-sm ${differs ? 'text-amber-900' : 'text-slate-600'}`} data-testid="invoice-computed-total">
            Lines + tax + shipping − discount = <span className="text-base font-semibold text-slate-900 tabular-nums">{computed === null ? '—' : formatMoney(computed, currency)}</span>
            {differs && ' — does not match the printed total; matching will raise a total mismatch for review.'}
          </p>
        </div>
      </div>

      {showErrors && hasErrors(validateInvoice(d, mode)) && (
        <p role="alert" className="text-sm text-red-700">Some fields need attention (marked in red).</p>
      )}
      {error instanceof ApiError && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          <p>{error.message}</p>
          {serverDetails.map((x, i) => (
            <p key={i}>{x.loc ? `${x.loc.filter((p) => p !== 'body').join(' › ')}: ` : ''}{x.msg}</p>
          ))}
        </div>
      )}
      <div className="flex flex-wrap gap-2 border-t border-slate-100 pt-4">
        <Button type="submit" loading={pending}>{pending ? 'Saving…' : submitLabel}</Button>
        <Button variant="secondary" onClick={onCancel} disabled={pending}>Cancel</Button>
      </div>
    </form>
  )
}

function normalise(v: string): string {
  const [w = '0', f = ''] = v.trim().split('.')
  return `${BigInt(w)}.${(f + '00').slice(0, 2)}`
}
