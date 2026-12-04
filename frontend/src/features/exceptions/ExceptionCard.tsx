import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { Button, ErrorState, StatusBadge } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api } from '../../lib/api/client'
import { ROLE_LABELS, type Role, type WorkException } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize, prettyText } from '../../lib/formatting/format'

const RESOLUTION_LABELS: Record<string, string> = {
  variance_accepted: 'Accept variance (finance)',
  not_a_duplicate: 'Not a duplicate (finance)',
  non_po_confirmed: 'Approve as non-PO invoice (finance)',
  duplicate_confirmed: 'Confirm duplicate (rejects this invoice)',
  resolved_externally: 'Resolved externally (then re-run matching)',
}

const SEVERITY_TONE: Record<string, string> = {
  critical: 'border-red-400',
  high: 'border-red-300',
  medium: 'border-amber-300',
  low: 'border-slate-300',
  info: 'border-slate-200',
}

/** One exception with its evidence and the resolutions this user may apply. */
export function ExceptionCard({ exc, showEntity = false, note }: { exc: WorkException; showEntity?: boolean; note?: string }) {
  const qc = useQueryClient()
  const canResolve = usePermission('exceptions:resolve')
  const confirm = useConfirm()
  const toast = useToast()
  // A financial resolution is never pre-selected: the user must choose one (UI-18).
  const [code, setCode] = useState('')
  const [notes, setNotes] = useState('')
  const open = ['open', 'assigned', 'waiting_external'].includes(exc.status)
  const refresh = () => qc.invalidateQueries({ predicate: (q) => ['invoices', 'exceptions'].includes(String(q.queryKey[0])) })
  const resolve = useMutation({
    mutationFn: () => api.post(`/exceptions/${exc.id}/resolve`, { resolution_code: code, notes }),
    onSuccess: () => {
      toast(`Exception resolved: ${RESOLUTION_LABELS[code] ?? humanize(code)}.`)
      return refresh()
    },
  })
  const waiting = useMutation({
    mutationFn: () => api.post(`/exceptions/${exc.id}/waiting`, { note: notes }),
    onSuccess: () => {
      toast('Exception marked as waiting on supplier/site.')
      return refresh()
    },
  })

  return (
    <article className={`min-w-0 rounded-lg border-l-4 border border-slate-200 bg-white p-4 ${SEVERITY_TONE[exc.severity] ?? ''}`} aria-label={exc.title}>
      <header className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold break-words">{prettyText(exc.title)}</h3>
        <StatusBadge status={exc.status} />
        <span className="rounded bg-slate-100 px-2 py-0.5 text-xs">Severity: {exc.severity}</span>
        {exc.overdue && <span className="rounded bg-red-100 px-2 py-0.5 text-xs text-red-900">Overdue</span>}
        {exc.amount_at_risk && <span className="text-sm text-slate-700">At risk {formatMoney(exc.amount_at_risk)}</span>}
      </header>
      {showEntity && exc.entity_type === 'invoice' && (
        <p className="mt-1 text-sm">
          <Link to={`/invoices/${exc.entity_id}`} className="text-blue-800 underline">{exc.entity_label ?? 'Invoice'}</Link>
          {exc.vendor_name && <span className="text-slate-600"> · {exc.vendor_name}</span>}
        </p>
      )}
      {note && <p className="mt-2 rounded bg-amber-50 px-2 py-1 text-xs text-amber-900">{note}</p>}
      <p className="mt-2 text-sm break-words">{prettyText(exc.description)}</p>
      {exc.recommended_action && open && <p className="mt-1 text-sm text-slate-700"><strong>Next step:</strong> {prettyText(exc.recommended_action)}</p>}
      <p className="mt-1 text-xs text-slate-500">
        Raised {formatDate(exc.created_at)} by the matching rules{exc.due_at && open ? ` · due ${formatDate(exc.due_at)}` : ''}
        {exc.assigned_to_name ? ` · assigned to ${exc.assigned_to_name}` : ''}
      </p>
      {!open && (
        <p className="mt-2 text-sm text-slate-700">
          {humanize(exc.resolution_code ?? exc.status)}{exc.resolution_notes ? `: ${exc.resolution_notes}` : ''}
          {exc.resolved_at ? ` (${formatDate(exc.resolved_at)})` : ''}
        </p>
      )}
      {open && canResolve && (
        <div className="mt-3 flex flex-wrap items-end gap-2">
          {exc.allowed_resolutions.length > 0 && (
            <label className="w-full text-sm sm:w-auto">
              <span className="block text-slate-700">Resolution</span>
              <select className="mt-1 min-h-11 w-full min-w-0 rounded border border-slate-300 px-2 py-1.5 sm:w-auto md:min-h-0" value={code} onChange={(e) => setCode(e.target.value)}>
                <option value="">Choose a resolution…</option>
                {exc.allowed_resolutions.map((c) => <option key={c} value={c}>{RESOLUTION_LABELS[c] ?? humanize(c)}</option>)}
              </select>
            </label>
          )}
          <label className="w-full text-sm sm:w-auto">
            <span className="block text-slate-700">Notes (required, at least 3 characters)</span>
            <input className="mt-1 min-h-11 w-full rounded border border-slate-300 px-2 py-1.5 sm:w-72 md:min-h-0" value={notes} onChange={(e) => setNotes(e.target.value)} aria-describedby={`exc-hint-${exc.id}`} />
          </label>
          {exc.allowed_resolutions.length > 0 && (
            <Button
              disabled={!code || notes.trim().length < 3 || resolve.isPending}
              onClick={async () => {
                const label = RESOLUTION_LABELS[code] ?? humanize(code)
                const ok = await confirm({
                  title: `${label}?`,
                  body: <>Exception “{prettyText(exc.title)}”{exc.entity_label ? <> on {exc.entity_label}</> : null}{exc.amount_at_risk ? <> ({formatMoney(exc.amount_at_risk)} at risk)</> : null}. Your notes are recorded in the audit trail.</>,
                  confirmLabel: label.replace(/ \(.*\)$/, ''),
                  destructive: code === 'duplicate_confirmed',
                })
                if (ok) resolve.mutate()
              }}
            >
              Resolve
            </Button>
          )}
          {exc.status !== 'waiting_external' && (
            <Button variant="secondary" disabled={notes.trim().length < 3 || waiting.isPending} onClick={() => waiting.mutate()}>
              Mark waiting on supplier/site
            </Button>
          )}
        </div>
      )}
      {open && canResolve && (!code || notes.trim().length < 3) && (
        <p id={`exc-hint-${exc.id}`} className="mt-1 text-xs text-slate-500">
          {exc.allowed_resolutions.length > 0 ? 'Choose a resolution and write a note (at least 3 characters) to enable Resolve.' : 'Write a note (at least 3 characters) to mark it waiting.'}
        </p>
      )}
      {(resolve.isError || waiting.isError) && <ErrorState error={resolve.error ?? waiting.error} />}
      {open && canResolve && <AssignControl exc={exc} onDone={refresh} />}
      {canResolve && (exc.supplier_contact_allowed ?? Boolean(exc.vendor_id)) && <SupplierMessageControl exc={exc} open={open} onDone={refresh} />}
    </article>
  )
}

