import { useQuery } from '@tanstack/react-query'
import {
  ArrowRight,
  BarChart3,
  Bot,
  Boxes,
  CalendarClock,
  CheckCircle2,
  ClipboardCheck,
  ClipboardList,
  FileUp,
  FolderKanban,
  Gauge,
  Hash,
  Inbox,
  Landmark,
  PackageCheck,
  ReceiptText,
  ShoppingCart,
  TriangleAlert,
  Truck,
  Users,
  Wallet,
} from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { Link } from 'react-router'

import { BlueprintGrid, SiteSkyline } from '../../components/illustrations'
import { Card, ErrorState, type IconType, Skeleton } from '../../components/ui'
import { usePageTitle } from '../../components/usePageTitle'
import { api } from '../../lib/api/client'
import type { Dashboard } from '../../lib/api/types'
import { ROLE_LABELS } from '../../lib/api/types'
import { useMe, usePermission } from '../../lib/auth/session'
import { formatMoney } from '../../lib/formatting/format'
import { Ring } from '../reports/charts'
import { countsText } from '../reports/reportFormat'
import { AgingBars, BudgetMeter, RateText, StatTile } from '../reports/widgets'
import { ActivityTimeline } from './ActivityTimeline'
import { SeverityDonut } from './SeverityDonut'

const MASTER: { key: keyof Dashboard; label: string; icon: IconType }[] = [
  { key: 'active_projects', label: 'Active projects', icon: FolderKanban },
  { key: 'total_projects', label: 'All projects', icon: FolderKanban },
  { key: 'active_vendors', label: 'Active vendors', icon: Users },
  { key: 'approved_vendors', label: 'Approved vendors', icon: CheckCircle2 },
  { key: 'active_materials', label: 'Active materials', icon: Boxes },
  { key: 'active_cost_codes', label: 'Active cost codes', icon: Hash },
]

