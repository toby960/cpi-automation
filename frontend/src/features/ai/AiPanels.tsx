/**
 * AI assistance UI (docs/AI_OPPORTUNITIES_PLAN.md §3.5): one clear "suggestion" pattern.
 * Every suggestion shows where it came from (rules, learned wording or AI) and why, and
 * changes nothing until a person accepts it. The server enforces every rule again.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BookMarked, Bot, Check, CircleHelp, Link2, MessageSquareText, Search, Send, Sparkles, Wand2, X } from 'lucide-react'
import { type FormEvent, useState } from 'react'
import { Link } from 'react-router'

import { Button, Card, ErrorState } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { InvoiceDetail, RequisitionDetail, WorkException } from '../../lib/api/types'
import { usePermission } from '../../lib/auth/session'
import { formatMoney, humanize, prettyText } from '../../lib/formatting/format'
import { inputCls } from '../invoices/kit'
import {
  type Advice,
  type AiFeature,
  type AskAnswer,
  type Suggestion,
  type SuggestionSource,
  type SuggestionsResult,
  SOURCE_HINT,
  SOURCE_LABEL,
  useAiEnabled,
  useAiFeatures,
} from './aiApi'

const SOURCE_ICON = { rules: Wand2, alias: BookMarked, ai: Sparkles } as const

export function AiTag({ source, label }: { source: SuggestionSource; label?: string }) {
  const Icon = SOURCE_ICON[source]
  const tone =
    source === 'ai'
      ? 'bg-violet-50 text-violet-800 ring-violet-600/20'
      : 'bg-slate-100 text-slate-700 ring-slate-500/20'
  return (
    <span title={SOURCE_HINT[source]} className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${tone}`}>
      <Icon className="size-3" aria-hidden="true" />
      {label ?? SOURCE_LABEL[source]}
    </span>
  )
}

function Notes({ notes }: { notes: string[] }) {
  if (notes.length === 0) return null
  return (
    <ul className="mt-3 space-y-1 text-xs text-slate-600" aria-label="Notes">
      {notes.map((n) => (
        <li key={n} className="flex gap-1.5"><CircleHelp className="mt-0.5 size-3.5 shrink-0 text-slate-400" aria-hidden="true" />{n}</li>
      ))}
    </ul>
  )
}

function useSuggestions(entityType: 'invoice' | 'quotation', entityId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['ai', 'suggestions', entityType, entityId],
    queryFn: () => api.get<SuggestionsResult>(`/ai/suggestions?entity_type=${entityType}&entity_id=${entityId}`),
    enabled,
  })
}

function useDecide(onChanged: () => unknown) {
  const qc = useQueryClient()
  const done = () => {
    void qc.invalidateQueries({ queryKey: ['ai', 'suggestions'] })
    return onChanged()
  }
  const accept = useMutation({
    mutationFn: ({ id, candidateId }: { id: string; candidateId?: string }) =>
      api.post(`/ai/suggestions/${id}/accept`, candidateId ? { candidate_id: candidateId } : {}),
    onSuccess: done,
    onError: () => void qc.invalidateQueries({ queryKey: ['ai', 'suggestions'] }),
  })
  const dismiss = useMutation({
    mutationFn: (id: string) => api.post(`/ai/suggestions/${id}/dismiss`, {}),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['ai', 'suggestions'] }),
  })
  return { accept, dismiss }
}

function LineSuggestion({ s, targetNoun, busy, onAccept, onDismiss }: { s: Suggestion; targetNoun: string; busy: boolean; onAccept: () => void; onDismiss: () => void }) {
  const o = s.output
  return (
    <li className="rounded-lg border border-slate-200 bg-surface p-3" data-testid="ai-line-suggestion">
      <div className="flex flex-wrap items-center gap-2">
        <AiTag source={s.source} />
        {s.source === 'ai' && s.provider && <span className="text-[11px] text-slate-500">{s.provider}{s.model ? ` · ${s.model}` : ''}</span>}
      </div>
      <p className="mt-2 text-sm text-slate-800">
        Line {o.line_number} <span className="font-medium">“{o.line_description}”</span>
        <span className="text-slate-500"> is probably </span>
        {targetNoun} #{o.target_number} <span className="font-medium">“{o.target_description}”</span>
      </p>
      {o.reason && <p className="mt-1 text-xs text-slate-600">Why: {o.reason}</p>}
      <div className="mt-2.5 flex flex-wrap gap-2">
        <Button size="sm" icon={Check} disabled={busy} onClick={onAccept}>Accept match</Button>
        <Button size="sm" variant="ghost" icon={X} disabled={busy} onClick={onDismiss}>Dismiss</Button>
      </div>
    </li>
  )
}

function CandidateSuggestion({ s, busy, onPick, onDismiss }: { s: Suggestion; busy: boolean; onPick: (id: string) => void; onDismiss: () => void }) {
  const isVendor = s.output.kind === 'vendor'
  return (
    <li className="rounded-lg border border-slate-200 bg-surface p-3" data-testid="ai-candidates">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-medium text-slate-900">{isVendor ? 'Possible vendors' : 'Possible purchase orders'}</p>
        <AiTag source={s.source} label={s.source === 'ai' ? 'Re-ranked by AI' : 'Rule suggestion'} />
      </div>
      <ol className="mt-2 space-y-2">
        {(s.output.candidates ?? []).map((c, i) => (
          <li key={c.id} className="flex flex-wrap items-start justify-between gap-2 rounded-md bg-slate-50 px-3 py-2">
            <div className="min-w-0 text-sm">
              <p className="font-medium text-slate-900">{i + 1}. {c.label} <span className="text-xs font-normal text-slate-500">score {Math.round(c.score * 100)}%</span></p>
              {!isVendor && (
                <p className="text-xs text-slate-600">
                  Remaining {formatMoney(String(c.facts.remaining_value ?? '0'))} of {formatMoney(String(c.facts.po_total ?? '0'))}
                  {' · '}ordered {String(c.facts.order_date ?? '—')} · {humanize(String(c.facts.status ?? ''))}
                </p>
              )}
              <p className="text-xs text-slate-500">{c.reason}</p>
            </div>
            <Button size="sm" variant="secondary" icon={Link2} disabled={busy} onClick={() => onPick(c.id)}>
              {isVendor ? 'Use this vendor' : 'Link this PO'}
            </Button>
          </li>
        ))}
      </ol>
      <div className="mt-2"><Button size="sm" variant="ghost" icon={X} disabled={busy} onClick={onDismiss}>None of these</Button></div>
    </li>
  )
}

/** Invoice detail: PO-line suggestions (§2.1) and vendor/PO candidates (§2.2). */
export function InvoiceAiPanel({ inv, editable, onChanged }: { inv: InvoiceDetail; editable: boolean; onChanged: () => unknown }) {
  const lineOn = useAiEnabled('line_matching')
  const candOn = useAiEnabled('vendor_po_candidates')
  const unmatched = inv.lines.some((l) => !l.purchase_order_line_id)
  const canLines = lineOn && Boolean(inv.purchase_order_id) && unmatched
  const canCands = candOn && (!inv.vendor_id || (!inv.purchase_order_id && !inv.non_po_confirmed))
  const listed = useSuggestions('invoice', inv.id, editable && (lineOn || candOn))
  const [notes, setNotes] = useState<string[]>([])
  const qc = useQueryClient()
  const ask = useMutation({
    mutationFn: (kind: 'line-suggestions' | 'candidates') => api.post<SuggestionsResult>(`/ai/invoices/${inv.id}/${kind}`, {}),
    onSuccess: (r) => {
      setNotes(r.notes)
      return qc.invalidateQueries({ queryKey: ['ai', 'suggestions', 'invoice', inv.id] })
    },
  })
  const { accept, dismiss } = useDecide(onChanged)
  if (!editable || !(canLines || canCands || (listed.data?.suggestions.length ?? 0) > 0)) return null
  const items = listed.data?.suggestions ?? []
  const busy = accept.isPending || dismiss.isPending
  return (
    <Card
      title="Suggestions"
      icon={Sparkles}
      description="Advice only: nothing changes until you accept. Accepting is recorded as your correction and re-runs matching."
    >
      <div className="flex flex-wrap gap-2">
        {canLines && <Button variant="secondary" icon={Wand2} loading={ask.isPending && ask.variables === 'line-suggestions'} onClick={() => ask.mutate('line-suggestions')}>Suggest PO lines</Button>}
        {canCands && <Button variant="secondary" icon={Search} loading={ask.isPending && ask.variables === 'candidates'} onClick={() => ask.mutate('candidates')}>Find vendor / PO</Button>}
      </div>
      <Notes notes={notes} />
      {items.length > 0 && (
        <ul className="mt-3 space-y-2" aria-label="Open suggestions">
          {items.map((s) =>
            s.feature === 'line_matching' ? (
              <LineSuggestion key={s.id} s={s} targetNoun="PO line" busy={busy} onAccept={() => accept.mutate({ id: s.id })} onDismiss={() => dismiss.mutate(s.id)} />
            ) : (
              <CandidateSuggestion key={s.id} s={s} busy={busy} onPick={(c) => accept.mutate({ id: s.id, candidateId: c })} onDismiss={() => dismiss.mutate(s.id)} />
            ),
          )}
        </ul>
      )}
      {(ask.isError || accept.isError || dismiss.isError) && <div className="mt-3"><ErrorState error={ask.error ?? accept.error ?? dismiss.error} /></div>}
    </Card>
  )
}

