import { useQuery } from '@tanstack/react-query'
import { Download, ExternalLink, FileImage, FileText } from 'lucide-react'
import { useEffect, useMemo } from 'react'

import { ErrorState, Skeleton } from '../../components/ui'
import { ApiError, apiBlob } from '../../lib/api/client'
import { Callout } from '../invoices/kit'

/**
 * Original-document viewer. The file is loaded as a Blob through the authenticated API so the
 * preview uses the same tenant-checked endpoint as downloads, without exposing a storage URL.
 * The original bytes are shown as stored; nothing here modifies them.
 */
export function DocumentPreview({
  documentId,
  contentType,
  filename,
  heightClass = 'h-[640px]',
  showToolbar = true,
  sourceText,
}: {
  /** Text read from the file; shown as a plain-text rendition where the browser cannot display PDFs. */
  sourceText?: string | null
  documentId: string
  contentType?: string | null
  filename?: string | null
  heightClass?: string
  showToolbar?: boolean
}) {
  const blob = useQuery({
    queryKey: ['documents', 'content', documentId],
    queryFn: () => apiBlob(`/documents/${documentId}/content`),
    staleTime: Infinity,
  })
  const url = useMemo(() => (blob.data ? URL.createObjectURL(blob.data) : null), [blob.data])
  useEffect(
    () => () => {
      if (url) URL.revokeObjectURL(url)
    },
    [url],
  )
  const type = contentType || blob.data?.type || ''
  const name = filename || 'original document'
  const isPdf = type === 'application/pdf'
  const Icon = isPdf ? FileText : FileImage
  // Chromium without its PDF plugin (e.g. headless or policy-disabled) reports this as false.
  const noPdfViewer = typeof navigator !== 'undefined' && (navigator as Navigator & { pdfViewerEnabled?: boolean }).pdfViewerEnabled === false

  if (blob.isPending)
    return (
      <div role="status" className={`flex flex-col gap-3 rounded-lg border border-slate-200 bg-slate-50 p-6 ${heightClass}`}>
        <span className="sr-only">Loading document…</span>
        <Skeleton className="h-5 w-1/2" />
        <Skeleton className="h-4 w-1/3" />
        <Skeleton className="mt-6 h-full w-full" />
      </div>
    )
  if (blob.isError) {
    if (blob.error instanceof ApiError && (blob.error.status === 404 || blob.error.status === 410)) {
      return (
        <Callout tone="warning">
          The original file is unavailable (it may not have been stored in this environment). The extracted fields are still shown.
        </Callout>
      )
    }
    return <ErrorState error={blob.error} onRetry={() => blob.refetch()} />
  }
  if (!url) return null
  return (
    <div className="min-w-0 overflow-hidden rounded-lg border border-slate-200 bg-slate-100">
      {showToolbar && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-slate-200 bg-surface px-3 py-2 text-sm">
          <span className="flex min-w-0 flex-1 items-center gap-2">
            <span className={`flex size-7 shrink-0 items-center justify-center rounded-md ${isPdf ? 'bg-red-50 text-red-700' : 'bg-blue-50 text-blue-700'}`}>
              <Icon className="size-4" aria-hidden="true" />
            </span>
            <span className="truncate font-medium text-slate-800" title={name}>{name}</span>
            <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-semibold text-slate-600 uppercase">{isPdf ? 'PDF' : type.replace('image/', '') || 'file'}</span>
          </span>
          <span className="flex items-center gap-1">
            <a
              href={url}
              target="_blank"
              rel="noreferrer"
              aria-label="Open in new tab"
              title="Open in new tab"
              className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-md text-slate-600 hover:bg-slate-100 hover:text-slate-900 md:min-h-8 md:min-w-8"
            >
              <ExternalLink className="size-4" aria-hidden="true" />
            </a>
            <a
              href={url}
              download={name}
              className="inline-flex min-h-11 items-center gap-1 rounded-md px-2 font-medium text-brand-700 hover:bg-brand-50 md:min-h-8 dark:text-brand-300 dark:hover:bg-brand-950"
            >
              <Download className="size-4" aria-hidden="true" />
              Download original
            </a>
          </span>
        </div>
      )}
      <div className="p-2 sm:p-3">
        {isPdf && noPdfViewer ? (
          <div className={`overflow-auto rounded-md bg-surface p-6 shadow-card sm:p-8 ${heightClass}`}>
            <p className="mb-4 flex items-center gap-2 border-b border-slate-200 pb-3 text-xs text-slate-500">
              <FileText className="size-3.5 shrink-0" aria-hidden="true" />
              This browser cannot display PDFs inline: showing the text read from the file. Use “Download original” for the exact page.
            </p>
            {sourceText ? (
              // Untrusted document text: rendered as plain text only.
              <pre className="font-mono text-[12.5px] leading-relaxed whitespace-pre-wrap break-words text-slate-800">{sourceText}</pre>
            ) : (
              <p className="text-sm text-slate-600">No text could be read from this file.</p>
            )}
          </div>
        ) : isPdf ? (
          <object data={url} type="application/pdf" className={`w-full rounded-md bg-surface shadow-card ${heightClass}`} aria-label={name}>
            <p className="p-4 text-sm text-slate-600">Preview unavailable in this browser. Use “Download original”.</p>
          </object>
        ) : (
          <div className={`flex items-start justify-center overflow-auto ${heightClass}`}>
            <img src={url} alt={`Uploaded document ${name}`} className="max-w-full rounded-md bg-surface shadow-card" />
          </div>
        )}
      </div>
    </div>
  )
}