function AssignControl({ exc, onDone }: { exc: WorkException; onDone: () => void }) {
  const people = useQuery({ queryKey: ['exceptions', 'assignees'], queryFn: () => api.get<{ user_id: string; full_name: string; role: string }[]>('/exceptions/assignees'), staleTime: 60_000 })
  const assign = useMutation({
    mutationFn: (userId: string | null) => api.post(`/exceptions/${exc.id}/assign`, { user_id: userId }),
    onSuccess: onDone,
  })
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
      <label className="flex w-full min-w-0 flex-wrap items-center gap-2 sm:w-auto">
        <span className="text-slate-700">Assign to</span>
        <select
          aria-label={`Assign ${exc.title}`}
          className="min-h-11 w-full min-w-0 rounded border border-slate-300 px-2 py-1 sm:w-auto md:min-h-0"
          value={exc.assigned_to_user_id ?? ''}
          disabled={assign.isPending}
          onChange={(e) => assign.mutate(e.target.value || null)}
        >
          <option value="">Unassigned</option>
          {people.data?.map((p) => <option key={p.user_id} value={p.user_id}>{p.full_name} ({ROLE_LABELS[p.role as Role] ?? humanize(p.role)})</option>)}
        </select>
      </label>
      {assign.isError && <ErrorState error={assign.error} />}
    </div>
  )
}

