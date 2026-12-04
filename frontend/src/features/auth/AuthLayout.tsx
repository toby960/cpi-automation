import { FileCheck2, type LucideIcon, Scale, ShieldCheck } from 'lucide-react'
import type { ReactNode } from 'react'

import { BlueprintGrid, LogoMark, SiteSkyline } from '../../components/illustrations'

const POINTS: { icon: LucideIcon; title: string; text: string }[] = [
  { icon: FileCheck2, title: 'Invoices matched line by line', text: 'Against the purchase order and what the site actually accepted.' },
  { icon: Scale, title: 'Exceptions, not busywork', text: 'Clean bills flow through; price and quantity gaps land in one queue.' },
  { icon: ShieldCheck, title: 'People approve the money', text: 'Policy-based routing and a full audit trail for every decision.' },
]

/**
 * Public pages (sign-in, invitation, password reset): a navy hero with the blueprint grid and
 * site skyline on large screens, a compact branded header on phones, the form card on the right.
 * The hero is decorative context only; it holds no heading so the page keeps a single h1.
 */
export function AuthLayout({ children, footer }: { children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="flex min-h-screen bg-canvas">
      <aside className="relative hidden w-[46%] max-w-[44rem] shrink-0 flex-col overflow-hidden bg-gradient-to-br from-ink-950 via-ink-900 to-ink-800 text-white lg:flex">
        <BlueprintGrid tone="onDark" />
        <div aria-hidden="true" className="pointer-events-none absolute -top-40 -right-32 size-[28rem] rounded-full bg-brand-600/25 blur-3xl" />
        <div aria-hidden="true" className="pointer-events-none absolute bottom-24 -left-24 size-72 rounded-full bg-accent-500/10 blur-3xl" />
        <div className="relative flex items-center gap-3 px-12 pt-10">
          <LogoMark className="size-10 ring-1 ring-white/15 rounded-lg" />
          <div className="leading-tight">
            <p className="text-[15px] font-semibold">Construction Ops</p>
            <p className="text-[11px] font-medium tracking-wider text-accent-400 uppercase">Procure · Pay · Prove</p>
          </div>
        </div>
        <div className="relative mt-auto px-12">
          <p className="max-w-lg text-[2.1rem] leading-[1.15] font-semibold tracking-tight text-balance">
            From material request to <span className="text-accent-400">exported bill</span>, in one auditable flow.
          </p>
          <p className="mt-4 max-w-md text-[15px] text-white/70">
            Procurement and accounts payable for general contractors: purchase orders, deliveries, invoices and approvals that agree with each other.
          </p>
          <ul className="mt-8 max-w-md space-y-4">
            {POINTS.map(({ icon: Icon, title, text }) => (
              <li key={title} className="flex gap-3.5">
                <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-white/[0.07] text-accent-400 ring-1 ring-white/10">
                  <Icon className="size-[18px]" aria-hidden="true" />
                </span>
                <span>
                  <span className="block text-sm font-semibold text-white">{title}</span>
                  <span className="block text-sm text-white/65">{text}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
        <SiteSkyline className="relative mt-10 w-full max-w-[40rem] self-end opacity-90" />
      </aside>

      <main className="flex min-w-0 flex-1 flex-col">
        {/* Phone/tablet: compact branded header instead of the hero. */}
        <div className="relative overflow-hidden bg-ink-900 lg:hidden">
          <BlueprintGrid tone="onDark" />
          <div className="relative flex items-center gap-3 px-5 py-4">
            <LogoMark className="size-9" />
            <div className="leading-tight">
              <p className="text-[15px] font-semibold text-white">Construction Ops</p>
              <p className="text-[11px] font-medium tracking-wider text-accent-400 uppercase">Procure · Pay · Prove</p>
            </div>
          </div>
        </div>
        <div className="flex flex-1 items-center justify-center px-4 py-8 sm:px-8 sm:py-12">
          <div className="w-full max-w-[26rem] animate-slide-up">{children}</div>
        </div>
        {footer && <div className="px-6 pb-6 text-center text-xs text-slate-500">{footer}</div>}
      </main>
    </div>
  )
}

/** Shared input styling for the public forms (44 px tall on every screen). */
export const authInput =
  'mt-1.5 block min-h-11 w-full rounded-lg border border-slate-300 bg-surface px-3 py-2 text-sm text-slate-900 shadow-sm transition-colors placeholder:text-slate-400 hover:border-slate-400 focus:border-brand-500 focus:ring-2 focus:ring-brand-500/25 focus:outline-none aria-[invalid]:border-red-500'

export const authButton =
  'inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-lg bg-brand-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-brand-700 active:bg-brand-800 disabled:cursor-not-allowed disabled:opacity-60'
