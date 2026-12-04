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

function ToastMessage({ item, onDismiss }: { item: ToastItem; onDismiss: (id: number) => void }) {
  useEffect(() => {
    const timer = window.setTimeout(() => onDismiss(item.id), TOAST_TIMEOUT_MS)
    return () => window.clearTimeout(timer)
  }, [onDismiss, item.id])
  return (
    <div
      data-testid="toast"
      className={`pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-lg border p-3 text-sm shadow-lg ${item.tone === 'success' ? 'border-green-300 bg-green-50 text-green-900' : 'border-slate-300 bg-white text-slate-900'}`}
    >
      <p className="flex-1">{item.message}</p>
      <button type="button" onClick={() => onDismiss(item.id)} className="rounded px-1 text-xs underline" aria-label="Dismiss message">
        Dismiss
      </button>
    </div>
  )
}

