import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { BackLink, Button, Card, ErrorState, Loading, PageHeader, StatusBadge, TableScroll } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { ApiError, api, apiBlob } from '../../lib/api/client'
import type { DocumentDetail, Extraction } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, humanize } from '../../lib/formatting/format'
import {
  CONFIDENCE_THRESHOLD,
  DOCUMENT_TYPE_LABELS,
  HEADER_FIELDS,
  LINE_COLUMNS,
  fieldError,
  invoiceGaps,
  toApiValue,
} from './documentFields'

const ACTIVE = new Set(['queued', 'processing'])
const REVIEWABLE = new Set(['extracted', 'needs_review'])

export function DocumentDetailPage() {
  const { id = '' } = useParams()
  const qc = useQueryClient()
  const canReview = usePermission('documents:review')
  const key = ['documents', 'detail', id]
  const doc = useQuery({
    queryKey: key,
    queryFn: () => api.get<DocumentDetail>(`/documents/${id}`),
    refetchInterval: (q) => (q.state.data && ACTIVE.has(q.state.data.processing_status) ? 2500 : false),
  })
  const reprocess = useMutation({
    mutationFn: () => api.post(`/documents/${id}/process`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['documents'] }),
  })
  const navigate = useNavigate()
  const canCreateInvoice = usePermission('invoices:manage')
  const toast = useToast()
  const createInvoice = useMutation({
    mutationFn: () => api.post<{ id: string; invoice_number: string }>('/invoices/from-document', { document_id: id }),
    onSuccess: (inv) => {
      toast(`Invoice ${inv.invoice_number} created and matched.`)
      navigate(`/invoices/${inv.id}`)
    },
  })

  const back = <BackLink to="/documents">Documents</BackLink>
  if (doc.isPending) return <Loading />
  if (doc.isError)
    return (
      <div className="space-y-3">
        {back}
        <ErrorState error={doc.error} onRetry={() => doc.refetch()} />
      </div>
    )

  const d = doc.data
  const ext = d.latest_extraction
  const processing = ACTIVE.has(d.processing_status)
  const missing = ext ? invoiceGaps(ext.extracted_json) : []

  return (
    <div className="space-y-4">
      {back}
      <PageHeader
        title={d.original_filename}
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            {DOCUMENT_TYPE_LABELS[d.document_type]} <StatusBadge status={d.processing_status} />
            <span className="text-sm">Uploaded {formatDate(d.created_at)}</span>
          </span>
        }
        actions={
          canReview && !processing && (d.processing_status !== 'completed' || d.can_rereview) ? (
            <Button variant="secondary" disabled={reprocess.isPending} onClick={() => reprocess.mutate()}>
              {d.processing_status === 'failed' ? 'Retry extraction' : 'Re-run extraction'}
            </Button>
          ) : null
        }
      />
      {reprocess.isError && <ErrorState error={reprocess.error} />}
      {d.related_entity_type === 'invoice' && d.related_entity_id ? (
        <p className="rounded border border-green-300 bg-green-50 p-3 text-sm">
          An invoice was created from this document. <Link to={`/invoices/${d.related_entity_id}`} className="text-blue-800 underline">Open the invoice</Link>
        </p>
      ) : canCreateInvoice && d.document_type === 'invoice' && ['completed', 'extracted'].includes(d.processing_status) && (
        missing.length === 0 ? (
          <div className="flex flex-wrap items-center gap-3 rounded border border-blue-200 bg-blue-50 p-3 text-sm">
            <span>This invoice's extraction is ready. Create the invoice to match it against the PO and deliveries (it uses the saved values, not unsaved edits below).</span>
            <Button disabled={createInvoice.isPending} onClick={() => createInvoice.mutate()}>Create invoice</Button>
            {createInvoice.isError && <ErrorState error={createInvoice.error} />}
          </div>
        ) : (
          // INV-04: never offer a button that is bound to fail.
          <div className="rounded border border-amber-300 bg-amber-50 p-3 text-sm" data-testid="not-creatable">
            <p>An invoice cannot be created from this extraction: {missing.join(' and ')}.</p>
            {d.processing_status === 'extracted' || d.can_rereview ? (
              <p className="mt-1">Correct the fields below and accept the extraction again.</p>
            ) : null}
            <p className="mt-1">
              Or key it in by hand from the original: <Link to={`/invoices/new?document=${d.id}`} className="text-blue-800 underline">Enter invoice manually</Link>.
            </p>
          </div>
        )
      )}
      {d.last_error_safe && (
        <p role="alert" className="rounded border border-amber-300 bg-amber-50 p-3 text-sm">
          {d.last_error_safe}
        </p>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <Card title="Original document">
          <Preview documentId={d.id} contentType={d.content_type} filename={d.original_filename} />
        </Card>
        <div className="min-w-0 space-y-4">
          {processing && (
            <Card title="Extraction">
              <p role="status" className="text-slate-700">
                Extraction is {d.processing_status === 'queued' ? 'queued' : 'running'}… this page updates automatically.
                {d.active_job && d.active_job.attempts > 0 && ` (attempt ${d.active_job.attempts} of ${d.active_job.max_attempts})`}
              </p>
            </Card>
          )}
          {ext && <ExtractionFindings ext={ext} />}
          {ext && !processing && (
            <ExtractionEditor
              key={ext.id}
              doc={d}
              ext={ext}
              editable={canReview && (REVIEWABLE.has(d.processing_status) || Boolean(d.can_rereview))}
            />
          )}
        </div>
      </div>
    </div>
  )
}

