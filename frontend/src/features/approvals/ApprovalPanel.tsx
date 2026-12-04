import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { Button, Card, ErrorState, Loading, StatusBadge } from '../../components/ui'
import { ApiError, api } from '../../lib/api/client'
import type { ApprovalView } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize } from '../../lib/formatting/format'

/** Approval request for a PO or invoice: steps, decisions, and the actions this user may take. */
export function ApprovalPanel({ requestId, onChanged }: { requestId: string; onChanged: () => void }) {
  const qc = useQueryClient()
  const canReassign = usePermission('approvals:reassign')
  const [comment, setComment] = useState('')
  const [hint, setHint] = useState<string | null>(null)
  const confirm = useConfirm()
  const toast = useToast()
  const key = ['approvals', 'detail', requestId]
  const q = useQuery({ queryKey: key, queryFn: () => api.get<ApprovalView>(`/approvals/${requestId}`) })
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

  if (q.isPending) return <Loading label="Loading approval…" />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const a = q.data
  const pending = a.status === 'pending'

  return (
    <Card title="Approval">
      <p className="text-sm text-slate-700">
        <StatusBadge status={a.status} /> Policy <strong>{a.policy.name ?? a.policy.policy_key}</strong> (version {a.policy.version}) for {formatMoney(a.amount)}
        {a.due_at && pending ? ` · current step due ${formatDate(a.due_at)}` : ''}
      </p>
      {a.outcome_reason && !pending && <p className="mt-1 text-sm">Outcome: {a.outcome_reason}</p>}
      <ol className="mt-3 space-y-1 text-sm">
        {a.steps.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center gap-2" data-testid="approval-step">
            <span className="font-medium">Step {s.step_number}</span>
            <StatusBadge status={s.status} />
            <span>{s.approver_name ? `Assigned to ${s.approver_name}` : s.approver_roles.map(humanize).join(' or ')}</span>
            {s.decided_by_name && <span className="text-slate-600">— {humanize(s.status)} by {s.decided_by_name} ({humanize(s.decided_role ?? '')}) {formatDate(s.decided_at)}{s.decision_comment ? `: “${s.decision_comment}”` : ''}</span>}
            {pending && s.status === 'pending' && canReassign && (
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
            )}
          </li>
        ))}
      </ol>
      {pending && (
        <div className="mt-3 space-y-2">
          {!a.can_decide && a.reason && <p className="text-sm text-slate-600">You cannot decide: {a.reason}.</p>}
          {(a.can_decide || canReassign) && (
            <label className="block text-sm">
              <span className="text-slate-700">Comment (required to reject or reassign)</span>
              <input className="mt-1 min-h-11 w-full rounded border border-slate-300 px-2 py-1.5 md:min-h-0" value={comment} onChange={(e) => setComment(e.target.value)} />
            </label>
          )}
          {hint && <p role="alert" className="text-sm text-red-700">{hint}</p>}
          {a.can_decide && (
            <div className="flex flex-wrap items-center gap-2">
              <Button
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
              {comment.trim().length < 3 && <span className="text-xs text-slate-500">Enter a comment to enable Reject.</span>}
            </div>
          )}
        </div>
      )}
      {pending && canReassign && (
        <div className="mt-2">
          <Button
            variant="secondary"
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
      {(decide.isError || reassign.isError || reroute.isError) && <ErrorState error={decide.error ?? reassign.error ?? reroute.error} />}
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
    return <Button variant="secondary" onClick={() => setOpen(true)}>Reassign step {stepNumber}…</Button>
  }
  return (
    <span className="flex flex-wrap items-center gap-2">
      <select aria-label={`Reassign step ${stepNumber}`} className="min-h-11 rounded border border-slate-300 px-1 py-0.5 text-sm md:min-h-0" value={target} onChange={(e) => setTarget(e.target.value)}>
        <option value="">{targets.isPending ? 'Loading…' : targets.data?.length === 0 ? 'Nobody else can take this step' : 'Choose a person…'}</option>
        {targets.data?.map((t) => <option key={t.id} value={t.id}>{t.full_name}</option>)}
      </select>
      <Button disabled={!target || disabled} onClick={() => onReassign(target)}>Reassign</Button>
      <Button variant="secondary" onClick={() => setOpen(false)}>Cancel</Button>
      {targets.isError && <ErrorState error={targets.error} />}
    </span>
  )
}
