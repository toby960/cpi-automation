import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Clock, CornerDownRight, Lock, Route, ShieldCheck, UserRoundCog, X } from 'lucide-react'
import { useState } from 'react'

import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { Button, Card, ErrorState, Loading, StatusBadge } from '../../components/ui'
import { ApiError, api } from '../../lib/api/client'
import type { ApprovalView } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize } from '../../lib/formatting/format'
import { Avatar, inputCls } from '../invoices/kit'

/** Approval request for a PO or invoice: steps, decisions, and the actions this user may take. */
export function ApprovalPanel({ requestId, onChanged }: { requestId: string; onChanged: () => void }) {
  const qc = useQueryClient()
  // Roles without approvals:read (site supervisor) must not call /approvals/{id}: it would
  // 403 and show a permission error on their own requisition (and it carries amounts, SEC-06).
  const canRead = usePermission('approvals:read')
  const canReassign = usePermission('approvals:reassign')
  const [comment, setComment] = useState('')
  const [hint, setHint] = useState<string | null>(null)
  const confirm = useConfirm()
  const toast = useToast()
  const key = ['approvals', 'detail', requestId]
  const q = useQuery({ queryKey: key, queryFn: () => api.get<ApprovalView>(`/approvals/${requestId}`), enabled: canRead })
  const after = (a: ApprovalView) => {
    qc.setQueryData(key, a)
    setComment('')
    void qc.invalidateQueries({ queryKey: ['approvals', 'list'] })
    onChanged()
  }
  const decide = useMutation({
    mutationFn: (decision: 'approve' | 'reject') => api.post<ApprovalView>(`/approvals/${requestId}/decision`, { decision, comment: comment.trim() || null }),
    onSuccess: (a, decision) => {
      after(a)
      toast(`${decision === 'approve' ? 'Approved' : 'Rejected'}: ${a.entity_label}.`)
    },
    onError: (err) => {
      // 409: the record changed (e.g. the invoice no longer passes matching and the approval was
      // cancelled). Refresh so the page shows the current state next to the server's message.
      if (err instanceof ApiError && err.status === 409) {
        void qc.invalidateQueries({ queryKey: key })
        onChanged()
      }
    },
  })
  const reroute = useMutation({
    mutationFn: () => api.post<ApprovalView>(`/approvals/${requestId}/reroute`, { reason: comment.trim() }),
    onSuccess: () => {
      setComment('')
      toast('Approval re-routed with the current policy.')
      void qc.invalidateQueries({ queryKey: ['approvals'] })
      onChanged()
    },
  })
  const reassign = useMutation({
    mutationFn: ({ stepId, userId }: { stepId: string; userId: string }) =>
      api.post<ApprovalView>(`/approvals/${requestId}/steps/${stepId}/reassign`, { user_id: userId, reason: comment.trim() }),
    onMutate: () => setHint(null),
    onSuccess: (a) => {
      after(a)
      toast('Approval step reassigned.')
    },
  })

  if (!canRead)
    return (
      <Card title="Approval" icon={ShieldCheck}>
        <p className="text-sm text-slate-600">
          This record has an approval request. Approval details are not available to your role; the status above shows where it stands.
        </p>
      </Card>
    )
  if (q.isPending) return <Loading label="Loading approval…" />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const a = q.data
  const pending = a.status === 'pending'

  const lastStep = Math.max(0, ...a.steps.map((s) => s.step_number))
  return (
    <Card title="Approval" icon={ShieldCheck} actions={<StatusBadge status={a.status} />}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 rounded-lg bg-slate-50 px-3 py-2.5 text-sm">
        <span className="min-w-0 text-slate-700">
          Policy <strong className="text-slate-900">{a.policy.name ?? a.policy.policy_key}</strong> <span className="text-slate-500">(version {a.policy.version})</span>
        </span>
        <span className="font-semibold text-slate-900 tabular-nums">{formatMoney(a.amount)}</span>
        {a.due_at && pending && <span className="w-full text-xs text-slate-500">Current step due {formatDate(a.due_at)}</span>}
      </div>
      {a.outcome_reason && !pending && <p className="mt-2 text-sm text-slate-700">Outcome: {a.outcome_reason}</p>}
      <ol className="mt-4" aria-label="Approval steps">
        {a.steps.map((s, i) => {
          const isLast = i === a.steps.length - 1
          const current = pending && s.status === 'pending' && s.step_number === a.current_step
          const tone =
            s.status === 'approved' ? 'bg-green-600 text-white dark:bg-green-500'
              : s.status === 'rejected' ? 'bg-red-600 text-white dark:bg-red-500'
                : current ? 'bg-brand-600 text-white ring-4 ring-brand-500/20'
                  : 'bg-surface text-slate-500 ring-1 ring-slate-300'
          const Icon = s.status === 'approved' ? Check : s.status === 'rejected' ? X : current ? Clock : s.status === 'skipped' || s.status === 'reassigned' ? CornerDownRight : null
          return (
            <li key={s.id} className="relative flex gap-3 pb-5 last:pb-0" data-testid="approval-step" aria-current={current ? 'step' : undefined}>
              {!isLast && <span aria-hidden="true" className={`absolute top-8 bottom-1 left-[15px] w-0.5 rounded-full ${s.status === 'approved' ? 'bg-green-500' : 'bg-slate-200'}`} />}
              <span aria-hidden="true" className={`relative z-10 flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${tone}`}>
                {Icon ? <Icon className="size-4" strokeWidth={2.5} /> : s.step_number}
              </span>
              <div className="min-w-0 flex-1 pt-0.5">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="text-sm font-semibold text-slate-900">Step {s.step_number}{lastStep > 1 ? <span className="font-normal text-slate-500"> of {lastStep}</span> : null}</span>
                  <StatusBadge status={s.status} />
                  {current && <span className="text-xs font-medium text-brand-700 dark:text-brand-300">Waiting for decision</span>}
                </div>
                <p className="mt-1 flex items-center gap-2 text-sm text-slate-700">
                  {s.approver_name && <Avatar name={s.approver_name} size="sm" />}
                  <span className="min-w-0">{s.approver_name ? `Assigned to ${s.approver_name}` : s.approver_roles.map(humanize).join(' or ')}</span>
                </p>
                {s.decided_by_name && (
                  <div className="mt-2 rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm">
                    <p className="text-slate-600">
                      {humanize(s.status)} by <span className="font-medium text-slate-900">{s.decided_by_name}</span> ({humanize(s.decided_role ?? '')}) · {formatDate(s.decided_at)}
                    </p>
                    {s.decision_comment && <p className="mt-1 text-slate-800 italic">“{s.decision_comment}”</p>}
                  </div>
                )}
                {pending && s.status === 'pending' && canReassign && (
                  <div className="mt-2">
                    <StepReassign
                      requestId={requestId}
                      stepId={s.id}
                      stepNumber={s.step_number}
                      disabled={reassign.isPending}
                      onReassign={(userId) => {
                        if (comment.trim().length < 3) {
                          setHint('Enter a reason in the comment box (at least 3 characters) before reassigning.')
                          return
                        }
                        reassign.mutate({ stepId: s.id, userId })
                      }}
                    />
                  </div>
                )}
              </div>
            </li>
          )
        })}
      </ol>
      {pending && (
        <div className="mt-4 space-y-3 border-t border-slate-100 pt-4">
          {!a.can_decide && a.reason && (
            <p className="flex gap-2 rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-600">
              <Lock className="mt-0.5 size-4 shrink-0 text-slate-400" aria-hidden="true" />
              <span>You cannot decide: {a.reason}.</span>
            </p>
          )}
          {a.can_decide && <p className="text-sm font-semibold text-brand-700 dark:text-brand-300">Your decision is needed</p>}
          {(a.can_decide || canReassign) && (
            <label className="block text-sm">
              <span className="font-medium text-slate-700">Comment (required to reject or reassign)</span>
              <textarea rows={2} className={`${inputCls} resize-y`} value={comment} onChange={(e) => setComment(e.target.value)} />
            </label>
          )}
          {hint && <p role="alert" className="text-sm text-red-700">{hint}</p>}
          {a.can_decide && (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                icon={Check}
                className="flex-1 sm:flex-none"
                disabled={decide.isPending}
                onClick={async () => {
                  const ok = await confirm({
                    title: `Approve ${a.entity_label}?`,
                    body: <>You are approving <strong>{formatMoney(a.amount)}</strong> under policy “{a.policy.name ?? a.policy.policy_key}” (version {a.policy.version}). Your decision is recorded in the audit trail.</>,
                    confirmLabel: `Approve ${formatMoney(a.amount)}`,
                  })
                  if (ok) decide.mutate('approve')
                }}
              >
                Approve
              </Button>
              <Button
                variant="secondary"
                icon={X}
                className="flex-1 sm:flex-none"
                disabled={decide.isPending || comment.trim().length < 3}
                onClick={async () => {
                  const ok = await confirm({
                    title: `Reject ${a.entity_label}?`,
                    body: <>Rejecting stops this approval. Reason recorded: “{comment.trim()}”.</>,
                    confirmLabel: 'Reject',
                    destructive: true,
                  })
                  if (ok) decide.mutate('reject')
                }}
              >
                Reject
              </Button>
              {comment.trim().length < 3 && <span className="w-full text-xs text-slate-500">Enter a comment to enable Reject.</span>}
            </div>
          )}
        </div>
      )}
      {pending && canReassign && (
        <div className="mt-3">
          <Button
            variant="ghost"
            size="sm"
            icon={Route}
            disabled={reroute.isPending}
            onClick={async () => {
              if (comment.trim().length < 3) {
                setHint('Enter a reason in the comment box (at least 3 characters) before re-routing.')
                return
              }
              const ok = await confirm({
                title: 'Re-route this approval?',
                body: `The pending request is cancelled and a new one is started with the current approval policy (for example after fixing a policy). Reason: “${comment.trim()}”.`,
                confirmLabel: 'Re-route approval',
              })
              if (ok) reroute.mutate()
            }}
          >
            Re-route (after fixing the policy)
          </Button>
        </div>
      )}
      {(decide.isError || reassign.isError || reroute.isError) && <div className="mt-3"><ErrorState error={decide.error ?? reassign.error ?? reroute.error} /></div>}
    </Card>
  )
}

