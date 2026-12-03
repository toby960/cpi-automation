import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { api } from '../../lib/api/client'
import type { AppNotification } from '../../lib/api/types'
import { formatDate } from '../../lib/formatting/format'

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
  return (
    <div className="relative">
      <button
        type="button"
        aria-expanded={open}
        aria-haspopup="true"
        onClick={() => setOpen((o) => !o)}
        className="rounded border border-slate-300 px-3 py-1 hover:bg-slate-100"
      >
        Notifications{unread > 0 && <span className="ml-1 rounded-full bg-red-600 px-1.5 text-xs text-white" data-testid="unread-count">{unread}</span>}
      </button>
      {open && (
        <div role="dialog" aria-label="Notifications" className="absolute right-0 z-10 mt-2 w-80 rounded-lg border border-slate-200 bg-white p-2 shadow-lg">
          <div className="flex items-center justify-between px-2 py-1">
            <span className="font-medium">Notifications</span>
            {unread > 0 && <button type="button" className="text-xs underline" onClick={() => readAll.mutate()}>Mark all read</button>}
          </div>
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
                  {n.title}
                </Link>
                <p className="text-xs">{n.body}</p>
                <p className="text-xs text-slate-500">{formatDate(n.created_at)}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
