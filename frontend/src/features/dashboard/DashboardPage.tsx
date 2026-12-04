import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'

import { Card, ErrorState, Loading, TableScroll } from '../../components/ui'
import { usePageTitle } from '../../components/usePageTitle'
import { api } from '../../lib/api/client'
import type { Dashboard } from '../../lib/api/types'
import { useMe, usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize } from '../../lib/formatting/format'
import { countsText } from '../reports/reportFormat'
import { AgingBars, BudgetMeter, RateText, StatTile } from '../reports/widgets'

const MASTER: { key: keyof Dashboard; label: string }[] = [
  { key: 'active_projects', label: 'Active projects' },
  { key: 'total_projects', label: 'All projects' },
  { key: 'active_vendors', label: 'Active vendors' },
  { key: 'approved_vendors', label: 'Approved vendors' },
  { key: 'active_materials', label: 'Active materials' },
  { key: 'active_cost_codes', label: 'Active cost codes' },
]
const SEVERITIES = ['critical', 'high', 'medium', 'low', 'info']

export function DashboardPage() {
  const { data: me } = useMe()
  const canReports = usePermission('reports:read')
  const canReceive = usePermission('receiving:create')
  const canRequest = usePermission('requisitions:create')
  const canUpload = usePermission('documents:upload')
  const canInvoice = usePermission('invoices:manage')
  const org = me?.active_organization
  usePageTitle('Overview')
  // Role-based shortcuts to the main task (UI-16): foremen record deliveries, AP uploads invoices.
  const actions: [string, string, string][] = [
    ...(canReceive ? [['/receiving/new', 'Record a delivery', 'Count what arrived against a purchase order.'] as [string, string, string]] : []),
    ...(canRequest ? [['/requisitions/new', 'Request materials', 'Ask procurement for materials for a project.'] as [string, string, string]] : []),
    ...(canUpload && canInvoice ? [['/documents', 'Upload an invoice', 'Upload a supplier invoice for extraction and matching.'] as [string, string, string]] : []),
  ]
  const q = useQuery({ queryKey: ['dashboard'], queryFn: () => api.get<Dashboard>('/reports/dashboard') })

  return (
    <section aria-labelledby="overview-heading" className="space-y-6">
      <div>
        <h1 id="overview-heading" className="text-2xl font-semibold">Overview</h1>
        <p className="mt-1 text-slate-600">
          {org?.organization_name}
          {q.data?.is_demo && <span data-testid="demo-label"> · all figures come from fictional demo data</span>}
          {canReports && <> · <Link to="/reports" className="text-blue-800 underline">Full reports</Link></>}
        </p>
      </div>

      {actions.length > 0 && (
        <nav aria-label="Quick actions" className="grid gap-3 sm:grid-cols-3">
          {actions.map(([to, label, hint]) => (
            <Link key={to} to={to} className="block min-h-11 rounded-lg border border-blue-200 bg-blue-50 p-4 hover:bg-blue-100">
              <span className="block font-semibold text-blue-900">{label}</span>
              <span className="block text-sm text-slate-700">{hint}</span>
            </Link>
          ))}
        </nav>
      )}
      {q.isPending && <Loading />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && <DashboardBody d={q.data} />}
    </section>
  )
}

