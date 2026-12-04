import { useMutation } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'
import { Link, Navigate } from 'react-router'

import { ErrorState } from '../../components/ui'
import { api } from '../../lib/api/client'
import type { Me } from '../../lib/api/types'
import { useApplySession } from '../../lib/auth/session'

const MIN = 12

/** The token travels in the URL fragment, which the browser never sends to a server. */
function tokenFromHash(): string {
  return new URLSearchParams(window.location.hash.slice(1)).get('token') ?? ''
}

function Shell({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <h1 className="text-xl font-semibold">{title}</h1>
        {children}
      </div>
    </main>
  )
}

function PasswordFields({ error }: { error: string | null }) {
  return (
    <>
      <label className="block text-sm">
        <span className="block font-medium text-slate-700">New password (at least {MIN} characters)</span>
        <input name="password" type="password" autoComplete="new-password" className="mt-1 w-full rounded border border-slate-300 px-3 py-2" />
      </label>
      <label className="block text-sm">
        <span className="block font-medium text-slate-700">Repeat password</span>
        <input name="confirm" type="password" autoComplete="new-password" className="mt-1 w-full rounded border border-slate-300 px-3 py-2" />
      </label>
      {error && <p role="alert" className="text-sm text-red-800">{error}</p>}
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
    <Shell title="Accept your invitation">
      {!token ? <p className="mt-3 text-sm">This link is incomplete. Ask your administrator for a new invitation.</p> : (
        <form className="mt-4 space-y-3" onSubmit={onSubmit} noValidate>
          <fieldset className="space-y-1 text-sm">
            <legend className="font-medium text-slate-700">Do you already have an account with this email?</legend>
            <label className="flex items-center gap-2"><input type="radio" name="account" checked={!existing} onChange={() => { setExisting(false); setError(null) }} /> No, I'm new here: choose a password</label>
            <label className="flex items-center gap-2"><input type="radio" name="account" checked={existing} onChange={() => { setExisting(true); setError(null) }} /> Yes: enter its current password</label>
          </fieldset>
          {!existing && (
            <label className="block text-sm">
              <span className="block font-medium text-slate-700">Your name (optional)</span>
              <input name="full_name" autoComplete="name" className="mt-1 w-full rounded border border-slate-300 px-3 py-2" />
            </label>
          )}
          {existing ? (
            <>
              <label className="block text-sm">
                <span className="block font-medium text-slate-700">Current password of your existing account</span>
                <input name="password" type="password" autoComplete="current-password" className="mt-1 w-full rounded border border-slate-300 px-3 py-2" />
              </label>
              {error && <p role="alert" className="text-sm text-red-800">{error}</p>}
            </>
          ) : (
            <PasswordFields error={error} />
          )}
          {accept.isError && <ErrorState error={accept.error} />}
          <button type="submit" disabled={accept.isPending} className="w-full rounded bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800 disabled:opacity-60">Join organization</button>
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
    <Shell title="Set a new password">
      {reset.isSuccess ? (
        <p className="mt-3 text-sm" role="status">Your password was changed and every existing session was signed out. <Link to="/login" className="text-blue-800 underline">Sign in</Link></p>
      ) : !token ? <p className="mt-3 text-sm">This link is incomplete. Ask your administrator for a new one.</p> : (
        <form className="mt-4 space-y-3" onSubmit={onSubmit} noValidate>
          <PasswordFields error={error} />
          {reset.isError && <ErrorState error={reset.error} />}
          <button type="submit" disabled={reset.isPending} className="w-full rounded bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800 disabled:opacity-60">Set password</button>
        </form>
      )}
    </Shell>
  )
}
