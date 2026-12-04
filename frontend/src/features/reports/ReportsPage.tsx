import { useQuery } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'

import { Card, Empty, ErrorState, Loading, PageHeader, StatusBadge, TableScroll } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { AgingReport, FulfillmentRow, PerformanceReport, SpendReport, VendorPerformanceRow } from '../../lib/api/types'
import { useMe } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize, qty } from '../../lib/formatting/format'
import { AGING_LABELS, countsText } from './reportFormat'
import { AgingBars, BudgetMeter, CsvButton, DurationText, RateText, StatTile } from './widgets'

type Tab = { id: string; label: string; orgWide?: boolean }
const TABS: Tab[] = [
  { id: 'aging', label: 'AP aging' },
  { id: 'spend', label: 'Project spend' },
  { id: 'fulfillment', label: 'PO fulfillment' },
  { id: 'performance', label: 'Processing & AI', orgWide: true },
  { id: 'vendors', label: 'Vendor performance', orgWide: true },
  { id: 'operations', label: 'Operations', orgWide: true },
]
const PROJECT_SCOPED = new Set(['project_manager', 'site_supervisor'])

export function ReportsPage() {
  const { data: me } = useMe()
  const scoped = PROJECT_SCOPED.has(me?.active_organization?.role ?? '')
  const tabs = TABS.filter((t) => !(t.orgWide && scoped))
  const [params, setParams] = useSearchParams()
  const active = tabs.find((t) => t.id === params.get('tab')) ?? tabs[0] ?? TABS[0]!
  return (
    <section className="space-y-4">
      <PageHeader
        title="Reports"
        subtitle={<>Every figure is a live query of this organization’s records{me?.active_organization?.is_demo ? ' (fictional demo data)' : ''}.{scoped ? ' You see the projects assigned to you.' : ''}</>}
      />
      <div
        role="tablist"
        aria-label="Reports"
        className="flex flex-wrap gap-1 border-b border-slate-200"
        onKeyDown={(e) => {
          // Arrow keys move between tabs (roving tabindex, WAI-ARIA tabs pattern; UI-19).
          const i = tabs.findIndex((t) => t.id === active.id)
          const next = e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : null
          if (next === null) return
          e.preventDefault()
          const t = tabs[(next + tabs.length) % tabs.length]!
          setParams({ tab: t.id }, { replace: true })
          requestAnimationFrame(() => document.getElementById(`report-tab-${t.id}`)?.focus())
        }}
      >
        {tabs.map((t) => (
          <button
            key={t.id}
            id={`report-tab-${t.id}`}
            role="tab"
            type="button"
            tabIndex={t.id === active.id ? 0 : -1}
            aria-controls="report-panel"
            aria-selected={t.id === active.id}
            className={`-mb-px rounded-t border px-3 py-1.5 text-sm ${t.id === active.id ? 'border-slate-200 border-b-white bg-white font-medium' : 'border-transparent text-slate-600 hover:text-slate-900'}`}
            onClick={() => setParams({ tab: t.id }, { replace: true })}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="report-panel" aria-labelledby={`report-tab-${active.id}`} tabIndex={0}>
        {active.id === 'aging' && <AgingTab />}
        {active.id === 'spend' && <SpendTab />}
        {active.id === 'fulfillment' && <FulfillmentTab />}
        {active.id === 'performance' && <PerformanceTab />}
        {active.id === 'vendors' && <VendorsTab />}
        {active.id === 'operations' && <OperationsTab />}
      </div>
    </section>
  )
}

function Query<T>({ path, children }: { path: string; children: (data: T) => ReactNode }) {
  const q = useQuery({ queryKey: ['reports', path], queryFn: () => api.get<T>(path) })
  if (q.isPending) return <Loading />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  return <>{children(q.data)}</>
}

function Th({ children }: { children: ReactNode }) {
  return <th scope="col" className="px-3 py-2 font-medium whitespace-nowrap">{children}</th>
}

function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <TableScroll label={`${head[0] ?? 'Report'} table`} className="rounded-lg border border-slate-200 bg-white">
      <table className="min-w-full text-left text-sm">
        <thead className="bg-slate-50 text-slate-600"><tr>{head.map((h) => <Th key={h}>{h}</Th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </TableScroll>
  )
}

const td = 'px-3 py-1.5'
const num = 'px-3 py-1.5 text-right tabular-nums'

function AgingTab() {
  const [includeExported, setIncludeExported] = useState(true)
  const [asOf, setAsOf] = useState('')
  const qs = new URLSearchParams({ include_exported: String(includeExported) })
  if (asOf) qs.set('as_of', asOf)
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-4">
        <label className="text-sm">
          <span className="block text-slate-700">As of</span>
          <input type="date" className="mt-1 rounded border border-slate-300 px-2 py-1.5" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={includeExported} onChange={(e) => setIncludeExported(e.target.checked)} />
          Include bills already exported to accounting
        </label>
        <CsvButton path={`/reports/ap-aging.csv?${qs}`} filename="ap-aging.csv" />
      </div>
      <Query<AgingReport> path={`/reports/ap-aging?${qs}`}>
        {(r) => (
          <>
            <p className="text-sm text-slate-600">{r.note} As of {formatDate(r.as_of)}.</p>
            <Card title="Totals by days past due"><AgingBars buckets={r.totals.buckets} /></Card>
            {r.rows.length === 0 ? <Empty>No open payables.</Empty> : (
              <Table head={['Vendor', ...AGING_LABELS.map(([, l]) => l), 'Approved total', 'In process', 'Bills']}>
                {[...r.rows, r.totals].map((row) => (
                  <tr key={row.vendor_id ?? row.vendor_name} className={`border-t border-slate-100 ${row === r.totals ? 'font-semibold' : ''}`}>
                    <td className={td}>{row.vendor_id ? <Link to={`/vendors/${row.vendor_id}`} className="text-blue-800 underline">{row.vendor_name}</Link> : row.vendor_name}</td>
                    {AGING_LABELS.map(([k]) => <td key={k} className={num}>{formatMoney(row.buckets[k])}</td>)}
                    <td className={num} data-testid={row === r.totals ? 'aging-total' : undefined}>{formatMoney(row.approved_total)}</td>
                    <td className={num}>{formatMoney(row.in_process_total)}</td>
                    <td className={num}>{row.invoice_count}</td>
                  </tr>
                ))}
              </Table>
            )}
          </>
        )}
      </Query>
    </div>
  )
}

function SpendTab() {
  return (
    <div className="space-y-3">
      <div className="flex justify-end"><CsvButton path="/reports/project-spend.csv" filename="project-spend.csv" /></div>
      <Query<SpendReport> path="/reports/project-spend">
        {(r) => r.projects.length === 0 ? <Empty>No projects to report.</Empty> : (
          <>
            <Table head={['Project', 'Budget', 'Committed', 'Approved invoiced', 'Pending invoiced', 'Exposure', 'Budget used']}>
              {r.projects.map((p) => (
                <tr key={p.project_id} className="border-t border-slate-100">
                  <td className={td}><Link to={`/projects/${p.project_id}`} className="text-blue-800 underline">{p.project_code}</Link> {p.project_name}</td>
                  <td className={num}>{formatMoney(p.budget)}</td>
                  <td className={num}>{formatMoney(p.committed)}</td>
                  <td className={num}>{formatMoney(p.invoiced_approved)}</td>
                  <td className={num}>{formatMoney(p.invoiced_pending)}</td>
                  <td className={num}>{formatMoney(p.exposure)}</td>
                  <td className={td}><BudgetMeter percent={p.percent_used} label={`${p.project_code} budget used`} /></td>
                </tr>
              ))}
            </Table>
            <details className="rounded-lg border border-slate-200 bg-white p-3" open>
              <summary className="cursor-pointer font-medium">By cost code</summary>
              <div className="mt-2">
                <Table head={['Project', 'Cost code', 'Budget', 'Committed', 'Approved invoiced', 'Pending', 'Remaining', 'Used']}>
                  {r.lines.map((l) => (
                    <tr key={`${l.project_id}-${l.cost_code}`} className="border-t border-slate-100">
                      <td className={td}>{l.project_code}</td>
                      <td className={td}>{l.cost_code} <span className="text-slate-600">{l.cost_code_name}</span></td>
                      <td className={num}>{formatMoney(l.budget)}</td>
                      <td className={num}>{formatMoney(l.committed)}</td>
                      <td className={num}>{formatMoney(l.invoiced_approved)}</td>
                      <td className={num}>{formatMoney(l.invoiced_pending)}</td>
                      <td className={num}>{formatMoney(l.remaining)}</td>
                      <td className={td}>{l.over_budget ? <strong className="text-red-800">▲ Over budget ({l.percent_used}%)</strong> : l.percent_used === null ? 'No budget' : `${l.percent_used}%`}</td>
                    </tr>
                  ))}
                </Table>
              </div>
            </details>
            <dl className="grid gap-1 text-xs text-slate-600 sm:grid-cols-2">
              {Object.entries(r.definitions).map(([k, v]) => <div key={k}><dt className="inline font-medium">{humanize(k)}:</dt> <dd className="inline">{v}</dd></div>)}
            </dl>
          </>
        )}
      </Query>
    </div>
  )
}

function FulfillmentTab() {
  const [openOnly, setOpenOnly] = useState(true)
  const path = `/reports/po-fulfillment?open_only=${openOnly}`
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} /> Open purchase orders only
        </label>
        <CsvButton path={`/reports/po-fulfillment.csv?open_only=${openOnly}`} filename="po-fulfillment.csv" />
      </div>
      <Query<FulfillmentRow[]> path={path}>
        {(rows) => rows.length === 0 ? <Empty>No purchase orders.</Empty> : (
          <Table head={['PO', 'Status', 'Vendor', 'Project', 'Expected', 'Received (by value)', 'Remaining qty', 'Ordered', 'Received value', 'Invoiced (approved)', 'Deliveries']}>
            {rows.map((r) => (
              <tr key={r.purchase_order_id} className="border-t border-slate-100">
                <td className={td}><Link to={`/purchase-orders/${r.purchase_order_id}`} className="text-blue-800 underline">{r.po_number}</Link></td>
                <td className={td}><StatusBadge status={r.status} /></td>
                <td className={td}>{r.vendor_name}</td>
                <td className={td}>{r.project_code}</td>
                <td className={td}>{formatDate(r.expected_delivery_date)}{r.overdue && <strong className="ml-1 text-red-800" data-testid="overdue">▲ Overdue</strong>}</td>
                <td className={num}>{r.percent_received === null ? '—' : `${r.percent_received}%`}</td>
                <td className={num}>{r.quantity_remaining === null ? <span className="text-xs text-slate-600">mixed units</span> : `${qty(r.quantity_remaining)}${r.unit_of_measure ? ` ${r.unit_of_measure}` : ''}`}</td>
                <td className={num}>{formatMoney(r.ordered_amount)}</td>
                <td className={num}>{formatMoney(r.received_value)}</td>
                <td className={num}>{formatMoney(r.invoiced_amount)}</td>
                <td className={num}>{r.deliveries}</td>
              </tr>
            ))}
          </Table>
        )}
      </Query>
    </div>
  )
}

