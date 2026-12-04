import { type ReactNode, createContext, useContext } from 'react'

export interface ConfirmOptions {
  title: string
  /** What will happen, including amount and record where relevant. */
  body?: ReactNode
  /** Explicit action text, e.g. "Approve $9,000.00" or "Reject invoice". */
  confirmLabel: string
  cancelLabel?: string
  /** Red styling and initial focus on Cancel. */
  destructive?: boolean
}

export type ConfirmFn = (options: ConfirmOptions) => Promise<boolean>

export const ConfirmContext = createContext<ConfirmFn | null>(null)

/** Returns `confirm(options) => Promise<boolean>`. Must be used under ConfirmProvider. */
export function useConfirm(): ConfirmFn {
  const ctx = useContext(ConfirmContext)
  if (!ctx) throw new Error('useConfirm must be used inside <ConfirmProvider>')
  return ctx
}
