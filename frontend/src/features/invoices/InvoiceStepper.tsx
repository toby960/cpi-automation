import { AlertTriangle, Check, Ban } from 'lucide-react'

import { humanize } from '../../lib/formatting/format'

const STEPS = ['Received', 'Matching', 'Approval', 'Approved', 'Ready for export', 'Exported'] as const

const POSITION: Record<string, number> = {
  received: 0,
  extracting: 0,
  needs_review: 0,
  matching: 1,
  exception: 2,
  pending_approval: 2,
  approved: 3,
  ready_for_export: 4,
  exported: 5,
}

/** Where the invoice is in the AP workflow, derived only from its real status. */
export function InvoiceStepper({ status }: { status: string }) {
  const stopped = status === 'rejected' || status === 'void'
  const current = POSITION[status] ?? 0
  const exception = status === 'exception'
  const allDone = status === 'exported'
  const label = (i: number) => (i === 2 && exception ? 'Exception' : STEPS[i])
  const summary = stopped
    ? `Workflow stopped: ${humanize(status)}`
    : allDone
      ? 'All steps complete'
      : `Step ${current + 1} of ${STEPS.length}: ${label(current)}`

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">Workflow</p>
        <p className={`text-xs font-medium ${stopped || exception ? 'text-red-700' : allDone ? 'text-green-700' : 'text-slate-600'}`}>
          {stopped && <Ban className="mr-1 inline size-3.5 align-[-2px]" aria-hidden="true" />}
          {summary}
        </p>
      </div>
      <ol aria-label="Invoice workflow" className="flex items-start">
        {STEPS.map((_, i) => {
          const done = !stopped && (allDone || i < current)
          const here = !stopped && !allDone && i === current
          const state = done ? 'completed' : here ? 'current' : 'upcoming'
          const danger = here && exception
          const circle = done
            ? 'bg-green-600 text-white ring-green-600 dark:bg-green-500'
            : danger
              ? 'bg-red-600 text-white ring-red-600/30 ring-4 dark:bg-red-500'
              : here
                ? 'bg-brand-600 text-white ring-4 ring-brand-500/25'
                : 'bg-surface text-slate-500 ring-1 ring-slate-300'
          return (
            <li key={i} className="relative flex min-w-0 flex-1 flex-col items-center text-center" aria-current={here ? 'step' : undefined}>
              {i > 0 && (
                <span
                  aria-hidden="true"
                  className={`absolute top-3.5 right-1/2 h-0.5 w-full -translate-y-1/2 ${done || here ? (danger ? 'bg-gradient-to-r from-green-500 to-red-500' : 'bg-green-500') : 'bg-slate-200'}`}
                />
              )}
              <span className={`relative z-10 flex size-7 items-center justify-center rounded-full text-xs font-semibold transition-colors ${circle}`} aria-hidden="true">
                {done ? <Check className="size-4" strokeWidth={3} /> : danger ? <AlertTriangle className="size-3.5" /> : i + 1}
              </span>
              <span
                className={`mt-2 hidden px-1 text-xs leading-tight sm:block ${here ? (danger ? 'font-semibold text-red-700' : 'font-semibold text-slate-900') : done ? 'font-medium text-slate-700' : 'text-slate-500'}`}
              >
                {label(i)}
              </span>
              <span className="sr-only">
                {label(i)} ({state})
              </span>
            </li>
          )
        })}
      </ol>
    </div>
  )
}
