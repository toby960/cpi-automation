import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useRef, useState } from 'react'
import { Link } from 'react-router'

import { Button, Empty, ErrorState, Loading, PageHeader, Pagination, StatusBadge, TableScroll } from '../../components/ui'
import { ApiError, api } from '../../lib/api/client'
import type { DocumentSummary, DocumentType, Page } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate } from '../../lib/formatting/format'
import { DOCUMENT_TYPE_LABELS } from './documentFields'

const PAGE_SIZE = 25
const MAX_MB = 25
const ACTIVE = new Set(['queued', 'processing'])

export function DocumentsPage() {
  const qc = useQueryClient()
  const canUpload = usePermission('documents:upload')
  const canReadAll = usePermission('documents:read')
  const [offset, setOffset] = useState(0)
  const [status, setStatus] = useState('')
  const [docType, setDocType] = useState<DocumentType>('invoice')
  const [fileError, setFileError] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ text: string; id: string } | null>(null)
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
      setNotice({
        id: res.document.id,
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

  return (
    <section>
      <PageHeader
        title="Documents"
        subtitle={canReadAll ? undefined : 'You can see the documents you uploaded.'}
      />

      {canUpload && (
        <form onSubmit={submit} className="mb-6 rounded-lg border border-slate-200 bg-white p-4" noValidate>
          <h2 className="mb-3 text-lg font-semibold">Upload a document</h2>
          <div className="flex flex-wrap items-end gap-3">
            <label className="min-w-0 max-w-full text-sm">
              <span className="block font-medium text-slate-700">File (PDF, PNG or JPEG, max {MAX_MB} MB)</span>
              <input
                ref={fileInput}
                type="file"
                accept="application/pdf,image/png,image/jpeg"
                aria-invalid={fileError ? true : undefined}
                className="mt-1 block w-full max-w-full text-sm file:mr-3 file:min-h-11 file:rounded file:border file:border-slate-300 file:bg-white file:px-3 file:font-medium md:file:min-h-0"
              />
            </label>
            <label className="text-sm">
              <span className="block font-medium text-slate-700">Document type</span>
              <select
                className="mt-1 rounded border border-slate-300 px-2 py-1.5"
                value={docType}
                onChange={(e) => setDocType(e.target.value as DocumentType)}
              >
                {Object.entries(DOCUMENT_TYPE_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <Button type="submit" disabled={upload.isPending}>
              {upload.isPending ? 'Uploading…' : 'Upload'}
            </Button>
          </div>
          {fileError && <p className="mt-2 text-sm text-red-700">{fileError}</p>}
          {upload.isError && (
            <p role="alert" className="mt-2 text-sm text-red-700">
              {upload.error instanceof ApiError ? upload.error.message : 'Upload failed. Please retry.'}
            </p>
          )}
          {notice && (
            <p role="status" className="mt-2 text-sm text-green-800">
              {notice.text}{' '}
              <Link to={`/documents/${notice.id}`} className="underline">
                Open document
              </Link>
            </p>
          )}
        </form>
      )}

      <div className="mb-3">
        <label className="text-sm">
          <span className="block font-medium text-slate-700">Status</span>
          <select
            className="mt-1 rounded border border-slate-300 px-2 py-1.5"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value)
              setOffset(0)
            }}
          >
            <option value="">All</option>
            {['queued', 'processing', 'extracted', 'needs_review', 'completed', 'failed'].map((s) => (
              <option key={s} value={s}>
                {s.replace('_', ' ')}
              </option>
            ))}
          </select>
        </label>
      </div>

      {list.isPending && <Loading />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && <Empty>No documents yet.</Empty>}
      {list.data && list.data.items.length > 0 && (
        <>
          <TableScroll label="Documents table" className="rounded-lg border border-slate-200 bg-white">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  <th scope="col" className="px-4 py-2 font-medium">File</th>
                  <th scope="col" className="px-4 py-2 font-medium">Type</th>
                  <th scope="col" className="px-4 py-2 font-medium">Status</th>
                  <th scope="col" className="px-4 py-2 font-medium">Uploaded</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((d) => (
                  <tr key={d.id} className="border-t border-slate-100">
                    <td className="min-w-40 px-4 py-2 [overflow-wrap:anywhere]">
                      <Link to={`/documents/${d.id}`} className="text-blue-800 underline">
                        {d.original_filename}
                      </Link>
                    </td>
                    <td className="px-4 py-2">{DOCUMENT_TYPE_LABELS[d.document_type]}</td>
                    <td className="px-4 py-2">
                      <StatusBadge status={d.processing_status} />
                    </td>
                    <td className="px-4 py-2">{formatDate(d.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
          <Pagination total={list.data.total} limit={list.data.limit} offset={list.data.offset} onChange={setOffset} />
        </>
      )}
    </section>
  )
}
