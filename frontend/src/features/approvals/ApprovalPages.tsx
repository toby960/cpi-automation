import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { Button, Card, Empty, ErrorState, Loading, PageHeader, StatusBadge } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api } from '../../lib/api/client'
import type { ApprovalPolicyView, ApprovalView } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize } from '../../lib/formatting/format'

const DECISION_ROLES = ['owner', 'finance_controller', 'procurement_manager', 'project_manager']

export function ApprovalsPage() {
  const [scope, setScope] = useState<'mine' | 'all'>('mine')
  const q = useQuery({
    queryKey: ['approvals', 'list', scope],
    queryFn: () => api.get<{ items: ApprovalView[] }>(`/approvals?scope=${scope}&status=pending`),
  })
  return (
    <section>
      <PageHeader title="Approvals" subtitle="Purchase orders and invoices waiting for a decision." />
      <div role="tablist" className="mb-4 flex gap-2">
        {(['mine', 'all'] as const).map((s) => (
          <button key={s} role="tab" aria-selected={scope === s} type="button" onClick={() => setScope(s)}
            className={`rounded px-3 py-1.5 text-sm ${scope === s ? 'bg-blue-700 text-white' : 'border border-slate-300 bg-white'}`}>
            {s === 'mine' ? 'Waiting for me' : 'All pending'}
          </button>
        ))}
      </div>
      {q.isPending && <Loading />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <Empty>{scope === 'mine' ? 'Nothing is waiting for your approval.' : 'No pending approvals.'}</Empty>}
      <ul className="space-y-2">
        {q.data?.items.map((a) => (
          <li key={a.id} className="rounded-lg border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center gap-2">
              <Link to={a.link} className="font-medium text-blue-800 underline">{a.entity_label}</Link>
              <span className="tabular-nums">{formatMoney(a.amount)}</span>
              <StatusBadge status={a.status} />
              {a.due_at && new Date(a.due_at) < new Date() && <span className="rounded bg-red-100 px-2 py-0.5 text-xs text-red-900">Overdue</span>}
            </div>
            <p className="mt-1 text-sm text-slate-600">
              Step {a.current_step} of {Math.max(...a.steps.map((s) => s.step_number))} · policy {a.policy.name ?? a.policy.policy_key} v{a.policy.version}
              {a.due_at ? ` · due ${formatDate(a.due_at)}` : ''}
              {!a.can_decide && a.reason ? ` · ${a.reason}` : ''}
            </p>
          </li>
        ))}
      </ul>
    </section>
  )
}

interface StepDraft {
  step: string
  roles: string[]
  project_scoped: boolean
  /** Approvals needed from this slot. Not editable here, but always preserved on save. */
  count: number
}

type DocType = ApprovalPolicyView['document_type']
const DOC_LABELS: Record<DocType, string> = { purchase_order: 'Purchase orders', invoice: 'Invoices', requisition: 'Requisitions' }
type TriState = '' | 'true' | 'false'

function tri(v: boolean | null | undefined): TriState {
  return v === true ? 'true' : v === false ? 'false' : ''
}