function greeting(d: Date): string {
  const h = d.getHours()
  return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

export function DashboardPage() {
  const { data: me } = useMe()
  const canReports = usePermission('reports:read')
  const canReceive = usePermission('receiving:create')
  const canRequest = usePermission('requisitions:create')
  const canUpload = usePermission('documents:upload')
  const canInvoice = usePermission('invoices:manage')
  const canDecide = usePermission('approvals:decide')
  const canExport = usePermission('accounting:export')
  const canPo = usePermission('purchase_orders:manage')
  const canExceptions = usePermission('exceptions:read')
  const canDeliveries = usePermission('receiving:read')
  const org = me?.active_organization
  usePageTitle('Overview')

  // Role-based shortcuts to the main task (UI-16): foremen record deliveries, AP uploads invoices.
  const actions: { to: string; label: string; icon: IconType }[] = [
    ...(canReceive ? [{ to: '/receiving/new', label: 'Record a delivery', icon: Truck }] : []),
    ...(canRequest ? [{ to: '/requisitions/new', label: 'Request materials', icon: ClipboardList }] : []),
    ...(canUpload && canInvoice ? [{ to: '/documents', label: 'Upload an invoice', icon: FileUp }] : []),
  ]
  const q = useQuery({ queryKey: ['dashboard'], queryFn: () => api.get<Dashboard>('/reports/dashboard') })
  // Only "waiting for me" needs its own query; `total` is exact (APR-13).
  const mine = useQuery({
    queryKey: ['approvals', 'mine-count'],
    queryFn: () => api.get<{ total?: number; items: unknown[] }>('/approvals?scope=mine&status=pending&limit=1'),
    enabled: canDecide,
  })
  const myApprovals = mine.data ? (mine.data.total ?? mine.data.items.length) : null

  const [now] = useState(() => new Date())
  const firstName = me?.user.full_name.split(/\s+/)[0] ?? ''
  const today = now.toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })

  const d = q.data
  const tasks: Task[] = []
  if (d) {
    if (canDecide && myApprovals !== null)
      tasks.push({ to: '/approvals', icon: ClipboardCheck, title: 'Waiting for your approval', count: myApprovals, hint: 'Purchase decisions and bills assigned to you', urgent: true })
    if (canInvoice && d.invoices)
      tasks.push({ to: '/invoices', icon: ReceiptText, title: 'Invoices to review', count: d.invoices.awaiting_review, hint: 'Check extracted fields before matching' })
    if (canExceptions && d.exceptions_by_severity) {
      const s = d.exceptions_by_severity
      const total = Object.values(s).reduce((a, b) => a + b, 0)
      const serious = (s.critical ?? 0) + (s.high ?? 0)
      tasks.push({ to: '/exceptions', icon: TriangleAlert, title: 'Exception queue', count: total, hint: serious ? `${serious} high or critical` : 'Price, quantity and duplicate checks', urgent: serious > 0 })
    }
    if (canExport && d.invoices)
      tasks.push({ to: '/accounting', icon: Landmark, title: 'Ready to export', count: d.invoices.ready_to_export, hint: 'Approved bills for the accounting system' })
    if (canPo && d.purchasing)
      tasks.push({ to: '/purchase-orders', icon: ShoppingCart, title: 'POs awaiting approval', count: d.purchasing.awaiting_po_approval, hint: 'Drafts submitted for a decision' })
    if (canDeliveries && d.purchasing)
      tasks.push({ to: '/deliveries', icon: CalendarClock, title: 'Overdue deliveries', count: d.purchasing.overdue_deliveries, hint: 'Past the expected date, not fully received', urgent: true })
  }

  return (
    <div className="space-y-8">
      {/* Hero */}
      <section aria-labelledby="overview-heading" className="relative isolate overflow-hidden rounded-2xl bg-gradient-to-br from-ink-950 via-ink-900 to-ink-700 text-white shadow-raised">
        <BlueprintGrid tone="onDark" />
        <div aria-hidden="true" className="pointer-events-none absolute -top-32 right-1/4 -z-10 size-80 rounded-full bg-brand-600/30 blur-3xl" />
        <div aria-hidden="true" className="pointer-events-none absolute right-0 bottom-0 hidden w-[40%] max-w-[34rem] md:block">
          <SiteSkyline className="block h-auto w-full opacity-75" />
        </div>
        <div className="relative px-5 py-6 sm:px-8 sm:py-8 md:max-w-[58%]">
          <h1 id="overview-heading">
            <span className="block text-xs font-semibold tracking-wider text-accent-400 uppercase">Overview · {today}</span>
            <span className="mt-2 block text-2xl font-semibold tracking-tight sm:text-[2rem] sm:leading-tight">
              {greeting(now)}{firstName ? `, ${firstName}` : ''}
            </span>
          </h1>
          <p className="mt-2 text-sm text-white/70 sm:text-[15px]">
            {org?.organization_name}
            {org && <> · {ROLE_LABELS[org.role]}</>}
          </p>
          {d?.is_demo && (
            <p className="mt-3 inline-flex items-center gap-1.5 rounded-full bg-accent-500/15 px-2.5 py-1 text-xs font-medium text-accent-300 ring-1 ring-accent-400/30 ring-inset">
              <span aria-hidden="true" className="size-1.5 rounded-full bg-accent-400" />
              <span data-testid="demo-label">All figures come from fictional demo data</span>
            </p>
          )}
          {(actions.length > 0 || canReports) && (
            <nav aria-label="Quick actions" className="mt-6 flex flex-wrap gap-2">
              {actions.map(({ to, label, icon: Icon }, i) => (
                <Link
                  key={to}
                  to={to}
                  className={`inline-flex min-h-11 items-center gap-2 rounded-lg px-3.5 text-sm font-medium transition-colors md:min-h-10 ${
                    i === 0 ? 'bg-white text-ink-900 shadow-sm hover:bg-white/90' : 'bg-white/10 text-white ring-1 ring-white/15 hover:bg-white/15'
                  }`}
                >
                  <Icon className="size-4" aria-hidden="true" />
                  {label}
                </Link>
              ))}
              {canReports && (
                <Link to="/reports" className="inline-flex min-h-11 items-center gap-2 rounded-lg px-3 text-sm font-medium text-white/80 hover:bg-white/10 hover:text-white md:min-h-10">
                  <BarChart3 className="size-4" aria-hidden="true" />
                  Full reports
                  <ArrowRight className="size-3.5" aria-hidden="true" />
                </Link>
              )}
            </nav>
          )}
        </div>
      </section>

      {q.isPending && <DashboardSkeleton />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {d && (
        <>
          {tasks.length > 0 && <Attention tasks={tasks} />}
          <DashboardBody d={d} />
        </>
      )}
    </div>
  )
}

