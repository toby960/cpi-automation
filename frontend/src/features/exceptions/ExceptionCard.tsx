import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertOctagon, AlertTriangle, Check, CheckCircle2, ChevronDown, ChevronUp, Clock, Hourglass, Info, Lightbulb, Lock, type LucideIcon, Mail, ReceiptText, Send, Sparkles, X } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'

import { Button, ErrorState, StatusBadge } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api } from '../../lib/api/client'
import { ROLE_LABELS, type Role, type WorkException } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatDate, formatMoney, humanize, prettyText } from '../../lib/formatting/format'
import { ExceptionAiSummary } from '../ai/AiPanels'
import { usePolishedMessage } from '../ai/aiApi'
import { Avatar, inputCls } from '../invoices/kit'
import { relativeDay } from '../invoices/kitUtils'

const RESOLUTION_LABELS: Record<string, string> = {
  variance_accepted: 'Accept variance (finance)',
  not_a_duplicate: 'Not a duplicate (finance)',
  non_po_confirmed: 'Approve as non-PO invoice (finance)',
  duplicate_confirmed: 'Confirm duplicate (rejects this invoice)',
  resolved_externally: 'Resolved externally (then re-run matching)',
  anomaly_reviewed: 'Reviewed: no action needed',
}

const SEVERITY: Record<string, { bar: string; tile: string; pill: string; Icon: LucideIcon; label: string }> = {
  critical: { bar: 'bg-red-600', tile: 'bg-red-100 text-red-700', pill: 'bg-red-50 text-red-800 ring-red-600/25', Icon: AlertOctagon, label: 'Critical' },
  high: { bar: 'bg-red-500', tile: 'bg-red-50 text-red-700', pill: 'bg-red-50 text-red-800 ring-red-600/20', Icon: AlertOctagon, label: 'High' },
  medium: { bar: 'bg-amber-500', tile: 'bg-amber-50 text-amber-700', pill: 'bg-amber-50 text-amber-800 ring-amber-600/25', Icon: AlertTriangle, label: 'Medium' },
  low: { bar: 'bg-slate-400', tile: 'bg-slate-100 text-slate-600', pill: 'bg-slate-100 text-slate-700 ring-slate-500/20', Icon: Info, label: 'Low' },
  info: { bar: 'bg-slate-300', tile: 'bg-slate-100 text-slate-600', pill: 'bg-slate-100 text-slate-700 ring-slate-500/20', Icon: Info, label: 'Info' },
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
  // In the queue the work area starts folded so the list stays scannable; on the invoice it is open.
  const [expanded, setExpanded] = useState(!showEntity)
  const open = ['open', 'assigned', 'waiting_external'].includes(exc.status)
  const sev = SEVERITY[exc.severity] ?? SEVERITY.info!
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
  const age = relativeDay(exc.created_at)

  return (
    <article
      className={`relative min-w-0 overflow-hidden rounded-xl border bg-surface shadow-card transition-shadow hover:shadow-raised animate-fade-in ${open ? 'border-slate-200' : 'border-slate-200 opacity-90'}`}
      aria-label={exc.title}
    >
      <span aria-hidden="true" className={`absolute inset-y-0 left-0 w-1 ${open ? sev.bar : 'bg-slate-300'}`} />
      <div className="p-4 pl-5 sm:p-5 sm:pl-6">
        <header className="flex flex-wrap items-start gap-3">
          <span className={`flex size-9 shrink-0 items-center justify-center rounded-lg ${open ? sev.tile : 'bg-green-50 text-green-700'}`}>
            {open ? <sev.Icon className="size-[18px]" aria-hidden="true" /> : <CheckCircle2 className="size-[18px]" aria-hidden="true" />}
          </span>
          <div className="min-w-0 flex-1 basis-56">
            <h3 className="font-semibold break-words text-slate-900">{prettyText(exc.title)}</h3>
            <div className="mt-1 flex flex-wrap items-center gap-1.5">
              <StatusBadge status={exc.status} />
              <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${sev.pill}`}>Severity: {exc.severity}</span>
              {exc.overdue && <span className="inline-flex items-center gap-1 rounded-full bg-red-600 px-2 py-0.5 text-xs font-semibold text-white dark:bg-red-500"><Clock className="size-3" aria-hidden="true" />Overdue</span>}
              {exc.blocking && open && <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700"><Lock className="size-3" aria-hidden="true" />Blocks approval</span>}
            </div>
            {showEntity && exc.entity_type === 'invoice' && (
              <p className="mt-2 flex flex-wrap items-center gap-x-1.5 text-sm">
                <ReceiptText className="size-4 text-slate-400" aria-hidden="true" />
                <Link to={`/invoices/${exc.entity_id}`} className="font-medium text-brand-700 hover:underline dark:text-brand-300">{exc.entity_label ?? 'Invoice'}</Link>
                {exc.vendor_name && <span className="text-slate-600"> · {exc.vendor_name}</span>}
              </p>
            )}
          </div>
          {exc.amount_at_risk && (
            <div className="ml-auto text-right">
              <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">At risk</p>
              <p className={`text-lg font-semibold tabular-nums ${open ? 'text-slate-900' : 'text-slate-500 line-through decoration-slate-400'}`}>{formatMoney(exc.amount_at_risk)}</p>
            </div>
          )}
        </header>

        {note && <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900 ring-1 ring-amber-200">{note}</p>}
        <p className="mt-3 text-sm break-words text-slate-700">{prettyText(exc.description)}</p>
        {exc.recommended_action && open && (
          <p className="mt-3 flex gap-2 rounded-lg bg-brand-50 px-3 py-2 text-sm text-brand-900 dark:bg-brand-950 dark:text-brand-100">
            <Lightbulb className="mt-0.5 size-4 shrink-0 text-brand-600 dark:text-brand-300" aria-hidden="true" />
            <span><strong>Next step:</strong> {prettyText(exc.recommended_action)}</span>
          </p>
        )}
        {open && <ExceptionAiSummary exc={exc} />}
        <p className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500">
          {exc.assigned_to_name ? <Avatar name={exc.assigned_to_name} size="sm" /> : null}
          <span>
            Raised {formatDate(exc.created_at)}{age && age !== 'today' ? ` (${age})` : ''} by {exc.exception_type.startsWith('anomaly_') ? 'the spend statistics (advisory)' : 'the matching rules'}{exc.due_at && open ? ` · due ${formatDate(exc.due_at)}` : ''}
            {exc.assigned_to_name ? ` · assigned to ${exc.assigned_to_name}` : open ? ' · unassigned' : ''}
          </span>
        </p>
        {!open && (
          <p className="mt-3 flex items-start gap-2 rounded-lg bg-green-50 px-3 py-2 text-sm text-green-900">
            <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-green-600" aria-hidden="true" />
            <span>
              {humanize(exc.resolution_code ?? exc.status)}{exc.resolution_notes ? `: ${exc.resolution_notes}` : ''}
              {exc.resolved_at ? ` (${formatDate(exc.resolved_at)})` : ''}
            </span>
          </p>
        )}
      </div>

      {open && canResolve && !expanded && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/70 px-5 py-2.5 sm:px-6">
          <span className="flex items-center gap-2 text-xs text-slate-600">
            {exc.assigned_to_name ? <><Avatar name={exc.assigned_to_name} size="sm" />{exc.assigned_to_name}</> : 'Nobody assigned yet'}
          </span>
          <Button variant="secondary" size="sm" icon={ChevronDown} aria-expanded={false} onClick={() => setExpanded(true)}>
            Work on this exception
          </Button>
        </div>
      )}
      {open && canResolve && expanded && (
        <div className="border-t border-slate-100 bg-slate-50/70 p-4 pl-5 sm:px-6">
          <div className="mb-2 flex items-center justify-between gap-2">
            <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">Resolve</p>
            {showEntity && (
              <Button variant="ghost" size="sm" icon={ChevronUp} aria-expanded onClick={() => setExpanded(false)}>Fold</Button>
            )}
          </div>
          <div className="grid gap-3 sm:grid-cols-[minmax(0,14rem)_minmax(0,1fr)] lg:flex lg:flex-wrap lg:items-end">
            {exc.allowed_resolutions.length > 0 && (
              <label className="min-w-0 text-sm lg:w-64">
                <span className="block font-medium text-slate-700">Resolution</span>
                <select className={inputCls} value={code} onChange={(e) => setCode(e.target.value)}>
                  <option value="">Choose a resolution…</option>
                  {exc.allowed_resolutions.map((c) => <option key={c} value={c}>{RESOLUTION_LABELS[c] ?? humanize(c)}</option>)}
                </select>
              </label>
            )}
            <label className={`min-w-0 text-sm lg:min-w-64 lg:flex-1 ${exc.allowed_resolutions.length > 0 ? '' : 'sm:col-span-2'}`}>
              <span className="block font-medium text-slate-700">Notes (required, at least 3 characters)</span>
              <input className={inputCls} value={notes} onChange={(e) => setNotes(e.target.value)} aria-describedby={`exc-hint-${exc.id}`} />
            </label>
            <div className="flex flex-wrap gap-2 sm:col-span-2 lg:col-span-1">
              {exc.allowed_resolutions.length > 0 && (
                <Button
                  icon={Check}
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
                <Button variant="secondary" icon={Hourglass} disabled={notes.trim().length < 3 || waiting.isPending} onClick={() => waiting.mutate()}>
                  Mark waiting on supplier/site
                </Button>
              )}
            </div>
          </div>
          {(!code || notes.trim().length < 3) && (
            <p id={`exc-hint-${exc.id}`} className="mt-2 text-xs text-slate-500">
              {exc.allowed_resolutions.length > 0 ? 'Choose a resolution and write a note (at least 3 characters) to enable Resolve.' : 'Write a note (at least 3 characters) to mark it waiting.'}
            </p>
          )}
          {(resolve.isError || waiting.isError) && <div className="mt-2"><ErrorState error={resolve.error ?? waiting.error} /></div>}
          <div className="mt-3 flex flex-wrap items-start gap-x-4 gap-y-3 border-t border-slate-200/70 pt-3">
            <AssignControl exc={exc} onDone={refresh} />
            {(exc.supplier_contact_allowed ?? Boolean(exc.vendor_id)) && <SupplierMessageControl exc={exc} open={open} onDone={refresh} />}
          </div>
        </div>
      )}
      {!(open && canResolve) && canResolve && (exc.supplier_contact_allowed ?? Boolean(exc.vendor_id)) && (
        <div className="border-t border-slate-100 px-5 py-3 sm:px-6">
          <SupplierMessageControl exc={exc} open={open} onDone={refresh} />
        </div>
      )}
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
    <div className="min-w-0 text-sm">
      <label className="flex min-w-0 flex-wrap items-center gap-2">
        <span className="font-medium text-slate-700">Assign to</span>
        <span className="flex min-w-0 items-center gap-2">
          {exc.assigned_to_name && <Avatar name={exc.assigned_to_name} size="sm" />}
          <select
            aria-label={`Assign ${exc.title}`}
            className="min-h-11 w-full min-w-0 rounded-lg border border-slate-300 bg-surface px-2 py-1 text-sm sm:w-auto md:min-h-8"
            value={exc.assigned_to_user_id ?? ''}
            disabled={assign.isPending}
            onChange={(e) => assign.mutate(e.target.value || null)}
          >
            <option value="">Unassigned</option>
            {people.data?.map((p) => <option key={p.user_id} value={p.user_id}>{p.full_name} ({ROLE_LABELS[p.role as Role] ?? humanize(p.role)})</option>)}
          </select>
        </span>
      </label>
      {assign.isError && <div className="mt-2"><ErrorState error={assign.error} /></div>}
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
  const [polished, setPolished] = useState<string | null>(null)
  const { on: polishOn, polish } = usePolishedMessage(exc.id)
  const history = useQuery({ queryKey: ['exceptions', 'comms', exc.id], queryFn: () => api.get<Comm[]>(`/exceptions/${exc.id}/communications`) })
  const draft = useMutation({
    mutationFn: () => api.get<Draft>(`/exceptions/${exc.id}/supplier-message`),
    onSuccess: (d) => {
      setMsg({ recipient: d.recipient ?? '', subject: d.subject, body: d.body })
      setPolished(null)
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
  const row = 'flex min-w-0 items-center gap-3 border-b border-slate-200 px-4'
  const bare = 'min-h-11 w-full min-w-0 border-0 bg-transparent py-2 text-sm text-slate-900 focus-visible:outline-offset-0 md:min-h-10'
  return (
    <div className={`min-w-0 text-sm ${editing ? 'basis-full' : ''}`}>
      {history.data && history.data.length > 0 && (
        <ul className="mb-3 space-y-1.5" aria-label="Messages to supplier">
          {history.data.map((c) => (
            <li key={c.id} className="flex min-w-0 items-start gap-2 rounded-lg bg-surface px-3 py-2 text-xs text-slate-600 ring-1 ring-slate-200">
              <Mail className="mt-0.5 size-3.5 shrink-0 text-slate-400" aria-hidden="true" />
              <span className="min-w-0 break-words">
                <span className="font-medium text-slate-800">“{c.subject}”</span> · to {c.recipient} · {formatDate(c.created_at)} · {humanize(c.status)}
                {c.provider === 'mock' ? ' (mock email: recorded, not delivered)' : ''}
              </span>
            </li>
          ))}
        </ul>
      )}
      {open && !editing && (
        <Button variant="secondary" icon={Mail} loading={draft.isPending} onClick={() => draft.mutate()}>Request clarification from supplier</Button>
      )}
      {editing && (
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-raised animate-slide-up">
          <div className="flex items-center justify-between gap-2 bg-ink-900 px-4 py-2.5 text-white">
            <span className="flex items-center gap-2 text-sm font-medium"><Mail className="size-4 text-accent-400" aria-hidden="true" />New message to supplier</span>
            <span className="rounded-full bg-white/10 px-2 py-0.5 text-[11px] font-medium text-white/80">{polished ?? 'Template draft · no AI'}</span>
          </div>
          <label className={row}>
            <span className="w-14 shrink-0 text-slate-500">To</span>
            <input type="email" className={bare} value={msg.recipient} onChange={(e) => setMsg({ ...msg, recipient: e.target.value })} />
          </label>
          <label className={row}>
            <span className="w-14 shrink-0 text-slate-500">Subject</span>
            <input className={`${bare} font-medium`} value={msg.subject} onChange={(e) => setMsg({ ...msg, subject: e.target.value })} />
          </label>
          <label className="block">
            <span className="sr-only">Message</span>
            <textarea rows={9} className="block w-full resize-y border-0 bg-transparent px-4 py-3 text-sm leading-relaxed text-slate-800 focus-visible:outline-offset-0" value={msg.body} onChange={(e) => setMsg({ ...msg, body: e.target.value })} />
          </label>
          <div className="flex flex-wrap items-center gap-2 border-t border-slate-200 bg-slate-50 px-4 py-3">
            <Button icon={Send} loading={send.isPending} disabled={!msg.recipient.includes('@')} onClick={() => send.mutate()}>Send to supplier</Button>
            <Button variant="ghost" icon={X} onClick={() => setEditing(false)}>Cancel</Button>
            {polishOn && (
              <Button
                variant="ghost"
                icon={Sparkles}
                loading={polish.isPending}
                onClick={() =>
                  polish.mutate(undefined, {
                    onSuccess: (r) => {
                      if (r.data?.polished) {
                        setMsg({ recipient: msg.recipient || (r.data.recipient ?? ''), subject: r.data.subject, body: r.data.body })
                        setPolished('AI-improved wording · facts checked · review before sending')
                      } else {
                        setPolished(r.note ?? 'Template kept')
                      }
                    },
                  })
                }
              >
                Improve wording
              </Button>
            )}
            <p className="w-full text-xs text-slate-500 sm:ml-auto sm:w-auto sm:max-w-sm sm:text-right">
              Review and edit before sending. The exception is then marked “waiting on supplier” and still blocks approval until it is resolved.
            </p>
          </div>
        </div>
      )}
      {(draft.isError || send.isError || polish.isError) && <div className="mt-2"><ErrorState error={draft.error ?? send.error ?? polish.error} /></div>}
    </div>
  )
}
