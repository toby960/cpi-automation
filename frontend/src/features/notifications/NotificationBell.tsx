import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { api } from '../../lib/api/client'
import type { AppNotification } from '../../lib/api/types'
import { formatDate, prettyText } from '../../lib/formatting/format'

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
        onClick={() => setOpen((o) => !o)}
        className="min-h-11 rounded border border-slate-300 px-3 py-1 text-sm hover:bg-slate-100 md:min-h-0"
      >
        Notifications{unread > 0 && <span className="ml-1 rounded-full bg-red-600 px-1.5 text-xs text-white" data-testid="unread-count">{unread}</span>}
      </button>
      {open && (
        <div
          id="notification-panel"
          ref={panel}
          tabIndex={-1}
          role="dialog"
          aria-label="Notifications"
          className="absolute right-0 z-30 mt-2 w-[min(22rem,calc(100vw-2rem))] rounded-lg border border-slate-200 bg-white p-2 shadow-lg focus:outline-none"
        >
          <div className="flex items-center justify-between px-2 py-1">
            <span className="font-medium">Notifications</span>
            {unread > 0 && <button type="button" className="min-h-11 text-xs underline md:min-h-0" onClick={() => readAll.mutate()}>Mark all read</button>}
          </div>
          {unread > shown && (
            <p className="px-2 pb-1 text-xs text-slate-600">
              {unread} unread; showing the latest {shown}. Use “Mark all read” once you have caught up.
            </p>
          )}
          {query.data && query.data.items.length === 0 && <p className="p-2 text-sm text-slate-600">Nothing yet.</p>}
          <ul className="max-h-96 overflow-y-auto">
            {query.data?.items.map((n) => (
              <li key={n.id} className={`rounded p-2 text-sm ${n.read_at ? 'text-slate-600' : 'bg-blue-50'}`}>
                <Link
                  to={n.link ?? '/'}
                  className="font-medium underline"
                  onClick={() => {
                    setOpen(false)
                    if (!n.read_at) read.mutate(n.id)
                  }}
                >
                  {prettyText(n.title)}
                </Link>
                <p className="text-xs">{prettyText(n.body)}</p>
                <p className="text-xs text-slate-500">{formatDate(n.created_at)}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