interface Task {
  to: string
  icon: IconType
  title: string
  count: number
  hint: string
  urgent?: boolean
}

function SectionTitle({ children, id, aside }: { children: ReactNode; id?: string; aside?: ReactNode }) {
  return (
    <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
      <h2 id={id} className="text-base font-semibold text-slate-900">{children}</h2>
      {aside}
    </div>
  )
}

function Attention({ tasks }: { tasks: Task[] }) {
  const open = tasks.filter((t) => t.count > 0).length
  return (
    <section aria-labelledby="attention-heading">
      <SectionTitle id="attention-heading" aside={<p className="text-sm text-slate-500">{open === 0 ? 'Nothing waiting on you right now.' : `${open} of ${tasks.length} areas need action`}</p>}>
        Needs your attention
      </SectionTitle>
      <ul className={`grid grid-cols-2 gap-3 ${tasks.length >= 4 ? 'xl:grid-cols-4' : tasks.length === 3 ? 'xl:grid-cols-3' : ''}`}>
        {tasks.slice(0, 4).map((t) => {
          const Icon = t.icon
          const hot = t.count > 0 && t.urgent
          const clear = t.count === 0
          return (
            <li key={t.to} className="min-w-0">
              <Link
                to={t.to}
                className="group relative flex h-full min-h-11 flex-col rounded-xl border border-slate-200 bg-surface p-3.5 shadow-card sm:p-4 transition-[box-shadow,border-color,transform] duration-150 hover:-translate-y-0.5 hover:border-brand-300 hover:shadow-raised dark:hover:border-brand-700"
              >
                {hot && <span aria-hidden="true" className="absolute inset-x-4 top-0 h-0.5 rounded-b bg-accent-500" />}
                <div className="flex items-start justify-between gap-3">
                  <span
                    className={`flex size-9 items-center justify-center rounded-xl sm:size-10 ${
                      clear ? 'bg-green-50 text-green-700' : hot ? 'bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-300' : 'bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300'
                    }`}
                  >
                    <Icon className="size-5" aria-hidden="true" />
                  </span>
                  <span className="text-2xl font-semibold tracking-tight text-slate-900 tabular-nums sm:text-3xl">{t.count}</span>
                </div>
                <span className="mt-3 flex items-center gap-1 text-sm leading-snug font-semibold text-slate-900">
                  {t.title}
                  <ArrowRight className="hidden size-3.5 shrink-0 text-slate-400 transition-transform sm:block duration-150 group-hover:translate-x-0.5 group-hover:text-brand-600" aria-hidden="true" />
                </span>
                <span className="mt-0.5 line-clamp-2 text-xs text-slate-500">
                  {clear ? (
                    <span className="inline-flex items-center gap-1 font-medium text-green-700">
                      <CheckCircle2 className="size-3.5" aria-hidden="true" /> All clear
                    </span>
                  ) : (
                    t.hint
                  )}
                </span>
              </Link>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function DashboardSkeleton() {
  return (
    <div role="status" className="space-y-6">
      <span className="sr-only">Loading…</span>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="space-y-3 rounded-xl border border-slate-200 bg-surface p-4 shadow-card">
            <Skeleton className="size-10 rounded-xl" />
            <Skeleton className="h-4 w-2/3" />
          </div>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Skeleton className="h-64 w-full rounded-xl" />
        <Skeleton className="h-64 w-full rounded-xl" />
      </div>
    </div>
  )
}

function NumberLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className="rounded decoration-slate-300 underline-offset-4 hover:text-brand-700 hover:underline dark:hover:text-brand-300">
      {children}
    </Link>
  )
}

function DashboardBody({ d }: { d: Dashboard }) {
  return (
    <>
      {d.invoices && (
        <section aria-label="Accounts payable">
          <SectionTitle>Accounts payable</SectionTitle>
          <dl className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <StatTile icon={Inbox} label="Received this month" value={d.invoices.received_this_month} testId="metric-received_this_month" />
            <StatTile icon={ReceiptText} label="Awaiting review" value={<NumberLink to="/invoices">{d.invoices.awaiting_review}</NumberLink>} />
            <StatTile icon={TriangleAlert} tone={d.invoices.in_exception ? 'red' : 'brand'} label="In exception" value={<NumberLink to="/exceptions">{d.invoices.in_exception}</NumberLink>} testId="metric-in_exception" />
            <StatTile icon={ClipboardCheck} tone={d.invoices.awaiting_approval ? 'amber' : 'brand'} label="Awaiting approval" value={<NumberLink to="/approvals">{d.invoices.awaiting_approval}</NumberLink>} testId="metric-awaiting_approval" />
            <StatTile icon={Wallet} label="Approved, awaiting export" value={d.invoices.ready_to_export} testId="metric-ready_to_export" />
            <StatTile icon={Landmark} tone="green" label="Exported this month" value={d.invoices.exported_this_month} />
          </dl>
        </section>
      )}

      {(d.ap_aging || d.exceptions_by_severity) && <div className="grid items-stretch gap-4 lg:grid-cols-12">
        {d.ap_aging && (
          <Card title="AP aging (approved bills)" icon={Wallet} description="Approved, unpaid bills by days past due" className={d.exceptions_by_severity ? 'lg:col-span-7' : 'lg:col-span-12'}>
            <AgingBars buckets={d.ap_aging} />
            <p className="mt-3 text-xs text-slate-500">
              Plus {formatMoney(d.ap_in_process ?? '0')} received but not yet approved. Payments are not tracked here.{' '}
              <Link to="/reports?tab=aging" className="font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-300">Aging details</Link>
            </p>
          </Card>
        )}
        {d.exceptions_by_severity && (
          <Card title="Open exceptions by severity" icon={TriangleAlert} className={d.ap_aging ? 'lg:col-span-5' : 'lg:col-span-12'}>
            <SeverityDonut counts={d.exceptions_by_severity} />
          </Card>
        )}
      </div>}

      {(d.project_spend || d.purchasing) && <div className="grid items-stretch gap-4 lg:grid-cols-12">
        {d.project_spend && (
          <Card title="Project spend vs budget" icon={FolderKanban} description="Exposure against the current budget" className={d.purchasing ? 'lg:col-span-7' : 'lg:col-span-12'}>
            {d.project_spend.length === 0 ? (
              <p className="text-sm text-slate-600">No projects.</p>
            ) : (
              <ul className="divide-y divide-slate-100">
                {d.project_spend.map((p) => (
                  <li key={p.project_id} className="py-3 first:pt-0 last:pb-0">
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
                      <p className="min-w-0 text-sm">
                        <Link to={`/projects/${p.project_id}`} className="font-semibold text-brand-700 hover:underline dark:text-brand-300">{p.project_code}</Link>{' '}
                        <span className="text-slate-600">{p.project_name}</span>
                      </p>
                      <p className="text-xs text-slate-600 tabular-nums">
                        <span className="font-medium text-slate-900">{formatMoney(p.exposure)}</span> of {formatMoney(p.budget)}
                      </p>
                    </div>
                    <div className="mt-2">
                      <BudgetMeter wide percent={p.percent_used} label={`${p.project_code} budget used`} />
                    </div>
                    {p.over_budget_lines > 0 && (
                      <p className="mt-1 text-xs font-medium text-red-800">▲ {p.over_budget_lines} cost code{p.over_budget_lines === 1 ? '' : 's'} over budget</p>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-4 text-xs text-slate-500">
              Exposure is the greater of committed POs and approved invoices per cost code.{' '}
              <Link to="/reports?tab=spend" className="font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-300">Spend details</Link>
            </p>
          </Card>
        )}
        {d.purchasing && (
          <Card title="Purchasing and deliveries" icon={Truck} className={d.project_spend ? 'lg:col-span-5' : 'lg:col-span-12'}>
            <dl className="grid grid-cols-2 gap-3">
              {([
                ['open_purchase_orders', 'Open POs', ShoppingCart],
                ['awaiting_po_approval', 'POs awaiting approval', ClipboardCheck],
                ['partially_received', 'Partially received', PackageCheck],
                ['overdue_deliveries', 'Overdue deliveries', CalendarClock],
              ] as const).map(([k, label, Icon]) => {
                const v = d.purchasing?.[k] ?? 0
                const warn = k === 'overdue_deliveries' && v > 0
                return (
                  <div key={k} className={`rounded-lg border p-3 ${warn ? 'border-red-200 bg-red-50' : 'border-slate-200 bg-slate-50/60'}`}>
                    <dt className={`flex items-center gap-1.5 text-xs font-medium ${warn ? 'text-red-800' : 'text-slate-600'}`}>
                      <Icon className="size-3.5" aria-hidden="true" />
                      {label}
                    </dt>
                    <dd className="mt-1 text-2xl font-semibold text-slate-900 tabular-nums" data-testid={`metric-${k}`}>{v}</dd>
                    {warn && <dd className="text-xs text-red-800">Needs follow-up</dd>}
                  </div>
                )
              })}
            </dl>
          </Card>
        )}
      </div>}

      {(d.recent_activity || d.automation) && <div className="grid items-start gap-4 lg:grid-cols-12">
        {d.recent_activity && (
          <Card title="Recent activity" icon={Gauge} className={d.automation ? 'lg:col-span-7' : 'lg:col-span-12'}>
            {/* Sign-ins are security events, not business activity (UI-17); they stay in the audit log. */}
            <ActivityTimeline items={d.recent_activity.filter((a) => !a.action.startsWith('auth.'))} />
          </Card>
        )}
        {d.automation && (
          <Card title={`Automation (last ${d.automation.window_days} days)`} icon={Bot} className={d.recent_activity ? 'lg:col-span-5' : 'lg:col-span-12'}>
            <dl className="space-y-3">
              <AutoRow label="Invoices received" value={<span className="text-2xl">{d.automation.invoices_received}</span>} />
              <AutoRow ring={d.automation.exception_rate.percent} label="Had an exception" value={<RateText rate={d.automation.exception_rate} />} testId="exception-rate" />
              <AutoRow ring={d.automation.touchless_rate.percent} label="Approved with no exception" value={<RateText rate={d.automation.touchless_rate} />} />
              <AutoRow label="Paid AI extraction calls" value={<span className="text-2xl">{d.automation.ai_calls}</span>} />
            </dl>
            <p className="mt-4 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
              <span className="font-medium text-slate-700">Extractions by method:</span> {countsText(d.automation.extractions_by_provider)}
            </p>
          </Card>
        )}
      </div>}

      <section aria-label="Records on file">
        <SectionTitle>Records on file</SectionTitle>
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          {MASTER.filter((m) => d[m.key] !== null).map((m) => (
            <StatTile key={m.key} icon={m.icon} tone="slate" label={m.label} value={d[m.key] as number} testId={`metric-${m.key}`} />
          ))}
        </dl>
      </section>
    </>
  )
}

function AutoRow({ label, value, ring, testId }: { label: string; value: ReactNode; ring?: string | null; testId?: string }) {
  return (
    <div className="flex items-center gap-3 rounded-lg border border-slate-100 p-3">
      {ring !== undefined ? (
        <Ring percent={ring === null ? null : Number(ring)} />
      ) : (
        <span className="flex size-11 shrink-0 items-center justify-center rounded-full bg-slate-100 text-slate-500">
          <Hash className="size-4" aria-hidden="true" />
        </span>
      )}
      <div className="min-w-0">
        <dt className="text-xs font-medium text-slate-600">{label}</dt>
        <dd className="text-lg font-semibold text-slate-900 tabular-nums" data-testid={testId}>{value}</dd>
      </div>
    </div>
  )
}