/** Quote comparison: requested-item suggestions for unmatched quote lines (§2.1). */
export function QuoteLineSuggestions({ quotation, onChanged }: { quotation: RequisitionDetail['quotations'][number]; onChanged: () => unknown }) {
  const on = useAiEnabled('line_matching')
  const canSource = usePermission('sourcing:manage')
  const unmatched = quotation.lines.some((l) => !l.requisition_line_item_id)
  const listed = useSuggestions('quotation', quotation.id, on && canSource && unmatched)
  const qc = useQueryClient()
  const [notes, setNotes] = useState<string[]>([])
  const ask = useMutation({
    mutationFn: () => api.post<SuggestionsResult>(`/ai/quotations/${quotation.id}/line-suggestions`, {}),
    onSuccess: (r) => {
      setNotes(r.notes)
      return qc.invalidateQueries({ queryKey: ['ai', 'suggestions', 'quotation', quotation.id] })
    },
  })
  const { accept, dismiss } = useDecide(onChanged)
  if (!on || !canSource || !unmatched) return null
  const busy = accept.isPending || dismiss.isPending
  return (
    <div className="mt-3 border-t border-slate-100 pt-3">
      <Button size="sm" variant="secondary" icon={Wand2} loading={ask.isPending} onClick={() => ask.mutate()}>Suggest item matches</Button>
      <Notes notes={notes} />
      {(listed.data?.suggestions.length ?? 0) > 0 && (
        <ul className="mt-2 space-y-2">
          {listed.data!.suggestions.map((s) => (
            <LineSuggestion key={s.id} s={s} targetNoun="requested item" busy={busy} onAccept={() => accept.mutate({ id: s.id })} onDismiss={() => dismiss.mutate(s.id)} />
          ))}
        </ul>
      )}
      {(ask.isError || accept.isError) && <div className="mt-2"><ErrorState error={ask.error ?? accept.error} /></div>}
    </div>
  )
}

