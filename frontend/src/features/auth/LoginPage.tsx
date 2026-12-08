import { ArrowRight, Loader2, LockKeyhole } from 'lucide-react'
import { type FormEvent, useRef, useState } from 'react'
import { Navigate } from 'react-router'
import { z } from 'zod'

import { usePageTitle } from '../../components/usePageTitle'
import { ApiError } from '../../lib/api/client'
import { useLogin, useMe } from '../../lib/auth/session'
import { AuthLayout, authButton, authInput } from './AuthLayout'

const loginSchema = z.object({
  email: z.string().trim().min(3, 'Enter your email address').max(320),
  password: z.string().min(1, 'Enter your password').max(256),
})

type FieldErrors = Partial<Record<'email' | 'password', string>>

/** Fictional seeded users (backend/app/seed/demo.py). Shown in development builds, and in a
 * hosted-demo build (VITE_SHOW_DEMO_ACCOUNTS=true). Never in a customer deployment. */
const SHOW_DEMO_ACCOUNTS = import.meta.env.DEV || import.meta.env.VITE_SHOW_DEMO_ACCOUNTS === 'true'

const DEMO_ACCOUNTS: { name: string; role: string; email: string }[] = [
  { name: 'Olivia Owner', role: 'Owner', email: 'olivia.owner@abc-construction.example' },
  { name: 'Frank Finance', role: 'Finance controller', email: 'frank.finance@abc-construction.example' },
  { name: 'Alex AP', role: 'AP specialist', email: 'alex.ap@abc-construction.example' },
  { name: 'Priya Procurement', role: 'Procurement', email: 'priya.procurement@abc-construction.example' },
  { name: 'Morgan PM', role: 'Project manager', email: 'morgan.pm@abc-construction.example' },
  { name: 'Sam Site', role: 'Site supervisor', email: 'sam.site@abc-construction.example' },
  { name: 'Ari Auditor', role: 'Auditor', email: 'ari.auditor@abc-construction.example' },
]

export function LoginPage() {
  const me = useMe()
  const login = useLogin()
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({})
  const emailRef = useRef<HTMLInputElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)
  const [picked, setPicked] = useState<string | null>(null)
  usePageTitle('Sign in')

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

  function pickDemo(email: string) {
    if (emailRef.current) emailRef.current.value = email
    setPicked(email)
    setFieldErrors((e) => ({ ...e, email: undefined }))
    passwordRef.current?.focus()
  }

  const serverError =
    login.error instanceof ApiError
      ? login.error.message
      : login.error
        ? 'Sign-in failed. Please retry.'
        : null

  return (
    <AuthLayout footer={<>Demonstration product · all companies, people and amounts are fictional</>}>
      <div className="rounded-2xl border border-slate-200 bg-surface p-6 shadow-raised sm:p-8">
        <span className="flex size-11 items-center justify-center rounded-xl bg-brand-50 text-brand-700 ring-1 ring-brand-600/10 dark:bg-brand-950 dark:text-brand-300">
          <LockKeyhole className="size-5" aria-hidden="true" />
        </span>
        <h1 className="mt-5 text-2xl font-semibold tracking-tight text-slate-900">Sign in</h1>
        <p className="mt-1 text-sm text-slate-600">Welcome back to the Construction Operations Platform.</p>

        <form className="mt-7 space-y-5" onSubmit={onSubmit} noValidate>
          <Field ref={emailRef} label="Email" name="email" type="email" autoComplete="username" placeholder="you@company.com" error={fieldErrors.email} />
          <Field
            ref={passwordRef}
            label="Password"
            name="password"
            type="password"
            autoComplete="current-password"
            placeholder="••••••••••••"
            error={fieldErrors.password}
          />
          {serverError && (
            <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
              {serverError}
            </p>
          )}
          <button type="submit" disabled={login.isPending} className={authButton}>
            {login.isPending ? (
              <>
                <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                Signing in…
              </>
            ) : (
              <>
                Sign in
                <ArrowRight className="size-4" aria-hidden="true" />
              </>
            )}
          </button>
        </form>
      </div>

      {SHOW_DEMO_ACCOUNTS && (
        <section aria-labelledby="demo-accounts-heading" className="mt-6">
          <div className="flex items-center gap-3">
            <span className="h-px flex-1 bg-slate-200" aria-hidden="true" />
            <h2 id="demo-accounts-heading" className="text-xs font-semibold tracking-wide text-slate-500 uppercase">
              Demo accounts
            </h2>
            <span className="h-px flex-1 bg-slate-200" aria-hidden="true" />
          </div>
          <p className="mt-2 text-center text-xs text-slate-500">Fictional demo users. Picks the user; you still type the password.</p>
          <ul className="mt-3 flex flex-wrap justify-center gap-2">
            {DEMO_ACCOUNTS.map((a) => (
              <li key={a.email}>
                <button
                  type="button"
                  aria-pressed={picked === a.email}
                  onClick={() => pickDemo(a.email)}
                  className={`inline-flex min-h-11 items-center gap-2 rounded-full border py-1 pr-3 pl-1 text-left text-xs transition-colors md:min-h-9 ${
                    picked === a.email
                      ? 'border-brand-500 bg-brand-50 text-brand-800 dark:bg-brand-950 dark:text-brand-200'
                      : 'border-slate-200 bg-surface text-slate-700 hover:border-slate-300 hover:bg-slate-50'
                  }`}
                >
                  <span aria-hidden="true" className="flex size-7 items-center justify-center rounded-full bg-gradient-to-br from-ink-700 to-ink-900 text-[10px] font-semibold text-white">
                    {a.name.split(' ').map((p) => p[0]).join('')}
                  </span>
                  <span>
                    <span className="block font-medium">{a.name}</span>
                    <span className="block text-[10px] text-slate-500">{a.role}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </AuthLayout>
  )
}

function Field(props: {
  label: string
  name: string
  type: string
  autoComplete: string
  placeholder?: string
  error?: string
  ref?: React.Ref<HTMLInputElement>
}) {
  const id = `login-${props.name}`
  const errorId = `${id}-error`
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-slate-700">
        {props.label}
      </label>
      <input
        ref={props.ref}
        id={id}
        name={props.name}
        type={props.type}
        autoComplete={props.autoComplete}
        placeholder={props.placeholder}
        aria-invalid={props.error ? true : undefined}
        aria-describedby={props.error ? errorId : undefined}
        className={authInput}
      />
      {props.error && (
        <p id={errorId} className="mt-1.5 text-sm text-red-700">
          {props.error}
        </p>
      )}
    </div>
  )
}
