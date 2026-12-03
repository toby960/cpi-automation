import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { Button, Card, ErrorState, Loading, StatusBadge } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { ExportPreview } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize } from '../../lib/formatting/format'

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
    onChanged()
  }
  const prepare = useMutation({
    mutationFn: () => api.post<ExportPreview>(`/invoices/${invoiceId}/prepare-export`, { version: invoiceVersion }),
    onSuccess: after,
  })
  const exportNow = useMutation({
    mutationFn: () => api.post<ExportPreview>(`/invoices/${invoiceId}/export`),
    onSuccess: after,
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
    },
  })

  // When a background export finishes, refresh the invoice (status, external ID).
  const lastStatus = useRef<string | undefined>(undefined)
  const eventStatus = q.data?.event?.status
  useEffect(() => {
    if (lastStatus.current && lastStatus.current !== eventStatus) onChanged()
    lastStatus.current = eventStatus
  }, [eventStatus, onChanged])

  if (q.isPending) return <Loading label="Loading export preview…" />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const p = q.data
  const ev = p.event
  const busy = prepare.isPending || exportNow.isPending || confirm.isPending
  const mutationError = prepare.error ?? exportNow.error ?? confirm.error

  return (
    <Card title="Accounting export">
      <p className="text-sm text-slate-700">
        Connection: <strong>{humanize(p.provider)}</strong>
        {p.provider === 'mock' && ' (development stand-in; no real accounting system)'}. Exporting creates a bill only; no payment is made.
      </p>

      {ev && (
        <div className="mt-2 rounded border border-slate-200 p-3 text-sm" data-testid="export-event">
          <p className="flex flex-wrap items-center gap-2">
            <StatusBadge status={ev.status} />
            {ev.in_progress && <span>Sending to the accounting system…</span>}
            {ev.status === 'confirmed' && (
              <span>
                Bill <strong data-testid="external-id">{ev.external_id}</strong> created {formatDate(ev.confirmed_at)}
                {ev.reconciled ? ' (found by reconciliation after a timeout; not created twice)' : ''}
              </span>
            )}
            {ev.status === 'unknown' && !ev.in_progress && <span>The last attempt timed out. A retry checks the accounting system first, so it cannot create a second bill.</span>}
            <span className="text-slate-600">· {ev.attempt_count} attempt{ev.attempt_count === 1 ? '' : 's'}</span>
          </p>
          {ev.last_error_safe && <p className="mt-1 text-red-800">Last error: {ev.last_error_safe}</p>}
        </div>
      )}

      {p.issues.length > 0 && invoiceStatus !== 'exported' && (
        <div className="mt-3 rounded border border-amber-300 bg-amber-50 p-3 text-sm" role="status">
          <p className="font-medium">Not ready for export:</p>
          <ul className="list-disc pl-5">{p.issues.map((i) => <li key={i}>{i}</li>)}</ul>
          <p className="mt-1">Mappings are managed on the <Link to="/accounting" className="text-blue-800 underline">Accounting</Link> page.</p>
        </div>
      )}

      <details className="mt-3 text-sm">
        <summary className="cursor-pointer font-medium">Bill preview (what will be sent)</summary>
        <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
          <dt className="text-slate-600">Vendor reference</dt><dd>{p.payload.vendor_ref ?? '—'} ({p.payload.vendor_name ?? 'no vendor'})</dd>
          <dt className="text-slate-600">Bill number / date</dt><dd>{p.payload.bill_number} · {formatDate(p.payload.bill_date)}</dd>
          <dt className="text-slate-600">Project / PO</dt><dd>{p.payload.project_code ?? '—'} / {p.payload.purchase_order_number ?? '—'}</dd>
          <dt className="text-slate-600">Idempotency key</dt><dd className="break-all font-mono text-xs">{p.payload.idempotency_key}</dd>
        </dl>
        <table className="mt-2 min-w-full text-left">
          <thead className="text-slate-600">
            <tr>{['Line', 'Description', 'Cost code', 'GL account', 'Amount'].map((h) => <th key={h} scope="col" className="py-1 pr-3 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody>
            {p.payload.lines.map((l) => (
              <tr key={l.line_number} className="border-t border-slate-100">
                <td className="py-1 pr-3">{l.line_number}</td>
                <td className="py-1 pr-3">{l.description}</td>
                <td className="py-1 pr-3">{l.cost_code ?? '—'}</td>
                <td className="py-1 pr-3">{l.gl_account ?? <span className="text-red-800">unmapped</span>}</td>
                <td className="py-1 pr-3 tabular-nums">{formatMoney(l.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-1">Total {formatMoney(p.payload.total_amount, p.payload.currency)} (tax {formatMoney(p.payload.tax_amount)}, shipping {formatMoney(p.payload.shipping_amount)}, discount {formatMoney(p.payload.discount_amount)})</p>
      </details>

      {canExport && (
        <div className="mt-3 flex flex-wrap items-end gap-2">
          {invoiceStatus === 'approved' && (
            <Button disabled={!p.can_prepare || busy} onClick={() => window.confirm('Mark this approved invoice ready for export?') && prepare.mutate()}>
              Prepare for export
            </Button>
          )}
          {p.can_export && (
            <Button disabled={busy} onClick={() => window.confirm(`Create this bill in ${humanize(p.provider)}?`) && exportNow.mutate()}>
              {ev?.retryable ? 'Retry export' : 'Export to accounting'}
            </Button>
          )}
          {p.can_manual_confirm && (
            <>
              <label className="text-sm">
                <span className="block text-slate-700">Reference assigned by the accounting system</span>
                <input
                  className="mt-1 w-64 rounded border border-slate-300 px-2 py-1.5"
                  value={reference}
                  onChange={(e) => setReference(e.target.value)}
                  aria-invalid={reference !== '' && !REF_PATTERN.test(reference.trim())}
                />
              </label>
              <Button
                disabled={busy || !REF_PATTERN.test(reference.trim())}
                onClick={() => window.confirm('Record this bill as imported? The invoice becomes exported and locked.') && confirm.mutate()}
              >
                Record as imported
              </Button>
            </>
          )}
        </div>
      )}
      {mutationError ? <ErrorState error={mutationError} /> : null}
    </Card>
  )
}
