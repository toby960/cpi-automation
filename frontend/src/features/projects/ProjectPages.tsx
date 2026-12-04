import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Building2, Landmark, PiggyBank, Plus, UserMinus, Users, Wallet } from 'lucide-react'
import { useState } from 'react'

import { EntityForm, type FieldSpec, type FormValues, Select } from '../../components/forms'
import { toPayload } from '../../components/formLogic'
import { ResourceDetailPage } from '../../components/ResourceDetailPage'
import { FilterSelect, HIDE_LG, HIDE_MD, ResourceListPage, TABLE_CLASS, TBODY_CLASS, TD_CLASS, TH_CLASS, THEAD_CLASS } from '../../components/ResourceListPage'
import { Button, Card, Empty, ErrorState, Loading, StatusBadge, TableScroll } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api } from '../../lib/api/client'
import type { CostCode, Member, Page, Project, ProjectBudget, ProjectMember, SpendReport } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { sumAmounts } from '../../lib/formatting/decimal'
import { formatDate, formatMoney, humanize } from '../../lib/formatting/format'
import { Avatar, Meter, StatTile } from '../purchase-orders/widgets'

const STATUS_OPTIONS = ['draft', 'active', 'on_hold', 'completed', 'archived'].map((s) => ({
  value: s,
  label: humanize(s),
}))

const FIELDS: FieldSpec[] = [
  { name: 'project_code', label: 'Project code', required: true, maxLength: 40, section: 'Basics', placeholder: 'e.g. DOB-2026' },
  { name: 'name', label: 'Name', required: true, maxLength: 200, section: 'Basics' },
  { name: 'status', label: 'Status', type: 'select', required: true, options: STATUS_OPTIONS, section: 'Basics' },
  { name: 'customer_name', label: 'Customer', maxLength: 200, section: 'Basics' },
  { name: 'start_date', label: 'Start date', type: 'date', section: 'Schedule' },
  { name: 'end_date', label: 'End date', type: 'date', section: 'Schedule' },
  { name: 'site_address_line1', label: 'Site address', maxLength: 200, section: 'Site' },
  { name: 'site_city', label: 'City', maxLength: 200, section: 'Site' },
  { name: 'site_state', label: 'State', maxLength: 50, section: 'Site' },
  { name: 'site_postal_code', label: 'Postal code', maxLength: 20, section: 'Site' },
  { name: 'description', label: 'Description', type: 'textarea', maxLength: 5000, section: 'Notes' },
]

/** Allowed project status changes (PROC-12; the server refuses others with 409). */
const NEXT_STATUS: Record<string, string[]> = {
  draft: ['active', 'archived'],
  active: ['on_hold', 'completed'],
  on_hold: ['active', 'completed', 'archived'],
  completed: ['active', 'archived'],
  archived: [],
}

function editFieldsFor(p: Project): FieldSpec[] {
  const allowed = new Set([p.status, ...(NEXT_STATUS[p.status] ?? [])])
  return FIELDS.map((f) =>
    f.name === 'status'
      ? { ...f, options: STATUS_OPTIONS.filter((o) => allowed.has(o.value)), help: allowed.size === 1 ? 'This status cannot be changed.' : 'Only the next allowed statuses are listed.' }
      : f,
  )
}

const toValues = (p: Project): FormValues => ({
  project_code: p.project_code,
  name: p.name,
  status: p.status,
  customer_name: p.customer_name ?? '',
  start_date: p.start_date ?? '',
  end_date: p.end_date ?? '',
  site_address_line1: p.site_address_line1 ?? '',
  site_city: p.site_city ?? '',
  site_state: p.site_state ?? '',
  site_postal_code: p.site_postal_code ?? '',
  description: p.description ?? '',
})

