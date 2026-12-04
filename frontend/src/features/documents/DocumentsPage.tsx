import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useRef, useState } from 'react'
import { CheckCircle2, CloudUpload, Copy, FileImage, FileText, Files, Loader2, Lock } from 'lucide-react'
import { Link } from 'react-router'

import { Button, Empty, ErrorState, Loading, PageHeader, Pagination, StatusBadge, TableScroll } from '../../components/ui'
import { ApiError, api } from '../../lib/api/client'
import type { DocumentSummary, DocumentType, Page } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, humanize } from '../../lib/formatting/format'
import { FilterChips, inputCls } from '../invoices/kit'
import { fileSize } from '../invoices/kitUtils'
import { DOCUMENT_TYPE_LABELS } from './documentFields'

const PAGE_SIZE = 25
const MAX_MB = 25
const ACTIVE = new Set(['queued', 'processing'])
const ACCEPTED = ['application/pdf', 'image/png', 'image/jpeg']
const STATUS_FILTERS = ['queued', 'processing', 'extracted', 'needs_review', 'completed', 'failed']

export function DocumentsPage() {
  const qc = useQueryClient()
  const canUpload = usePermission('documents:upload')
  const canReadAll = usePermission('documents:read')
  const [offset, setOffset] = useState(0)
  const [status, setStatus] = useState('')
  const [docType, setDocType] = useState<DocumentType>('invoice')
  const [fileError, setFileError] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ text: string; id: string; duplicate: boolean } | null>(null)
  const [picked, setPicked] = useState<File | null>(null)
  const [dragging, setDragging] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)

  const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) })
  if (status) params.set('processing_status', status)
  const list = useQuery({
    queryKey: ['documents', 'list', params.toString()],
    queryFn: () => api.get<Page<DocumentSummary>>(`/documents?${params}`),
    // Refresh while anything is being processed by the background worker.
    refetchInterval: (q) => (q.state.data?.items.some((d) => ACTIVE.has(d.processing_status)) ? 3000 : false),
  })

  const upload = useMutation({
    mutationFn: (form: FormData) => api.upload<{ document: DocumentSummary; duplicate: boolean }>('/documents', form),
    onSuccess: (res) => {
      setPicked(null)
      setNotice({
        id: res.document.id,
        duplicate: res.duplicate,
        text: res.duplicate
          ? `This exact file was already uploaded as “${res.document.original_filename}”. No copy was stored.`
          : `Uploaded “${res.document.original_filename}”. Extraction has been queued.`,
      })
      if (fileInput.current) fileInput.current.value = ''
      // Show the new document immediately, then refresh from the server.
      qc.setQueriesData<Page<DocumentSummary>>({ queryKey: ['documents', 'list'] }, (old) =>
        old && !old.items.some((d) => d.id === res.document.id)
          ? { ...old, items: [res.document, ...old.items], total: old.total + 1 }
          : old,
      )
      return qc.invalidateQueries({ queryKey: ['documents'] })
    },
  })

  function pick(file: File | null) {
    setNotice(null)
    upload.reset()
    setPicked(file)
    if (!file) {
      setFileError(null)
      return
    }
    if (!ACCEPTED.includes(file.type)) setFileError('Only PDF, PNG or JPEG files can be uploaded')
    else if (file.size > MAX_MB * 1024 * 1024) setFileError(`Files must be ${MAX_MB} MB or smaller`)
    else setFileError(null)
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    setNotice(null)
    const file = fileInput.current?.files?.[0]
    if (!file) return setFileError('Choose a file to upload')
    if (file.size > MAX_MB * 1024 * 1024) return setFileError(`Files must be ${MAX_MB} MB or smaller`)
    setFileError(null)
    const form = new FormData()
    form.append('file', file)
    form.append('document_type', docType)
    upload.mutate(form)
  }

  const counts = list.data?.items
  return (
    <section>
      <PageHeader
        title="Documents"
        eyebrow="Accounts payable"
        icon={Files}
        subtitle={canReadAll ? 'Supplier invoices, delivery tickets and quotes. The original file is kept unchanged; extraction results are reviewed by people.' : 'You can see the documents you uploaded.'}
      />

      {canUpload && (
        <form onSubmit={submit} className="mb-6 rounded-xl border border-slate-200 bg-surface p-4 shadow-card sm:p-5" noValidate>
          <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-base font-semibold text-slate-900">Upload a document</h2>
            <p className="flex items-center gap-1.5 text-xs text-slate-500"><Lock className="size-3.5" aria-hidden="true" />Stored privately · checked for duplicates</p>
          </div>
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_16rem]">
            <label
              onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault()
                setDragging(false)
                const files = e.dataTransfer.files
                if (files.length && fileInput.current) {
                  fileInput.current.files = files
                  pick(files[0] ?? null)
                }
              }}
              className={`group relative flex min-h-40 cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed px-4 py-6 text-center transition-colors has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-brand-500 ${
                dragging ? 'border-brand-500 bg-brand-50 dark:bg-brand-950' : fileError ? 'border-red-300 bg-red-50/50' : 'border-slate-300 bg-slate-50/60 hover:border-brand-400 hover:bg-brand-50/50 dark:hover:bg-brand-950/40'
              }`}
            >
              <input
                ref={fileInput}
                type="file"
                accept="application/pdf,image/png,image/jpeg"
                aria-label={`File (PDF, PNG or JPEG, max ${MAX_MB} MB)`}
                aria-invalid={fileError ? true : undefined}
                aria-describedby={fileError ? 'upload-file-error' : undefined}
                className="sr-only"
                onChange={(e) => pick(e.target.files?.[0] ?? null)}
              />
              {picked ? (
                <>
                  <span className={`flex size-12 items-center justify-center rounded-xl ${picked.type === 'application/pdf' ? 'bg-red-50 text-red-700' : 'bg-blue-50 text-blue-700'}`}>
                    {picked.type === 'application/pdf' ? <FileText className="size-6" aria-hidden="true" /> : <FileImage className="size-6" aria-hidden="true" />}
                  </span>
                  <span className="max-w-full font-medium break-all text-slate-900">{picked.name}</span>
                  <span className="text-xs text-slate-500">{fileSize(picked.size)} · click or drop to choose another file</span>
                </>
              ) : (
                <>
                  <span className="flex size-12 items-center justify-center rounded-xl bg-brand-600 text-white shadow-raised transition-transform group-hover:-translate-y-0.5">
                    <CloudUpload className="size-6" aria-hidden="true" />
                  </span>
                  <span className="font-medium text-slate-900">
                    Drop a file here or <span className="text-brand-700 underline decoration-brand-300 underline-offset-2 dark:text-brand-300">browse</span>
                  </span>
                  <span className="flex flex-wrap items-center justify-center gap-1.5 text-xs text-slate-500">
                    {['PDF', 'PNG', 'JPEG'].map((t) => <span key={t} className="rounded bg-surface px-1.5 py-0.5 font-semibold text-slate-600 ring-1 ring-slate-200">{t}</span>)}
                    <span>up to {MAX_MB} MB</span>
                  </span>
                </>
              )}
            </label>
            <div className="flex flex-col gap-3">
              <label className="text-sm">
                <span className="block font-medium text-slate-700">Document type</span>
                <select className={inputCls} value={docType} onChange={(e) => setDocType(e.target.value as DocumentType)}>
                  {Object.entries(DOCUMENT_TYPE_LABELS).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <p className="text-xs text-slate-500">AI extraction runs in the background. Low-confidence or missing fields are sent to review; nothing is approved automatically.</p>
              <Button type="submit" icon={CloudUpload} loading={upload.isPending} className="mt-auto w-full">
                {upload.isPending ? 'Uploading…' : 'Upload'}
              </Button>
            </div>
          </div>
          {upload.isPending && (
            <div className="mt-3 h-1 overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
              <div className="h-full w-full animate-shimmer bg-[linear-gradient(90deg,transparent,var(--color-brand-500),transparent)] bg-[length:200%_100%]" />
            </div>
          )}
          {fileError && <p id="upload-file-error" className="mt-3 text-sm text-red-700">{fileError}</p>}
          {upload.isError && (
            <p role="alert" className="mt-3 text-sm text-red-700">
              {upload.error instanceof ApiError ? upload.error.message : 'Upload failed. Please retry.'}
            </p>
          )}
          {notice && (
            <p role="status" className={`mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg px-3 py-2 text-sm ring-1 animate-fade-in ${notice.duplicate ? 'bg-amber-50 text-amber-900 ring-amber-200' : 'bg-green-50 text-green-900 ring-green-200'}`}>
              {notice.duplicate ? <Copy className="size-4 shrink-0 text-amber-600" aria-hidden="true" /> : <CheckCircle2 className="size-4 shrink-0 text-green-600" aria-hidden="true" />}
              <span className="min-w-0 break-words">{notice.text}</span>{' '}
              <Link to={`/documents/${notice.id}`} className="font-medium underline">
                Open document
              </Link>
            </p>
          )}
        </form>
      )}

      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <FilterChips
          label="Status"
          value={status}
          onChange={(v) => { setStatus(v); setOffset(0) }}
          options={[{ value: '', label: 'All' }, ...STATUS_FILTERS.map((s) => ({ value: s, label: humanize(s) }))]}
        />
        {list.data && <p className="text-sm text-slate-500 tabular-nums">{list.data.total} document{list.data.total === 1 ? '' : 's'}</p>}
      </div>

      {list.isPending && <Loading />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && (
        <Empty art={status ? 'search' : 'inbox'} title={status ? 'No documents with this status' : 'No documents yet'}>
          {status ? 'Choose another status.' : 'Upload a supplier invoice above to get started.'}
        </Empty>
      )}
      {counts && counts.length > 0 && list.data && (
        <>
          <TableScroll label="Documents table" className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-card">
            <table className="min-w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50">
                <tr>
                  <th scope="col" className="px-4 py-2.5">File</th>
                  <th scope="col" className="px-4 py-2.5">Type</th>
                  <th scope="col" className="px-4 py-2.5">Status</th>
                  <th scope="col" className="px-4 py-2.5">Uploaded</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {list.data.items.map((d) => {
                  const pdf = d.content_type === 'application/pdf'
                  return (
                    <tr key={d.id}>
                      <td className="min-w-56 px-4 py-3">
                        <span className="flex items-center gap-3">
                          <span className={`flex size-9 shrink-0 items-center justify-center rounded-lg ${pdf ? 'bg-red-50 text-red-700' : 'bg-blue-50 text-blue-700'}`}>
                            {pdf ? <FileText className="size-[18px]" aria-hidden="true" /> : <FileImage className="size-[18px]" aria-hidden="true" />}
                          </span>
                          <span className="min-w-0">
                            <Link to={`/documents/${d.id}`} className="font-medium [overflow-wrap:anywhere] text-slate-900 hover:text-brand-700 hover:underline dark:hover:text-brand-300">
                              {d.original_filename}
                            </Link>
                            <span className="block text-xs text-slate-500">{pdf ? 'PDF' : d.content_type.replace('image/', '').toUpperCase()} · {fileSize(d.file_size)} · {humanize(d.source_channel)}</span>
                          </span>
                        </span>
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap text-slate-700">{DOCUMENT_TYPE_LABELS[d.document_type]}</td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        <span className="inline-flex items-center gap-1.5">
                          {ACTIVE.has(d.processing_status) && <Loader2 className="size-3.5 animate-spin text-amber-600" aria-hidden="true" />}
                          <StatusBadge status={d.processing_status} />
                        </span>
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap text-slate-700">{formatDate(d.created_at)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </TableScroll>
          <Pagination total={list.data.total} limit={list.data.limit} offset={list.data.offset} onChange={setOffset} />
        </>
      )}
    </section>
  )
}
