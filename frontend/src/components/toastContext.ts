import { createContext, useContext } from 'react'

export type ToastTone = 'success' | 'info'
export type ToastFn = (message: string, tone?: ToastTone) => void

export const ToastContext = createContext<ToastFn | null>(null)

/** `toast(message)`; a no-op outside the provider (isolated component tests). */
export function useToast(): ToastFn {
  return useContext(ToastContext) ?? noop
}

function noop() {}