function Preview({ documentId, contentType, filename }: { documentId: string; contentType: string; filename: string }) {
  // Load as a Blob through the authenticated API so the preview uses the same
  // tenant-checked endpoint as downloads, without exposing a storage URL.
  const blob = useQuery({
    queryKey: ['documents', 'content', documentId],
    queryFn: () => apiBlob(`/documents/${documentId}/content`),
    staleTime: Infinity,
  })
  const url = useMemo(() => (blob.data ? URL.createObjectURL(blob.data) : null), [blob.data])
  useEffect(() => () => {
    if (url) URL.revokeObjectURL(url)
  }, [url])

  if (blob.isPending) return <Loading label="Loading document…" />
  if (blob.isError) {
    if (blob.error instanceof ApiError && (blob.error.status === 404 || blob.error.status === 410)) {
      return <p className="rounded border border-amber-300 bg-amber-50 p-3 text-sm">The original file is unavailable (it may not have been stored in this environment). The extracted fields are still shown.</p>
    }
    return <ErrorState error={blob.error} onRetry={() => blob.refetch()} />
  }
  if (!url) return null
  return (
    <div className="space-y-2">
      {contentType === 'application/pdf' ? (
        <object data={url} type="application/pdf" className="h-[600px] w-full rounded border" aria-label={filename}>
          <p className="text-sm">Preview unavailable in this browser.</p>
        </object>
      ) : (
        <img src={url} alt={`Uploaded document ${filename}`} className="max-h-[600px] rounded border" />
      )}
      <a href={url} download={filename} className="text-sm text-blue-800 underline">
        Download original
      </a>
    </div>
  )
}