function PerformanceTab() {
  const [days, setDays] = useState(90)
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <label className="text-sm">
          <span className="block text-slate-700">Period</span>
          <select className="mt-1 rounded border border-slate-300 px-2 py-1.5" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {[30, 90, 180, 365].map((d) => <option key={d} value={d}>Last {d} days</option>)}
          </select>
        </label>
        <CsvButton path={`/reports/processing-performance.csv?days=${days}`} filename="processing-throughput.csv" />
      </div>
      <Query<PerformanceReport> path={`/reports/processing-performance?days=${days}`}>
        {(p) => (
          <>
            <p className="text-sm text-slate-600">{p.note}</p>
            <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <StatTile label="Invoices received" value={p.invoices_received} />
              <StatTile label="Had an exception" value={<RateText rate={p.exception_rate} />} hint="Open or resolved" testId="perf-exception-rate" />
              <StatTile label="Approved with no exception" value={<RateText rate={p.touchless_rate} />} />
              <StatTile label="Machine extractions sent to review" value={<RateText rate={p.extraction_review_rate} />} />
              <StatTile label="Receipt → approval" value={<DurationText d={p.receipt_to_approval} />} />
              <StatTile label="Approval → export" value={<DurationText d={p.approval_to_export} />} />
              <StatTile label="Approval decision time" value={<DurationText d={p.approval_decision_time} />} />
              <StatTile label="Requisition → draft PO" value={<DurationText d={p.requisition_to_po} />} />
            </dl>
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="Pending approvals by age">
                <p className="text-sm">{countsText(p.approvals_pending_by_age)} · <strong>{p.approvals_overdue}</strong> past due</p>
              </Card>
              <Card title="Documents and AI use">
                <p className="text-sm">Documents: {countsText(p.documents_by_status)}</p>
                <p className="text-sm">Extractions by method: {countsText(p.extractions_by_provider)}</p>
                <p className="text-sm" data-testid="ai-usage">Paid AI calls: <strong>{p.ai_calls}</strong> · tokens in {p.ai_prompt_tokens.toLocaleString()} / out {p.ai_completion_tokens.toLocaleString()}</p>
              </Card>
            </div>
            <Card title="Exceptions by type">
              {p.exceptions_by_type.length === 0 ? <Empty>No exceptions in this period.</Empty> : (
                <Table head={['Type', 'Raised', 'Still open', 'Median time to resolve']}>
                  {p.exceptions_by_type.map((e) => (
                    <tr key={e.exception_type} className="border-t border-slate-100">
                      <td className={td}>{humanize(e.exception_type)}</td>
                      <td className={num}>{e.raised}</td>
                      <td className={num}>{e.open}</td>
                      <td className={num}>{e.median_hours_to_resolve ? `${e.median_hours_to_resolve} h` : '—'}</td>
                    </tr>
                  ))}
                </Table>
              )}
            </Card>
            <Card title="Weekly throughput">
              {p.throughput.length === 0 ? <Empty>No activity in this period.</Empty> : (
                <Table head={['Week', 'Invoices received', 'Approved', 'Exported', 'Documents uploaded']}>
                  {p.throughput.map((w) => (
                    <tr key={w.week} className="border-t border-slate-100">
                      <td className={td}>{w.week}</td>
                      <td className={num}>{w.invoices_received}</td>
                      <td className={num}>{w.invoices_approved}</td>
                      <td className={num}>{w.invoices_exported}</td>
                      <td className={num}>{w.documents_uploaded}</td>
                    </tr>
                  ))}
                </Table>
              )}
            </Card>
          </>
        )}
      </Query>
    </div>
  )
}