/** Exception card: one-paragraph summary and a suggested next step (§2.3). */
export function ExceptionAiSummary({ exc }: { exc: WorkException }) {
  const on = useAiEnabled('exception_summary')
  const qc = useQueryClient()
  const summary = useMutation({
    mutationFn: () => api.post<Advice<{ summary: string; next_step: string; next_step_label: string }>>(`/ai/exceptions/${exc.id}/summary`, {}),
  })
  const dismiss = useMutation({
    mutationFn: (id: string) => api.post(`/ai/suggestions/${id}/dismiss`, {}),
    onSuccess: () => {
      summary.reset()
      return qc.invalidateQueries({ queryKey: ['ai'] })
    },
  })
  if (!on || exc.entity_type !== 'invoice') return null
  const d = summary.data
  return (
    <div className="mt-3">
      {!d && <Button size="sm" variant="ghost" icon={Sparkles} loading={summary.isPending} onClick={() => summary.mutate()}>Summarise with AI</Button>}
      {d?.data && (
        <div className="rounded-lg bg-violet-50 px-3 py-2 text-sm text-violet-950 ring-1 ring-violet-200 dark:bg-violet-950 dark:text-violet-100" data-testid="ai-summary">
          <div className="mb-1 flex flex-wrap items-center gap-2">
            <AiTag source="ai" label={d.source === 'cached' ? 'AI summary (saved)' : 'AI summary'} />
            <span className="text-[11px] text-violet-800 dark:text-violet-200">Advice only · numbers checked against the evidence</span>
          </div>
          <p>{prettyText(d.data.summary)}</p>
          <p className="mt-1 text-xs"><strong>Suggested next step:</strong> {d.data.next_step_label}</p>
          {d.suggestion_id && <Button size="sm" variant="ghost" icon={X} className="mt-1" onClick={() => dismiss.mutate(d.suggestion_id!)}>Not helpful</Button>}
        </div>
      )}
      {d && !d.data && <p className="text-xs text-slate-500">{d.note ?? 'No AI summary available.'}</p>}
      {summary.isError && <ErrorState error={summary.error} />}
    </div>
  )
}

