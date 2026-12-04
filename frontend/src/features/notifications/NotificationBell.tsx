import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlarmClock,
  Bell,
  BellOff,
  CheckCheck,
  ClipboardCheck,
  ClipboardList,
  CloudAlert,
  type LucideIcon,
  ShieldAlert,
  SlidersHorizontal,
  UserPlus,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { api } from '../../lib/api/client'
import type { AppNotification } from '../../lib/api/types'
import { formatDateTime, prettyText } from '../../lib/formatting/format'
import { relativeTime } from './relativeTime'

const KIND_ICONS: Record<string, { icon: LucideIcon; tone: string }> = {
  approval_requested: { icon: ClipboardCheck, tone: 'bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300' },
  approval_reminder: { icon: AlarmClock, tone: 'bg-amber-50 text-amber-700' },
  approval_escalation: { icon: AlarmClock, tone: 'bg-red-50 text-red-700' },
  export_failed: { icon: CloudAlert, tone: 'bg-red-50 text-red-700' },
  vendor_payment_details_changed: { icon: ShieldAlert, tone: 'bg-red-50 text-red-700' },
  requisition_ready: { icon: ClipboardList, tone: 'bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300' },
  requisition_needs_information: { icon: ClipboardList, tone: 'bg-amber-50 text-amber-700' },
  member_role_granted: { icon: UserPlus, tone: 'bg-green-50 text-green-700' },
  policy_changed: { icon: SlidersHorizontal, tone: 'bg-slate-100 text-slate-600' },
  control_settings_changed: { icon: SlidersHorizontal, tone: 'bg-slate-100 text-slate-600' },
}
const DEFAULT_KIND = { icon: Bell, tone: 'bg-slate-100 text-slate-600' }

export function NotificationBell() {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const query = useQuery({
    queryKey: ['notifications'],
    queryFn: () => api.get<{ items: AppNotification[]; unread: number }>('/notifications?limit=15'),
    refetchInterval: 60_000,
  })
  const read = useMutation({
    mutationFn: (id: string) => api.post(`/notifications/${id}/read`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['notifications'] }),
  })
  const readAll = useMutation({
    mutationFn: () => api.post('/notifications/read-all'),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['notifications'] }),
  })
  const unread = query.data?.unread ?? 0
  const shown = query.data?.items.length ?? 0
  const button = useRef<HTMLButtonElement>(null)
  const container = useRef<HTMLDivElement>(null)
  const panel = useRef<HTMLDivElement>(null)

  // Esc and outside clicks close the panel; Esc returns focus to the button (UI-08).
  useEffect(() => {
    if (!open) return
    panel.current?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false)
        button.current?.focus()
      }
    }
    const onPointer = (e: MouseEvent) => {
      if (container.current && !container.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('mousedown', onPointer)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('mousedown', onPointer)
    }
  }, [open])

  return (
    <div className="relative" ref={container}>
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-controls="notification-panel"
        title="Notifications"
        onClick={() => setOpen((o) => !o)}
        className={`relative flex size-11 items-center justify-center rounded-lg border text-slate-600 transition-colors md:size-10 ${
          open ? 'border-brand-300 bg-brand-50 text-brand-700 dark:border-brand-700 dark:bg-brand-950 dark:text-brand-300' : 'border-slate-200 bg-surface hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900'
        }`}
      >
        <Bell className="size-[18px]" aria-hidden="true" />
        <span className="sr-only">Notifications</span>
        {unread > 0 && (
          <span
            className="absolute -top-1.5 -right-1.5 flex h-5 min-w-5 items-center justify-center rounded-full bg-accent-600 px-1 text-[11px] leading-none font-semibold text-white tabular-nums ring-2 ring-surface"
            data-testid="unread-count"
          >
            <span aria-hidden="true">{unread > 99 ? '99+' : unread}</span>
            <span className="sr-only">{unread} unread</span>
          </span>
        )}
      </button>
      {open && (
        <div
          id="notification-panel"
          ref={panel}
          tabIndex={-1}
          role="dialog"
          aria-label="Notifications"
          className="absolute right-0 z-30 mt-2 w-[min(24rem,calc(100vw-2rem))] overflow-hidden rounded-xl border border-slate-200 bg-surface-raised shadow-overlay animate-slide-up focus:outline-none"
        >
          <div className="flex items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold text-slate-900">Notifications</span>
              {unread > 0 && (
                <span className="rounded-full bg-accent-50 px-2 py-0.5 text-xs font-medium text-accent-700 dark:bg-accent-500/15 dark:text-accent-300">
                  {unread} new
                </span>
              )}
            </div>
            {unread > 0 && (
              <button
                type="button"
                className="inline-flex min-h-11 items-center gap-1.5 rounded-md px-2 text-xs font-medium text-brand-700 hover:bg-brand-50 md:min-h-8 dark:text-brand-300 dark:hover:bg-brand-950"
                disabled={readAll.isPending}
                onClick={() => readAll.mutate()}
              >
                <CheckCheck className="size-3.5" aria-hidden="true" />
                Mark all read
              </button>
            )}
          </div>
          {unread > shown && (
            <p className="border-b border-slate-100 bg-slate-50 px-4 py-2 text-xs text-slate-600">
              {unread} unread; showing the latest {shown}. Use “Mark all read” once you have caught up.
            </p>
          )}
          {query.isPending && <p className="px-4 py-6 text-center text-sm text-slate-500">Loading…</p>}
          {query.isError && <p className="px-4 py-6 text-center text-sm text-red-700">Notifications could not be loaded.</p>}
          {query.data && query.data.items.length === 0 && (
            <div className="flex flex-col items-center gap-2 px-6 py-10 text-center">
              <span className="flex size-11 items-center justify-center rounded-full bg-slate-100 text-slate-500">
                <BellOff className="size-5" aria-hidden="true" />
              </span>
              <p className="text-sm font-medium text-slate-900">You are all caught up</p>
              <p className="text-xs text-slate-500">Approval requests, reminders and export problems appear here.</p>
            </div>
          )}
          {query.data && query.data.items.length > 0 && (
            <ul className="max-h-[26rem] divide-y divide-slate-100 overflow-y-auto">
              {query.data.items.map((n) => {
                const { icon: Icon, tone } = KIND_ICONS[n.kind] ?? DEFAULT_KIND
                const isUnread = !n.read_at
                return (
                  <li key={n.id} className="relative">
                    <Link
                      to={n.link ?? '/'}
                      className={`flex gap-3 px-4 py-3 transition-colors hover:bg-slate-50 focus-visible:-outline-offset-2 ${isUnread ? 'bg-brand-50/70 dark:bg-brand-950/50' : ''}`}
                      onClick={() => {
                        setOpen(false)
                        if (isUnread) read.mutate(n.id)
                      }}
                    >
                      <span className={`mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg ${tone}`}>
                        <Icon className="size-4" aria-hidden="true" />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className={`block text-sm ${isUnread ? 'font-semibold text-slate-900' : 'font-medium text-slate-700'}`}>{prettyText(n.title)}</span>
                        <span className="mt-0.5 block text-xs text-slate-600">{prettyText(n.body)}</span>
                        <span className="mt-1 block text-[11px] text-slate-500" title={formatDateTime(n.created_at)}>
                          {relativeTime(n.created_at)}
                          {isUnread && <span className="sr-only"> · unread</span>}
                        </span>
                      </span>
                      {isUnread && <span aria-hidden="true" className="mt-2 size-2 shrink-0 rounded-full bg-accent-500" />}
                    </Link>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