function VendorsTab() {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-600">Rates appear only for vendors with at least 3 deliveries. On-time needs an expected delivery date on the PO.</p>
        <CsvButton path="/reports/vendor-performance.csv" filename="vendor-performance.csv" />
      </div>
      <Query<VendorPerformanceRow[]> path="/reports/vendor-performance">
        {(rows) => rows.length === 0 ? <Empty>No vendor activity yet.</Empty> : (
          <Table head={['Vendor', 'POs', 'Deliveries', 'On time', 'Damaged or rejected', 'Invoices', 'Invoices with variance']}>
            {rows.map((v) => (
              <tr key={v.vendor_id} className="border-t border-slate-100" data-testid={`vendor-${v.vendor_code}`}>
                <td className={td}><Link to={`/vendors/${v.vendor_id}`} className="text-blue-800 underline">{v.vendor_name}</Link></td>
                <td className={num}>{v.purchase_orders}</td>
                <td className={num}>{v.deliveries}</td>
                <td className={num}><RateText rate={v.on_time} /></td>
                <td className={num}>{v.damage_reject_percent === null ? <span className="text-slate-500">Not enough data</span> : `${v.damage_reject_percent}%`}</td>
                <td className={num}>{v.invoices}</td>
                <td className={num}><RateText rate={v.invoice_variance} /></td>
              </tr>
            ))}
          </Table>
        )}
      </Query>
    </div>
  )
}