/** Requisition: "Check my request" (§2.4). Never blocks submission. */
export function RequisitionCheck({ reqId }: { reqId: string }) {
  const on = useAiEnabled('requisition_check')
  const check = useMutation({
    mutationFn: () => api.post<Advice<{ questions: { line_number: number | null; question: string }[] }>>(`/ai/requisitions/${reqId}/clarity-check`, {}),
  })
  if (!on) return null
  const qs = check.data?.data?.questions ?? []
  return (
    <div className="mt-3 rounded-lg border border-violet-200 bg-violet-50/60 p-3 dark:border-violet-900 dark:bg-violet-950/40">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="flex items-center gap-1.5 text-sm font-medium text-slate-900"><MessageSquareText className="size-4 text-violet-600" aria-hidden="true" />Will suppliers know exactly what to quote?</p>
        <Button size="sm" variant="secondary" icon={Sparkles} loading={check.isPending} onClick={() => check.mutate()}>Check my request</Button>
      </div>
      {check.data && (
        qs.length > 0 ? (
          <ul className="mt-2 space-y-1 text-sm text-slate-800" data-testid="ai-questions">
            {qs.map((q) => <li key={q.question} className="flex gap-1.5"><CircleHelp className="mt-0.5 size-4 shrink-0 text-violet-600" aria-hidden="true" />{q.question}</li>)}
          </ul>
        ) : <p className="mt-2 text-sm text-slate-600">{check.data.note ?? 'No questions: the request looks specific.'}</p>
      )}
      <p className="mt-2 text-xs text-slate-500">AI questions are optional: answer them by editing the request, or ignore them. Submitting is never blocked by AI.</p>
      {check.isError && <ErrorState error={check.error} />}
    </div>
  )
}

