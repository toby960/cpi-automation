import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, FileSearch, FileText, ListChecks, PanelLeftClose, PanelLeftOpen, Plus, ReceiptText, RefreshCw, Scale, Search, XCircle } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { BackLink, Button, ButtonLink, Card, Empty, ErrorState, Loading, PageHeader, Pagination, StatusBadge, TableScroll } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { DocumentDetail, InvoiceDetail, InvoiceSummary, MatchLineResult, Page } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, formatUnitPrice, humanize, qty } from '../../lib/formatting/format'
import { ExportCard } from '../accounting/ExportCard'
import { InvoiceAiPanel } from '../ai/AiPanels'
import { ApprovalPanel } from '../approvals/ApprovalPanel'
import { Timeline } from '../audit/AuditPages'
import { DocumentPreview } from '../documents/DocumentPreview'
import { ExceptionCard } from '../exceptions/ExceptionCard'
import { InvoiceForm } from './InvoiceForm'
import { InvoiceStepper } from './InvoiceStepper'
import { EMPTY_INVOICE, type InvoiceDraft, createPayload, draftFromExtraction, draftFromInvoice, patchPayload } from './invoiceDraft'
import { Callout, FilterChips, Stat, inputCls } from './kit'
import { daysFromToday, relativeDay, useMediaQuery } from './kitUtils'

const STATUSES = ['exception', 'pending_approval', 'approved', 'ready_for_export', 'exported', 'rejected']
const EDITABLE = new Set(['received', 'needs_review', 'matching', 'exception', 'pending_approval'])
const SETTLED = new Set(['exported', 'rejected', 'void'])

