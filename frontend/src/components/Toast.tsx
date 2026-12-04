import { CircleCheck, Info, X } from 'lucide-react'
import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react'

import { ToastContext, type ToastFn, type ToastTone } from './toastContext'

/**
 * Success/outcome messages after the server confirmed an action (CLAUDE.md §8.6: never before).
 * The live region is always in the DOM so screen readers announce new messages politely.
 */
interface ToastItem {
  id: number
  message: string
  tone: ToastTone
}
const TOAST_TIMEOUT_MS = 5000

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([])
  const nextId = useRef(1)
  const dismiss = useCallback((id: number) => setItems((xs) => xs.filter((x) => x.id !== id)), [])
  const toast = useCallback<ToastFn>((message, tone = 'success') => {
    const id = nextId.current++
    // One message at a time, so a run of actions never stacks toasts over the form (VER-03).
    setItems([{ id, message, tone }])
  }, [])
  return (
    <ToastContext.Provider value={toast}>
      {children}
      <div
        role="status"
        aria-live="polite"
        aria-label="Notifications from recent actions"
        className="pointer-events-none fixed inset-x-0 bottom-0 z-40 flex flex-col items-center gap-2 p-4 sm:items-end"
      >
        {items.map((t) => (
          <ToastMessage key={t.id} item={t} onDismiss={dismiss} />
        ))}
      </div>
    </ToastContext.Provider>
  )
}

const TONES: Record<ToastTone, { icon: typeof CircleCheck; title: string; tile: string; bar: string }> = {
  success: { icon: CircleCheck, title: 'Done', tile: 'bg-green-100 text-green-700', bar: 'bg-green-500' },
  info: { icon: Info, title: 'Heads up', tile: 'bg-brand-100 text-brand-700 dark:bg-brand-900 dark:text-brand-200', bar: 'bg-brand-500' },
}

function ToastMessage({ item, onDismiss }: { item: ToastItem; onDismiss: (id: number) => void }) {
  useEffect(() => {
    const timer = window.setTimeout(() => onDismiss(item.id), TOAST_TIMEOUT_MS)
    return () => window.clearTimeout(timer)
  }, [onDismiss, item.id])
  // Countdown bar: starts full and shrinks over the timeout (a transition, so reduced motion skips it).
  const [running, setRunning] = useState(false)
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => setRunning(true))
    return () => window.cancelAnimationFrame(frame)
  }, [])
  const tone = TONES[item.tone] ?? TONES.info
  const Icon = tone.icon
  return (
    <div
      data-testid="toast"
      className="pointer-events-auto relative flex w-full max-w-sm items-start gap-3 overflow-hidden rounded-xl border border-slate-200 bg-surface-raised p-3.5 pr-2 text-sm shadow-overlay ring-1 ring-black/5 animate-slide-up"
    >
      <span aria-hidden="true" className={`flex size-8 shrink-0 items-center justify-center rounded-full ${tone.tile}`}>
        <Icon className="size-4.5" aria-hidden="true" />
      </span>
      <div className="min-w-0 flex-1 pt-0.5">
        <p className="font-semibold text-slate-900">{tone.title}</p>
        <p className="mt-0.5 break-words text-slate-600">{item.message}</p>
      </div>
      <button
        type="button"
        onClick={() => onDismiss(item.id)}
        aria-label="Dismiss message"
        className="-mt-1 flex size-11 shrink-0 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700 sm:size-8"
      >
        <X className="size-4" aria-hidden="true" />
      </button>
      <span
        aria-hidden="true"
        className={`absolute bottom-0 left-0 h-0.5 w-full origin-left opacity-60 transition-transform ease-linear ${tone.bar}`}
        style={{ transitionDuration: `${TOAST_TIMEOUT_MS}ms`, transform: running ? 'scaleX(0)' : 'scaleX(1)' }}
      />
    </div>
  )
}
