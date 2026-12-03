import { type FormEvent, useState } from 'react'
import { Navigate } from 'react-router'
import { z } from 'zod'

import { ApiError } from '../../lib/api/client'
import { useLogin, useMe } from '../../lib/auth/session'

const loginSchema = z.object({
  email: z.string().trim().min(3, 'Enter your email address').max(320),
  password: z.string().min(1, 'Enter your password').max(256),
})

type FieldErrors = Partial<Record<'email' | 'password', string>>

export function LoginPage() {
  const me = useMe()
  const login = useLogin()
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({})

  if (me.data) return <Navigate to="/" replace />

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const parsed = loginSchema.safeParse({ email: form.get('email'), password: form.get('password') })
    if (!parsed.success) {
      const errors: FieldErrors = {}
      for (const issue of parsed.error.issues) {
        const key = issue.path[0] as keyof FieldErrors
        errors[key] ??= issue.message
      }
      setFieldErrors(errors)
      return
    }
    setFieldErrors({})
    login.mutate(parsed.data)
  }

  const serverError =
    login.error instanceof ApiError
      ? login.error.message
      : login.error
        ? 'Sign-in failed. Please retry.'
        : null

  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <h1 className="text-xl font-semibold">Sign in</h1>
        <p className="mt-1 text-sm text-slate-600">Construction Operations Platform</p>

        <form className="mt-6 space-y-4" onSubmit={onSubmit} noValidate>
          <Field label="Email" name="email" type="email" autoComplete="username" error={fieldErrors.email} />
          <Field
            label="Password"
            name="password"
            type="password"
            autoComplete="current-password"
            error={fieldErrors.password}
          />
          {serverError && (
            <p role="alert" className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
              {serverError}
            </p>
          )}
          <button
            type="submit"
            disabled={login.isPending}
            className="w-full rounded bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {login.isPending ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
      </div>
    </main>
  )
}

function Field(props: { label: string; name: string; type: string; autoComplete: string; error?: string }) {
  const id = `login-${props.name}`
  const errorId = `${id}-error`
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-slate-700">
        {props.label}
      </label>
      <input
        id={id}
        name={props.name}
        type={props.type}
        autoComplete={props.autoComplete}
        aria-invalid={props.error ? true : undefined}
        aria-describedby={props.error ? errorId : undefined}
        className="mt-1 w-full rounded border border-slate-300 px-3 py-2 aria-[invalid]:border-red-500"
      />
      {props.error && (
        <p id={errorId} className="mt-1 text-sm text-red-700">
          {props.error}
        </p>
      )}
    </div>
  )
}
