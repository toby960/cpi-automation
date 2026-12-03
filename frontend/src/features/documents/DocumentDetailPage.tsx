import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { Button, Card, ErrorState, Loading, PageHeader, StatusBadge } from '../../components/ui'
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
  const createInvoice = useMutation({
    mutationFn: () => api.post<{ id: string }>('/invoices/from-document', { document_id: id }),
    onSuccess: (inv) => navigate(`/invoices/${inv.id}`),
  })

  const back = (
    <Link to="/documents" className="text-sm text-blue-800 underline">
      ← Documents
    </Link>
  )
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
          canReview && !processing && d.processing_status !== 'completed' ? (
            <Button variant="secondary" disabled={reprocess.isPending} onClick={() => reprocess.mutate()}>
              {d.processing_status === 'failed' ? 'Retry extraction' : 'Re-run extraction'}
            </Button>
          ) : null
        }
      />
      {reprocess.isError && <ErrorState error={reprocess.error} />}
      {canCreateInvoice && d.document_type === 'invoice' && ['completed', 'extracted'].includes(d.processing_status) && (
        <div className="flex flex-wrap items-center gap-3 rounded border border-blue-200 bg-blue-50 p-3 text-sm">
          <span>This invoice's extraction is ready. Create the invoice to match it against the PO and deliveries.</span>
          <Button disabled={createInvoice.isPending} onClick={() => createInvoice.mutate()}>Create invoice</Button>
          {createInvoice.isError && <ErrorState error={createInvoice.error} />}
        </div>
      )}
      {d.last_error_safe && (
        <p role="alert" className="rounded border border-amber-300 bg-amber-50 p-3 text-sm">
          {d.last_error_safe}
        </p>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Original document">
          <Preview documentId={d.id} contentType={d.content_type} filename={d.original_filename} />
        </Card>
        <div className="space-y-4">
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
              editable={canReview && REVIEWABLE.has(d.processing_status)}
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
  if (blob.isError) return <ErrorState error={blob.error} onRetry={() => blob.refetch()} />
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
    onSuccess: (updated) => {
      qc.setQueryData(['documents', 'detail', doc.id], updated)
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
  const serverError = review.error instanceof ApiError ? review.error : null
  const serverDetails = Array.isArray(serverError?.details)
    ? (serverError.details as { field?: string; message?: string; msg?: string }[])
    : []

  return (
    <Card title={editable ? 'Review and correct' : 'Extracted fields'}>
      <fieldset disabled={!editable || review.isPending} className="space-y-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {headerFields.map((f) => {
            const id = `ext-${f.name}`
            const err = touched ? fieldError(f.kind, header[f.name] ?? '') : null
            return (
              <div key={f.name}>
                <label htmlFor={id} className="flex items-center justify-between text-sm font-medium text-slate-700">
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
                  className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5 aria-[invalid]:border-red-500 disabled:bg-slate-50"
                />
                {err && <p className="mt-1 text-xs text-red-700">{err}</p>}
              </div>
            )
          })}
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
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
                        className={`w-full rounded border border-slate-300 px-1.5 py-1 disabled:bg-slate-50 ${c.kind === 'text' ? 'min-w-40' : 'w-24'}`}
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
        </div>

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
            <div className="flex flex-wrap gap-2">
              <Button
                disabled={errors.length > 0}
                onClick={() => {
                  setTouched(true)
                  if (window.confirm('Confirm these values as the reviewed extraction?')) review.mutate('accept')
                }}
              >
                Accept extraction
              </Button>
              <Button
                variant="secondary"
                onClick={() => {
                  if (window.confirm('Reject this document as unusable?')) review.mutate('reject')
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