interface Draft { recipient: string | null; subject: string; body: string; note: string }
interface Comm { id: string; recipient: string; subject: string; status: string; provider: string; sent_at: string | null; created_at: string }

function SupplierMessageControl({ exc, open, onDone }: { exc: WorkException; open: boolean; onDone: () => void }) {
  const toast = useToast()
  const qc = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [msg, setMsg] = useState({ recipient: '', subject: '', body: '' })
  const history = useQuery({ queryKey: ['exceptions', 'comms', exc.id], queryFn: () => api.get<Comm[]>(`/exceptions/${exc.id}/communications`) })
  const draft = useMutation({
    mutationFn: () => api.get<Draft>(`/exceptions/${exc.id}/supplier-message`),
    onSuccess: (d) => {
      setMsg({ recipient: d.recipient ?? '', subject: d.subject, body: d.body })
      setEditing(true)
    },
  })
  const send = useMutation({
    mutationFn: () => api.post(`/exceptions/${exc.id}/contact-supplier`, msg),
    onSuccess: () => {
      setEditing(false)
      void qc.invalidateQueries({ queryKey: ['exceptions', 'comms', exc.id] })
      toast(`Message to ${msg.recipient} queued. The exception now waits on the supplier.`, 'success')
      onDone()
    },
  })
  return (
    <div className="mt-2 text-sm">
      {history.data && history.data.length > 0 && (
        <ul className="mb-2 space-y-0.5 text-xs text-slate-600" aria-label="Messages to supplier">
          {history.data.map((c) => <li key={c.id}>{formatDate(c.created_at)} · to {c.recipient} · “{c.subject}” · {humanize(c.status)}{c.provider === 'mock' ? ' (mock email: recorded, not delivered)' : ''}</li>)}
        </ul>
      )}
      {open && !editing && <Button variant="secondary" disabled={draft.isPending} onClick={() => draft.mutate()}>Request clarification from supplier</Button>}
      {editing && (
        <div className="space-y-2 rounded border border-slate-200 p-3">
          <p className="text-xs text-slate-500">Drafted from a template (no AI). Review and edit before sending. The exception is then marked “waiting on supplier” and still blocks approval until it is resolved.</p>
          <label className="block"><span className="block text-slate-700">To</span><input type="email" className="mt-1 w-full rounded border border-slate-300 px-2 py-1" value={msg.recipient} onChange={(e) => setMsg({ ...msg, recipient: e.target.value })} /></label>
          <label className="block"><span className="block text-slate-700">Subject</span><input className="mt-1 w-full rounded border border-slate-300 px-2 py-1" value={msg.subject} onChange={(e) => setMsg({ ...msg, subject: e.target.value })} /></label>
          <label className="block"><span className="block text-slate-700">Message</span><textarea rows={8} className="mt-1 w-full rounded border border-slate-300 px-2 py-1 font-mono text-xs" value={msg.body} onChange={(e) => setMsg({ ...msg, body: e.target.value })} /></label>
          <div className="flex gap-2">
            <Button disabled={send.isPending || !msg.recipient.includes('@')} onClick={() => send.mutate()}>Send to supplier</Button>
            <Button variant="secondary" onClick={() => setEditing(false)}>Cancel</Button>
          </div>
        </div>
      )}
      {(draft.isError || send.isError) && <ErrorState error={draft.error ?? send.error} />}
    </div>
  )
}
