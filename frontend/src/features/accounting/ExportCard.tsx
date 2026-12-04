import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { CheckCircle2, ChevronDown, ClipboardCheck, Landmark, Loader2, Plug, Send } from 'lucide-react'
import { Link } from 'react-router'

import { Button, Card, ErrorState, Loading, StatusBadge, TableScroll } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api } from '../../lib/api/client'
import type { ExportPreview } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, providerLabel } from '../../lib/formatting/format'
import { Callout, inputCls } from '../invoices/kit'

const REF_PATTERN = /^[A-Za-z0-9._:/-]{1,100}$/

/** Accounting export for one invoice: mapping check, preview, export and its result. */
export function ExportCard({
  invoiceId,
  invoiceVersion,
  invoiceStatus,
  onChanged,
}: {
  invoiceId: string
  invoiceVersion: number
  invoiceStatus: string
  onChanged: () => void
}) {
  const qc = useQueryClient()
  const ask = useConfirm()
  const toast = useToast()
  const canExport = usePermission('accounting:export')
  const [reference, setReference] = useState('')
  const key = ['accounting', 'preview', invoiceId]
  const q = useQuery({
    queryKey: key,
    queryFn: () => api.get<ExportPreview>(`/invoices/${invoiceId}/export-preview`),
    // Poll only while the worker is pushing the bill.
    refetchInterval: (query) => (query.state.data?.event?.in_progress ? 1500 : false),
  })
  const after = (p: ExportPreview) => {
    qc.setQueryData(key, p)
    void qc.invalidateQueries({ queryKey: ['accounting', 'exports'] })
    void qc.invalidateQueries({ queryKey: ['accounting', 'status'] })
    void qc.invalidateQueries({ queryKey: ['timeline'] }) // ACC-06: export attempts appear in the audit timeline
    onChanged()
  }
  const prepare = useMutation({
    mutationFn: () => api.post<ExportPreview>(`/invoices/${invoiceId}/prepare-export`, { version: invoiceVersion }),
    onSuccess: (p) => {
      after(p)
      toast('Invoice marked ready for export.')
    },
  })
  const exportNow = useMutation({
    mutationFn: () => api.post<ExportPreview>(`/invoices/${invoiceId}/export`),
    onSuccess: (p) => {
      after(p)
      toast('Export started. The status below updates when the accounting system answers.', 'info')
    },
  })
  const confirmMapping = useMutation({
    mutationFn: () => api.post<ExportPreview>(`/invoices/${invoiceId}/prepare-export`, { version: invoiceVersion, confirm_mapping_changes: true }),
    onSuccess: (p) => {
      after(p)
      toast('Mapping changes confirmed for this invoice.')
    },
  })
  const [abandonReason, setAbandonReason] = useState('')
  const abandon = useMutation({
    mutationFn: () => api.post<ExportPreview>(`/invoices/${invoiceId}/export/abandon`, { reason: abandonReason.trim() }),
    onSuccess: (p) => {
      setAbandonReason('')
      after(p)
      toast('Export abandoned. The invoice can be exported again after checking the accounting system.')
    },
  })
  const confirm = useMutation({
    mutationFn: () =>
      api.post<ExportPreview>(`/invoices/${invoiceId}/export/manual-confirm`, {
        version: invoiceVersion,
        external_reference: reference.trim(),
      }),
    onSuccess: (p) => {
      setReference('')
      after(p)
      toast('Bill recorded as imported. The invoice is now exported and locked.')
    },
  })

  // When a background export finishes, refresh the invoice (status, external ID).
  const lastStatus = useRef<string | undefined>(undefined)
  const eventStatus = q.data?.event?.status
  useEffect(() => {
    if (lastStatus.current && lastStatus.current !== eventStatus) {
      void qc.invalidateQueries({ queryKey: ['timeline'] })
      onChanged()
    }
    lastStatus.current = eventStatus
  }, [eventStatus, onChanged, qc])

  if (q.isPending) return <Loading label="Loading export preview…" />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const p = q.data
  const ev = p.event
  const busy = prepare.isPending || exportNow.isPending || confirm.isPending || confirmMapping.isPending || abandon.isPending
  const mutationError = prepare.error ?? exportNow.error ?? confirm.error ?? confirmMapping.error ?? abandon.error

  const confirmed = ev?.status === 'confirmed'
  return (
    <Card title="Accounting export" icon={Landmark} actions={ev ? <StatusBadge status={ev.status} /> : undefined}>
      <p className="flex items-start gap-2 text-sm text-slate-600">
        <Plug className="mt-0.5 size-4 shrink-0 text-slate-400" aria-hidden="true" />
        <span>
          Connection: <strong className="text-slate-900">{providerLabel(p.provider)}</strong>
          {p.provider === 'mock' && ' (development stand-in; no real accounting system)'}. Exporting creates a bill only; no payment is made.
        </span>
      </p>

      {ev && (
        <div
          className={`mt-3 rounded-lg p-3 text-sm ring-1 ${confirmed ? 'bg-green-50 ring-green-200' : ev.status === 'failed' || ev.status === 'unknown' ? 'bg-amber-50 ring-amber-200' : 'bg-slate-50 ring-slate-200'}`}
          data-testid="export-event"
        >
          <p className="flex flex-wrap items-center gap-2">
            {ev.in_progress ? <Loader2 className="size-4 animate-spin text-amber-600" aria-hidden="true" /> : confirmed ? <CheckCircle2 className="size-4 text-green-600" aria-hidden="true" /> : null}
            <StatusBadge status={ev.status} />
            <span className="text-slate-600">{ev.attempt_count} attempt{ev.attempt_count === 1 ? '' : 's'}</span>
          </p>
          {ev.in_progress && <p className="mt-2 text-slate-700">Sending to the accounting system…</p>}
          {confirmed && (
            <p className="mt-2 text-slate-800">
              Bill <strong data-testid="external-id" className="font-mono text-[13px]">{ev.external_id}</strong> created {formatDate(ev.confirmed_at)}
              {ev.reconciled ? ' (found by reconciliation after a timeout; not created twice)' : ''}
            </p>
          )}
          {ev.status === 'unknown' && !ev.in_progress && <p className="mt-2 text-slate-800">The last attempt timed out. A retry checks the accounting system first, so it cannot create a second bill.</p>}
          {ev.last_error_safe && <p className="mt-1 text-red-800">Last error: {ev.last_error_safe}</p>}
        </div>
      )}

      {p.issues.length > 0 && invoiceStatus !== 'exported' && (
        <Callout tone="warning" role="status" className="mt-3" title="Not ready for export:">
          <ul className="list-disc pl-4">{p.issues.map((i) => <li key={i}>{i}</li>)}</ul>
          <p className="mt-1">Mappings are managed on the <Link to="/accounting" className="font-medium underline">Accounting</Link> page.</p>
        </Callout>
      )}

      <details className="group mt-3 rounded-lg border border-slate-200 text-sm">
        <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 px-3 py-2 font-medium text-slate-800">
          Bill preview (what will be sent)
          <ChevronDown className="size-4 text-slate-500 transition-transform group-open:rotate-180" aria-hidden="true" />
        </summary>
        <div className="border-t border-slate-200 px-3 pt-2 pb-3">
          <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1.5">
            <dt className="text-slate-500">Vendor reference</dt><dd className="break-words text-slate-900">{p.payload.vendor_ref ?? '—'} ({p.payload.vendor_name ?? 'no vendor'})</dd>
            <dt className="text-slate-500">Bill number / date</dt><dd className="text-slate-900">{p.payload.bill_number} · {formatDate(p.payload.bill_date)}</dd>
            <dt className="text-slate-500">Project / PO</dt><dd className="text-slate-900">{p.payload.project_code ?? '—'} / {p.payload.purchase_order_number ?? '—'}</dd>
            <dt className="text-slate-500">Idempotency key</dt><dd className="font-mono text-xs break-all text-slate-700">{p.payload.idempotency_key}</dd>
          </dl>
          <TableScroll label="Bill lines" className="mt-3">
            <table className="min-w-full text-left">
              <thead>
                <tr className="[&>th]:py-1.5 [&>th]:pr-3">{['Line', 'Description', 'Cost code', 'GL account'].map((h) => <th key={h} scope="col">{h}</th>)}<th scope="col" className="text-right">Amount</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {p.payload.lines.map((l) => (
                  <tr key={l.line_number}>
                    <td className="py-1.5 pr-3 text-slate-500 tabular-nums">{l.line_number}</td>
                    <td className="py-1.5 pr-3 text-slate-900">{l.description}</td>
                    <td className="py-1.5 pr-3">{l.cost_code ?? '—'}</td>
                    <td className="py-1.5 pr-3">{l.gl_account ?? <span className="rounded bg-red-50 px-1.5 text-xs font-medium text-red-800">unmapped</span>}</td>
                    <td className="py-1.5 text-right whitespace-nowrap tabular-nums">{formatMoney(l.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
          <p className="mt-2 text-right text-slate-600">
            <span className="font-semibold text-slate-900 tabular-nums">Total {formatMoney(p.payload.total_amount, p.payload.currency)}</span>
            <span className="block text-xs">tax {formatMoney(p.payload.tax_amount)}, shipping {formatMoney(p.payload.shipping_amount)}, discount {formatMoney(p.payload.discount_amount)}</span>
          </p>
        </div>
      </details>

      {p.mapping_changed && invoiceStatus !== 'exported' && (
        <Callout tone="warning" className="mt-3" testId="mapping-changed" title="An accounting mapping used by this invoice changed after it was approved.">
          <p>Someone other than the person who changed the mapping must confirm it before export.</p>
          {canExport && p.can_confirm_mapping && (
            <Button className="mt-2" disabled={busy} onClick={async () => {
              if (await ask({ title: 'Confirm the mapping changes?', body: 'You confirm that the changed vendor ID / GL accounts are correct for this bill. Your confirmation is recorded in the audit trail.', confirmLabel: 'Confirm mapping changes' })) confirmMapping.mutate()
            }}>Confirm mapping changes</Button>
          )}
        </Callout>
      )}
      {canExport && ev?.abandonable && (
        <div className="mt-3 space-y-2 rounded-lg border border-slate-200 p-3 text-sm">
          <label className="block">
            <span className="font-medium text-slate-700">Reason to abandon this export (at least 3 characters)</span>
            <input className={inputCls} value={abandonReason} onChange={(e) => setAbandonReason(e.target.value)} />
          </label>
          <Button variant="secondary" disabled={busy || abandonReason.trim().length < 3} onClick={async () => {
            if (await ask({ title: 'Abandon this export?', body: 'Only do this after checking in the accounting system that the bill was not created. The attempt stays in the history.', confirmLabel: 'Abandon export', destructive: true })) abandon.mutate()
          }}>Abandon export</Button>
        </div>
      )}

      {canExport && (invoiceStatus === 'approved' || p.can_export || p.can_manual_confirm) && (
        <div className="mt-4 space-y-3 border-t border-slate-100 pt-4">
          {invoiceStatus === 'approved' && (
            <Button className="w-full" icon={ClipboardCheck} disabled={!p.can_prepare || busy} onClick={async () => {
              if (await ask({ title: 'Mark ready for export?', body: `Checks the accounting mappings and marks this approved invoice (${formatMoney(p.payload.total_amount, p.payload.currency)}) ready for export.`, confirmLabel: 'Mark ready for export' })) prepare.mutate()
            }}>
              Prepare for export
            </Button>
          )}
          {p.can_export && (
            <Button className="w-full" icon={Send} loading={exportNow.isPending} disabled={busy} onClick={async () => {
              if (await ask({ title: `Create this bill in ${providerLabel(p.provider)}?`, body: `Bill ${p.payload.bill_number} for ${formatMoney(p.payload.total_amount, p.payload.currency)} to ${p.payload.vendor_name ?? 'the vendor'}. A retry never creates a second bill (idempotency key ${p.payload.idempotency_key}). No payment is made.`, confirmLabel: `Export ${formatMoney(p.payload.total_amount, p.payload.currency)}` })) exportNow.mutate()
            }}>
              {ev?.retryable ? 'Retry export' : 'Export to accounting'}
            </Button>
          )}
          {p.can_manual_confirm && (
            <div className="space-y-2">
              <label className="block text-sm">
                <span className="font-medium text-slate-700">Reference assigned by the accounting system</span>
                <input
                  className={`${inputCls} font-mono`}
                  value={reference}
                  onChange={(e) => setReference(e.target.value)}
                  aria-invalid={reference !== '' && !REF_PATTERN.test(reference.trim())}
                />
              </label>
              <Button
                className="w-full"
                disabled={busy || !REF_PATTERN.test(reference.trim())}
                onClick={async () => {
                  if (await ask({ title: 'Record this bill as imported?', body: `Reference “${reference.trim()}”. The invoice becomes exported and locked; corrections then need a controlled revision.`, confirmLabel: 'Record as imported' })) confirm.mutate()
                }}
              >
                Record as imported
              </Button>
            </div>
          )}
        </div>
      )}
      {mutationError ? <div className="mt-3"><ErrorState error={mutationError} /></div> : null}
    </Card>
  )
}