/** Reports: ask a question, answered from one read-only report with citations (§2.6). */
export function AskData() {
  const on = useAiEnabled('ask_data')
  const [q, setQ] = useState('')
  const ask = useMutation({ mutationFn: (question: string) => api.post<AskAnswer>('/ai/ask', { question }) })
  if (!on) return null
  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (q.trim().length >= 3) ask.mutate(q.trim())
  }
  const a = ask.data
  return (
    <Card title="Ask about your data" icon={Bot} description="Answered from the read-only reports below, within your access. The AI only picks the report; the numbers come from the database.">
      <form onSubmit={onSubmit} className="flex flex-col gap-2 sm:flex-row">
        <label className="min-w-0 flex-1">
          <span className="sr-only">Question</span>
          <input className={`${inputCls} mt-0`} placeholder="For example: How much do we owe suppliers?" value={q} maxLength={300} onChange={(e) => setQ(e.target.value)} />
        </label>
        <Button type="submit" icon={Send} loading={ask.isPending} disabled={q.trim().length < 3}>Ask</Button>
      </form>
      {a && (
        <div className="mt-3 rounded-lg bg-slate-50 p-3 text-sm" data-testid="ai-answer">
          <p className="text-slate-900">{a.answer}</p>
          {a.citations.length > 0 && (
            <p className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-slate-600">
              Sources:
              {a.citations.map((c) =>
                c.type === 'report' && c.link ? (
                  <Link key={`${c.type}-${c.id}`} to={c.link} className="font-medium text-brand-700 hover:underline dark:text-brand-300">{c.label}</Link>
                ) : (
                  <span key={`${c.type}-${c.id}`} className="rounded bg-surface px-1.5 py-0.5 ring-1 ring-slate-200">{c.label}</span>
                ),
              )}
            </p>
          )}
          {a.note && <p className="mt-1 text-xs text-slate-500">{a.note}</p>}
        </div>
      )}
      {ask.isError && <div className="mt-2"><ErrorState error={ask.error} /></div>}
    </Card>
  )
}

/** Settings: per-feature switches (§3.3), all off for a new organization. */
export function AiFeaturesCard({ canManage }: { canManage: boolean }) {
  const features = useAiFeatures()
  const qc = useQueryClient()
  const [draft, setDraft] = useState<Partial<Record<AiFeature, boolean>>>({})
  const [reason, setReason] = useState('')
  const save = useMutation({
    mutationFn: () => api.put('/ai/features', { features: draft, reason }),
    onSuccess: () => {
      setDraft({})
      setReason('')
      return qc.invalidateQueries({ queryKey: ['ai', 'features'] })
    },
  })
  const f = features.data
  const dirty = Object.keys(draft).length > 0
  return (
    <section id="ai" aria-label="AI assistance" className="min-w-0 rounded-xl border border-slate-200 bg-surface p-5 shadow-card">
      <h2 className="flex items-center gap-2 text-base font-semibold text-slate-900"><Sparkles className="size-4 text-violet-600" aria-hidden="true" />AI assistance</h2>
      <p className="mt-1 text-sm text-slate-500">
        AI reads, suggests and drafts. It never approves, sends, links or changes a record by itself. Rules are always tried first.
      </p>
      {f && (
        <>
          <p className="mt-2 text-xs text-slate-600">
            Provider: <strong>{f.provider}</strong>{f.provider === 'mock' ? ' (offline stand-in; no cost)' : ''} · paid calls today {f.calls_today} of {f.daily_limit} (shared with document extraction)
          </p>
          <ul className="mt-3 divide-y divide-slate-100">
            {f.features.map((x) => {
              const value = draft[x.name] ?? x.enabled
              return (
                <li key={x.name} className="flex items-center justify-between gap-3 py-2.5">
                  <label htmlFor={`ai-${x.name}`} className="min-w-0 text-sm text-slate-800">{x.label}</label>
                  <input
                    id={`ai-${x.name}`}
                    type="checkbox"
                    role="switch"
                    className="size-5 accent-brand-600"
                    checked={value}
                    disabled={!canManage}
                    onChange={(e) => setDraft({ ...draft, [x.name]: e.target.checked })}
                  />
                </li>
              )
            })}
          </ul>
          {canManage && dirty && (
            <div className="mt-3 flex flex-col gap-2 border-t border-slate-100 pt-3 sm:flex-row sm:items-end">
              <label className="min-w-0 flex-1 text-sm">
                <span className="font-medium text-slate-700">Reason (recorded in the audit log)</span>
                <input className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} />
              </label>
              <Button loading={save.isPending} disabled={reason.trim().length < 3} onClick={() => save.mutate()}>Save AI settings</Button>
            </div>
          )}
        </>
      )}
      {(features.isError || save.isError) && <div className="mt-2"><ErrorState error={features.error ?? save.error} /></div>}
    </section>
  )
}