/** Pick a new approver from the server's list of valid targets, then confirm with a button (APR-08). */
function StepReassign({ requestId, stepId, stepNumber, disabled, onReassign }: { requestId: string; stepId: string; stepNumber: number; disabled: boolean; onReassign: (userId: string) => void }) {
  const [open, setOpen] = useState(false)
  const [target, setTarget] = useState('')
  const targets = useQuery({
    queryKey: ['approvals', 'reassign-targets', requestId, stepId],
    queryFn: () => api.get<{ id: string; full_name: string }[]>(`/approvals/${requestId}/steps/${stepId}/reassign-targets`),
    enabled: open,
  })
  if (!open) {
    return <Button variant="ghost" size="sm" icon={UserRoundCog} onClick={() => setOpen(true)}>Reassign step {stepNumber}…</Button>
  }
  return (
    <span className="flex flex-wrap items-center gap-2">
      <select aria-label={`Reassign step ${stepNumber}`} className="min-h-11 min-w-0 rounded-lg border border-slate-300 bg-surface px-2 py-1 text-sm md:min-h-8" value={target} onChange={(e) => setTarget(e.target.value)}>
        <option value="">{targets.isPending ? 'Loading…' : targets.data?.length === 0 ? 'Nobody else can take this step' : 'Choose a person…'}</option>
        {targets.data?.map((t) => <option key={t.id} value={t.id}>{t.full_name}</option>)}
      </select>
      <Button size="sm" disabled={!target || disabled} onClick={() => onReassign(target)}>Reassign</Button>
      <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>Cancel</Button>
      {targets.isError && <ErrorState error={targets.error} />}
    </span>
  )
}