export function ProjectsPage() {
  const [status, setStatus] = useState('')
  return (
    <ResourceListPage<Project>
      title="Projects"
      itemLabel="project"
      icon={Building2}
      subtitle="Job sites with their budgets, cost codes and assigned teams."
      rowLabel={(p) => p.project_code}
      resource="projects"
      searchLabel="Search code or name"
      managePermission="projects:manage"
      createFields={FIELDS}
      createDefaults={{ status: 'draft' }}
      detailPath={(p) => `/projects/${p.id}`}
      extraParams={status ? { status } : undefined}
      filters={<FilterSelect label="Status" value={status} onChange={setStatus} options={STATUS_OPTIONS} />}
      emptyText="No projects to show. Project managers and site supervisors only see projects they are assigned to."
      columns={[
        { header: 'Project', cell: (p) => p.name },
        { header: 'Code', cell: (p) => <span className="font-medium text-slate-700 tabular-nums">{p.project_code}</span>, nowrap: true },
        { header: 'Status', nowrap: true, cell: (p) => <StatusBadge status={p.status} /> },
        {
          header: 'Project manager',
          hideBelow: 'md',
          cell: (p) =>
            p.project_manager ? (
              <span className="flex items-center gap-2">
                <Avatar name={p.project_manager.full_name} className="size-7 text-[10px]" />
                {p.project_manager.full_name}
              </span>
            ) : (
              '—'
            ),
        },
        { header: 'Location', hideBelow: 'lg', cell: (p) => [p.site_city, p.site_state].filter(Boolean).join(', ') || '—' },
        { header: 'Schedule', hideBelow: 'lg', nowrap: true, cell: (p) => (p.start_date || p.end_date ? `${formatDate(p.start_date)} – ${formatDate(p.end_date)}` : '—') },
      ]}
    />
  )
}

export function ProjectDetailPage() {
  const canReadBudget = usePermission('budgets:read')
  return (
    <ResourceDetailPage<Project>
      resource="projects"
      backLabel="Projects"
      icon={Building2}
      eyebrow="Project"
      title={(p) => p.name}
      subtitle={(p) => (
        <span className="flex flex-wrap items-center gap-2">
          <span className="font-medium text-slate-700 tabular-nums">{p.project_code}</span> <StatusBadge status={p.status} />
        </span>
      )}
      managePermission="projects:manage"
      editFields={editFieldsFor}
      toFormValues={toValues}
      details={(p) => [
        ['Customer', p.customer_name],
        ['Project manager', p.project_manager?.full_name],
        ['Start', formatDate(p.start_date)],
        ['End', formatDate(p.end_date)],
        ['Site', [p.site_address_line1, p.site_city, p.site_state, p.site_postal_code].filter(Boolean).join(', ') || null],
        ['Description', p.description],
      ]}
    >
      {(p) => (
        <>
          {canReadBudget && <BudgetCard projectId={p.id} />}
          <MembersCard projectId={p.id} />
        </>
      )}
    </ResourceDetailPage>
  )
}

const REVISION_FIELDS = (codes: CostCode[]): FieldSpec[] => [
  {
    name: 'cost_code_id',
    label: 'Cost code',
    type: 'select',
    required: true,
    options: codes.map((c) => ({ value: c.id, label: `${c.code} · ${c.name}` })),
  },
  { name: 'budget_amount', label: 'Budget amount (USD)', type: 'money', required: true },
  { name: 'effective_date', label: 'Effective date', type: 'date', required: true },
  {
    name: 'reason',
    label: 'Reason',
    type: 'textarea',
    maxLength: 1000,
    help: 'Required when revising an existing budget line.',
  },
]

function pct(value: string | null | undefined): number | null {
  if (value === null || value === undefined) return null
  const n = Number(value)
  return Number.isFinite(n) ? n : null
}

