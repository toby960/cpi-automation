import { useMutation } from '@tanstack/react-query'
import { CircleCheck, KeyRound, type LucideIcon, TriangleAlert, UserPlus } from 'lucide-react'
import { type FormEvent, useState } from 'react'
import { Link, Navigate } from 'react-router'

import { ErrorState } from '../../components/ui'
import { usePageTitle } from '../../components/usePageTitle'
import { api } from '../../lib/api/client'
import type { Me } from '../../lib/api/types'
import { useApplySession } from '../../lib/auth/session'
import { AuthLayout, authButton, authInput } from '../auth/AuthLayout'

const MIN = 12

/** The token travels in the URL fragment, which the browser never sends to a server. */
function tokenFromHash(): string {
  return new URLSearchParams(window.location.hash.slice(1)).get('token') ?? ''
}

function Shell({ title, subtitle, icon: Icon, children }: { title: string; subtitle: string; icon: LucideIcon; children: React.ReactNode }) {
  usePageTitle(title)
  return (
    <AuthLayout>
      <div className="rounded-2xl border border-slate-200 bg-surface p-6 shadow-raised sm:p-8">
        <span className="flex size-11 items-center justify-center rounded-xl bg-brand-50 text-brand-700 ring-1 ring-brand-600/10 dark:bg-brand-950 dark:text-brand-300">
          <Icon className="size-5" aria-hidden="true" />
        </span>
        <h1 className="mt-5 text-2xl font-semibold tracking-tight text-slate-900">{title}</h1>
        <p className="mt-1 text-sm text-slate-600">{subtitle}</p>
        {children}
      </div>
    </AuthLayout>
  )
}

const label = 'block text-sm font-medium text-slate-700'

function Incomplete({ children }: { children: React.ReactNode }) {
  return (
    <div className="mt-6 flex gap-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
      <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <p>{children}</p>
    </div>
  )
}

function PasswordFields({ error }: { error: string | null }) {
  return (
    <>
      <label className={label}>
        New password (at least {MIN} characters)
        <input name="password" type="password" autoComplete="new-password" className={authInput} />
      </label>
      <label className={label}>
        Repeat password
        <input name="confirm" type="password" autoComplete="new-password" className={authInput} />
      </label>
      {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
    </>
  )
}

function checkPasswords(f: FormData, required: boolean): string | null {
  const p = String(f.get('password') ?? '')
  if (!p && !required) return null
  if (p.length < MIN) return `Use at least ${MIN} characters.`
  if (p !== String(f.get('confirm') ?? '')) return 'The passwords do not match.'
  return null
}

export function AcceptInvitePage() {
  const [token] = useState(tokenFromHash)
  const [error, setError] = useState<string | null>(null)
  const [existing, setExisting] = useState(false)
  const apply = useApplySession()
  const accept = useMutation({
    mutationFn: (body: { token: string; password?: string; full_name?: string }) => api.post<Me>('/auth/accept-invite', body),
    onSuccess: (me) => apply(me),
  })
  if (accept.isSuccess) return <Navigate to="/" replace />
  function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    // An existing account joins with its current password (checked by the server); a new one sets a password.
    const problem = existing ? (String(f.get('password') ?? '') ? null : 'Enter the current password of your existing account.') : checkPasswords(f, false)
    setError(problem)
    if (problem) return
    const password = String(f.get('password') ?? '')
    const name = String(f.get('full_name') ?? '').trim()
    accept.mutate({ token, ...(password ? { password } : {}), ...(name ? { full_name: name } : {}) })
  }
  return (
    <Shell title="Accept your invitation" subtitle="Join your team’s workspace on the Construction Operations Platform." icon={UserPlus}>
      {!token ? <Incomplete>This link is incomplete. Ask your administrator for a new invitation.</Incomplete> : (
        <form className="mt-6 space-y-5" onSubmit={onSubmit} noValidate>
          <fieldset>
            <legend className="text-sm font-medium text-slate-700">Do you already have an account with this email?</legend>
            <div className="mt-2 grid gap-2">
              {([
                [false, 'No, I’m new here: choose a password'],
                [true, 'Yes: enter its current password'],
              ] as const).map(([value, text]) => (
                <label
                  key={String(value)}
                  className={`flex min-h-11 cursor-pointer items-center gap-3 rounded-lg border px-3 py-2 text-sm transition-colors ${
                    existing === value ? 'border-brand-500 bg-brand-50 text-brand-900 dark:bg-brand-950 dark:text-brand-100' : 'border-slate-200 text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  <input type="radio" name="account" className="size-4 accent-brand-600" checked={existing === value} onChange={() => { setExisting(value); setError(null) }} />
                  {text}
                </label>
              ))}
            </div>
          </fieldset>
          {!existing && (
            <label className={label}>
              Your name (optional)
              <input name="full_name" autoComplete="name" className={authInput} />
            </label>
          )}
          {existing ? (
            <>
              <label className={label}>
                Current password of your existing account
                <input name="password" type="password" autoComplete="current-password" className={authInput} />
              </label>
              {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
            </>
          ) : (
            <PasswordFields error={error} />
          )}
          {accept.isError && <ErrorState error={accept.error} />}
          <button type="submit" disabled={accept.isPending} className={authButton}>Join organization</button>
        </form>
      )}
    </Shell>
  )
}

export function ResetPasswordPage() {
  const [token] = useState(tokenFromHash)
  const [error, setError] = useState<string | null>(null)
  const reset = useMutation({ mutationFn: (password: string) => api.post('/auth/reset-password', { token, password }) })
  function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    const problem = checkPasswords(f, true)
    setError(problem)
    if (!problem) reset.mutate(String(f.get('password')))
  }
  return (
    <Shell title="Set a new password" subtitle="Choose a password of at least 12 characters. A short sentence works well." icon={KeyRound}>
      {reset.isSuccess ? (
        <div role="status" className="mt-6 flex gap-3 rounded-lg border border-green-200 bg-green-50 p-3 text-sm text-green-900">
          <CircleCheck className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <p>Your password was changed and every existing session was signed out. <Link to="/login" className="font-medium underline">Sign in</Link></p>
        </div>
      ) : !token ? <Incomplete>This link is incomplete. Ask your administrator for a new one.</Incomplete> : (
        <form className="mt-6 space-y-5" onSubmit={onSubmit} noValidate>
          <PasswordFields error={error} />
          {reset.isError && <ErrorState error={reset.error} />}
          <button type="submit" disabled={reset.isPending} className={authButton}>Set password</button>
        </form>
      )}
    </Shell>
  )
}
