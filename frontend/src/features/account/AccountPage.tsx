import { useMutation } from '@tanstack/react-query'
import { Building2, KeyRound, Mail, Plus, ShieldCheck, UserRound } from 'lucide-react'
import { type FormEvent, type ReactNode, useState } from 'react'

import { BlueprintGrid } from '../../components/illustrations'
import { Button, ErrorState, PageHeader } from '../../components/ui'
import { api } from '../../lib/api/client'
import { type Me, ROLE_LABELS } from '../../lib/api/types'
import { useApplySession, useMe } from '../../lib/auth/session'

const input =
  'mt-1.5 block min-h-11 w-full rounded-lg border border-slate-300 bg-surface px-3 py-2 text-sm text-slate-900 shadow-sm transition-colors hover:border-slate-400 focus:border-brand-500 focus:ring-2 focus:ring-brand-500/25 focus:outline-none md:min-h-10'
const labelCls = 'block text-sm font-medium text-slate-700'
const TIMEZONES = ['America/New_York', 'America/Chicago', 'America/Denver', 'America/Phoenix', 'America/Los_Angeles', 'America/Anchorage', 'Pacific/Honolulu']

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]!.toUpperCase())
    .join('')
}

/** Settings-style section: title and explanation on the left, the form card on the right (lg+). */
function SettingsSection({ title, description, icon: Icon, children }: { title: string; description: ReactNode; icon: typeof KeyRound; children: ReactNode }) {
  return (
    <section aria-label={title} className="grid gap-4 border-t border-slate-200 pt-8 lg:grid-cols-[18rem_1fr] lg:gap-10">
      <div>
        <div className="flex items-center gap-2.5">
          <span className="flex size-8 items-center justify-center rounded-lg bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300">
            <Icon className="size-4" aria-hidden="true" />
          </span>
          <h2 className="text-base font-semibold text-slate-900">{title}</h2>
        </div>
        <p className="mt-2 text-sm text-slate-600">{description}</p>
      </div>
      <div className="min-w-0 rounded-xl border border-slate-200 bg-surface p-5 shadow-card sm:p-6">{children}</div>
    </section>
  )
}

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

  const org = me?.active_organization

  return (
    <div className="mx-auto max-w-5xl space-y-8">
      <PageHeader title="Your account" eyebrow="Settings" icon={UserRound} subtitle="Your profile, sign-in and organizations." />

      {me && (
        <section aria-label="Profile" className="relative overflow-hidden rounded-2xl bg-ink-900 p-5 text-white shadow-raised sm:p-6">
          <BlueprintGrid tone="onDark" />
          <div aria-hidden="true" className="pointer-events-none absolute -top-24 -right-16 size-64 rounded-full bg-brand-600/30 blur-3xl" />
          <div className="relative flex flex-wrap items-center gap-4">
            <span aria-hidden="true" className="flex size-14 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-accent-400 to-accent-600 text-lg font-semibold ring-4 ring-white/10">
              {initials(me.user.full_name)}
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate text-lg font-semibold">{me.user.full_name}</p>
              <p className="flex min-w-0 items-center gap-1.5 text-sm text-white/70">
                <Mail className="size-3.5 shrink-0" aria-hidden="true" />
                <span className="truncate">{me.user.email}</span>
              </p>
            </div>
            {org && (
              <dl className="flex flex-wrap gap-2 text-sm">
                <div className="rounded-lg bg-white/[0.07] px-3 py-2 ring-1 ring-white/10">
                  <dt className="text-[11px] font-medium tracking-wide text-white/55 uppercase">Organization</dt>
                  <dd className="font-medium">{org.organization_name}</dd>
                </div>
                <div className="rounded-lg bg-white/[0.07] px-3 py-2 ring-1 ring-white/10">
                  <dt className="text-[11px] font-medium tracking-wide text-white/55 uppercase">Role</dt>
                  <dd className="flex items-center gap-1.5 font-medium">
                    <ShieldCheck className="size-3.5 text-accent-400" aria-hidden="true" />
                    {ROLE_LABELS[org.role]}
                  </dd>
                </div>
              </dl>
            )}
          </div>
          {me.memberships.length > 1 && (
            <p className="relative mt-4 text-xs text-white/60">Member of {me.memberships.length} organizations; switch between them from the top bar.</p>
          )}
        </section>
      )}

      <SettingsSection
        title="Change password"
        icon={KeyRound}
        description="Use at least 12 characters. Changing it signs out your other sessions on every device."
      >
        <form className="grid gap-4 sm:grid-cols-2" onSubmit={onChange} noValidate>
          <label className={`${labelCls} sm:col-span-2`}>
            Current password
            <input name="current_password" type="password" autoComplete="current-password" className={`${input} sm:max-w-[calc(50%-0.5rem)]`} />
          </label>
          <label className={labelCls}>
            New password
            <input name="new_password" type="password" autoComplete="new-password" className={input} />
          </label>
          <label className={labelCls}>
            Repeat new password
            <input name="confirm" type="password" autoComplete="new-password" className={input} />
          </label>
          <div className="flex flex-wrap items-center gap-3 border-t border-slate-100 pt-4 sm:col-span-2">
            <Button type="submit" loading={change.isPending}>Change password</Button>
            {pwError && <p role="alert" className="text-sm text-red-800">{pwError}</p>}
            {change.isSuccess && <p role="status" className="text-sm text-green-800">Password changed. Your other sessions were signed out.</p>}
          </div>
        </form>
        {change.isError && <div className="mt-3"><ErrorState error={change.error} /></div>}
      </SettingsSection>

      <SettingsSection
        title="Create a new organization"
        icon={Building2}
        description="You become its owner. Default approval policies are installed; add people from Members."
      >
        <form className="grid gap-4 sm:grid-cols-2" onSubmit={onCreate}>
          <label className={labelCls}>
            Name
            <input name="name" required minLength={2} className={input} />
          </label>
          <label className={labelCls}>
            Legal name (optional)
            <input name="legal_name" className={input} />
          </label>
          <label className={labelCls}>
            Timezone
            <select name="timezone" defaultValue="America/Chicago" className={input}>
              {TIMEZONES.map((t) => <option key={t}>{t}</option>)}
            </select>
          </label>
          <div className="flex items-end border-t border-slate-100 pt-4 sm:col-span-2">
            <Button type="submit" icon={Plus} loading={create.isPending}>Create organization</Button>
          </div>
        </form>
        {create.isError && <div className="mt-3"><ErrorState error={create.error} /></div>}
      </SettingsSection>
    </div>
  )
}