/** Create a policy (no ``policy``) or save a new version of one. */
function PolicyEditor({ policy, documentType, onDone }: { policy?: ApprovalPolicyView; documentType: DocType; onDone: () => void }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const [name, setName] = useState(policy?.name ?? '')
  const [priority, setPriority] = useState(String(policy?.priority ?? 50))
  const [dueHours, setDueHours] = useState(String(policy?.due_hours ?? 48))
  const [minAmount, setMin] = useState(policy?.conditions.min_amount ?? '0')
  const [maxAmount, setMax] = useState(policy?.conditions.max_amount ?? '')
  const [nonPo, setNonPo] = useState<TriState>(tri(policy?.conditions.non_po))
  const [vendorApproved, setVendorApproved] = useState<TriState>(tri(policy?.conditions.vendor_approved))
  const [steps, setSteps] = useState<StepDraft[]>(
    policy
      ? policy.steps.map((s) => ({ step: String(s.step), roles: s.any_of_roles, project_scoped: !!s.project_scoped, count: s.count ?? 1 }))
      : [{ step: '1', roles: ['project_manager'], project_scoped: true, count: 1 }],
  )
  const body = () => {
    const conditions: Record<string, unknown> = {
      ...(policy?.conditions ?? {}),
      min_amount: minAmount || '0',
      max_amount: maxAmount.trim() ? maxAmount.trim() : null,
    }
    if (nonPo) conditions.non_po = nonPo === 'true'
    else delete conditions.non_po
    if (vendorApproved) conditions.vendor_approved = vendorApproved === 'true'
    else delete conditions.vendor_approved
    return {
      name,
      document_type: documentType,
      priority: Number(priority),
      due_hours: Number(dueHours),
      conditions,
      steps: steps.map((s) => ({ step: Number(s.step), any_of_roles: s.roles, project_scoped: s.project_scoped, count: s.count })),
    }
  }
  const save = useMutation({
    mutationFn: () => (policy ? api.put<ApprovalPolicyView>(`/approval-policies/${policy.id}`, body()) : api.post<ApprovalPolicyView>('/approval-policies', body())),
    onSuccess: (p) => {
      void qc.invalidateQueries({ queryKey: ['approval-policies'] })
      toast(policy ? `Policy “${p.name}” saved as version ${p.version}.` : `Policy “${p.name}” created.`)
      onDone()
    },
  })
  const setStep = (i: number, patch: Partial<StepDraft>) => setSteps((x) => x.map((y, j) => (j === i ? { ...y, ...patch } : y)))
  const input = 'mt-1 rounded border border-slate-300 px-2 py-1.5'
  return (
    <div className="mt-3 space-y-3 rounded border border-slate-200 p-3" data-testid="policy-editor">
      <p className="text-sm text-amber-900">
        {policy ? `Saving creates version ${policy.version + 1}. Requests already in progress keep version ${policy.version}.` : `New policy for ${DOC_LABELS[documentType].toLowerCase()}.`}
      </p>
      <label className="block text-sm">Name<input className={`${input} w-full`} value={name} onChange={(e) => setName(e.target.value)} /></label>
      <div className="flex flex-wrap gap-3">
        <label className="text-sm">Priority (lower is checked first)<input inputMode="numeric" className={`${input} block w-24`} value={priority} onChange={(e) => setPriority(e.target.value.replace(/\D/g, ''))} /></label>
        <label className="text-sm">Hours to decide each step<input inputMode="numeric" className={`${input} block w-24`} value={dueHours} onChange={(e) => setDueHours(e.target.value.replace(/\D/g, ''))} /></label>
        <label className="text-sm">From amount (inclusive)<input inputMode="decimal" className={`${input} block w-32`} value={minAmount} onChange={(e) => setMin(e.target.value)} /></label>
        <label className="text-sm">Up to (exclusive, blank = no limit)<input inputMode="decimal" className={`${input} block w-32`} value={maxAmount} onChange={(e) => setMax(e.target.value)} /></label>
        {documentType === 'invoice' && (
          <label className="text-sm">Applies to
            <select className={`${input} block`} value={nonPo} onChange={(e) => setNonPo(e.target.value as TriState)}>
              <option value="">PO and non-PO invoices</option><option value="false">Invoices with a PO</option><option value="true">Non-PO invoices only</option>
            </select>
          </label>
        )}
        {documentType !== 'requisition' && (
          <label className="text-sm">Vendor
            <select className={`${input} block`} value={vendorApproved} onChange={(e) => setVendorApproved(e.target.value as TriState)}>
              <option value="">Any vendor</option><option value="true">Approved vendors</option><option value="false">Unapproved or unknown vendors</option>
            </select>
          </label>
        )}
      </div>
      {steps.map((s, i) => (
        <fieldset key={i} className="rounded border border-slate-200 p-2 text-sm">
          <legend className="px-1">Approval slot {i + 1}</legend>
          <label>Step number <input aria-label={`Slot ${i + 1} step number`} className={`${input} w-16`} value={s.step} onChange={(e) => setStep(i, { step: e.target.value })} /></label>
          <label className="ml-3">Approvals needed <input aria-label={`Slot ${i + 1} approvals needed`} type="number" min={1} max={5} className={`${input} w-16`} value={s.count} onChange={(e) => setStep(i, { count: Math.max(1, Math.min(5, Number(e.target.value) || 1)) })} /></label>
          <span className="ml-3">Any of:</span>
          {DECISION_ROLES.map((r) => (
            <label key={r} className="ml-2 inline-flex items-center gap-1">
              <input type="checkbox" checked={s.roles.includes(r)} onChange={(e) => setStep(i, { roles: e.target.checked ? [...s.roles, r] : s.roles.filter((z) => z !== r) })} />
              {humanize(r)}
            </label>
          ))}
          <label className="ml-3 inline-flex items-center gap-1">
            <input type="checkbox" checked={s.project_scoped} onChange={(e) => setStep(i, { project_scoped: e.target.checked })} />
            PM must be on the project
          </label>
          <Button variant="secondary" className="ml-3" disabled={steps.length === 1} onClick={() => setSteps((x) => x.filter((_, j) => j !== i))}>Remove</Button>
        </fieldset>
      ))}
      <p className="text-xs text-slate-500">Slots with the same step number run in parallel; lower numbers come first. "Approvals needed" counts distinct people. Admins, AP, auditors and site staff cannot hold approval authority.</p>
      <div className="flex gap-2">
        <Button variant="secondary" onClick={() => setSteps((x) => [...x, { step: String(x.length + 1), roles: ['owner'], project_scoped: false, count: 1 }])}>Add slot</Button>
        <Button disabled={save.isPending || name.trim().length < 3} onClick={async () => {
            const ok = await confirm(
              policy
                ? { title: `Save a new version of “${policy.name}”?`, body: 'New submissions use the new version; requests already in progress keep the version they started with.', confirmLabel: 'Save new version' }
                : { title: 'Create this approval policy?', body: 'It applies to new submissions that match its conditions.', confirmLabel: 'Create policy' },
            )
            if (ok) save.mutate()
          }}>{policy ? 'Save new version' : 'Create policy'}</Button>
        <Button variant="secondary" onClick={onDone}>Cancel</Button>
      </div>
      {save.isError && <ErrorState error={save.error} />}
    </div>
  )
}

