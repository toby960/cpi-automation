import { useQuery } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import {
  Activity,
  BarChart3,
  Bot,
  CalendarClock,
  CheckCircle2,
  ChevronRight,
  Cog,
  FileX2,
  FolderKanban,
  Hourglass,
  Inbox,
  Info,
  Landmark,
  type LucideIcon,
  PackageCheck,
  ReceiptText,
  ScanText,
  ShoppingCart,
  Timer,
  TrendingUp,
  TriangleAlert,
  Truck,
  Users,
  Wallet,
} from 'lucide-react'

import { Card, Empty, ErrorState, Loading, PageHeader, StatusBadge, TableScroll } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { AgingReport, FulfillmentRow, PerformanceReport, SpendReport, VendorPerformanceRow } from '../../lib/api/types'
import { useMe } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize, qty } from '../../lib/formatting/format'
import { AskData } from '../ai/AiPanels'
import { ColumnChart } from './charts'
import { sumMoney } from './chartUtils'
import { AGING_LABELS, countsText } from './reportFormat'
import { AgingBars, BudgetMeter, CsvButton, DurationText, RateText, StatTile } from './widgets'

type Tab = { id: string; label: string; icon: LucideIcon; orgWide?: boolean }
const TABS: Tab[] = [
  { id: 'aging', label: 'AP aging', icon: Wallet },
  { id: 'spend', label: 'Project spend', icon: FolderKanban },
  { id: 'fulfillment', label: 'PO fulfillment', icon: PackageCheck },
  { id: 'performance', label: 'Processing & AI', icon: Bot, orgWide: true },
  { id: 'vendors', label: 'Vendor performance', icon: Users, orgWide: true },
  { id: 'operations', label: 'Operations', icon: Activity, orgWide: true },
]
const PROJECT_SCOPED = new Set(['project_manager', 'site_supervisor'])

