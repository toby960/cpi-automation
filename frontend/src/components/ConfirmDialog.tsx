import { LockKeyhole, ShieldCheck, TriangleAlert } from 'lucide-react'
import { type ReactNode, useCallback, useEffect, useId, useRef, useState } from 'react'

import { ConfirmContext, type ConfirmFn, type ConfirmOptions } from './confirmContext'

/**
 * Accessible in-app confirmation for financial and destructive actions (CLAUDE.md §8.6),
 * replacing window.confirm: labelled modal dialog, focus trapped inside, Esc or the backdrop
 * cancels, focus returns to the control that opened it, and the confirm button names the action.
 */
export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [request, setRequest] = useState<{ options: ConfirmOptions; resolve: (ok: boolean) => void } | null>(null)
  const confirm = useCallback<ConfirmFn>(
    (options) =>
      new Promise<boolean>((resolve) => {
        setRequest((current) => {
          current?.resolve(false) // a newer request supersedes an unanswered one
          return { options, resolve }
        })
      }),
    [],
  )
  const close = (ok: boolean) => {
    request?.resolve(ok)
    setRequest(null)
  }
  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {request && <ConfirmDialog {...request.options} onConfirm={() => close(true)} onCancel={() => close(false)} />}
    </ConfirmContext.Provider>
  )
}

const FOCUSABLE = 'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

export function ConfirmDialog({
  title,
  body,
  confirmLabel,
  cancelLabel = 'Cancel',
  destructive = false,
  onConfirm,
  onCancel,
}: ConfirmOptions & { onConfirm: () => void; onCancel: () => void }) {
  const titleId = useId()
  const bodyId = useId()
  const panel = useRef<HTMLDivElement>(null)
  const cancelRef = useRef<HTMLButtonElement>(null)
  const confirmRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    ;(destructive ? cancelRef : confirmRef).current?.focus()
    return () => {
      if (previous && document.contains(previous)) previous.focus()
    }
  }, [destructive])

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === 'Escape') {
      event.stopPropagation()
      onCancel()
      return
    }
    if (event.key !== 'Tab' || !panel.current) return
    const items = Array.from(panel.current.querySelectorAll<HTMLElement>(FOCUSABLE))
    if (items.length === 0) return
    const first = items[0]!
    const last = items[items.length - 1]!
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault()
      first.focus()
    }
  }

  const Icon = destructive ? TriangleAlert : ShieldCheck
  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-ink-950/55 p-3 backdrop-blur-[3px] animate-fade-in sm:items-center sm:p-6"
      onMouseDown={(e) => e.target === e.currentTarget && onCancel()}
    >
      <div
        ref={panel}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={body ? bodyId : undefined}
        onKeyDown={onKeyDown}
        className="relative w-full max-w-lg overflow-hidden rounded-2xl border border-slate-200 bg-surface-raised shadow-overlay ring-1 ring-black/5 animate-slide-up"
      >
        <span aria-hidden="true" className={`absolute inset-x-0 top-0 h-1 ${destructive ? 'bg-red-500' : 'bg-gradient-to-r from-brand-500 to-brand-700'}`} />
        <div className="flex gap-4 px-5 pt-6 pb-5 sm:px-6">
          <span
            aria-hidden="true"
            className={`flex size-11 shrink-0 items-center justify-center rounded-full ring-4 ${
              destructive
                ? 'bg-red-100 text-red-700 ring-red-50/60'
                : 'bg-brand-100 text-brand-700 ring-brand-50 dark:bg-brand-900 dark:text-brand-200 dark:ring-brand-950'
            }`}
          >
            <Icon className="size-5" aria-hidden="true" />
          </span>
          <div className="min-w-0 flex-1 pt-1">
            <h2 id={titleId} className="text-lg leading-snug font-semibold tracking-tight break-words text-slate-900">
              {title}
            </h2>
            {body && (
              <div id={bodyId} className="mt-2 text-sm leading-relaxed break-words text-slate-600">
                {body}
              </div>
            )}
          </div>
        </div>
        <div className="flex flex-col gap-3 border-t border-slate-200 bg-slate-50 px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <p className="flex shrink-0 items-center gap-1.5 text-xs whitespace-nowrap text-slate-500">
            <LockKeyhole className="size-3.5 shrink-0" aria-hidden="true" />
            Recorded in the audit log
          </p>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <button
              ref={cancelRef}
              type="button"
              onClick={onCancel}
              className="min-h-11 rounded-lg border border-slate-300 bg-surface px-4 py-2 text-sm font-medium text-slate-800 shadow-sm transition-colors hover:border-slate-400 hover:bg-slate-100 sm:min-h-9"
            >
              {cancelLabel}
            </button>
            <button
              ref={confirmRef}
              type="button"
              onClick={onConfirm}
              data-testid="confirm-dialog-confirm"
              className={`min-h-11 rounded-lg px-4 py-2 text-sm font-semibold text-balance text-white shadow-sm transition-colors sm:min-h-9 ${
                destructive
                  ? 'bg-red-600 hover:bg-red-700 active:bg-red-800 dark:bg-red-400 dark:hover:bg-red-300 dark:active:bg-red-200'
                  : 'bg-brand-600 hover:bg-brand-700 active:bg-brand-800'
              }`}
            >
              {confirmLabel}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
