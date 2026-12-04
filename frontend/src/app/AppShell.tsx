import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router'

import { NotificationBell } from '../features/notifications/NotificationBell'
import { OUTAGE_MESSAGE, isOutage } from '../lib/api/errors'
import { ROLE_LABELS, type Me } from '../lib/api/types'
import { useLogout, useSwitchOrganization } from '../lib/auth/session'
import { visibleNav } from './nav'

/** Shows a banner while API calls fail because the server cannot be reached (UI-12). */
function useApiOutage(): boolean {
  const qc = useQueryClient()
  const [down, setDown] = useState(false)
  useEffect(
    () =>
      qc.getQueryCache().subscribe((event) => {
        if (event.type !== 'updated') return
        const { status, error } = event.query.state
        if (status === 'error' && isOutage(error)) setDown(true)
        else if (status === 'success' && event.action.type === 'success') setDown(false)
      }),
    [qc],
  )
  return down
}

export function AppShell({ me }: { me: Me }) {
  const logout = useLogout()
  const switchOrg = useSwitchOrganization()
  const org = me.active_organization
  const permissions = new Set(org?.permissions ?? [])
  const groups = visibleNav(permissions, org?.role)
  const { pathname } = useLocation()
  const [menuOpen, setMenuOpen] = useState(false)
  // Close the phone menu when the route changes (state adjusted during render, not in an effect).
  const [menuPath, setMenuPath] = useState(pathname)
  if (menuPath !== pathname) {
    setMenuPath(pathname)
    setMenuOpen(false)
  }
  const menuButton = useRef<HTMLButtonElement>(null)
  const main = useRef<HTMLElement>(null)
  const lastPath = useRef(pathname)
  const outage = useApiOutage()

  // On navigation: move focus to the new page so screen readers start there (UI-19).
  useEffect(() => {
    // Compare paths (not "first run") so React StrictMode's double effect does not steal focus on load.
    if (lastPath.current === pathname) return
    lastPath.current = pathname
    main.current?.focus({ preventScroll: true })
    window.scrollTo?.(0, 0)
  }, [pathname])

  useEffect(() => {
    if (!menuOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setMenuOpen(false)
        menuButton.current?.focus()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [menuOpen])

  return (
    <div className="min-h-screen">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2 focus:shadow"
      >
        Skip to main content
      </a>
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-x-3 gap-y-2 px-4 py-2 md:py-3">
          <div className="flex min-w-0 items-center gap-2">
            <Link to="/" className="font-semibold">Construction Ops</Link>
            {org?.is_demo && (
              <span className="rounded bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900">
                Demo data (fictional)
              </span>
            )}
          </div>
          <div className="flex items-center gap-2 md:order-last">
            {org && <NotificationBell />}
            <button
              ref={menuButton}
              type="button"
              className="min-h-11 rounded border border-slate-300 px-3 text-sm font-medium hover:bg-slate-100 md:hidden"
              aria-expanded={menuOpen}
              aria-controls="main-nav user-menu"
              onClick={() => setMenuOpen((o) => !o)}
            >
              {menuOpen ? 'Close menu' : 'Menu'}
            </button>
          </div>
          <div
            id="user-menu"
            className={`${menuOpen ? 'flex' : 'hidden'} w-full flex-wrap items-center gap-3 border-t border-slate-100 pt-2 text-sm md:flex md:w-auto md:border-0 md:pt-0`}
          >
            {me.memberships.length > 1 ? (
              <label className="flex items-center gap-2">
                <span className="text-slate-600">Organization</span>
                <select
                  className="min-h-11 rounded border border-slate-300 px-2 py-1 md:min-h-0"
                  value={org?.organization_id ?? ''}
                  disabled={switchOrg.isPending}
                  onChange={(e) => switchOrg.mutate(e.target.value)}
                >
                  {me.memberships.map((m) => (
                    <option key={m.organization_id} value={m.organization_id}>
                      {m.organization_name}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <span data-testid="org-name" className="font-medium">
                {org?.organization_name ?? 'No organization'}
              </span>
            )}
            <span className="text-slate-600">
              {me.user.full_name}
              {org && <> · {ROLE_LABELS[org.role]}</>}
            </span>
            <Link to="/account" className="inline-flex min-h-11 items-center rounded border border-slate-300 px-3 py-1 hover:bg-slate-100 md:min-h-0">Account</Link>
            <button
              type="button"
              onClick={() => logout.mutate()}
              disabled={logout.isPending}
              className="min-h-11 rounded border border-slate-300 px-3 py-1 hover:bg-slate-100 md:min-h-0"
            >
              Sign out
            </button>
          </div>
        </div>
        {logout.isError && (
          <p role="alert" className="mx-auto max-w-7xl px-4 pb-2 text-sm text-red-700">
            Sign-out failed: {logout.error.message} Please retry.
          </p>
        )}
        {switchOrg.isError && (
          <p role="alert" className="mx-auto max-w-7xl px-4 pb-2 text-sm text-red-700">
            Could not switch organization: {switchOrg.error.message}
          </p>
        )}
      </header>
      {outage && (
        <div role="alert" className="border-b border-amber-300 bg-amber-50">
          <p className="mx-auto max-w-7xl px-4 py-2 text-sm text-amber-950">{OUTAGE_MESSAGE} Pages will refresh when you retry.</p>
        </div>
      )}

      <div className="mx-auto flex max-w-7xl flex-col gap-4 px-4 py-4 md:flex-row md:gap-6 md:py-6">
        <nav id="main-nav" aria-label="Main" className={`${menuOpen ? 'block' : 'hidden'} md:block md:w-52 md:shrink-0`}>
          {groups.map((g, i) => (
            <div key={g.heading ?? `group-${i}`} className={i > 0 ? 'mt-3' : undefined}>
              {g.heading && (
                <p id={`nav-${i}`} className="px-3 pb-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">
                  {g.heading}
                </p>
              )}
              <ul className="grid grid-cols-1 gap-0.5 sm:grid-cols-2 md:grid-cols-1" aria-labelledby={g.heading ? `nav-${i}` : undefined}>
                {g.items.map((item) => (
                  <li key={item.to}>
                    <NavLink
                      to={item.to}
                      end={item.to === '/'}
                      className={({ isActive }) =>
                        `flex min-h-11 items-center rounded px-3 text-sm md:min-h-0 md:py-2 ${isActive ? 'bg-blue-50 font-medium text-blue-800' : 'text-slate-700 hover:bg-slate-100'}`
                      }
                    >
                      {item.label}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
        <main id="main-content" ref={main} tabIndex={-1} className="min-w-0 flex-1 focus:outline-none">
          {org ? (
            <Outlet />
          ) : (
            <p className="rounded border border-slate-200 bg-white p-4">
              Your account is not a member of any active organization. Ask an administrator for access.
            </p>
          )}
        </main>
      </div>
    </div>
  )
}
