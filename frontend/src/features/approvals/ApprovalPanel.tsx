import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { Button, Card, ErrorState, Loading, StatusBadge } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { ApprovalView, Member, Page } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize } from '../../lib/formatting/format'

/** Approval request for a PO or invoice: steps, decisions, and the actions this user may take. */
export function ApprovalPanel({ requestId, onChanged }: { requestId: string; onChanged: () => void }) {
  const qc = useQueryClient()
  const canReassign = usePermission('approvals:reassign')
  const canListMembers = usePermission('members:read')
  const [comment, setComment] = useState('')
  const key = ['approvals', 'detail', requestId]
  const q = useQuery({ queryKey: key, queryFn: () => api.get<ApprovalView>(`/approvals/${requestId}`) })
  const members = useQuery({
    queryKey: ['members', 'options'],
    queryFn: () => api.get<Page<Member>>('/organizations/current/members?limit=200'),
    enabled: canReassign && canListMembers,
  })
  const after = (a: ApprovalView) => {
    qc.setQueryData(key, a)
    setComment('')
    void qc.invalidateQueries({ queryKey: ['approvals', 'list'] })
    onChanged()
  }
  const decide = useMutation({
    mutationFn: (decision: 'approve' | 'reject') => api.post<ApprovalView>(`/approvals/${requestId}/decision`, { decision, comment: comment.trim() || null }),
    onSuccess: after,
  })
  const reassign = useMutation({
    mutationFn: ({ stepId, userId }: { stepId: string; userId: string }) =>
      api.post<ApprovalView>(`/approvals/${requestId}/steps/${stepId}/reassign`, { user_id: userId, reason: comment.trim() }),
    onSuccess: after,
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
            {pending && s.status === 'pending' && canReassign && members.data && (
              <select
                aria-label={`Reassign step ${s.step_number}`}
                className="rounded border border-slate-300 px-1 py-0.5 text-xs"
                defaultValue=""
                onChange={(e) => {
                  if (!e.target.value) return
                  if (comment.trim().length < 3) {
                    window.alert('Enter a reason in the comment box first.')
                    e.target.value = ''
                    return
                  }
                  reassign.mutate({ stepId: s.id, userId: e.target.value })
                }}
              >
                <option value="">Reassign to…</option>
                {members.data.items.filter((m) => s.approver_roles.includes(m.role) && m.status === 'active').map((m) => (
                  <option key={m.user_id} value={m.user_id}>{m.full_name}</option>
                ))}
              </select>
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
              <input className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5" value={comment} onChange={(e) => setComment(e.target.value)} />
            </label>
          )}
          {a.can_decide && (
            <div className="flex gap-2">
              <Button disabled={decide.isPending} onClick={() => window.confirm(`Approve ${a.entity_label} for ${formatMoney(a.amount)}?`) && decide.mutate('approve')}>Approve</Button>
              <Button variant="secondary" disabled={decide.isPending || comment.trim().length < 3} onClick={() => window.confirm(`Reject ${a.entity_label}?`) && decide.mutate('reject')}>Reject</Button>
            </div>
          )}
        </div>
      )}
      {(decide.isError || reassign.isError) && <ErrorState error={decide.error ?? reassign.error} />}
    </Card>
  )
}