function describeSteps(p: ApprovalPolicyView): string {
  return [...new Set(p.steps.map((s) => s.step))]
    .sort((a, b) => a - b)
    .map((n) => `step ${n}: ${p.steps.filter((s) => s.step === n).map((s) => `${(s.count ?? 1) > 1 ? `${s.count} of ` : ''}${s.any_of_roles.map(humanize).join(' or ')}`).join(' AND ')}`)
    .join(' → ')
}

export function ApprovalPoliciesPage() {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const canManage = usePermission('approval_policies:manage')
  const [editing, setEditing] = useState<string | null>(null)
  const q = useQuery({ queryKey: ['approval-policies'], queryFn: () => api.get<ApprovalPolicyView[]>('/approval-policies') })
  const deactivate = useMutation({
    mutationFn: (id: string) => api.post(`/approval-policies/${id}/deactivate`),
    onSuccess: () => {
      toast('Policy deactivated.')
      return qc.invalidateQueries({ queryKey: ['approval-policies'] })
    },
  })
  if (q.isPending) return <Loading />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const groups = (['purchase_order', 'invoice', 'requisition'] as const).map((d) => [d, q.data.filter((p) => p.document_type === d)] as const)
  return (
    <section className="space-y-4">
      <PageHeader title="Approval policies" subtitle="The first matching policy (lowest priority number) decides who approves. Every change is versioned and audited; requests in progress keep the version they started with." />
      {deactivate.isError && <ErrorState error={deactivate.error} />}
      {groups.map(([doc, list]) => (
        <Card key={doc} title={DOC_LABELS[doc]} actions={canManage && editing !== `new-${doc}` ? <Button variant="secondary" onClick={() => setEditing(`new-${doc}`)}>New policy</Button> : undefined}>
          {editing === `new-${doc}` && <PolicyEditor documentType={doc} onDone={() => setEditing(null)} />}
          {list.length === 0 && <p className="text-sm text-slate-600">No active policy: submissions of this type cannot be routed until one exists.</p>}
          <ul className="divide-y divide-slate-100">
            {list.map((p) => (
              <li key={p.id} className="py-2 text-sm" data-testid={`policy-${p.policy_key}`}>
                <div className="flex flex-wrap items-center gap-2">
                  <strong>{p.name}</strong>
                  <span className="text-slate-500">v{p.version} · priority {p.priority} · {p.due_hours} h per step</span>
                  {p.conditions.non_po === true && <span className="rounded bg-slate-100 px-1.5 text-xs">non-PO only</span>}
                  {p.conditions.non_po === false && <span className="rounded bg-slate-100 px-1.5 text-xs">with PO only</span>}
                  {p.conditions.vendor_approved === false && <span className="rounded bg-slate-100 px-1.5 text-xs">unapproved vendors</span>}
                  {canManage && editing !== p.id && <Button variant="secondary" onClick={() => setEditing(p.id)}>Edit</Button>}
                  {canManage && editing !== p.id && (
                    <Button variant="secondary" disabled={deactivate.isPending} onClick={async () => {
                      const ok = await confirm({ title: `Deactivate “${p.name}”?`, body: 'New submissions will use the next matching policy.', confirmLabel: 'Deactivate policy', destructive: true })
                      if (ok) deactivate.mutate(p.id)
                    }}>Deactivate</Button>
                  )}
                </div>
                <p className="text-slate-700">
                  {formatMoney(p.conditions.min_amount ?? '0')} {p.conditions.max_amount ? `to below ${formatMoney(p.conditions.max_amount)}` : 'and above'}: {describeSteps(p)}
                </p>
                {editing === p.id && <PolicyEditor policy={p} documentType={p.document_type} onDone={() => setEditing(null)} />}
              </li>
            ))}
          </ul>
        </Card>
      ))}
      {canManage && <DeactivatedPolicies activeKeys={new Set(q.data.map((p) => p.policy_key))} />}
    </section>
  )
}