function DashboardBody({ d }: { d: Dashboard }) {
  return (
    <>
      {d.invoices && (
        <section aria-label="Accounts payable">
          <h2 className="mb-2 text-lg font-semibold">Accounts payable</h2>
          <dl className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
            <StatTile label="Received this month" value={d.invoices.received_this_month} testId="metric-received_this_month" />
            <StatTile label="Awaiting review" value={<Link to="/invoices" className="underline decoration-slate-300">{d.invoices.awaiting_review}</Link>} />
            <StatTile label="In exception" value={<Link to="/exceptions" className="underline decoration-slate-300">{d.invoices.in_exception}</Link>} testId="metric-in_exception" />
            <StatTile label="Awaiting approval" value={<Link to="/approvals" className="underline decoration-slate-300">{d.invoices.awaiting_approval}</Link>} testId="metric-awaiting_approval" />
            <StatTile label="Approved, awaiting export" value={d.invoices.ready_to_export} testId="metric-ready_to_export" />
            <StatTile label="Exported this month" value={d.invoices.exported_this_month} />
          </dl>
        </section>
      )}

      <div className="grid items-start gap-4 lg:grid-cols-2">
        {d.exceptions_by_severity && (
          <Card title="Open exceptions by severity">
            <dl className="grid grid-cols-3 gap-2 text-center sm:grid-cols-5">
              {SEVERITIES.map((s) => (
                <div key={s}>
                  <dt className="text-xs text-slate-600">{humanize(s)}</dt>
                  <dd className="text-xl font-semibold tabular-nums" data-testid={`severity-${s}`}>{d.exceptions_by_severity?.[s] ?? 0}</dd>
                </div>
              ))}
            </dl>
          </Card>
        )}
        {d.purchasing && (
          <Card title="Purchasing and deliveries">
            <dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
              {([
                ['open_purchase_orders', 'Open POs'],
                ['awaiting_po_approval', 'POs awaiting approval'],
                ['partially_received', 'Partially received'],
                ['overdue_deliveries', 'Overdue deliveries'],
              ] as const).map(([k, label]) => (
                <div key={k}>
                  <dt className="text-xs text-slate-600">{label}</dt>
                  <dd className="text-xl font-semibold tabular-nums" data-testid={`metric-${k}`}>{d.purchasing?.[k]}</dd>
                </div>
              ))}
            </dl>
          </Card>
        )}
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        {d.ap_aging && (
          <Card title="AP aging (approved bills)">
            <AgingBars buckets={d.ap_aging} />
            <p className="mt-2 text-xs text-slate-500">
              Plus {formatMoney(d.ap_in_process ?? '0')} received but not yet approved. Payments are not tracked here. <Link to="/reports?tab=aging" className="underline">Details</Link>
            </p>
          </Card>
        )}
        {d.project_spend && (
          <Card title="Project spend vs budget">
            {d.project_spend.length === 0 ? <p className="text-sm text-slate-600">No projects.</p> : (
              <TableScroll label="Project spend table">
              <table className="min-w-full text-left text-sm">
                <thead className="text-slate-600">
                  <tr>{['Project', 'Committed or billed / budget', 'Used'].map((h) => <th key={h} scope="col" className="py-1 pr-3 font-medium">{h}</th>)}</tr>
                </thead>
                <tbody>
                  {d.project_spend.map((p) => (
                    <tr key={p.project_id} className="border-t border-slate-100">
                      <td className="py-1 pr-3"><Link to={`/projects/${p.project_id}`} className="text-blue-800 underline">{p.project_code}</Link> <span className="text-slate-600">{p.project_name}</span></td>
                      <td className="py-1 pr-3 whitespace-nowrap tabular-nums">{formatMoney(p.exposure)} / {formatMoney(p.budget)}</td>
                      <td className="py-1 pr-3"><BudgetMeter percent={p.percent_used} label={`${p.project_code} budget used`} />{p.over_budget_lines > 0 && <span className="text-xs text-red-800">{p.over_budget_lines} cost code(s) over</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </TableScroll>
            )}
            <p className="mt-2 text-xs text-slate-500">Exposure is the greater of committed POs and approved invoices per cost code. <Link to="/reports?tab=spend" className="underline">Details</Link></p>
          </Card>
        )}
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        {d.automation && (
          <Card title={`Automation (last ${d.automation.window_days} days)`}>
            <dl className="grid grid-cols-2 gap-3 text-sm">
              <div><dt className="text-slate-600">Invoices received</dt><dd className="text-xl font-semibold tabular-nums">{d.automation.invoices_received}</dd></div>
              <div><dt className="text-slate-600">Had an exception</dt><dd className="text-xl font-semibold tabular-nums" data-testid="exception-rate"><RateText rate={d.automation.exception_rate} /></dd></div>
              <div><dt className="text-slate-600">Approved with no exception</dt><dd className="text-xl font-semibold tabular-nums"><RateText rate={d.automation.touchless_rate} /></dd></div>
              <div><dt className="text-slate-600">Paid AI extraction calls</dt><dd className="text-xl font-semibold tabular-nums">{d.automation.ai_calls}</dd></div>
            </dl>
            <p className="mt-2 text-xs text-slate-500">Extractions by method: {countsText(d.automation.extractions_by_provider)}</p>
          </Card>
        )}
        {d.recent_activity && (
          <Card title="Recent activity">
            <ul className="space-y-1 text-sm">
              {/* Sign-ins are security events, not business activity (UI-17); they stay in the audit log. */}
              {d.recent_activity.filter((a) => !a.action.startsWith('auth.')).map((a, i) => (
                <li key={`${a.created_at}-${i}`} className="flex flex-wrap gap-x-2">
                  <span className="text-slate-500 tabular-nums">{formatDate(a.created_at)}</span>
                  <span>{humanize(a.action.replace('.', ' '))}</span>
                  <span className="text-slate-600">by {a.actor_name ?? humanize(a.actor_type)}</span>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>

      <section aria-label="Records on file">
        <h2 className="mb-2 text-lg font-semibold">Records on file</h2>
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
          {MASTER.filter((m) => d[m.key] !== null).map((m) => (
            <StatTile key={m.key} label={m.label} value={d[m.key] as number} testId={`metric-${m.key}`} />
          ))}
        </dl>
      </section>
    </>
  )
}