function BudgetCard({ projectId }: { projectId: string }) {
  const qc = useQueryClient()
  const toast = useToast()
  const canManage = usePermission('budgets:manage')
  const canReport = usePermission('reports:read')
  const [revising, setRevising] = useState(false)
  const [today] = useState(() => new Date().toISOString().slice(0, 10))
  const budget = useQuery({
    queryKey: ['projects', 'budget', projectId],
    queryFn: () => api.get<ProjectBudget>(`/projects/${projectId}/budget`),
  })
  // Spend vs budget comes from the reporting service (committed POs / approved invoices).
  const spend = useQuery({
    queryKey: ['reports', 'project-spend', projectId],
    queryFn: () => api.get<SpendReport>(`/reports/project-spend?project_id=${projectId}`),
    enabled: canReport,
  })
  const codes = useQuery({
    queryKey: ['cost-codes', 'active-options'],
    queryFn: () => api.get<Page<CostCode>>('/cost-codes?active=true&limit=200'),
    enabled: revising,
  })
  const revise = useMutation({
    mutationFn: (values: FormValues) => api.post(`/projects/${projectId}/budget-revisions`, toPayload(REVISION_FIELDS([]), values, 'create')),
    onSuccess: () => {
      setRevising(false)
      toast('Budget revision saved. Earlier versions stay in the history.')
      void qc.invalidateQueries({ queryKey: ['reports', 'project-spend', projectId] })
      return qc.invalidateQueries({ queryKey: ['projects', 'budget', projectId] })
    },
  })
  const spendByCode = new Map((spend.data?.lines ?? []).map((l) => [l.cost_code_id, l]))
  const totals = spend.data?.projects.find((x) => x.project_id === projectId)
  const showSpend = Boolean(spend.data)
  const used = pct(totals?.percent_used)
  // Exact decimal subtraction (no floats for money).
  const remaining = totals ? sumAmounts([totals.budget, totals.exposure.startsWith('-') ? totals.exposure.slice(1) : `-${totals.exposure}`]) : '0.00'

  return (
    <Card
      title="Budget"
      icon={PiggyBank}
      description={showSpend ? 'Exposure is the greater of committed purchase orders and approved invoices, per cost code.' : 'Current budget version per cost code. Revisions keep the history.'}
      actions={
        canManage && !revising ? (
          <Button
            variant="secondary"
            icon={Plus}
            onClick={() => {
              revise.reset()
              setRevising(true)
            }}
          >
            Revise budget
          </Button>
        ) : null
      }
    >
      {revising && (
        <div className="mb-5 rounded-xl border border-brand-200 bg-brand-50/40 p-4 animate-slide-up dark:border-brand-800 dark:bg-brand-950/30">
          <h3 className="mb-3 text-sm font-semibold text-slate-900">New budget revision</h3>
          {codes.isPending && <Loading label="Loading cost codes…" />}
          {codes.isError && <ErrorState error={codes.error} />}
          {codes.data && (
            <EntityForm
              fields={REVISION_FIELDS(codes.data.items)}
              initial={{
                cost_code_id: codes.data.items[0]?.id ?? '',
                effective_date: today,
              }}
              submitLabel="Save revision"
              pending={revise.isPending}
              error={revise.error}
              onSubmit={(v) => revise.mutate(v)}
              onCancel={() => setRevising(false)}
            />
          )}
        </div>
      )}
      {budget.isPending && <Loading />}
      {budget.isError && <ErrorState error={budget.error} onRetry={() => budget.refetch()} />}
      {budget.data && budget.data.lines.length === 0 && (
        <Empty art="inbox" title="No budget yet">
          No budget recorded for this project.
        </Empty>
      )}
      {budget.data && budget.data.lines.length > 0 && (
        <>
          <div className="mb-5 grid grid-cols-1 gap-3 sm:grid-cols-3">
            <StatTile label="Budget" icon={Wallet} value={formatMoney(budget.data.total_budget, budget.data.currency ?? 'USD')} hint={`${budget.data.lines.length} cost codes`} />
            {totals && (
              <>
                <StatTile label="Exposure" icon={Landmark} tone={used !== null && used > 100 ? 'red' : 'brand'} value={formatMoney(totals.exposure)} hint={`Committed ${formatMoney(totals.committed)}`}>
                  {used !== null && (
                    <div className="mt-2 flex items-center gap-2">
                      <Meter max={100} segments={[{ value: used, tone: used > 100 ? 'red' : used >= 85 ? 'amber' : 'brand' }]} />
                      <span className="text-xs font-medium text-slate-600 tabular-nums">{Math.round(used)}%</span>
                    </div>
                  )}
                </StatTile>
                <StatTile
                  label="Remaining"
                  icon={PiggyBank}
                  tone={remaining.startsWith('-') ? 'red' : 'green'}
                  value={formatMoney(remaining)}
                  hint={totals.over_budget_lines > 0 ? `${totals.over_budget_lines} cost ${totals.over_budget_lines === 1 ? 'code' : 'codes'} over budget` : 'No cost code over budget'}
                />
              </>
            )}
          </div>
          <div className="-mx-5 border-y border-slate-200">
            <TableScroll label="Budget lines">
              <table className={TABLE_CLASS}>
                <thead className={THEAD_CLASS}>
                  <tr>
                    <th scope="col" className={TH_CLASS}>Cost code</th>
                    <th scope="col" className={`${TH_CLASS} text-right`}>Budget</th>
                    {showSpend && <th scope="col" className={`${TH_CLASS} text-right`}>Exposure</th>}
                    {showSpend && <th scope="col" className={`${TH_CLASS} min-w-40`}>Used</th>}
                    <th scope="col" className={`${TH_CLASS} ${HIDE_MD}`}>Version</th>
                    <th scope="col" className={`${TH_CLASS} ${HIDE_MD}`}>Effective</th>
                    <th scope="col" className={`${TH_CLASS} ${HIDE_LG}`}>Reason</th>
                  </tr>
                </thead>
                <tbody className={TBODY_CLASS}>
                  {budget.data.lines.map((ln) => {
                    const sp = spendByCode.get(ln.cost_code_id)
                    const p = pct(sp?.percent_used)
                    return (
                      <tr key={ln.id}>
                        <td className={`${TD_CLASS} min-w-40 font-medium text-slate-900`}>
                          {ln.cost_code} · {ln.cost_code_name}
                        </td>
                        <td className={`${TD_CLASS} text-right whitespace-nowrap tabular-nums`}>{formatMoney(ln.budget_amount, ln.currency)}</td>
                        {showSpend && <td className={`${TD_CLASS} text-right whitespace-nowrap tabular-nums`}>{sp ? formatMoney(sp.exposure) : formatMoney('0')}</td>}
                        {showSpend && (
                          <td className={TD_CLASS}>
                            <div className="flex items-center gap-2">
                              <Meter max={100} segments={[{ value: p ?? 0, tone: (p ?? 0) > 100 ? 'red' : (p ?? 0) >= 85 ? 'amber' : 'brand' }]} />
                              <span className={`w-11 shrink-0 text-right text-xs font-medium tabular-nums ${(p ?? 0) > 100 ? 'text-red-700' : 'text-slate-600'}`}>{p === null ? '—' : `${Math.round(p)}%`}</span>
                            </div>
                            {sp?.over_budget && <span className="mt-0.5 block text-xs font-medium text-red-700">Over budget</span>}
                          </td>
                        )}
                        <td className={`${TD_CLASS} whitespace-nowrap ${HIDE_MD}`}>
                          <span className="rounded-md bg-slate-100 px-1.5 py-0.5 text-xs font-medium text-slate-700 tabular-nums">v{ln.version}</span>
                        </td>
                        <td className={`${TD_CLASS} whitespace-nowrap text-slate-600 tabular-nums ${HIDE_MD}`}>{formatDate(ln.effective_date)}</td>
                        <td className={`${TD_CLASS} text-slate-600 ${HIDE_LG}`}>{ln.reason ?? '—'}</td>
                      </tr>
                    )
                  })}
                </tbody>
                <tfoot className="border-t-2 border-slate-200 bg-slate-50/60">
                  <tr className="font-semibold text-slate-900">
                    <td className={TD_CLASS}>Total</td>
                    <td className={`${TD_CLASS} text-right whitespace-nowrap tabular-nums`}>{formatMoney(budget.data.total_budget, budget.data.currency ?? 'USD')}</td>
                    {showSpend && <td className={`${TD_CLASS} text-right whitespace-nowrap tabular-nums`}>{totals ? formatMoney(totals.exposure) : '—'}</td>}
                    {showSpend && <td className={TD_CLASS} />}
                    <td colSpan={3} className={`${TD_CLASS} ${HIDE_MD}`} />
                  </tr>
                </tfoot>
              </table>
            </TableScroll>
          </div>
        </>
      )}
    </Card>
  )
}