/** Deactivated policies can be restored (APR-13); superseded versions of active policies are not listed. */
function DeactivatedPolicies({ activeKeys }: { activeKeys: Set<string> }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const all = useQuery({
    queryKey: ['approval-policies', 'with-inactive'],
    queryFn: () => api.get<ApprovalPolicyView[]>('/approval-policies?include_inactive=true'),
    enabled: open,
  })
  const restore = useMutation({
    mutationFn: (id: string) => api.post(`/approval-policies/${id}/reactivate`),
    onSuccess: () => {
      toast('Policy restored. It applies to new submissions.')
      return qc.invalidateQueries({ queryKey: ['approval-policies'] })
    },
  })
  const latest = new Map<string, ApprovalPolicyView>()
  for (const p of all.data ?? []) {
    if (p.active || activeKeys.has(p.policy_key)) continue
    const seen = latest.get(p.policy_key)
    if (!seen || p.version > seen.version) latest.set(p.policy_key, p)
  }
  return (
    <details className="rounded-lg border border-slate-200 bg-white p-4" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary className="cursor-pointer font-medium">Deactivated policies</summary>
      {all.isPending && open && <Loading />}
      {all.isError && <ErrorState error={all.error} />}
      {all.data && latest.size === 0 && <p className="mt-2 text-sm text-slate-600">No deactivated policies.</p>}
      <ul className="mt-2 divide-y divide-slate-100">
        {[...latest.values()].map((p) => (
          <li key={p.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
            <strong>{p.name}</strong>
            <span className="text-slate-500">{DOC_LABELS[p.document_type]} · v{p.version}</span>
            <Button variant="secondary" disabled={restore.isPending} onClick={async () => {
              if (await confirm({ title: `Restore “${p.name}”?`, body: 'It becomes active again for new submissions that match its conditions.', confirmLabel: 'Restore policy' })) restore.mutate(p.id)
            }}>Restore</Button>
          </li>
        ))}
      </ul>
      {restore.isError && <ErrorState error={restore.error} />}
    </details>
  )
}