function ExtractionFindings({ ext }: { ext: Extraction }) {
  const reasons = ext.review_reasons_json
  return (
    <Card title={`Extraction v${ext.extraction_version}`}>
      <p className="text-sm text-slate-600">
        {ext.provider === 'human_review'
          ? 'Confirmed by a reviewer'
          : `Machine extraction by ${ext.provider}${ext.model ? ` (${ext.model})` : ''}`}{' '}
        · {humanize(ext.review_status)} · schema {ext.schema_version}
      </p>
      {reasons.length > 0 && (
        <div className="mt-3 rounded border border-amber-300 bg-amber-50 p-3 text-sm">
          <p className="font-medium">Needs review because:</p>
          <ul className="ml-5 list-disc">
            {reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
      )}
      {ext.validation_errors_json.length > 0 && (
        <div className="mt-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          <p className="font-medium">Checks that failed (calculated by the system, not the AI):</p>
          <ul className="ml-5 list-disc">
            {ext.validation_errors_json.map((e) => (
              <li key={e.field + e.message}>{e.message}</li>
            ))}
          </ul>
        </div>
      )}
      {ext.warnings_json.length > 0 && (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer">Extractor warnings ({ext.warnings_json.length})</summary>
          {/* Warnings come from untrusted document/AI text: rendered as plain text only. */}
          <ul className="ml-5 list-disc text-slate-700">
            {ext.warnings_json.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </details>
      )}
    </Card>
  )
}

type Row = Record<string, string>

function asString(v: unknown): string {
  return v === null || v === undefined ? '' : String(v)
}

function ConfidenceTag({ score, critical }: { score: number | undefined; critical?: boolean }) {
  if (score === undefined) return null
  if (score === 0) return <span className="text-xs font-medium text-red-700">Not found</span>
  if (score < CONFIDENCE_THRESHOLD)
    return <span className="text-xs font-medium text-amber-800">Low confidence ({Math.round(score * 100)}%)</span>
  if (critical) return <span className="text-xs text-slate-500">{Math.round(score * 100)}%</span>
  return null
}

function ExtractionEditor({ doc, ext, editable }: { doc: DocumentDetail; ext: Extraction; editable: boolean }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const headerFields = HEADER_FIELDS[doc.document_type] ?? []
  const lineColumns = LINE_COLUMNS[doc.document_type] ?? []
  const data = ext.extracted_json ?? {}
  const [header, setHeader] = useState<Row>(() =>
    Object.fromEntries(headerFields.map((f) => [f.name, asString(data[f.name])])),
  )
  const [lines, setLines] = useState<Row[]>(() =>
    ((data.line_items as Record<string, unknown>[] | undefined) ?? []).map((li) =>
      Object.fromEntries(lineColumns.map((c) => [c.name, asString(li[c.name])])),
    ),
  )
  const [reason, setReason] = useState('')
  const [touched, setTouched] = useState(false)

  const review = useMutation({
    mutationFn: (decision: 'accept' | 'reject') => {
      const payload: Record<string, unknown> = { document_type: doc.document_type }
      for (const f of headerFields) payload[f.name] = toApiValue(f.kind, header[f.name] ?? '')
      payload.line_items = lines.map((row) =>
        Object.fromEntries(lineColumns.map((c) => [c.name, toApiValue(c.kind, row[c.name] ?? '')])),
      )
      return api.post<DocumentDetail>(`/documents/${doc.id}/review`, {
        base_extraction_id: ext.id,
        decision,
        data: decision === 'accept' ? payload : undefined,
        reason: reason.trim() || undefined,
      })
    },
    onSuccess: (updated, decision) => {
      qc.setQueryData(['documents', 'detail', doc.id], updated)
      toast(decision === 'accept' ? 'Extraction accepted as reviewed.' : 'Document rejected as unusable.')
      return qc.invalidateQueries({ queryKey: ['documents', 'list'] })
    },
  })

  if (headerFields.length === 0) {
    return (
      <Card title="Review">
        <p className="text-sm text-slate-700">This document type has no structured fields. Review the original manually.</p>
      </Card>
    )
  }

  const errors = [
    ...headerFields.map((f) => fieldError(f.kind, header[f.name] ?? '')),
    ...lines.flatMap((row) => lineColumns.map((c) => fieldError(c.kind, row[c.name] ?? ''))),
  ].filter(Boolean)
  // INV-04: an invoice extraction without a number or lines cannot become an invoice, so it cannot be accepted.
  const blockers = doc.document_type === 'invoice' ? invoiceGaps({ invoice_number: header.invoice_number, total_amount: header.total_amount, line_items: lines }) : []
  const serverError = review.error instanceof ApiError ? review.error : null
  const serverDetails = Array.isArray(serverError?.details)
    ? (serverError.details as { field?: string; message?: string; msg?: string }[])
    : []

  return (
    <Card title={editable ? 'Review and correct' : 'Extracted fields'}>
      <fieldset disabled={!editable || review.isPending} className="min-w-0 space-y-4">
        <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,13rem),1fr))] gap-3">
          {headerFields.map((f) => {
            const id = `ext-${f.name}`
            const err = touched ? fieldError(f.kind, header[f.name] ?? '') : null
            return (
              <div key={f.name} className="min-w-0">
                <label htmlFor={id} className="flex flex-wrap items-center justify-between gap-x-2 text-sm font-medium text-slate-700">
                  <span>
                    {f.label}
                    {f.critical && <span className="sr-only"> (critical)</span>}
                  </span>
                  <ConfidenceTag score={ext.confidence_json[f.name]} critical={f.critical} />
                </label>
                <input
                  id={id}
                  value={header[f.name] ?? ''}
                  inputMode={f.kind === 'money' || f.kind === 'int' ? 'decimal' : undefined}
                  placeholder={f.kind === 'date' ? 'YYYY-MM-DD' : undefined}
                  onChange={(e) => {
                    setTouched(true)
                    setHeader((h) => ({ ...h, [f.name]: e.target.value }))
                  }}
                  aria-invalid={err ? true : undefined}
                  className="mt-1 min-h-11 w-full min-w-0 rounded border md:min-h-0 border-slate-300 px-2 py-1.5 aria-[invalid]:border-red-500 disabled:bg-slate-50"
                />
                {err && <p className="mt-1 text-xs text-red-700">{err}</p>}
              </div>
            )
          })}
        </div>

        <TableScroll label="Line items">
          <table className="w-full min-w-[40rem] text-left text-sm">
            <caption className="mb-1 text-left font-medium">Line items</caption>
            <thead className="text-slate-600">
              <tr>
                {lineColumns.map((c) => (
                  <th key={c.name} scope="col" className="pr-2 font-medium">
                    {c.label}
                  </th>
                ))}
                {editable && <th scope="col" className="sr-only">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {lines.map((row, i) => (
                <tr key={i}>
                  {lineColumns.map((c) => (
                    <td key={c.name} className="py-1 pr-2">
                      <input
                        aria-label={`Line ${i + 1} ${c.label}`}
                        value={row[c.name] ?? ''}
                        onChange={(e) =>
                          setLines((ls) => ls.map((r, j) => (j === i ? { ...r, [c.name]: e.target.value } : r)))
                        }
                        inputMode={c.kind === 'money' || c.kind === 'int' ? 'decimal' : undefined}
                        className={`w-full rounded border border-slate-300 px-1.5 py-1 disabled:bg-slate-50 ${c.kind === 'text' ? 'min-w-48' : 'min-w-24 text-right tabular-nums'}`}
                      />
                    </td>
                  ))}
                  {editable && (
                    <td>
                      <Button variant="secondary" onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}>
                        Remove
                      </Button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
          {editable && (
            <Button
              variant="secondary"
              className="mt-2"
              onClick={() => setLines((ls) => [...ls, Object.fromEntries(lineColumns.map((c) => [c.name, '']))])}
            >
              Add line
            </Button>
          )}
        </TableScroll>

        {editable && (
          <>
            <label className="block text-sm">
              <span className="font-medium text-slate-700">Reviewer note / reason</span>
              <textarea
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                rows={2}
                className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5"
              />
              <span className="text-xs text-slate-500">
                Required to reject, or to accept amounts that do not reconcile as issued by the supplier.
              </span>
            </label>
            {serverError && (
              <div role="alert" className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">
                <p>{serverError.message}</p>
                {serverDetails.length > 0 && (
                  <ul className="ml-5 list-disc">
                    {serverDetails.map((e, i) => (
                      <li key={i}>
                        {e.field ? `${e.field}: ` : ''}
                        {e.message ?? e.msg}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
            {blockers.length > 0 && (
              <p className="text-sm text-amber-900" data-testid="accept-blockers">
                To accept, add {blockers.join(' and ')}. If the supplier really sent no number, reject the document and ask for a corrected invoice.
              </p>
            )}
            <div className="flex flex-wrap gap-2">
              <Button
                disabled={errors.length > 0 || blockers.length > 0}
                onClick={async () => {
                  setTouched(true)
                  const ok = await confirm({
                    title: 'Accept the reviewed extraction?',
                    body: `These values become the reviewed record for ${doc.original_filename}${header.total_amount ? ` (total ${header.total_amount}${header.currency ? ` ${header.currency}` : ''})` : ''}. The original file is not changed.`,
                    confirmLabel: 'Accept extraction',
                  })
                  if (ok) review.mutate('accept')
                }}
              >
                Accept extraction
              </Button>
              <Button
                variant="secondary"
                onClick={async () => {
                  const ok = await confirm({
                    title: 'Reject this document as unusable?',
                    body: 'No invoice or quotation can be created from it. The original stays on record.',
                    confirmLabel: 'Reject document',
                    destructive: true,
                  })
                  if (ok) review.mutate('reject')
                }}
              >
                Reject document
              </Button>
            </div>
          </>
        )}
      </fieldset>
    </Card>
  )
}