export function ReportsPage() {
  const { data: me } = useMe()
  const scoped = PROJECT_SCOPED.has(me?.active_organization?.role ?? '')
  const tabs = TABS.filter((t) => !(t.orgWide && scoped))
  const [params, setParams] = useSearchParams()
  const active = tabs.find((t) => t.id === params.get('tab')) ?? tabs[0] ?? TABS[0]!
  return (
    <section className="space-y-5">
      <PageHeader
        title="Reports"
        eyebrow="Insights"
        icon={BarChart3}
        subtitle={<>Every figure is a live query of this organization’s records{me?.active_organization?.is_demo ? ' (fictional demo data)' : ''}.{scoped ? ' You see the projects assigned to you.' : ''}</>}
      />
      <AskData />
      <div
        role="tablist"
        aria-label="Reports"
        className="-mx-1 flex max-w-full gap-1 overflow-x-auto rounded-xl border border-slate-200 bg-slate-100/70 p-1 sm:mx-0 sm:inline-flex sm:flex-wrap"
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
            className={`inline-flex min-h-11 shrink-0 items-center gap-2 rounded-lg px-3.5 text-sm whitespace-nowrap transition-colors md:min-h-9 ${
              t.id === active.id ? 'bg-surface font-semibold text-slate-900 shadow-card ring-1 ring-slate-200' : 'font-medium text-slate-600 hover:bg-surface/60 hover:text-slate-900'
            }`}
            onClick={() => setParams({ tab: t.id }, { replace: true })}
          >
            <t.icon className={`size-4 ${t.id === active.id ? 'text-brand-600 dark:text-brand-300' : 'text-slate-400'}`} aria-hidden="true" />
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="report-panel" aria-labelledby={`report-tab-${active.id}`} tabIndex={0} className="rounded-xl focus-visible:outline-offset-4">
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

function Th({ children, right }: { children: ReactNode; right?: boolean }) {
  return <th scope="col" className={`sticky top-0 z-[1] border-b border-slate-200 bg-slate-50 px-3 py-2.5 font-semibold whitespace-nowrap ${right ? 'text-right' : ''}`}>{children}</th>
}

/** Report table: bordered surface, sticky header (desktop scrolls inside the card), numeric columns right-aligned. */
function Table({ head, children, numeric = [], caption }: { head: string[]; children: ReactNode; numeric?: number[]; caption?: string }) {
  return (
    <TableScroll label={`${head[0] ?? 'Report'} table`} className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-card">
      <div className="lg:max-h-[34rem] lg:overflow-y-auto">
        <table className="min-w-full text-left text-sm">
          {caption && <caption className="sr-only">{caption}</caption>}
          <thead className="text-slate-600"><tr>{head.map((h, i) => <Th key={h} right={numeric.includes(i)}>{h}</Th>)}</tr></thead>
          <tbody className="divide-y divide-slate-100">{children}</tbody>
        </table>
      </div>
    </TableScroll>
  )
}

/** Filter bar above a report: controls left, export right. */
function Toolbar({ children, actions }: { children?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3 rounded-xl border border-slate-200 bg-surface p-3 shadow-card sm:px-4">
      <div className="flex min-w-0 flex-wrap items-end gap-x-5 gap-y-3">{children}</div>
      {actions}
    </div>
  )
}

function Note({ children }: { children: ReactNode }) {
  return (
    <p className="flex gap-2 text-sm text-slate-600">
      <Info className="mt-0.5 size-4 shrink-0 text-slate-400" aria-hidden="true" />
      <span>{children}</span>
    </p>
  )
}

const control = 'mt-1 block min-h-11 rounded-lg border border-slate-300 bg-surface px-3 py-1.5 text-sm text-slate-900 shadow-sm hover:border-slate-400 focus:border-brand-500 focus:ring-2 focus:ring-brand-500/25 focus:outline-none md:min-h-9'
const fieldLabel = 'text-xs font-medium tracking-wide text-slate-500 uppercase'
const check = 'flex min-h-11 cursor-pointer items-center gap-2 text-sm text-slate-700 md:min-h-9'
const checkbox = 'size-4 rounded accent-brand-600'
const link = 'font-medium text-brand-700 hover:underline dark:text-brand-300'

const td = 'px-3 py-2'
const num = 'px-3 py-2 text-right tabular-nums'

function AgingTab() {
  const [includeExported, setIncludeExported] = useState(true)
  const [asOf, setAsOf] = useState('')
  const qs = new URLSearchParams({ include_exported: String(includeExported) })
  if (asOf) qs.set('as_of', asOf)
  return (
    <div className="space-y-4">
      <Toolbar actions={<CsvButton path={`/reports/ap-aging.csv?${qs}`} filename="ap-aging.csv" />}>
        <label className="text-sm">
          <span className={fieldLabel}>As of</span>
          <input type="date" className={control} value={asOf} onChange={(e) => setAsOf(e.target.value)} />
        </label>
        <label className={check}>
          <input type="checkbox" className={checkbox} checked={includeExported} onChange={(e) => setIncludeExported(e.target.checked)} />
          Include bills already exported to accounting
        </label>
      </Toolbar>
      <Query<AgingReport> path={`/reports/ap-aging?${qs}`}>
        {(r) => (
          <>
            <Note>{r.note} As of {formatDate(r.as_of)}.</Note>
            <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <StatTile icon={Wallet} label="Approved, unpaid" value={formatMoney(r.totals.approved_total)} />
              <StatTile
                icon={CalendarClock}
                tone="amber"
                label="Past due"
                value={formatMoney(sumMoney([r.totals.buckets.days_1_30, r.totals.buckets.days_31_60, r.totals.buckets.days_61_90, r.totals.buckets.days_over_90]))}
                hint={`Over 90 days: ${formatMoney(r.totals.buckets.days_over_90)}`}
              />
              <StatTile icon={Inbox} tone="slate" label="Received, in process" value={formatMoney(r.totals.in_process_total)} hint="Not yet approved" />
              <StatTile icon={ReceiptText} tone="slate" label="Bills" value={r.totals.invoice_count} hint={`${r.rows.length} vendor${r.rows.length === 1 ? '' : 's'}`} />
            </dl>
            <Card title="Totals by days past due" icon={BarChart3}><AgingBars buckets={r.totals.buckets} /></Card>
            {r.rows.length === 0 ? <Empty art="inbox" title="No open payables">Approved bills that are not yet paid appear here.</Empty> : (
              <Table head={['Vendor', ...AGING_LABELS.map(([, l]) => l), 'Approved total', 'In process', 'Bills']} numeric={[1, 2, 3, 4, 5, 6, 7, 8, 9]} caption="Payables by vendor and days past due">
                {[...r.rows, r.totals].map((row) => (
                  <tr key={row.vendor_id ?? row.vendor_name} className={row === r.totals ? 'bg-slate-50 font-semibold' : ''}>
                    <td className={`${td} whitespace-nowrap`}>{row.vendor_id ? <Link to={`/vendors/${row.vendor_id}`} className={link}>{row.vendor_name}</Link> : row.vendor_name}</td>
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
    <div className="space-y-4">
      <Toolbar actions={<CsvButton path="/reports/project-spend.csv" filename="project-spend.csv" />}>
        <p className="py-2 text-sm text-slate-600">Budget, commitments and invoices per project and cost code.</p>
      </Toolbar>
      <Query<SpendReport> path="/reports/project-spend">
        {(r) => r.projects.length === 0 ? <Empty art="search" title="No projects to report">Projects with a budget appear here.</Empty> : (
          <>
            <Card title="Budget used by project" icon={FolderKanban} description="Exposure as a share of the current budget">
              <ul className="grid gap-x-8 gap-y-4 md:grid-cols-2">
                {r.projects.map((p) => (
                  <li key={p.project_id} className="min-w-0">
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
                      <span className="min-w-0 truncate"><span className="font-semibold text-slate-900">{p.project_code}</span> <span className="text-slate-600">{p.project_name}</span></span>
                      <span className="text-xs text-slate-600 tabular-nums"><span className="font-medium text-slate-900">{formatMoney(p.exposure)}</span> of {formatMoney(p.budget)}</span>
                    </div>
                    <div className="mt-1.5"><BudgetMeter wide percent={p.percent_used} label={`${p.project_code} budget used`} /></div>
                  </li>
                ))}
              </ul>
            </Card>
            <Table head={['Project', 'Budget', 'Committed', 'Approved invoiced', 'Pending invoiced', 'Exposure', 'Budget used']} numeric={[1, 2, 3, 4, 5, 6]} caption="Spend by project">
              {r.projects.map((p) => (
                <tr key={p.project_id}>
                  <td className={`${td} min-w-[14rem]`}><Link to={`/projects/${p.project_id}`} className={link}>{p.project_code}</Link> <span className="text-slate-600">{p.project_name}</span></td>
                  <td className={num}>{formatMoney(p.budget)}</td>
                  <td className={num}>{formatMoney(p.committed)}</td>
                  <td className={num}>{formatMoney(p.invoiced_approved)}</td>
                  <td className={num}>{formatMoney(p.invoiced_pending)}</td>
                  <td className={num}>{formatMoney(p.exposure)}</td>
                  <td className={num}>{p.percent_used === null ? 'No budget' : `${p.percent_used}%`}{Number(p.percent_used) > 100 && <strong className="ml-1 text-red-800">▲ over</strong>}</td>
                </tr>
              ))}
            </Table>
            <details className="group rounded-xl border border-slate-200 bg-surface p-4 shadow-card" open>
              <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 font-semibold text-slate-900 md:min-h-0">
                <ChevronRight className="size-4 text-slate-400 transition-transform group-open:rotate-90" aria-hidden="true" />
                By cost code
                <span className="text-sm font-normal text-slate-500">({r.lines.length})</span>
              </summary>
              <div className="mt-3">
                <Table head={['Project', 'Cost code', 'Budget', 'Committed', 'Approved invoiced', 'Pending', 'Remaining', 'Used']} numeric={[2, 3, 4, 5, 6, 7]} caption="Spend by cost code">
                  {r.lines.map((l) => (
                    <tr key={`${l.project_id}-${l.cost_code}`} className={l.over_budget ? 'bg-red-50/60' : ''}>
                      <td className={`${td} whitespace-nowrap`}>{l.project_code}</td>
                      <td className={`${td} min-w-[13rem]`}>{l.cost_code} <span className="text-slate-600">{l.cost_code_name}</span></td>
                      <td className={num}>{formatMoney(l.budget)}</td>
                      <td className={num}>{formatMoney(l.committed)}</td>
                      <td className={num}>{formatMoney(l.invoiced_approved)}</td>
                      <td className={num}>{formatMoney(l.invoiced_pending)}</td>
                      <td className={num}>{formatMoney(l.remaining)}</td>
                      <td className={`${num} whitespace-nowrap`}>{l.over_budget ? <strong className="text-red-800">▲ Over budget ({l.percent_used}%)</strong> : l.percent_used === null ? 'No budget' : `${l.percent_used}%`}</td>
                    </tr>
                  ))}
                </Table>
              </div>
            </details>
            <dl className="grid gap-x-6 gap-y-2 rounded-xl border border-dashed border-slate-300 p-4 text-xs text-slate-600 sm:grid-cols-2">
              {Object.entries(r.definitions).map(([k, v]) => <div key={k}><dt className="inline font-semibold text-slate-700">{humanize(k)}:</dt> <dd className="inline">{v}</dd></div>)}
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
    <div className="space-y-4">
      <Toolbar actions={<CsvButton path={`/reports/po-fulfillment.csv?open_only=${openOnly}`} filename="po-fulfillment.csv" />}>
        <label className={check}>
          <input type="checkbox" className={checkbox} checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} /> Open purchase orders only
        </label>
      </Toolbar>
      <Query<FulfillmentRow[]> path={path}>
        {(rows) => rows.length === 0 ? <Empty art="search" title="No purchase orders">Try including closed purchase orders.</Empty> : (
          <>
          <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatTile icon={ShoppingCart} label="Purchase orders" value={rows.length} />
            <StatTile icon={CalendarClock} tone={rows.some((r) => r.overdue) ? 'red' : 'green'} label="Overdue" value={rows.filter((r) => r.overdue).length} hint="Past the expected delivery date" />
            <StatTile icon={PackageCheck} tone="slate" label="Ordered value" value={formatMoney(sumMoney(rows.map((r) => r.ordered_amount)))} />
            <StatTile icon={Truck} tone="slate" label="Received value" value={formatMoney(sumMoney(rows.map((r) => r.received_value)))} />
          </dl>
          <Table head={['PO', 'Status', 'Vendor', 'Project', 'Expected', 'Received (by value)', 'Remaining qty', 'Ordered', 'Received value', 'Invoiced (approved)', 'Deliveries']} numeric={[6, 7, 8, 9, 10]} caption="Purchase order fulfillment">
            {rows.map((r) => (
              <tr key={r.purchase_order_id}>
                <td className={`${td} whitespace-nowrap`}><Link to={`/purchase-orders/${r.purchase_order_id}`} className={link}>{r.po_number}</Link></td>
                <td className={td}><StatusBadge status={r.status} /></td>
                <td className={td}>{r.vendor_name}</td>
                <td className={td}>{r.project_code}</td>
                <td className={`${td} whitespace-nowrap`}>{formatDate(r.expected_delivery_date)}{r.overdue && <strong className="ml-1 text-red-800" data-testid="overdue">▲ Overdue</strong>}</td>
                <td className={td}><ProgressCell percent={r.percent_received} /></td>
                <td className={num}>{r.quantity_remaining === null ? <span className="text-xs text-slate-600">mixed units</span> : `${qty(r.quantity_remaining)}${r.unit_of_measure ? ` ${r.unit_of_measure}` : ''}`}</td>
                <td className={num}>{formatMoney(r.ordered_amount)}</td>
                <td className={num}>{formatMoney(r.received_value)}</td>
                <td className={num}>{formatMoney(r.invoiced_amount)}</td>
                <td className={num}>{r.deliveries}</td>
              </tr>
            ))}
          </Table>
          </>
        )}
      </Query>
    </div>
  )
}

/** Received share as a thin single-hue bar with the number as text. */
function ProgressCell({ percent }: { percent: string | null }) {
  if (percent === null) return <span className="text-slate-500">—</span>
  const p = Math.max(0, Math.min(100, Number(percent)))
  return (
    <span className="flex items-center gap-2">
      <span aria-hidden="true" className="h-1.5 w-16 overflow-hidden rounded-full bg-slate-200">
        <span className="block h-full rounded-full bg-brand-600 dark:bg-brand-400" style={{ width: `${p}%` }} />
      </span>
      <span className="text-xs text-slate-700 tabular-nums">{percent}%</span>
    </span>
  )
}

function PerformanceTab() {
  const [days, setDays] = useState(90)
  return (
    <div className="space-y-4">
      <Toolbar actions={<CsvButton path={`/reports/processing-performance.csv?days=${days}`} filename="processing-throughput.csv" />}>
        <label className="text-sm">
          <span className={fieldLabel}>Period</span>
          <select className={control} value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {[30, 90, 180, 365].map((d) => <option key={d} value={d}>Last {d} days</option>)}
          </select>
        </label>
      </Toolbar>
      <Query<PerformanceReport> path={`/reports/processing-performance?days=${days}`}>
        {(p) => (
          <>
            <Note>{p.note}</Note>
            <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <StatTile icon={Inbox} label="Invoices received" value={p.invoices_received} />
              <StatTile icon={TriangleAlert} tone="amber" label="Had an exception" value={<RateText rate={p.exception_rate} />} hint="Open or resolved" testId="perf-exception-rate" />
              <StatTile icon={CheckCircle2} tone="green" label="Approved with no exception" value={<RateText rate={p.touchless_rate} />} />
              <StatTile icon={ScanText} label="Machine extractions sent to review" value={<RateText rate={p.extraction_review_rate} />} />
              <StatTile icon={Timer} tone="slate" label="Receipt → approval" value={<DurationText d={p.receipt_to_approval} />} />
              <StatTile icon={Timer} tone="slate" label="Approval → export" value={<DurationText d={p.approval_to_export} />} />
              <StatTile icon={Timer} tone="slate" label="Approval decision time" value={<DurationText d={p.approval_decision_time} />} />
              <StatTile icon={Timer} tone="slate" label="Requisition → draft PO" value={<DurationText d={p.requisition_to_po} />} />
            </dl>

            <Card title="Weekly throughput" icon={TrendingUp} description="Counts per week; hover or focus a column for the exact number">
              {p.throughput.length === 0 ? <Empty art="inbox" title="No activity in this period">Try a longer period.</Empty> : (
                <>
                  <div className="grid gap-x-8 gap-y-6 md:grid-cols-2">
                    {([
                      ['invoices_received', 'Invoices received'],
                      ['invoices_approved', 'Approved'],
                      ['invoices_exported', 'Exported'],
                      ['documents_uploaded', 'Documents uploaded'],
                    ] as const).map(([k, title]) => {
                      const total = p.throughput.reduce((a, w) => a + w[k], 0)
                      return (
                        <figure key={k} className="min-w-0">
                          <figcaption className="mb-1 flex items-baseline justify-between gap-2">
                            <span className="text-sm font-medium text-slate-700">{title}</span>
                            <span className="text-xs text-slate-500 tabular-nums"><span className="text-base font-semibold text-slate-900">{total}</span> in period</span>
                          </figcaption>
                          <ColumnChart
                            height={150}
                            label={`${title} per week`}
                            data={p.throughput.map((w) => ({ key: w.week, label: shortWeek(w.week), value: w[k], display: `${w[k]} · week of ${w.week}`, short: String(w[k]) }))}
                          />
                        </figure>
                      )
                    })}
                  </div>
                  <details className="group mt-5 border-t border-slate-100 pt-3">
                    <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 text-sm font-medium text-brand-700 md:min-h-0 dark:text-brand-300">
                      <ChevronRight className="size-4 transition-transform group-open:rotate-90" aria-hidden="true" />
                      Show as table
                    </summary>
                    <div className="mt-3">
                      <Table head={['Week', 'Invoices received', 'Approved', 'Exported', 'Documents uploaded']} numeric={[1, 2, 3, 4]} caption="Weekly throughput">
                        {p.throughput.map((w) => (
                          <tr key={w.week}>
                            <td className={td}>{w.week}</td>
                            <td className={num}>{w.invoices_received}</td>
                            <td className={num}>{w.invoices_approved}</td>
                            <td className={num}>{w.invoices_exported}</td>
                            <td className={num}>{w.documents_uploaded}</td>
                          </tr>
                        ))}
                      </Table>
                    </div>
                  </details>
                </>
              )}
            </Card>

            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="Pending approvals by age" icon={Hourglass}>
                <CountBars counts={p.approvals_pending_by_age} empty="No pending approvals." />
                <p className="mt-3 text-sm text-slate-600">
                  <strong className={p.approvals_overdue ? 'text-red-800' : 'text-slate-900'}>{p.approvals_overdue}</strong> past due
                </p>
              </Card>
              <Card title="Documents and AI use" icon={Bot}>
                <h3 className={fieldLabel}>Documents by status</h3>
                <div className="mt-2"><CountBars counts={p.documents_by_status} empty="No documents." /></div>
                <p className="mt-4 text-sm text-slate-600">Extractions by method: {countsText(p.extractions_by_provider)}</p>
                <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700" data-testid="ai-usage">
                  Paid AI calls: <strong>{p.ai_calls}</strong> · tokens in {p.ai_prompt_tokens.toLocaleString()} / out {p.ai_completion_tokens.toLocaleString()}
                </p>
              </Card>
            </div>
            {p.ai_by_feature.length > 0 && (
              <Card title="AI assistance by feature" icon={Bot} description="Suggestions by tier (rules first, then learned wording, then AI) and what people did with them. Acceptance shows once enough were decided.">
                <Table head={['Feature', 'Suggestions', 'Rules', 'Learned', 'AI', 'Accepted', 'Rejected', 'Acceptance', 'Paid calls', 'Tokens in / out']} numeric={[1, 2, 3, 4, 5, 6, 7, 8, 9]} caption="AI assistance by feature">
                  {p.ai_by_feature.map((f) => (
                    <tr key={f.feature} className="border-t border-slate-100" data-testid="ai-feature-row">
                      <td className="px-4 py-2.5 text-slate-900">{f.label}</td>
                      {[f.suggestions, f.by_source.rules, f.by_source.alias, f.by_source.ai, f.accepted, f.rejected].map((n, i) => (
                        <td key={i} className="px-4 py-2.5 text-right tabular-nums">{n}</td>
                      ))}
                      <td className="px-4 py-2.5 text-right tabular-nums">{f.acceptance_percent ? `${f.acceptance_percent}%` : '—'}</td>
                      <td className="px-4 py-2.5 text-right tabular-nums">{f.paid_calls}</td>
                      <td className="px-4 py-2.5 text-right tabular-nums">{f.prompt_tokens.toLocaleString()} / {f.completion_tokens.toLocaleString()}</td>
                    </tr>
                  ))}
                </Table>
              </Card>
            )}
            <Card title="Exceptions by type" icon={TriangleAlert}>
              {p.exceptions_by_type.length === 0 ? <Empty art="clipboard" title="No exceptions in this period">Clean invoices flowed straight through.</Empty> : (
                <Table head={['Type', 'Raised', 'Still open', 'Median time to resolve']} numeric={[1, 2, 3]} caption="Exceptions by type">
                  {p.exceptions_by_type.map((e) => (
                    <tr key={e.exception_type}>
                      <td className={td}>{humanize(e.exception_type)}</td>
                      <td className={num}>{e.raised}</td>
                      <td className={num}>{e.open}</td>
                      <td className={num}>{e.median_hours_to_resolve ? `${e.median_hours_to_resolve} h` : '—'}</td>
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

/** "2026-W49" -> "W49", "2026-11-23" -> "Nov 23" for axis labels; the tooltip and table keep the full date. */
function shortWeek(week: string): string {
  const iso = /^\d{4}-W(\d{1,2})$/.exec(week)
  if (iso) return `W${iso[1]}`
  const d = new Date(`${week}T00:00:00`)
  return Number.isNaN(d.getTime()) ? week : d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

/** Labelled single-hue bars for a small set of counts; the number is always printed. */
function CountBars({ counts, empty }: { counts: Record<string, number>; empty: string }) {
  const entries = Object.entries(counts)
  const max = Math.max(1, ...entries.map(([, n]) => n))
  if (entries.length === 0 || entries.every(([, n]) => n === 0)) return <p className="text-sm text-slate-600">{empty}</p>
  return (
    <ul className="space-y-2">
      {entries.map(([k, n]) => (
        <li key={k} className="grid grid-cols-[minmax(6rem,9rem)_1fr_2.5rem] items-center gap-3 text-sm">
          <span className="truncate text-slate-700">{humanize(k)}</span>
          <span aria-hidden="true" className="h-2 rounded-full bg-slate-100">
            {n > 0 && <span className="block h-full rounded-full bg-brand-600 dark:bg-brand-400" style={{ width: `${Math.max(3, (n / max) * 100)}%` }} />}
          </span>
          <span className="text-right font-medium text-slate-900 tabular-nums">{n}</span>
        </li>
      ))}
    </ul>
  )
}

function VendorsTab() {
  return (
    <div className="space-y-4">
      <Toolbar actions={<CsvButton path="/reports/vendor-performance.csv" filename="vendor-performance.csv" />}>
        <Note>Rates appear only for vendors with at least 3 deliveries. On-time needs an expected delivery date on the PO.</Note>
      </Toolbar>
      <Query<VendorPerformanceRow[]> path="/reports/vendor-performance">
        {(rows) => rows.length === 0 ? <Empty art="inbox" title="No vendor activity yet">Vendors appear once they have orders or invoices.</Empty> : (
          <Table head={['Vendor', 'POs', 'Deliveries', 'On time', 'Damaged or rejected', 'Invoices', 'Invoices with variance']} numeric={[1, 2, 3, 4, 5, 6]} caption="Vendor performance">
            {rows.map((v) => (
              <tr key={v.vendor_id} data-testid={`vendor-${v.vendor_code}`}>
                <td className={`${td} whitespace-nowrap`}><Link to={`/vendors/${v.vendor_id}`} className={link}>{v.vendor_name}</Link> <span className="text-xs text-slate-500">{v.vendor_code}</span></td>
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
        <div className="space-y-4">
          <Note>{o.note}</Note>
          <dl className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
            <StatTile icon={Hourglass} tone="slate" label="Oldest waiting job" value={o.oldest_queued_minutes === null ? 'None' : `${o.oldest_queued_minutes} min`} testId="ops-oldest" />
            <StatTile icon={Cog} tone={o.stuck_running ? 'red' : 'green'} label="Stuck jobs" value={o.stuck_running} />
            <StatTile icon={FileX2} tone={o.documents_failed ? 'red' : 'green'} label="Failed documents" value={<NumLink to="/documents">{o.documents_failed}</NumLink>} />
            <StatTile icon={Landmark} tone={o.exports_unresolved ? 'amber' : 'green'} label="Exports not confirmed" value={<NumLink to="/accounting">{o.exports_unresolved}</NumLink>} />
            <StatTile icon={CalendarClock} tone={o.approvals_overdue ? 'amber' : 'green'} label="Approvals past due" value={<NumLink to="/approvals">{o.approvals_overdue}</NumLink>} />
          </dl>
          <Table head={['Job type', 'Queued', 'Running', 'Succeeded', 'Failed']} numeric={[1, 2, 3, 4]} caption="Background jobs by status">
            {Object.entries(o.jobs_by_status).map(([type, counts]) => (
              <tr key={type}>
                <td className={td}>{humanize(type.replace('.', ' '))}</td>
                {['queued', 'running', 'succeeded', 'failed'].map((st) => (
                  <td key={st} className={`${num} ${st === 'failed' && (counts[st] ?? 0) > 0 ? 'font-semibold text-red-800' : ''}`}>{counts[st] ?? 0}</td>
                ))}
              </tr>
            ))}
          </Table>
          <Card title="Recent failures" icon={TriangleAlert}>
            {o.recent_failures.length === 0 ? <Empty art="clipboard" title="All clear">No failed background jobs.</Empty> : (
              <ul className="divide-y divide-slate-100 text-sm">
                {o.recent_failures.map((f) => (
                  <li key={f.id} className="flex flex-wrap gap-x-3 gap-y-0.5 py-2.5">
                    <span className="font-medium text-slate-900">{humanize(f.job_type.replace('.', ' '))}</span>
                    <span className="text-slate-500">{formatDate(f.updated_at)} · after {f.attempts} attempt(s)</span>
                    <span className="w-full text-red-800">{f.last_error_safe ?? 'no detail'}</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}
    </Query>
  )
}

function NumLink({ to, children }: { to: string; children: ReactNode }) {
  return <Link to={to} className="rounded decoration-slate-300 underline-offset-4 hover:text-brand-700 hover:underline dark:hover:text-brand-300">{children}</Link>
}