function MembersCard({ projectId }: { projectId: string }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const canManage = usePermission('projects:manage')
  const canListOrgMembers = usePermission('members:read')
  const [selected, setSelected] = useState('')
  const key = ['projects', 'members', projectId]
  const members = useQuery({ queryKey: key, queryFn: () => api.get<ProjectMember[]>(`/projects/${projectId}/members`) })
  const orgMembers = useQuery({
    queryKey: ['members', 'options'],
    queryFn: () => api.get<Page<Member>>('/organizations/current/members?limit=200'),
    enabled: canManage && canListOrgMembers,
  })
  const assign = useMutation({
    mutationFn: (userId: string) => api.post(`/projects/${projectId}/members`, { user_id: userId }),
    onSuccess: () => {
      setSelected('')
      toast('Member assigned to the project.')
      return qc.invalidateQueries({ queryKey: key })
    },
  })
  const remove = useMutation({
    mutationFn: (userId: string) => api.delete(`/projects/${projectId}/members/${userId}`),
    onSuccess: () => {
      toast('Member removed from the project.')
      return qc.invalidateQueries({ queryKey: key })
    },
  })

  const assignedIds = new Set(members.data?.map((m) => m.user_id))
  const candidates = orgMembers.data?.items.filter((m) => !assignedIds.has(m.user_id) && m.status === 'active') ?? []

  return (
    <Card title="Assigned team" icon={Users} description="Project managers and site supervisors can only access projects they are assigned to (or manage).">
      {members.isPending && <Loading />}
      {members.isError && <ErrorState error={members.error} onRetry={() => members.refetch()} />}
      {members.data && members.data.length === 0 && (
        <Empty art="inbox" title="No one assigned">
          No one is assigned yet.
        </Empty>
      )}
      {members.data && members.data.length > 0 && (
        <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {members.data.map((m) => (
            <li key={m.user_id} className="flex min-w-0 items-center gap-3 rounded-xl border border-slate-200 p-3 text-sm">
              <Avatar name={m.full_name} />
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium text-slate-900">{m.full_name}</span>
                <span className="block truncate text-xs text-slate-500">{m.email}</span>
              </span>
              {canManage && (
                <Button
                  variant="ghost"
                  size="sm"
                  icon={UserMinus}
                  disabled={remove.isPending}
                  onClick={async () => {
                    if (await confirm({ title: `Remove ${m.full_name} from this project?`, body: 'If their role is limited to assigned projects, they lose access to this project at once.', confirmLabel: `Remove ${m.full_name}`, destructive: true }))
                      remove.mutate(m.user_id)
                  }}
                >
                  Remove
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {(assign.isError || remove.isError) && (
        <div className="mt-3">
          <ErrorState error={assign.error ?? remove.error} />
        </div>
      )}
      {canManage && canListOrgMembers && candidates.length > 0 && (
        <div className="mt-4 flex flex-col gap-2 border-t border-slate-200 pt-4 sm:flex-row sm:items-end">
          <label className="min-w-0 flex-1 text-sm sm:max-w-sm">
            <span className="mb-1.5 block font-medium text-slate-700">Assign member</span>
            <Select value={selected} onChange={(e) => setSelected(e.target.value)}>
              <option value="">Select a person…</option>
              {candidates.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.full_name} ({humanize(m.role)})
                </option>
              ))}
            </Select>
          </label>
          <Button icon={Plus} disabled={!selected || assign.isPending} loading={assign.isPending} onClick={() => assign.mutate(selected)}>
            Assign
          </Button>
        </div>
      )}
    </Card>
  )
}
