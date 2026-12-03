import { useMutation } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'

import { Button, Card, ErrorState, PageHeader } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { Me } from '../../lib/api/types'
import { useApplySession, useMe } from '../../lib/auth/session'

export function AccountPage() {
  const { data: me } = useMe()
  const apply = useApplySession()
  const [pwError, setPwError] = useState<string | null>(null)
  const change = useMutation({
    mutationFn: (body: { current_password: string; new_password: string }) => api.post<Me>('/auth/change-password', body),
  })
  const create = useMutation({
    mutationFn: (body: { name: string; legal_name?: string; timezone: string }) => api.post<Me>('/organizations', body),
    onSuccess: (m) => apply(m),
  })

  function onChange(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    const next = String(f.get('new_password'))
    if (next.length < 12) return setPwError('Use at least 12 characters.')
    if (next !== String(f.get('confirm'))) return setPwError('The new passwords do not match.')
    setPwError(null)
    change.mutate({ current_password: String(f.get('current_password')), new_password: next })
    e.currentTarget.reset()
  }

  function onCreate(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    const legal = String(f.get('legal_name')).trim()
    create.mutate({ name: String(f.get('name')).trim(), timezone: String(f.get('timezone')), ...(legal ? { legal_name: legal } : {}) })
  }

  return (
    <section className="space-y-4">
      <PageHeader title="Your account" subtitle={me ? `${me.user.full_name} · ${me.user.email}` : undefined} />
      <Card title="Change password">
        <form className="flex flex-wrap items-end gap-3" onSubmit={onChange} noValidate>
          <label className="text-sm"><span className="block text-slate-700">Current password</span><input name="current_password" type="password" autoComplete="current-password" className="mt-1 rounded border border-slate-300 px-2 py-1.5" /></label>
          <label className="text-sm"><span className="block text-slate-700">New password</span><input name="new_password" type="password" autoComplete="new-password" className="mt-1 rounded border border-slate-300 px-2 py-1.5" /></label>
          <label className="text-sm"><span className="block text-slate-700">Repeat new password</span><input name="confirm" type="password" autoComplete="new-password" className="mt-1 rounded border border-slate-300 px-2 py-1.5" /></label>
          <Button type="submit" disabled={change.isPending}>Change password</Button>
        </form>
        {pwError && <p role="alert" className="mt-2 text-sm text-red-800">{pwError}</p>}
        {change.isError && <ErrorState error={change.error} />}
        {change.isSuccess && <p role="status" className="mt-2 text-sm text-green-800">Password changed. Your other sessions were signed out.</p>}
      </Card>
      <Card title="Create a new organization">
        <p className="mb-2 text-sm text-slate-600">You become its owner. Default approval policies are installed; add people from Members.</p>
        <form className="flex flex-wrap items-end gap-3" onSubmit={onCreate}>
          <label className="text-sm"><span className="block text-slate-700">Name</span><input name="name" required minLength={2} className="mt-1 w-56 rounded border border-slate-300 px-2 py-1.5" /></label>
          <label className="text-sm"><span className="block text-slate-700">Legal name (optional)</span><input name="legal_name" className="mt-1 w-56 rounded border border-slate-300 px-2 py-1.5" /></label>
          <label className="text-sm"><span className="block text-slate-700">Timezone</span>
            <select name="timezone" defaultValue="America/Chicago" className="mt-1 rounded border border-slate-300 px-2 py-1.5">
              {['America/New_York', 'America/Chicago', 'America/Denver', 'America/Phoenix', 'America/Los_Angeles', 'America/Anchorage', 'Pacific/Honolulu'].map((t) => <option key={t}>{t}</option>)}
            </select>
          </label>
          <Button type="submit" disabled={create.isPending}>Create organization</Button>
        </form>
        {create.isError && <ErrorState error={create.error} />}
      </Card>
    </section>
  )
}