interface Operations {
  jobs_by_status: Record<string, Record<string, number>>
  oldest_queued_minutes: string | null
  stuck_running: number
  recent_failures: { id: string; job_type: string; attempts: number; last_error_safe: string | null; updated_at: string }[]
  documents_failed: number
  exports_unresolved: number
  approvals_overdue: number
  note: string
}

function OperationsTab() {
  return (
    <Query<Operations> path="/reports/operations">
      {(o) => (
        <div className="space-y-3">
          <p className="text-sm text-slate-600">{o.note}</p>
          <dl className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <StatTile label="Oldest waiting job" value={o.oldest_queued_minutes === null ? 'None' : `${o.oldest_queued_minutes} min`} testId="ops-oldest" />
            <StatTile label="Stuck jobs" value={o.stuck_running} />
            <StatTile label="Failed documents" value={<Link to="/documents" className="underline decoration-slate-300">{o.documents_failed}</Link>} />
            <StatTile label="Exports not confirmed" value={<Link to="/accounting" className="underline decoration-slate-300">{o.exports_unresolved}</Link>} />
            <StatTile label="Approvals past due" value={<Link to="/approvals" className="underline decoration-slate-300">{o.approvals_overdue}</Link>} />
          </dl>
          <Table head={['Job type', 'Queued', 'Running', 'Succeeded', 'Failed']}>
            {Object.entries(o.jobs_by_status).map(([type, counts]) => (
              <tr key={type} className="border-t border-slate-100">
                <td className={td}>{humanize(type.replace('.', ' '))}</td>
                {['queued', 'running', 'succeeded', 'failed'].map((s) => <td key={s} className={num}>{counts[s] ?? 0}</td>)}
              </tr>
            ))}
          </Table>
          <Card title="Recent failures">
            {o.recent_failures.length === 0 ? <Empty>No failed background jobs.</Empty> : (
              <ul className="space-y-1 text-sm">
                {o.recent_failures.map((f) => (
                  <li key={f.id}>{formatDate(f.updated_at)} · {humanize(f.job_type.replace('.', ' '))} after {f.attempts} attempt(s): <span className="text-red-800">{f.last_error_safe ?? 'no detail'}</span></li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}
    </Query>
  )
}