export function InvoicesPage() {
  const canManage = usePermission('invoices:manage')
  const [status, setStatus] = useState('')
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const params = new URLSearchParams({ limit: '25', offset: String(offset) })
  if (status) params.set('status', status)
  if (q.trim()) params.set('q', q.trim())
  const list = useQuery({
    queryKey: ['invoices', 'list', params.toString()],
    queryFn: () => api.get<Page<InvoiceSummary>>(`/invoices?${params}`),
  })
  const filtered = Boolean(status || q.trim())
  return (
    <section>
      <PageHeader
        title="Invoices"
        eyebrow="Accounts payable"
        icon={ReceiptText}
        subtitle="Supplier bills matched against purchase orders and accepted deliveries. Create them from reviewed documents, or enter one by hand."
        actions={canManage ? <ButtonLink to="/invoices/new" icon={Plus}>New invoice</ButtonLink> : null}
      />
      <div className="mb-4 flex flex-col gap-3 rounded-xl border border-slate-200 bg-surface p-3 shadow-card lg:flex-row lg:items-center">
        <label className="relative block w-full lg:w-72 lg:shrink-0">
          <span className="sr-only">Search number or vendor</span>
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
          <input
            type="search"
            placeholder="Search number or vendor"
            className={`${inputCls} mt-0 pl-9`}
            value={q}
            onChange={(e) => { setQ(e.target.value); setOffset(0) }}
          />
        </label>
        <FilterChips
          label="Status"
          value={status}
          onChange={(v) => { setStatus(v); setOffset(0) }}
          options={[{ value: '', label: 'All' }, ...STATUSES.map((s) => ({ value: s, label: humanize(s) }))]}
        />
      </div>
      {list.isPending && <Loading />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && (
        <Empty art={filtered ? 'search' : 'inbox'} title={filtered ? 'No matching invoices' : 'No invoices yet'}>
          {filtered ? 'Try another number, vendor or status.' : 'Upload a supplier invoice on the Documents page, or enter one by hand.'}
        </Empty>
      )}
      {list.data && list.data.items.length > 0 && (
        <>
          {/* Phones get cards (status and total visible without sideways scrolling); the table from sm up. */}
          <ul className="space-y-2 sm:hidden" aria-label="Invoices">
            {list.data.items.map((i) => {
              const days = daysFromToday(i.due_date)
              const overdue = days !== null && days < 0 && !SETTLED.has(i.status)
              return (
                <li key={i.id} className="relative rounded-xl border border-slate-200 bg-surface p-4 shadow-card">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <Link to={`/invoices/${i.id}`} className="font-semibold text-brand-700 after:absolute after:inset-0 after:rounded-xl dark:text-brand-300">{i.invoice_number}</Link>
                      <p className="truncate text-sm text-slate-700">{i.vendor_name ?? 'Unknown vendor'}{!i.vendor_id && <span className="ml-1.5 text-xs font-medium text-red-700">unrecognised</span>}</p>
                    </div>
                    <span className="shrink-0 font-semibold text-slate-900 tabular-nums">{formatMoney(i.total_amount, i.currency)}</span>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
                    <StatusBadge status={i.status} />
                    {i.open_exceptions ? <span className="font-semibold text-red-700">{i.open_exceptions} open exception{i.open_exceptions === 1 ? '' : 's'}</span> : null}
                    <span className={overdue ? 'font-medium text-red-700' : ''}>Due {formatDate(i.due_date)}{overdue ? ' · overdue' : ''}</span>
                    <span>{i.po_number ?? 'No PO'}</span>
                  </div>
                </li>
              )
            })}
          </ul>
          <TableScroll label="Invoices table" className="hidden overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-card sm:block">
            <table className="min-w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50">
                <tr>
                  {['Invoice', 'Vendor', 'PO / project', 'Status', 'Exceptions', 'Due'].map((h) => <th key={h} scope="col" className="px-4 py-2.5">{h}</th>)}
                  <th scope="col" className="px-4 py-2.5 text-right">Total</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {list.data.items.map((i) => {
                  const days = daysFromToday(i.due_date)
                  const overdue = days !== null && days < 0 && !SETTLED.has(i.status)
                  return (
                    <tr key={i.id}>
                      <td className="px-4 py-3 whitespace-nowrap">
                        <Link to={`/invoices/${i.id}`} className="font-semibold text-brand-700 hover:underline dark:text-brand-300">{i.invoice_number}</Link>
                        <p className="text-xs text-slate-500">{i.invoice_date ? formatDate(i.invoice_date) : 'No invoice date'}</p>
                      </td>
                      <td className="max-w-56 px-4 py-3">
                        <span className="text-slate-900">{i.vendor_name ?? '—'}</span>
                        {!i.vendor_id && <span className="ml-1.5 rounded bg-red-50 px-1.5 py-0.5 text-xs font-medium text-red-800 ring-1 ring-red-600/20 ring-inset">unrecognised</span>}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        <span className="font-medium text-slate-800">{i.po_number ?? <span className="text-slate-500">No PO</span>}</span>
                        {i.project_label && <p className="max-w-48 truncate text-xs text-slate-500" title={i.project_label}>{i.project_label}</p>}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap"><StatusBadge status={i.status} /></td>
                      <td className="px-4 py-3">
                        {i.open_exceptions ? (
                          <span className="inline-flex items-center rounded-full bg-red-50 px-2 py-0.5 text-xs font-semibold text-red-800 ring-1 ring-red-600/20 ring-inset">{i.open_exceptions} open</span>
                        ) : <span className="text-slate-400">—</span>}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        <span className={overdue ? 'font-medium text-red-700' : 'text-slate-800'}>{formatDate(i.due_date)}</span>
                        {overdue && <p className="text-xs text-red-700">Overdue</p>}
                      </td>
                      <td className="px-4 py-3 text-right font-semibold whitespace-nowrap text-slate-900 tabular-nums">{formatMoney(i.total_amount, i.currency)}</td>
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

/** Manual invoice entry (INV-04/INV-08): for paper invoices or extractions that cannot be used. */
export function NewInvoicePage() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  // Invoices are in the organization's currency; other currencies are refused by the server.
  const currency = 'USD'
  // Keyed in from an uploaded document (INV-04): link it and pre-fill from its extraction.
  const [params] = useSearchParams()
  const documentId = params.get('document')
  const doc = useQuery({
    queryKey: ['documents', 'detail', documentId],
    queryFn: () => api.get<DocumentDetail>(`/documents/${documentId}`),
    enabled: Boolean(documentId),
  })
  const create = useMutation({
    mutationFn: (d: InvoiceDraft) => api.post<InvoiceDetail>('/invoices', { ...createPayload(d), ...(documentId ? { source_document_id: documentId } : {}) }),
    onSuccess: (inv) => {
      void qc.invalidateQueries({ queryKey: ['invoices'] })
      void qc.invalidateQueries({ queryKey: ['exceptions'] })
      toast(`Invoice ${inv.invoice_number} created and matched.`)
      navigate(`/invoices/${inv.id}`)
    },
  })
  const form = (!documentId || doc.isFetched) && (
    <Card title="Invoice" icon={ReceiptText} description="Header, lines and totals as printed.">
      <InvoiceForm
        key={doc.data?.id ?? 'blank'}
        initial={doc.data ? draftFromExtraction(doc.data.latest_extraction?.extracted_json) : EMPTY_INVOICE}
        mode="create"
        currency={currency}
        pending={create.isPending}
        error={create.error}
        submitLabel="Create invoice"
        onSubmit={(d) => create.mutate(d)}
        onCancel={() => navigate('/invoices')}
      />
    </Card>
  )
  return (
    <section className="space-y-4">
      <BackLink to="/invoices">Invoices</BackLink>
      <PageHeader
        title="New invoice"
        eyebrow="Accounts payable"
        icon={ReceiptText}
        subtitle="Enter the invoice exactly as the supplier issued it. Matching against the PO and deliveries runs when you save."
      />
      {documentId && doc.isPending && <Loading label="Loading the document…" />}
      {documentId && doc.isError && <ErrorState error={doc.error} />}
      {doc.data && (
        <Callout tone="info" icon={FileText}>
          Keying in <Link to={`/documents/${doc.data.id}`} className="font-medium underline">{doc.data.original_filename}</Link>; the invoice stays linked to it.
          Values read from the document are pre-filled for you to check.
          {doc.data.latest_extraction?.extracted_json?.vendor_name ? <> Printed vendor: “{String(doc.data.latest_extraction.extracted_json.vendor_name)}”.</> : null}
          {doc.data.latest_extraction?.extracted_json?.purchase_order_number ? <> Printed PO number: “{String(doc.data.latest_extraction.extracted_json.purchase_order_number)}”.</> : null}
          {' '}Choose the vendor and purchase order yourself; nothing is guessed.
        </Callout>
      )}
      {doc.data ? (
        <div className="grid gap-6 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
          <section aria-label="Original document" className="min-w-0 xl:sticky xl:top-20 xl:self-start">
            <DocumentPreview documentId={doc.data.id} contentType={doc.data.content_type} filename={doc.data.original_filename} sourceText={doc.data.source_text} heightClass="h-[480px] xl:h-[calc(100vh-11rem)]" />
          </section>
          <div className="min-w-0">{form}</div>
        </div>
      ) : form}
    </section>
  )
}

function usePersistentChoice(key: string, fallback: boolean): [boolean, (v: boolean) => void] {
  const [value, setValue] = useState<boolean>(() => {
    try {
      const v = window.localStorage.getItem(key)
      return v === null ? fallback : v === '1'
    } catch {
      return fallback
    }
  })
  return [
    value,
    (v: boolean) => {
      setValue(v)
      try {
        window.localStorage.setItem(key, v ? '1' : '0')
      } catch {
        /* storage unavailable: the choice lasts for this page only */
      }
    },
  ]
}

export function InvoiceDetailPage() {
  const { id = '' } = useParams()
  const qc = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const canManage = usePermission('invoices:manage')
  const canSeeExport = usePermission('accounting:read')
  const wide = useMediaQuery('(min-width: 1280px)')
  const [docOpenWide, setDocOpenWide] = usePersistentChoice('cpa-invoice-original-open', true)
  const [docOpenNarrow, setDocOpenNarrow] = useState(false)
  const key = ['invoices', 'detail', id]
  const inv = useQuery({ queryKey: key, queryFn: () => api.get<InvoiceDetail>(`/invoices/${id}`) })
  const sourceId = inv.data?.source_document_id ?? null
  const docMeta = useQuery({
    queryKey: ['documents', 'detail', sourceId],
    queryFn: () => api.get<DocumentDetail>(`/documents/${sourceId}`),
    enabled: Boolean(sourceId),
    retry: false,
  })
  const [reason, setReason] = useState('')
  const [editing, setEditing] = useState(false)
  const onDone = (d: InvoiceDetail) => {
    qc.setQueryData(key, d)
    // Includes the audit timeline, so corrections show up in the history at once (INV-21).
    return qc.invalidateQueries({ predicate: (q) => ['exceptions', 'timeline'].includes(String(q.queryKey[0])) || (q.queryKey[0] === 'invoices' && q.queryKey[1] === 'list') })
  }
  const rematch = useMutation({
    mutationFn: () => api.post<InvoiceDetail>(`/invoices/${id}/match`, { version: inv.data?.version }),
    onSuccess: (d) => {
      toast(`Matching re-run: ${humanize(d.status)}.`)
      return onDone(d)
    },
  })
  const reject = useMutation({
    mutationFn: () => api.post<InvoiceDetail>(`/invoices/${id}/reject`, { version: inv.data?.version, reason }),
    onSuccess: (d) => {
      toast(`Invoice ${d.invoice_number} rejected.`)
      return onDone(d)
    },
  })
  const patch = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.patch<InvoiceDetail>(`/invoices/${id}`, { version: inv.data?.version, ...body }),
    onSuccess: (d) => {
      setEditing(false)
      toast(`Invoice corrected and re-matched: ${humanize(d.status)}.`)
      return onDone(d)
    },
  })

  if (inv.isPending) return <Loading />
  if (inv.isError) return <ErrorState error={inv.error} onRetry={() => inv.refetch()} />
  const d = inv.data
  const editable = canManage && EDITABLE.has(d.status)
  const results = new Map(d.match?.line_results.map((r) => [r.invoice_line_id, r]))
  const openExc = d.exceptions.filter((e) => ['open', 'assigned', 'waiting_external'].includes(e.status))
  const closedExc = d.exceptions.filter((e) => !openExc.includes(e))
  const needsVendor = openExc.some((e) => e.exception_type === 'unknown_vendor' || e.exception_type === 'vendor_mismatch')
  const needsPO = openExc.some((e) => ['missing_po', 'po_not_found'].includes(e.exception_type))
  const docOpen = wide ? docOpenWide : docOpenNarrow
  const setDocOpen = wide ? setDocOpenWide : setDocOpenNarrow
  const split = Boolean(d.source_document_id) && wide && docOpenWide
  const dueIn = daysFromToday(d.due_date)
  const overdue = dueIn !== null && dueIn < 0 && !SETTLED.has(d.status)

  const remap = (lineId: string, poLineId: string | null) =>
    patch.mutate({
      lines: d.lines.map((x) => ({
        description: x.description,
        quantity: x.quantity,
        unit_price: x.unit_price,
        unit_of_measure: x.unit_of_measure,
        line_total: x.line_total,
        material_id: x.material_id ?? null,
        purchase_order_line_id: x.id === lineId ? poLineId : x.purchase_order_line_id,
      })),
    })

  const docPanel = d.source_document_id && (
    <section id="invoice-original" aria-label="Original document" className={split ? 'min-w-0 xl:sticky xl:top-20 xl:self-start' : 'min-w-0'}>
      <DocumentPreview
        documentId={d.source_document_id}
        contentType={docMeta.data?.content_type}
        filename={docMeta.data?.original_filename}
        sourceText={docMeta.data?.source_text}
        heightClass={split ? 'h-[calc(100vh-10rem)] min-h-[520px]' : 'h-[520px]'}
      />
    </section>
  )

  const banners = (
    <>
      {d.status === 'pending_approval' && (
        <Callout tone="success" title="Ready for a decision">
          Matching passed{d.match?.status === 'manually_approved' ? ' with exceptions accepted by finance' : ''}. Awaiting approval.
        </Callout>
      )}
      {d.status_reason && <Callout tone={d.status === 'rejected' || d.status === 'void' ? 'danger' : 'neutral'}>{d.status_reason}</Callout>}
    </>
  )

  const aiPanel = <InvoiceAiPanel inv={d} editable={editable} onChanged={() => qc.invalidateQueries({ predicate: (q) => ['invoices', 'exceptions', 'timeline'].includes(String(q.queryKey[0])) })} />

  const blockingOpen = openExc.filter((e) => e.blocking)
  const exceptionsBlock = openExc.length > 0 && (
    <section aria-label="Open exceptions" className="space-y-3">
      <h2 className="text-base font-semibold text-slate-900">
        Open exceptions ({openExc.length})
        <span className="block text-sm font-normal text-slate-500 sm:ml-2 sm:inline">{blockingOpen.length > 0 ? 'Approval is blocked until the blocking ones are resolved' : 'Advisory only: approval is not blocked'}</span>
      </h2>
      {openExc.map((e) => (
        <ExceptionCard
          key={e.id}
          exc={e}
          note={closedExc.some((c) => c.exception_type === e.exception_type && c.resolution_code === 'resolved_externally') ? 'Re-checked after it was marked resolved externally: the difference is still present.' : undefined}
        />
      ))}
    </section>
  )

  const correction = editable && (editing || needsVendor || needsPO) && (
    <Card title={needsVendor || needsPO ? 'Fix vendor / purchase order' : 'Correct invoice data'} icon={FileSearch}
      description={<>Corrections are audited with before and after values and re-run the matching rules. Nothing is guessed automatically.{d.source_document_id && ' The original document is never changed.'}</>}
    >
      <InvoiceForm
        key={d.version}
        initial={draftFromInvoice(d)}
        mode="edit"
        currency={d.currency}
        vendorLabel={d.vendor_name}
        pending={patch.isPending}
        error={patch.error}
        submitLabel="Save and re-match"
        onSubmit={(next) => {
          const body = patchPayload(draftFromInvoice(d), next)
          if (Object.keys(body).length === 0) {
            setEditing(false)
            return
          }
          patch.mutate(body)
        }}
        onCancel={() => setEditing(false)}
      />
    </Card>
  )

  const matchCard = (
    <Card
      title="Match evidence"
      icon={Scale}
      description="Calculated by the system's matching rules, not the AI."
      actions={d.match ? <StatusBadge status={d.match.status} /> : undefined}
    >
      {!d.match ? <Empty art="none" title="Not matched yet">Matching runs when the invoice is saved or re-matched.</Empty> : (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-600">
            <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium text-slate-700">{humanize(d.match.match_type)} match</span>
            <span>Policy <span className="font-mono text-[11px]">{d.match.tolerance_policy_version}</span></span>
            <span>Evaluated {formatDate(d.match.evaluated_at)}</span>
          </div>
          <TableScroll label="Match evidence by line" className="-mx-5 border-y border-slate-200">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50">
                <tr className="[&>th]:px-2 [&>th]:pt-2 [&>th]:pb-0 [&>th]:text-[10px]">
                  <th colSpan={2} scope="colgroup" className="pl-5" />
                  <th colSpan={5} scope="colgroup" className="border-l border-slate-200 text-center">Quantity</th>
                  <th colSpan={3} scope="colgroup" className="border-l border-slate-200 pr-5 text-center">Unit price</th>
                </tr>
                <tr className="align-bottom [&>th]:px-2 [&>th]:py-2 [&>th]:leading-tight [&>th]:whitespace-normal">
                  <th scope="col" className="pl-5">Line</th>
                  <th scope="col">Item / PO line</th>
                  <th scope="col" className="border-l border-slate-200 text-right">Ordered</th>
                  <th scope="col" className="text-right">Accepted</th>
                  <th scope="col" className="text-right">Billed before</th>
                  <th scope="col" className="text-right">Billed now</th>
                  <th scope="col" className="text-right">Over</th>
                  <th scope="col" className="border-l border-slate-200 text-right">PO</th>
                  <th scope="col" className="text-right">Invoice</th>
                  <th scope="col" className="pr-5 text-right">Δ</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {d.lines.map((l) => {
                  const r = results.get(l.id)
                  const bad = Boolean(r && !r.ok)
                  const over = r?.quantity_variance && Number(r.quantity_variance) > 0
                  return (
                    <tr key={l.id} className={bad ? 'bg-red-50/40 shadow-[inset_3px_0_0_var(--color-red-500)]' : ''}>
                      <td className="py-3 pr-2 pl-5 align-top font-medium text-slate-700 tabular-nums">{l.line_number}</td>
                      <td className="min-w-36 px-2 py-3 align-top">
                        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                          <span className="font-medium text-slate-900">{l.description}</span>
                          {r && (r.ok
                            ? <span className="inline-flex items-center rounded-full bg-green-50 px-1.5 py-px text-[11px] font-medium text-green-800 ring-1 ring-green-600/20 ring-inset">✓ Pass</span>
                            : <span className="inline-flex items-center rounded-full bg-red-50 px-1.5 py-px text-[11px] font-medium text-red-800 ring-1 ring-red-600/20 ring-inset">! Variance</span>)}
                        </span>
                        <span className="mt-1.5 block">
                          {editable && d.po_lines.length > 0 ? (
                            <select
                              aria-label={`Line ${l.line_number} PO line`}
                              className="min-h-11 w-full max-w-60 rounded-md border border-slate-300 bg-surface px-2 py-0.5 text-xs md:min-h-7"
                              value={l.purchase_order_line_id ?? ''}
                              disabled={patch.isPending}
                              onChange={(e) => remap(l.id, e.target.value || null)}
                            >
                              <option value="">Unmatched</option>
                              {d.po_lines.map((p) => <option key={p.id} value={p.id}>#{p.line_number} {p.description}</option>)}
                            </select>
                          ) : <span className="text-xs text-slate-500">PO line {l.po_line_number ? `#${l.po_line_number}` : '—'}</span>}
                        </span>
                        {r && <QuantityBar r={r} />}
                      </td>
                      <Num className="border-l border-slate-100">{r?.ordered ? qty(r.ordered) : '—'}</Num>
                      <Num>{r?.accepted ? qty(r.accepted) : '—'}</Num>
                      <Num>{r?.previously_billed ? qty(r.previously_billed) : '—'}</Num>
                      <Num className="font-semibold text-slate-900">{qty(l.quantity)}</Num>
                      <td className="px-2 py-3 text-right align-top tabular-nums">
                        <span data-testid={`over-${l.line_number}`} className={over ? 'inline-block rounded-md bg-red-100 px-1.5 font-semibold text-red-800' : 'text-slate-500'}>
                          {over ? qty(r!.quantity_variance!) : '0'}
                        </span>
                      </td>
                      <Num className="border-l border-slate-100">{r?.po_unit_price ? formatUnitPrice(r.po_unit_price) : '—'}</Num>
                      <Num>{formatUnitPrice(l.unit_price)}</Num>
                      <td className="py-3 pr-4 pl-2 text-right align-top whitespace-nowrap tabular-nums">
                        {r?.price_variance_pct
                          ? <span className={`inline-block rounded-md px-1.5 font-semibold ${r.ok ? 'bg-amber-100 text-amber-900' : 'bg-red-100 text-red-800'}`}>+{r.price_variance_pct}%</span>
                          : <span className="text-slate-500">—</span>}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </TableScroll>
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
            <span className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="h-1.5 w-4 rounded-full bg-green-500" />Accepted on site</span>
            <span className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="h-1.5 w-4 rounded-full bg-brand-500" />Billed (cumulative)</span>
            <span className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="h-1.5 w-4 rounded-full bg-red-500" />Billed beyond accepted</span>
          </div>
          {editable && d.po_lines.length === 1 && (
            <p className="mt-2 text-xs text-slate-500">This PO has a single line: an invoice line left “Unmatched” is matched to it automatically.</p>
          )}
        </>
      )}
      {patch.isError && !editing && !(needsVendor || needsPO) && <div className="mt-3"><ErrorState error={patch.error} /></div>}
    </Card>
  )

  const linesCard = (
    <Card title="Invoice lines" icon={ListChecks} description="As billed by the supplier.">
      <TableScroll label="Invoice lines" className="-mx-5 border-y border-slate-200">
        <table className="min-w-full text-left text-sm">
          <thead className="bg-slate-50">
            <tr className="[&>th]:px-3 [&>th]:py-2">
              <th scope="col" className="pl-5">#</th>
              <th scope="col">Description</th>
              <th scope="col" className="text-right">Qty</th>
              <th scope="col">Unit</th>
              <th scope="col" className="text-right">Unit price</th>
              <th scope="col" className="pr-5 text-right">Amount</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {d.lines.map((l) => (
              <tr key={l.id}>
                <td className="py-2.5 pr-3 pl-5 text-slate-500 tabular-nums">{l.line_number}</td>
                <td className="min-w-48 px-3 py-2.5 text-slate-900">{l.description}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{qty(l.quantity)}</td>
                <td className="px-3 py-2.5 text-slate-600">{l.unit_of_measure ?? '—'}</td>
                <td className="px-3 py-2.5 text-right whitespace-nowrap tabular-nums">{formatUnitPrice(l.unit_price, d.currency)}</td>
                <td className="py-2.5 pr-5 pl-3 text-right font-medium whitespace-nowrap text-slate-900 tabular-nums">{formatMoney(l.line_total, d.currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
      <dl className="mt-4 ml-auto max-w-xs space-y-1.5 text-sm">
        {([['Subtotal', d.subtotal, ''], ['Tax', d.tax_amount, ''], ['Shipping', d.shipping_amount, ''], ['Discount', d.discount_amount, '−']] as const).map(([label, v, sign]) => (
          <div key={label} className="flex justify-between gap-4">
            <dt className="text-slate-600">{label}</dt>
            <dd className="text-slate-900 tabular-nums">{sign && Number(v) !== 0 ? sign : ''}{formatMoney(v, d.currency)}</dd>
          </div>
        ))}
        <div className="flex justify-between gap-4 border-t border-slate-200 pt-2 text-base">
          <dt className="font-semibold text-slate-900">Total</dt>
          <dd className="font-semibold text-slate-900 tabular-nums">{formatMoney(d.total_amount, d.currency)}</dd>
        </div>
      </dl>
    </Card>
  )

  const facts = (
    <Card title="Key facts" icon={FileText}>
      <dl className="divide-y divide-slate-100 text-sm">
        <Fact label="Vendor">{d.vendor_name ?? <span className="text-red-700">Unknown vendor</span>}</Fact>
        <Fact label="Vendor (as printed)">{d.vendor_name_extracted}</Fact>
        <Fact label="Purchase order">
          {d.purchase_order_id
            ? <Link to={`/purchase-orders/${d.purchase_order_id}`} className="font-medium text-brand-700 hover:underline dark:text-brand-300">{d.po_number}</Link>
            : d.non_po_confirmed ? 'Non-PO (confirmed by finance)' : null}
        </Fact>
        <Fact label="PO number printed">{d.purchase_order_number_extracted}</Fact>
        <Fact label="Project">{d.project_label}</Fact>
        <Fact label="Invoice date">{formatDate(d.invoice_date)}</Fact>
        <Fact label="Due date">
          <span className={overdue ? 'font-medium text-red-700' : ''}>{formatDate(d.due_date)}</span>
        </Fact>
        <Fact label="Source document">
          {d.source_document_id ? <Link to={`/documents/${d.source_document_id}`} className="font-medium text-brand-700 hover:underline dark:text-brand-300">View original</Link> : 'Entered manually'}
        </Fact>
        {d.external_accounting_id && <Fact label="Accounting reference"><span className="font-mono text-xs">{d.external_accounting_id}</span></Fact>}
      </dl>
    </Card>
  )

  const actions = canManage && EDITABLE.has(d.status) && (
    <Card title="Actions" description="Re-check or stop this invoice.">
      <div className="space-y-3">
        <Button variant="secondary" icon={RefreshCw} loading={rematch.isPending} className="w-full" onClick={() => rematch.mutate()}>Re-run matching</Button>
        <div className="border-t border-slate-100 pt-3">
          <label className="block text-sm">
            <span className="font-medium text-slate-700">Rejection reason (at least 3 characters)</span>
            <input className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
          <Button
            variant="secondary"
            icon={XCircle}
            className="mt-2 w-full text-red-700 hover:border-red-300 hover:bg-red-50"
            disabled={reason.trim().length < 3 || reject.isPending}
            onClick={async () => {
              const ok = await confirm({
                title: `Reject invoice ${d.invoice_number}?`,
                body: <>{d.vendor_name ?? 'Unknown vendor'} · {formatMoney(d.total_amount, d.currency)}. The invoice will not be approved or exported. Reason: “{reason.trim()}”.</>,
                confirmLabel: 'Reject invoice',
                destructive: true,
              })
              if (ok) reject.mutate()
            }}
          >
            Reject invoice
          </Button>
        </div>
      </div>
      {(rematch.isError || reject.isError) && <div className="mt-3"><ErrorState error={rematch.error ?? reject.error} /></div>}
    </Card>
  )

  const approval = d.approval && (
    <ApprovalPanel key={`${d.approval.id}-${d.version}`} requestId={d.approval.id} onChanged={() => void qc.invalidateQueries({ queryKey: key })} />
  )
  const exportCard = canSeeExport && ['approved', 'ready_for_export', 'exported'].includes(d.status) && (
    <ExportCard invoiceId={d.id} invoiceVersion={d.version} invoiceStatus={d.status} onChanged={() => void qc.invalidateQueries({ queryKey: key })} />
  )
  const closed = closedExc.length > 0 && (
    <details className="group rounded-xl border border-slate-200 bg-surface p-4 shadow-card">
      <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 font-medium text-slate-900 md:min-h-0">
        Closed exceptions ({closedExc.length})
        <ChevronDown className="size-4 text-slate-500 transition-transform group-open:rotate-180" aria-hidden="true" />
      </summary>
      <div className="mt-3 space-y-3">{closedExc.map((e) => <ExceptionCard key={e.id} exc={e} />)}</div>
    </details>
  )
  const timeline = <Timeline path={`/invoices/${d.id}/timeline`} />

  return (
    <div className="space-y-6">
      <div>
        <BackLink to="/invoices">Invoices</BackLink>
        <PageHeader
          title={`Invoice ${d.invoice_number}`}
          eyebrow="Accounts payable · Invoice"
          icon={ReceiptText}
          actions={
            <>
              {d.source_document_id && (
                <Button
                  variant="secondary"
                  icon={docOpen ? PanelLeftClose : PanelLeftOpen}
                  aria-expanded={docOpen}
                  aria-controls="invoice-original"
                  onClick={() => setDocOpen(!docOpen)}
                >
                  {docOpen ? 'Hide original' : 'Show original'}
                </Button>
              )}
              {editable && !editing && !(needsVendor || needsPO) ? (
                <Button variant="secondary" onClick={() => { patch.reset(); setEditing(true) }}>Correct invoice data</Button>
              ) : null}
            </>
          }
          subtitle={
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span data-testid="invoice-status"><StatusBadge status={d.status} /></span>
              <span className="font-medium text-slate-800">{d.vendor_name ?? 'Unknown vendor'}</span>
              <span aria-hidden="true" className="text-slate-300">·</span>
              <span className="font-semibold text-slate-900 tabular-nums">{formatMoney(d.total_amount, d.currency)}</span>
              {d.po_number && <><span aria-hidden="true" className="text-slate-300">·</span><span>{d.po_number}</span></>}
            </span>
          }
        />
        <section aria-label="Invoice summary" className="-mt-1 overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-card animate-fade-in">
          <div className="grid grid-cols-2 gap-x-4 gap-y-4 border-b border-slate-100 p-5 sm:grid-cols-4">
            <Stat label="Invoice total" value={formatMoney(d.total_amount, d.currency)} hint={`${d.lines.length} line${d.lines.length === 1 ? '' : 's'} · ${d.currency}`} />
            <Stat
              label="Due"
              value={formatDate(d.due_date)}
              hint={SETTLED.has(d.status) ? humanize(d.status) : overdue ? `Overdue · ${relativeDay(d.due_date)}` : relativeDay(d.due_date) ?? 'No due date'}
              tone={overdue ? 'danger' : 'default'}
            />
            <Stat
              label="Open exceptions"
              value={openExc.length}
              hint={openExc.length ? 'Blocking approval' : 'None open'}
              tone={openExc.length ? 'danger' : 'success'}
            />
            <Stat
              label="Match"
              value={d.match ? humanize(d.match.status) : 'Not run'}
              hint={d.match ? `${humanize(d.match.match_type)} match` : 'Runs on save'}
              tone={!d.match ? 'default' : d.match.status === 'exception' ? 'danger' : 'success'}
            />
          </div>
          <div className="px-5 pt-4 pb-5">
            <InvoiceStepper status={d.status} />
          </div>
        </section>
      </div>

      {split ? (
        <div className="grid gap-6 xl:grid-cols-[minmax(0,4fr)_minmax(0,7fr)]">
          {docPanel}
          <div className="min-w-0 space-y-6">
            {banners}
            {exceptionsBlock}
            {aiPanel}
            {correction}
            {approval}
            {exportCard}
            {matchCard}
            {linesCard}
            <div className="grid gap-6 2xl:grid-cols-2">
              {facts}
              {actions}
            </div>
            {closed}
            {timeline}
          </div>
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem] 2xl:grid-cols-[minmax(0,1fr)_22rem]">
          <div className="min-w-0 space-y-6">
            {docOpen && docPanel}
            {banners}
            {exceptionsBlock}
            {aiPanel}
            {correction}
            {matchCard}
            {linesCard}
            {closed}
          </div>
          <aside aria-label="Invoice side panel" className="min-w-0 space-y-6">
            {approval}
            {exportCard}
            {facts}
            {actions}
            {timeline}
          </aside>
        </div>
      )}
    </div>
  )
}

function Num({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <td className={`px-2 py-3 text-right align-top whitespace-nowrap text-slate-700 tabular-nums ${className}`}>{children}</td>
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2 first:pt-0 last:pb-0">
      <dt className="shrink-0 text-slate-500">{label}</dt>
      <dd className="min-w-0 text-right break-words text-slate-900">{children ?? '—'}</dd>
    </div>
  )
}

/**
 * Decorative bars under a line's description: what was accepted on site versus what has been
 * billed so far, relative to the larger of ordered and billed. The exact numbers are in the row.
 */
function QuantityBar({ r }: { r: MatchLineResult }) {
  const ordered = Number(r.ordered ?? 0)
  const accepted = Number(r.accepted ?? 0)
  const billed = Number(r.cumulative_billed ?? r.quantity_billed ?? 0)
  const scale = Math.max(ordered, billed, accepted)
  if (!scale) return null
  const pct = (v: number) => `${Math.min(100, (v / scale) * 100)}%`
  const within = Math.min(billed, accepted)
  return (
    <span aria-hidden="true" className="mt-2 block w-full max-w-56 space-y-1">
      <span className="relative block h-1.5 overflow-hidden rounded-full bg-slate-100">
        <span className="absolute inset-y-0 left-0 rounded-full bg-green-500" style={{ width: pct(accepted) }} />
      </span>
      <span className="relative block h-1.5 overflow-hidden rounded-full bg-slate-100">
        <span className="absolute inset-y-0 left-0 rounded-full bg-brand-500" style={{ width: pct(within) }} />
        {billed > accepted && (
          <span className="absolute inset-y-0 rounded-r-full bg-red-500" style={{ left: pct(accepted), width: `calc(${pct(billed)} - ${pct(accepted)})` }} />
        )}
      </span>
    </span>
  )
}
