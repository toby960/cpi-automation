import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Ban, Check, FileText, ListChecks, Loader2, PencilLine, Plus, ReceiptText, RefreshCw, Sparkles, Trash2, UserCheck } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { BackLink, Button, ButtonLink, Card, ErrorState, Loading, PageHeader, Skeleton, StatusBadge, TableScroll } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { ApiError, api } from '../../lib/api/client'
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
import { DocumentPreview } from './DocumentPreview'
import { Callout, inputCls } from '../invoices/kit'
import { fileSize } from '../invoices/kitUtils'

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
    <div className="space-y-5">
      <div>
        {back}
        <PageHeader
          title={d.original_filename}
          eyebrow={`Document · ${DOCUMENT_TYPE_LABELS[d.document_type]}`}
          icon={FileText}
          subtitle={
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <StatusBadge status={d.processing_status} />
              {processing && <Loader2 className="size-3.5 animate-spin text-amber-600" aria-hidden="true" />}
              <span className="text-sm">Uploaded {formatDate(d.created_at)}</span>
              <span aria-hidden="true" className="text-slate-300">·</span>
              <span className="text-sm">{fileSize(d.file_size)}</span>
              <span aria-hidden="true" className="text-slate-300">·</span>
              <span className="text-sm">via {humanize(d.source_channel).toLowerCase()}</span>
            </span>
          }
          actions={
            canReview && !processing && (d.processing_status !== 'completed' || d.can_rereview) ? (
              <Button variant="secondary" icon={RefreshCw} loading={reprocess.isPending} onClick={() => reprocess.mutate()}>
                {d.processing_status === 'failed' ? 'Retry extraction' : 'Re-run extraction'}
              </Button>
            ) : null
          }
        />
      </div>
      {reprocess.isError && <ErrorState error={reprocess.error} />}
      {d.related_entity_type === 'invoice' && d.related_entity_id ? (
        <Callout tone="success" action={<ButtonLink to={`/invoices/${d.related_entity_id}`} variant="secondary">Open the invoice</ButtonLink>}>
          An invoice was created from this document.
        </Callout>
      ) : canCreateInvoice && d.document_type === 'invoice' && ['completed', 'extracted'].includes(d.processing_status) && (
        missing.length === 0 ? (
          <Callout
            tone="info"
            icon={Sparkles}
            title="Extraction ready"
            action={<Button icon={ReceiptText} loading={createInvoice.isPending} onClick={() => createInvoice.mutate()}>Create invoice</Button>}
          >
            Create the invoice to match it against the PO and deliveries (it uses the saved values, not unsaved edits below).
            {createInvoice.isError && <div className="mt-2"><ErrorState error={createInvoice.error} /></div>}
          </Callout>
        ) : (
          // INV-04: never offer a button that is bound to fail.
          <Callout tone="warning" testId="not-creatable">
            <p>An invoice cannot be created from this extraction: {missing.join(' and ')}.</p>
            {d.processing_status === 'extracted' || d.can_rereview ? (
              <p className="mt-1">Correct the fields below and accept the extraction again.</p>
            ) : null}
            <p className="mt-1">
              Or key it in by hand from the original: <Link to={`/invoices/new?document=${d.id}`} className="font-medium underline">Enter invoice manually</Link>.
            </p>
          </Callout>
        )
      )}
      {d.last_error_safe && (
        <Callout tone="warning" role="alert">{d.last_error_safe}</Callout>
      )}

      <div className="grid gap-5 xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
        <section aria-label="Original document" className="min-w-0 xl:sticky xl:top-20 xl:self-start">
          <DocumentPreview documentId={d.id} contentType={d.content_type} filename={d.original_filename} sourceText={d.source_text} heightClass="h-[420px] sm:h-[520px] xl:h-[calc(100vh-11rem)]" />
        </section>
        <div className="min-w-0 space-y-5">
          {processing && (
            <Card title="Extraction" icon={Loader2}>
              <div role="status" className="text-slate-700">
                <p>
                  Extraction is {d.processing_status === 'queued' ? 'queued' : 'running'}… this page updates automatically.
                  {d.active_job && d.active_job.attempts > 0 && ` (attempt ${d.active_job.attempts} of ${d.active_job.max_attempts})`}
                </p>
                <div className="mt-3 space-y-2" aria-hidden="true">
                  <Skeleton className="h-4 w-2/3" />
                  <Skeleton className="h-4 w-1/2" />
                  <Skeleton className="h-4 w-3/4" />
                </div>
              </div>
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

function ExtractionFindings({ ext }: { ext: Extraction }) {
  const reasons = ext.review_reasons_json
  const human = ext.provider === 'human_review'
  const scores = Object.values(ext.confidence_json)
  const low = scores.filter((v) => v < CONFIDENCE_THRESHOLD).length
  return (
    <Card title={`Extraction v${ext.extraction_version}`} icon={human ? UserCheck : Sparkles}>
      <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
        <span>
          {human
            ? 'Confirmed by a reviewer'
            : `Machine extraction by ${ext.provider}${ext.model ? ` (${ext.model})` : ''}`}
        </span>
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">{humanize(ext.review_status)}</span>
        <span className="text-xs text-slate-500">schema {ext.schema_version}</span>
      </div>
      {!human && scores.length > 0 && (
        <div className="mt-3 grid grid-cols-3 gap-2 text-center">
          <div className="rounded-lg bg-slate-50 px-2 py-2"><p className="text-lg font-semibold text-slate-900 tabular-nums">{scores.length}</p><p className="text-xs text-slate-500">fields read</p></div>
          <div className={`rounded-lg px-2 py-2 ${low ? 'bg-amber-50' : 'bg-green-50'}`}><p className={`text-lg font-semibold tabular-nums ${low ? 'text-amber-800' : 'text-green-800'}`}>{low}</p><p className="text-xs text-slate-600">below {Math.round(CONFIDENCE_THRESHOLD * 100)}% confidence</p></div>
          <div className={`rounded-lg px-2 py-2 ${ext.validation_errors_json.length ? 'bg-red-50' : 'bg-slate-50'}`}><p className={`text-lg font-semibold tabular-nums ${ext.validation_errors_json.length ? 'text-red-800' : 'text-slate-900'}`}>{ext.validation_errors_json.length}</p><p className="text-xs text-slate-600">failed checks</p></div>
        </div>
      )}
      {reasons.length > 0 && (
        <Callout tone="warning" className="mt-3" title="Needs review because:">
          <ul className="ml-4 list-disc">
            {reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </Callout>
      )}
      {ext.validation_errors_json.length > 0 && (
        <Callout tone="danger" className="mt-3" title="Checks that failed (calculated by the system, not the AI):">
          <ul className="ml-4 list-disc">
            {ext.validation_errors_json.map((e) => (
              <li key={e.field + e.message}>{e.message}</li>
            ))}
          </ul>
        </Callout>
      )}
      {ext.warnings_json.length > 0 && (
        <details className="mt-3 rounded-lg border border-slate-200 px-3 py-2 text-sm">
          <summary className="min-h-11 cursor-pointer content-center font-medium text-slate-700 md:min-h-0">Extractor warnings ({ext.warnings_json.length})</summary>
          {/* Warnings come from untrusted document/AI text: rendered as plain text only. */}
          <ul className="mt-2 ml-5 list-disc text-slate-700">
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

/** Per-field confidence: a small meter plus the value as text. Missing and low values are called out in words. */
function ConfidenceTag({ score, id }: { score: number | undefined; id: string }) {
  if (score === undefined) return null
  const pct = Math.round(score * 100)
  if (score === 0) return <span id={id} className="text-xs font-semibold text-red-700">Not found</span>
  const low = score < CONFIDENCE_THRESHOLD
  return (
    <span id={id} className="inline-flex items-center gap-1.5">
      <span aria-hidden="true" className="relative h-1.5 w-10 overflow-hidden rounded-full bg-slate-200">
        <span className={`absolute inset-y-0 left-0 rounded-full ${low ? 'bg-amber-500' : 'bg-green-500'}`} style={{ width: `${pct}%` }} />
      </span>
      <span className={`text-xs tabular-nums ${low ? 'font-semibold text-amber-800' : 'text-slate-500'}`}>{low ? `Low confidence (${pct}%)` : `${pct}%`}</span>
    </span>
  )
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
        <p className="text-sm text-slate-600">This document type has no structured fields. Review the original manually.</p>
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
    <Card title={editable ? 'Review and correct' : 'Extracted fields'} icon={editable ? PencilLine : ListChecks} description={editable ? 'Highlighted fields need a closer look. Values are saved only when you accept.' : undefined}>
      <fieldset disabled={!editable || review.isPending} className="min-w-0 space-y-4">
        <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,13rem),1fr))] gap-x-3 gap-y-2">
          {headerFields.map((f) => {
            const id = `ext-${f.name}`
            const err = touched ? fieldError(f.kind, header[f.name] ?? '') : null
            const score = ext.confidence_json[f.name]
            const flagged = score !== undefined && score < CONFIDENCE_THRESHOLD
            const failed = ext.validation_errors_json.some((v) => v.field === f.name)
            const attention = (flagged || failed) && editable
            return (
              <div key={f.name} className={`min-w-0 rounded-lg p-2 transition-colors ${attention ? 'bg-amber-50 ring-1 ring-amber-300' : ''}`}>
                <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5">
                  <label htmlFor={id} className="flex items-center gap-1 text-sm font-medium text-slate-700">
                    {f.label}
                    {f.critical && <span className="sr-only"> (critical)</span>}
                    {f.critical && <span aria-hidden="true" title="Critical field" className="size-1.5 rounded-full bg-accent-500" />}
                  </label>
                  <ConfidenceTag score={score} id={`${id}-conf`} />
                </div>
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
                  aria-describedby={score !== undefined ? `${id}-conf` : undefined}
                  className={`${inputCls} ${f.kind === 'money' ? 'text-right tabular-nums' : ''}`}
                />
                {err && <p className="mt-1 text-xs text-red-700">{err}</p>}
                {attention && !err && <p className="mt-1 text-xs text-amber-800">Check this value against the original.</p>}
              </div>
            )
          })}
        </div>

        <TableScroll label="Line items">
          <table className="w-full min-w-[34rem] text-left text-sm">
            <caption className="mb-2 text-left text-sm font-semibold text-slate-900">Line items</caption>
            <thead className="text-slate-600">
              <tr>
                {lineColumns.map((c) => (
                  <th key={c.name} scope="col" className={`pr-2 pb-1 ${c.kind === 'text' ? '' : 'text-right'}`}>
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
                        className={`min-h-11 w-full rounded-md border border-slate-300 bg-surface px-2 py-1 disabled:bg-slate-50 disabled:text-slate-600 md:min-h-8 ${c.name === 'description' ? 'min-w-44' : c.kind === 'text' ? 'min-w-16' : 'min-w-20 text-right tabular-nums'}`}
                      />
                    </td>
                  ))}
                  {editable && (
                    <td>
                      <Button variant="ghost" size="sm" icon={Trash2} onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}>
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
              size="sm"
              icon={Plus}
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
                className={`${inputCls} resize-y`}
              />
              <span className="text-xs text-slate-500">
                Required to reject, or to accept amounts that do not reconcile as issued by the supplier.
              </span>
            </label>
            {serverError && (
              <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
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
              <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-amber-200" data-testid="accept-blockers">
                To accept, add {blockers.join(' and ')}. If the supplier really sent no number, reject the document and ask for a corrected invoice.
              </p>
            )}
            <div className="-mx-5 -mb-5 flex flex-wrap items-center gap-2 rounded-b-xl border-t border-slate-200 bg-slate-50 px-5 py-4">
              <Button
                icon={Check}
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
                icon={Ban}
                className="text-red-700 hover:border-red-300 hover:bg-red-50"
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
              <span className="text-xs text-slate-500 sm:ml-auto">The original file is never changed.</span>
            </div>
          </>
        )}
      </fieldset>
    </Card>
  )
}

