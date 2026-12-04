import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Clock, Plus, ReceiptText, ShieldCheck, ShoppingCart } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'

import { BlueprintGrid } from '../../components/illustrations'
import { Button, Card, Empty, ErrorState, Loading, PageHeader, StatusBadge } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api } from '../../lib/api/client'
import type { ApprovalPolicyView, ApprovalView } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { sumAmounts } from '../../lib/formatting/decimal'
import { formatDate, formatMoney, humanize } from '../../lib/formatting/format'
import { inputCls } from '../invoices/kit'

const DECISION_ROLES = ['owner', 'finance_controller', 'procurement_manager', 'project_manager']

export function ApprovalsPage() {
  const [scope, setScope] = useState<'mine' | 'all'>('mine')
  const mine = useQuery({
    queryKey: ['approvals', 'list', 'mine'],
    queryFn: () => api.get<{ items: ApprovalView[] }>('/approvals?scope=mine&status=pending'),
  })
  const all = useQuery({
    queryKey: ['approvals', 'list', 'all'],
    queryFn: () => api.get<{ items: ApprovalView[] }>('/approvals?scope=all&status=pending'),
  })
  const q = scope === 'mine' ? mine : all
  const waiting = mine.data?.items ?? []
  const waitingTotal = sumAmounts(waiting.map((a) => a.amount))
  const overdue = waiting.filter((a) => a.due_at && new Date(a.due_at) < new Date()).length
  return (
    <section>
      <PageHeader title="Approvals" eyebrow="Accounts payable" icon={ShieldCheck} subtitle="Purchase orders and invoices waiting for a decision." />
      {mine.data && (
        <div className="relative mb-5 overflow-hidden rounded-xl bg-ink-900 p-5 text-white shadow-raised">
          <BlueprintGrid tone="onDark" />
          <div className="relative flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="text-xs font-semibold tracking-wider text-accent-300 uppercase">Waiting for you</p>
              <p className="mt-1 text-3xl font-semibold tabular-nums">{waiting.length} <span className="text-base font-normal text-white/75">decision{waiting.length === 1 ? '' : 's'}</span></p>
            </div>
            <dl className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
              <div><dt className="text-white/65">Value</dt><dd className="font-semibold tabular-nums">{formatMoney(waitingTotal)}</dd></div>
              <div><dt className="text-white/65">Overdue</dt><dd className={`font-semibold tabular-nums ${overdue ? 'text-accent-300' : ''}`}>{overdue}</dd></div>
              <div><dt className="text-white/65">All pending</dt><dd className="font-semibold tabular-nums">{all.data ? all.data.items.length : '…'}</dd></div>
            </dl>
          </div>
        </div>
      )}
      <div role="tablist" aria-label="Approval queue" className="mb-4 inline-flex rounded-lg border border-slate-200 bg-surface p-1 shadow-card">
        {(['mine', 'all'] as const).map((s) => {
          const n = (s === 'mine' ? mine : all).data?.items.length
          return (
            <button key={s} role="tab" aria-selected={scope === s} type="button" onClick={() => setScope(s)}
              className={`inline-flex min-h-11 items-center gap-2 rounded-md px-3.5 text-sm font-medium transition-colors md:min-h-8 ${scope === s ? 'bg-brand-600 text-white shadow-sm' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'}`}>
              {s === 'mine' ? 'Waiting for me' : 'All pending'}
              {n !== undefined && <span className={`rounded-full px-1.5 text-xs tabular-nums ${scope === s ? 'bg-white/20' : 'bg-slate-100 text-slate-600'}`}>{n}</span>}
            </button>
          )
        })}
      </div>
      {q.isPending && <Loading />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && (
        <Empty art="clipboard" title={scope === 'mine' ? 'All caught up' : 'Queue is empty'}>{scope === 'mine' ? 'Nothing is waiting for your approval.' : 'No pending approvals.'}</Empty>
      )}
      <ul className="space-y-3">
        {q.data?.items.map((a) => {
          const total = Math.max(...a.steps.map((s) => s.step_number))
          const late = Boolean(a.due_at && new Date(a.due_at) < new Date())
          const Icon = a.entity_type === 'invoice' ? ReceiptText : ShoppingCart
          const labelId = `appr-${a.id}`
          return (
            <li key={a.id} className={`relative overflow-hidden rounded-xl border bg-surface p-4 shadow-card transition-shadow hover:shadow-raised sm:p-5 ${a.can_decide ? 'border-brand-200 dark:border-brand-800' : 'border-slate-200'}`}>
              {a.can_decide && <span aria-hidden="true" className="absolute inset-y-0 left-0 w-1 bg-brand-600" />}
              <div className="flex flex-wrap items-start gap-4">
                <span className={`flex size-10 shrink-0 items-center justify-center rounded-lg ${a.can_decide ? 'bg-brand-600 text-white' : 'bg-slate-100 text-slate-600'}`}>
                  <Icon className="size-5" aria-hidden="true" />
                </span>
                <div className="min-w-0 flex-1 basis-60">
                  <div className="flex flex-wrap items-center gap-2">
                    <Link id={labelId} to={a.link} className="font-semibold text-slate-900 hover:text-brand-700 hover:underline dark:hover:text-brand-300">{a.entity_label}</Link>
                    {a.can_decide && <span className="rounded-full bg-brand-50 px-2 py-0.5 text-xs font-semibold text-brand-700 ring-1 ring-brand-600/20 ring-inset dark:bg-brand-950 dark:text-brand-300">Your turn</span>}
                    {late && <span className="inline-flex items-center gap-1 rounded-full bg-red-50 px-2 py-0.5 text-xs font-semibold text-red-800 ring-1 ring-red-600/20 ring-inset"><Clock className="size-3" aria-hidden="true" />Overdue</span>}
                  </div>
                  <p className="mt-1 text-sm text-slate-600">
                    Policy {a.policy.name ?? a.policy.policy_key} v{a.policy.version}
                    {a.due_at ? ` · due ${formatDate(a.due_at)}` : ''}
                    {!a.can_decide && a.reason ? ` · ${a.reason}` : ''}
                  </p>
                  <div className="mt-3 flex items-center gap-2" aria-label={`Step ${a.current_step} of ${total}`} role="img">
                    {Array.from({ length: total }, (_, i) => i + 1).map((n) => (
                      <span key={n} className={`h-1.5 w-10 rounded-full ${n < (a.current_step ?? 0) ? 'bg-green-500' : n === a.current_step ? 'bg-brand-500' : 'bg-slate-200'}`} />
                    ))}
                    <span className="text-xs text-slate-500">Step {a.current_step} of {total}</span>
                  </div>
                </div>
                <div className="ml-auto flex flex-col items-end gap-2">
                  <span className="text-lg font-semibold text-slate-900 tabular-nums">{formatMoney(a.amount)}</span>
                  <StatusBadge status={a.status} />
                  {a.can_decide && (
                    <Link to={a.link} aria-describedby={labelId} className="inline-flex min-h-11 items-center gap-1 rounded-lg bg-brand-600 px-3 text-sm font-medium text-white shadow-sm hover:bg-brand-700 md:min-h-8">
                      Review<ArrowRight className="size-4" aria-hidden="true" />
                    </Link>
                  )}
                </div>
              </div>
            </li>
          )
        })}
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
  const input = inputCls
  const lbl = 'min-w-0 text-sm font-medium text-slate-700'
  return (
    <div className="mt-3 space-y-4 rounded-xl border border-brand-200 bg-brand-50/40 p-4 animate-slide-up dark:border-brand-800 dark:bg-brand-950/30" data-testid="policy-editor">
      <p className="flex items-start gap-2 text-sm text-slate-700">
        <span aria-hidden="true" className="mt-1.5 size-1.5 shrink-0 rounded-full bg-accent-500" />
        {policy ? `Saving creates version ${policy.version + 1}. Requests already in progress keep version ${policy.version}.` : `New policy for ${DOC_LABELS[documentType].toLowerCase()}.`}
      </p>
      <label className={`block ${lbl}`}>Name<input className={input} value={name} onChange={(e) => setName(e.target.value)} /></label>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <label className={lbl}>Priority (lower is checked first)<input inputMode="numeric" className={`${input} tabular-nums`} value={priority} onChange={(e) => setPriority(e.target.value.replace(/\D/g, ''))} /></label>
        <label className={lbl}>Hours to decide each step<input inputMode="numeric" className={`${input} tabular-nums`} value={dueHours} onChange={(e) => setDueHours(e.target.value.replace(/\D/g, ''))} /></label>
        <label className={lbl}>From amount (inclusive)<input inputMode="decimal" className={`${input} tabular-nums`} value={minAmount} onChange={(e) => setMin(e.target.value)} /></label>
        <label className={lbl}>Up to (exclusive, blank = no limit)<input inputMode="decimal" className={`${input} tabular-nums`} value={maxAmount} onChange={(e) => setMax(e.target.value)} /></label>
        {documentType === 'invoice' && (
          <label className={lbl}>Applies to
            <select className={input} value={nonPo} onChange={(e) => setNonPo(e.target.value as TriState)}>
              <option value="">PO and non-PO invoices</option><option value="false">Invoices with a PO</option><option value="true">Non-PO invoices only</option>
            </select>
          </label>
        )}
        {documentType !== 'requisition' && (
          <label className={lbl}>Vendor
            <select className={input} value={vendorApproved} onChange={(e) => setVendorApproved(e.target.value as TriState)}>
              <option value="">Any vendor</option><option value="true">Approved vendors</option><option value="false">Unapproved or unknown vendors</option>
            </select>
          </label>
        )}
      </div>
      <div className="space-y-2">
        {steps.map((s, i) => (
          <fieldset key={i} className="min-w-0 rounded-lg border border-slate-200 bg-surface p-3 text-sm">
            <legend className="px-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">Approval slot {i + 1}</legend>
            <div className="flex flex-wrap items-end gap-3">
              <label className="text-slate-700">Step number <input aria-label={`Slot ${i + 1} step number`} className={`${input} w-20 tabular-nums`} value={s.step} onChange={(e) => setStep(i, { step: e.target.value })} /></label>
              <label className="text-slate-700">Approvals needed <input aria-label={`Slot ${i + 1} approvals needed`} type="number" min={1} max={5} className={`${input} w-20 tabular-nums`} value={s.count} onChange={(e) => setStep(i, { count: Math.max(1, Math.min(5, Number(e.target.value) || 1)) })} /></label>
              <Button variant="ghost" size="sm" className="ml-auto" disabled={steps.length === 1} onClick={() => setSteps((x) => x.filter((_, j) => j !== i))}>Remove</Button>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <span className="text-slate-600">Any of:</span>
              {DECISION_ROLES.map((r) => (
                <label key={r} className="inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-full border border-slate-200 px-3 has-[:checked]:border-brand-500 has-[:checked]:bg-brand-50 has-[:checked]:text-brand-800 md:min-h-8 dark:has-[:checked]:bg-brand-950 dark:has-[:checked]:text-brand-200">
                  <input type="checkbox" className="accent-brand-600" checked={s.roles.includes(r)} onChange={(e) => setStep(i, { roles: e.target.checked ? [...s.roles, r] : s.roles.filter((z) => z !== r) })} />
                  {humanize(r)}
                </label>
              ))}
              <label className="inline-flex min-h-11 items-center gap-2 px-1 text-slate-700 md:min-h-8">
                <input type="checkbox" className="accent-brand-600" checked={s.project_scoped} onChange={(e) => setStep(i, { project_scoped: e.target.checked })} />
                PM must be on the project
              </label>
            </div>
          </fieldset>
        ))}
      </div>
      <p className="text-xs text-slate-500">Slots with the same step number run in parallel; lower numbers come first. "Approvals needed" counts distinct people. Admins, AP, auditors and site staff cannot hold approval authority.</p>
      <div className="flex flex-wrap gap-2 border-t border-slate-200 pt-3">
        <Button variant="secondary" icon={Plus} onClick={() => setSteps((x) => [...x, { step: String(x.length + 1), roles: ['owner'], project_scoped: false, count: 1 }])}>Add slot</Button>
        <span className="hidden flex-1 sm:block" />
        <Button variant="ghost" onClick={onDone}>Cancel</Button>
        <Button disabled={save.isPending || name.trim().length < 3} onClick={async () => {
            const ok = await confirm(
              policy
                ? { title: `Save a new version of “${policy.name}”?`, body: 'New submissions use the new version; requests already in progress keep the version they started with.', confirmLabel: 'Save new version' }
                : { title: 'Create this approval policy?', body: 'It applies to new submissions that match its conditions.', confirmLabel: 'Create policy' },
            )
            if (ok) save.mutate()
          }}>{policy ? 'Save new version' : 'Create policy'}</Button>
      </div>
      {save.isError && <ErrorState error={save.error} />}
    </div>
  )
}

function stepGroups(p: ApprovalPolicyView): { step: number; slots: string[] }[] {
  return [...new Set(p.steps.map((s) => s.step))]
    .sort((a, b) => a - b)
    .map((n) => ({ step: n, slots: p.steps.filter((s) => s.step === n).map((s) => `${(s.count ?? 1) > 1 ? `${s.count} of ` : ''}${s.any_of_roles.map(humanize).join(' or ')}`) }))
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
    <section className="space-y-6">
      <PageHeader title="Approval policies" eyebrow="Settings" icon={ShieldCheck} subtitle="The first matching policy (lowest priority number) decides who approves. Every change is versioned and audited; requests in progress keep the version they started with." />
      {deactivate.isError && <ErrorState error={deactivate.error} />}
      {groups.map(([doc, list]) => (
        <Card key={doc} title={DOC_LABELS[doc]} icon={doc === 'invoice' ? ReceiptText : ShoppingCart} description={`${list.length} active polic${list.length === 1 ? 'y' : 'ies'}, checked by priority`} actions={canManage && editing !== `new-${doc}` ? <Button variant="secondary" size="sm" icon={Plus} onClick={() => setEditing(`new-${doc}`)}>New policy</Button> : undefined}>
          {editing === `new-${doc}` && <PolicyEditor documentType={doc} onDone={() => setEditing(null)} />}
          {list.length === 0 && <p className="text-sm text-slate-600">No active policy: submissions of this type cannot be routed until one exists.</p>}
          <ul className="-mx-5 -mb-5 divide-y divide-slate-100 border-t border-slate-100">
            {list.map((p) => (
              <li key={p.id} className="px-5 py-4 text-sm" data-testid={`policy-${p.policy_key}`}>
                <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
                  <span aria-hidden="true" className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md bg-slate-100 text-xs font-semibold text-slate-600 tabular-nums" title="Priority">{p.priority}</span>
                  <div className="min-w-0 flex-1 basis-60">
                    <div className="flex flex-wrap items-center gap-2">
                      <strong className="text-slate-900">{p.name}</strong>
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600">v{p.version}</span>
                      {p.conditions.non_po === true && <span className="rounded-full bg-violet-50 px-2 py-0.5 text-xs font-medium text-violet-800">non-PO only</span>}
                      {p.conditions.non_po === false && <span className="rounded-full bg-violet-50 px-2 py-0.5 text-xs font-medium text-violet-800">with PO only</span>}
                      {p.conditions.vendor_approved === false && <span className="rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">unapproved vendors</span>}
                    </div>
                    <p className="mt-1 text-slate-600">
                      <span className="font-medium text-slate-900 tabular-nums">{formatMoney(p.conditions.min_amount ?? '0')} {p.conditions.max_amount ? `to below ${formatMoney(p.conditions.max_amount)}` : 'and above'}</span>
                      <span className="text-slate-500"> · priority {p.priority} · {p.due_hours} h per step</span>
                    </p>
                    <ol className="mt-2 flex flex-wrap items-center gap-1.5" aria-label="Approval steps">
                      {stepGroups(p).map((g, gi) => (
                        <li key={g.step} className="flex flex-wrap items-center gap-1.5">
                          {gi > 0 && <ArrowRight className="size-3.5 text-slate-400" aria-hidden="true" />}
                          <span className="text-xs font-medium text-slate-500">Step {g.step}:</span>
                          {g.slots.map((slot, si) => (
                            <span key={si} className="inline-flex items-center gap-1">
                              {si > 0 && <span className="text-xs font-semibold text-slate-500">and</span>}
                              <span className="rounded-md bg-brand-50 px-2 py-0.5 text-xs font-medium text-brand-800 ring-1 ring-brand-600/15 ring-inset dark:bg-brand-950 dark:text-brand-200">{slot}</span>
                            </span>
                          ))}
                        </li>
                      ))}
                    </ol>
                  </div>
                  {canManage && editing !== p.id && (
                    <div className="flex gap-2">
                      <Button variant="secondary" size="sm" onClick={() => setEditing(p.id)}>Edit</Button>
                      <Button variant="ghost" size="sm" disabled={deactivate.isPending} onClick={async () => {
                        const ok = await confirm({ title: `Deactivate “${p.name}”?`, body: 'New submissions will use the next matching policy.', confirmLabel: 'Deactivate policy', destructive: true })
                        if (ok) deactivate.mutate(p.id)
                      }}>Deactivate</Button>
                    </div>
                  )}
                </div>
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
    <details className="group rounded-xl border border-slate-200 bg-surface p-4 shadow-card" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary className="flex min-h-11 cursor-pointer items-center font-medium text-slate-900 md:min-h-0">Deactivated policies</summary>
      {all.isPending && open && <Loading />}
      {all.isError && <ErrorState error={all.error} />}
      {all.data && latest.size === 0 && <p className="mt-2 text-sm text-slate-600">No deactivated policies.</p>}
      <ul className="mt-2 divide-y divide-slate-100">
        {[...latest.values()].map((p) => (
          <li key={p.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
            <strong>{p.name}</strong>
            <span className="text-slate-500">{DOC_LABELS[p.document_type]} · v{p.version}</span>
            <Button variant="secondary" size="sm" disabled={restore.isPending} onClick={async () => {
              if (await confirm({ title: `Restore “${p.name}”?`, body: 'It becomes active again for new submissions that match its conditions.', confirmLabel: 'Restore policy' })) restore.mutate(p.id)
            }}>Restore</Button>
          </li>
        ))}
      </ul>
      {restore.isError && <ErrorState error={restore.error} />}
    </details>
  )
}
