import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { EntityForm, type FieldSpec, type FormValues } from '../../components/forms'
import { toPayload } from '../../components/formLogic'
import { ResourceDetailPage } from '../../components/ResourceDetailPage'
import { ResourceListPage } from '../../components/ResourceListPage'
import { Button, Card, Empty, ErrorState, Loading, StatusBadge, TableScroll } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api } from '../../lib/api/client'
import type { CostCode, Member, Page, Project, ProjectBudget, ProjectMember } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize } from '../../lib/formatting/format'

const STATUS_OPTIONS = ['draft', 'active', 'on_hold', 'completed', 'archived'].map((s) => ({
  value: s,
  label: humanize(s),
}))

const FIELDS: FieldSpec[] = [
  { name: 'project_code', label: 'Project code', required: true, maxLength: 40 },
  { name: 'name', label: 'Name', required: true, maxLength: 200 },
  { name: 'status', label: 'Status', type: 'select', required: true, options: STATUS_OPTIONS },
  { name: 'customer_name', label: 'Customer', maxLength: 200 },
  { name: 'start_date', label: 'Start date', type: 'date' },
  { name: 'end_date', label: 'End date', type: 'date' },
  { name: 'site_address_line1', label: 'Site address', maxLength: 200 },
  { name: 'site_city', label: 'City', maxLength: 200 },
  { name: 'site_state', label: 'State', maxLength: 50 },
  { name: 'site_postal_code', label: 'Postal code', maxLength: 20 },
  { name: 'description', label: 'Description', type: 'textarea', maxLength: 5000 },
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
  return (
    <ResourceListPage<Project>
      title="Projects"
      itemLabel="project"
      rowLabel={(p) => p.project_code}
      resource="projects"
      searchLabel="Search code or name"
      managePermission="projects:manage"
      createFields={FIELDS}
      createDefaults={{ status: 'draft' }}
      detailPath={(p) => `/projects/${p.id}`}
      emptyText="No projects to show. Project managers and site supervisors only see projects they are assigned to."
      columns={[
        { header: 'Project', cell: (p) => p.name },
        { header: 'Code', cell: (p) => p.project_code, nowrap: true },
        { header: 'Status', nowrap: true, cell: (p) => <StatusBadge status={p.status} /> },
        { header: 'Project manager', cell: (p) => p.project_manager?.full_name ?? '—' },
        { header: 'Location', cell: (p) => [p.site_city, p.site_state].filter(Boolean).join(', ') || '—' },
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
      title={(p) => p.name}
      subtitle={(p) => (
        <span className="flex items-center gap-2">
          {p.project_code} <StatusBadge status={p.status} />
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

function BudgetCard({ projectId }: { projectId: string }) {
  const qc = useQueryClient()
  const toast = useToast()
  const canManage = usePermission('budgets:manage')
  const [revising, setRevising] = useState(false)
  const [today] = useState(() => new Date().toISOString().slice(0, 10))
  const budget = useQuery({
    queryKey: ['projects', 'budget', projectId],
    queryFn: () => api.get<ProjectBudget>(`/projects/${projectId}/budget`),
  })
  const codes = useQuery({
    queryKey: ['cost-codes', 'active-options'],
    queryFn: () => api.get<Page<CostCode>>('/cost-codes?active=true&limit=200'),
    enabled: revising,
  })
  const revise = useMutation({
    mutationFn: (values: FormValues) =>
      api.post(`/projects/${projectId}/budget-revisions`, toPayload(REVISION_FIELDS([]), values, 'create')),
    onSuccess: () => {
      setRevising(false)
      toast('Budget revision saved. Earlier versions stay in the history.')
      return qc.invalidateQueries({ queryKey: ['projects', 'budget', projectId] })
    },
  })

  return (
    <Card
      title="Budget"
      actions={
        canManage && !revising ? (
          <Button
            variant="secondary"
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
        <div className="mb-4 rounded border border-slate-200 p-3">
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
      {budget.data && budget.data.lines.length === 0 && <Empty>No budget recorded for this project.</Empty>}
      {budget.data && budget.data.lines.length > 0 && (
        <TableScroll label="Budget lines">
          <table className="min-w-full text-left text-sm">
            <thead className="text-slate-600">
              <tr>
                <th scope="col" className="py-1 pr-4 font-medium">Cost code</th>
                <th scope="col" className="py-1 pr-4 text-right font-medium">Budget</th>
                <th scope="col" className="py-1 pr-4 font-medium">Version</th>
                <th scope="col" className="py-1 pr-4 font-medium">Effective</th>
                <th scope="col" className="py-1 font-medium">Reason</th>
              </tr>
            </thead>
            <tbody>
              {budget.data.lines.map((ln) => (
                <tr key={ln.id} className="border-t border-slate-100">
                  <td className="py-1 pr-4">
                    {ln.cost_code} · {ln.cost_code_name}
                  </td>
                  <td className="py-1 pr-4 text-right tabular-nums">{formatMoney(ln.budget_amount, ln.currency)}</td>
                  <td className="py-1 pr-4">v{ln.version}</td>
                  <td className="py-1 pr-4">{formatDate(ln.effective_date)}</td>
                  <td className="py-1">{ln.reason ?? '—'}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="border-t border-slate-300 font-semibold">
                <td className="py-1 pr-4">Total</td>
                <td className="py-1 pr-4 text-right tabular-nums">
                  {formatMoney(budget.data.total_budget, budget.data.currency ?? 'USD')}
                </td>
                <td colSpan={3} />
              </tr>
            </tfoot>
          </table>
        </TableScroll>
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
    <Card title="Assigned team">
      <p className="mb-2 text-sm text-slate-600">
        Project managers and site supervisors can only access projects they are assigned to (or manage).
      </p>
      {members.isPending && <Loading />}
      {members.isError && <ErrorState error={members.error} onRetry={() => members.refetch()} />}
      {members.data && members.data.length === 0 && <Empty>No one is assigned yet.</Empty>}
      {members.data && members.data.length > 0 && (
        <ul className="divide-y divide-slate-100">
          {members.data.map((m) => (
            <li key={m.user_id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
              <span>
                {m.full_name} <span className="text-slate-500">· {m.email}</span>
              </span>
              {canManage && (
                <Button
                  variant="secondary"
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
      {(assign.isError || remove.isError) && <ErrorState error={assign.error ?? remove.error} />}
      {canManage && canListOrgMembers && candidates.length > 0 && (
        <div className="mt-3 flex flex-wrap items-end gap-2">
          <label className="text-sm">
            <span className="block font-medium text-slate-700">Assign member</span>
            <select
              className="mt-1 rounded border border-slate-300 px-2 py-1.5"
              value={selected}
              onChange={(e) => setSelected(e.target.value)}
            >
              <option value="">Select a person…</option>
              {candidates.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.full_name} ({humanize(m.role)})
                </option>
              ))}
            </select>
          </label>
          <Button disabled={!selected || assign.isPending} onClick={() => assign.mutate(selected)}>
            Assign
          </Button>
        </div>
      )}
    </Card>
  )
}
