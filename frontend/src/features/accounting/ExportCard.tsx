import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { Button, Card, ErrorState, Loading, StatusBadge, TableScroll } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api } from '../../lib/api/client'
import type { ExportPreview } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, providerLabel } from '../../lib/formatting/format'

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

  return (
    <Card title="Accounting export">
      <p className="text-sm text-slate-700">
        Connection: <strong>{providerLabel(p.provider)}</strong>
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
        <TableScroll label="Bill lines" className="mt-2">
        <table className="min-w-full text-left">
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
        </TableScroll>
        <p className="mt-1">Total {formatMoney(p.payload.total_amount, p.payload.currency)} (tax {formatMoney(p.payload.tax_amount)}, shipping {formatMoney(p.payload.shipping_amount)}, discount {formatMoney(p.payload.discount_amount)})</p>
      </details>

      {p.mapping_changed && invoiceStatus !== 'exported' && (
        <div className="mt-3 rounded border border-amber-300 bg-amber-50 p-3 text-sm" data-testid="mapping-changed">
          <p className="font-medium">An accounting mapping used by this invoice changed after it was approved.</p>
          <p className="mt-1">Someone other than the person who changed the mapping must confirm it before export.</p>
          {canExport && p.can_confirm_mapping && (
            <Button className="mt-2" disabled={busy} onClick={async () => {
              if (await ask({ title: 'Confirm the mapping changes?', body: 'You confirm that the changed vendor ID / GL accounts are correct for this bill. Your confirmation is recorded in the audit trail.', confirmLabel: 'Confirm mapping changes' })) confirmMapping.mutate()
            }}>Confirm mapping changes</Button>
          )}
        </div>
      )}
      {canExport && ev?.abandonable && (
        <div className="mt-3 flex flex-wrap items-end gap-2 rounded border border-slate-200 p-3 text-sm">
          <label className="w-full sm:w-auto">
            <span className="block text-slate-700">Reason to abandon this export (at least 3 characters)</span>
            <input className="mt-1 min-h-11 w-full rounded border border-slate-300 px-2 py-1.5 sm:w-72 md:min-h-0" value={abandonReason} onChange={(e) => setAbandonReason(e.target.value)} />
          </label>
          <Button variant="secondary" disabled={busy || abandonReason.trim().length < 3} onClick={async () => {
            if (await ask({ title: 'Abandon this export?', body: 'Only do this after checking in the accounting system that the bill was not created. The attempt stays in the history.', confirmLabel: 'Abandon export', destructive: true })) abandon.mutate()
          }}>Abandon export</Button>
        </div>
      )}

      {canExport && (
        <div className="mt-3 flex flex-wrap items-end gap-2">
          {invoiceStatus === 'approved' && (
            <Button disabled={!p.can_prepare || busy} onClick={async () => {
              if (await ask({ title: 'Mark ready for export?', body: `Checks the accounting mappings and marks this approved invoice (${formatMoney(p.payload.total_amount, p.payload.currency)}) ready for export.`, confirmLabel: 'Mark ready for export' })) prepare.mutate()
            }}>
              Prepare for export
            </Button>
          )}
          {p.can_export && (
            <Button disabled={busy} onClick={async () => {
              if (await ask({ title: `Create this bill in ${providerLabel(p.provider)}?`, body: `Bill ${p.payload.bill_number} for ${formatMoney(p.payload.total_amount, p.payload.currency)} to ${p.payload.vendor_name ?? 'the vendor'}. A retry never creates a second bill (idempotency key ${p.payload.idempotency_key}). No payment is made.`, confirmLabel: `Export ${formatMoney(p.payload.total_amount, p.payload.currency)}` })) exportNow.mutate()
            }}>
              {ev?.retryable ? 'Retry export' : 'Export to accounting'}
            </Button>
          )}
          {p.can_manual_confirm && (
            <>
              <label className="text-sm">
                <span className="block text-slate-700">Reference assigned by the accounting system</span>
                <input
                  className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5 sm:w-64"
                  value={reference}
                  onChange={(e) => setReference(e.target.value)}
                  aria-invalid={reference !== '' && !REF_PATTERN.test(reference.trim())}
                />
              </label>
              <Button
                disabled={busy || !REF_PATTERN.test(reference.trim())}
                onClick={async () => {
                  if (await ask({ title: 'Record this bill as imported?', body: `Reference “${reference.trim()}”. The invoice becomes exported and locked; corrections then need a controlled revision.`, confirmLabel: 'Record as imported' })) confirm.mutate()
                }}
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
