import { useQueryClient } from '@tanstack/react-query'
import { ChevronsLeft, ChevronsRight, LogOut, Menu as MenuIcon, Monitor, Moon, Search, Sun, UserRound, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router'

import { CommandPalette } from '../components/CommandPalette'
import { BlueprintGrid, LogoMark } from '../components/illustrations'
import { NotificationBell } from '../features/notifications/NotificationBell'
import { OUTAGE_MESSAGE, isOutage } from '../lib/api/errors'
import { ROLE_LABELS, type Me } from '../lib/api/types'
import { useLogout, useSwitchOrganization } from '../lib/auth/session'
import { type ThemePreference, useTheme } from '../lib/theme/theme'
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

function usePersistentFlag(key: string): [boolean, (v: boolean) => void] {
  const [value, setValue] = useState(() => {
    try {
      return window.localStorage.getItem(key) === '1'
    } catch {
      return false
    }
  })
  const set = (v: boolean) => {
    setValue(v)
    try {
      window.localStorage.setItem(key, v ? '1' : '0')
    } catch {
      /* storage unavailable */
    }
  }
  return [value, set]
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]!.toUpperCase())
    .join('')
}

const THEME_OPTIONS: { value: ThemePreference; label: string; icon: typeof Sun }[] = [
  { value: 'light', label: 'Light', icon: Sun },
  { value: 'dark', label: 'Dark', icon: Moon },
  { value: 'system', label: 'System', icon: Monitor },
]

/** Three-way theme switch (light / dark / follow the system). */
function ThemeSwitch() {
  const { preference, setPreference } = useTheme()
  return (
    <div role="radiogroup" aria-label="Colour theme" className="flex items-center rounded-lg border border-slate-200 bg-surface p-0.5">
      {THEME_OPTIONS.map(({ value, label, icon: Icon }) => (
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={preference === value}
          title={`${label} theme`}
          onClick={() => setPreference(value)}
          className={`flex size-8 items-center justify-center rounded-md transition-colors ${preference === value ? 'bg-brand-600 text-white shadow-sm' : 'text-slate-500 hover:bg-slate-100 hover:text-slate-800'}`}
        >
          <Icon className="size-4" aria-hidden="true" />
          <span className="sr-only">{label}</span>
        </button>
      ))}
    </div>
  )
}

export function AppShell({ me }: { me: Me }) {
  const logout = useLogout()
  const switchOrg = useSwitchOrganization()
  const org = me.active_organization
  const permissions = new Set(org?.permissions ?? [])
  const groups = visibleNav(permissions, org?.role)
  const { pathname } = useLocation()
  const [menuOpen, setMenuOpen] = useState(false)
  const [collapsed, setCollapsed] = usePersistentFlag('cpa-nav-collapsed')
  const [paletteOpen, setPaletteOpen] = useState(false)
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

  // ⌘K / Ctrl+K opens the command palette anywhere.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPaletteOpen((o) => !o)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  const rail = collapsed && !menuOpen
  const roleLabel = org ? ROLE_LABELS[org.role] : null

  return (
    <div className="min-h-screen">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[60] focus:rounded-lg focus:bg-surface focus:px-3 focus:py-2 focus:shadow-raised"
      >
        Skip to main content
      </a>

      {/* Phone backdrop behind the drawer */}
      {menuOpen && <div className="fixed inset-0 z-30 bg-ink-950/50 backdrop-blur-[2px] lg:hidden animate-fade-in" onClick={() => setMenuOpen(false)} aria-hidden="true" />}

      {/* Sidebar: drawer on phones, fixed rail/panel on large screens. */}
      <aside
        id="main-nav-panel"
        className={`${menuOpen ? 'flex animate-slide-up' : 'hidden'} fixed inset-y-0 left-0 z-40 w-72 flex-col overflow-hidden bg-ink-900 text-white/75 lg:flex ${rail ? 'lg:w-[4.75rem]' : 'lg:w-64'} transition-[width] duration-200`}
      >
        <BlueprintGrid tone="onDark" />
        <div className="relative flex h-16 shrink-0 items-center gap-3 border-b border-white/10 px-4">
          <LogoMark className="size-9 shrink-0" />
          {!rail && (
            <Link to="/" className="min-w-0 leading-tight">
              <span className="block truncate text-[15px] font-semibold text-white">Construction Ops</span>
              <span className="block truncate text-[11px] font-medium tracking-wider text-accent-400 uppercase">Procure · Pay · Prove</span>
            </Link>
          )}
          <button
            type="button"
            className="ml-auto flex size-9 items-center justify-center rounded-lg text-white/55 hover:bg-white/10 hover:text-white lg:hidden"
            onClick={() => {
              setMenuOpen(false)
              menuButton.current?.focus()
            }}
          >
            <X className="size-5" aria-hidden="true" />
            <span className="sr-only">Close navigation</span>
          </button>
        </div>

        <nav id="main-nav" aria-label="Main" className="relative flex-1 overflow-y-auto px-3 py-4">
          {groups.map((g, i) => (
            <div key={g.heading ?? `group-${i}`} className={i > 0 ? 'mt-5' : undefined}>
              {g.heading && !rail && (
                <p id={`nav-${i}`} className="px-3 pb-1.5 text-[11px] font-semibold tracking-wider text-white/45 uppercase">
                  {g.heading}
                </p>
              )}
              {g.heading && rail && <div className="mx-3 mb-2 border-t border-white/10" aria-hidden="true" />}
              <ul className="space-y-0.5" aria-labelledby={g.heading && !rail ? `nav-${i}` : undefined}>
                {g.items.map((item) => {
                  const Icon = item.icon
                  return (
                    <li key={item.to}>
                      <NavLink
                        to={item.to}
                        end={item.to === '/'}
                        title={rail ? item.label : undefined}
                        className={({ isActive }) =>
                          `group relative flex min-h-11 items-center gap-3 rounded-lg px-3 text-sm transition-colors lg:min-h-10 ${rail ? 'lg:justify-center lg:px-0' : ''} ${
                            isActive ? 'bg-white/10 font-medium text-white' : 'text-white/75 hover:bg-white/5 hover:text-white'
                          }`
                        }
                      >
                        {({ isActive }) => (
                          <>
                            {isActive && <span aria-hidden="true" className="absolute inset-y-2 left-0 w-1 rounded-r bg-accent-500" />}
                            <Icon className={`size-[18px] shrink-0 ${isActive ? 'text-accent-400' : 'text-white/55 group-hover:text-white/90'}`} aria-hidden="true" />
                            <span className={rail ? 'lg:sr-only' : 'truncate'}>{item.label}</span>
                          </>
                        )}
                      </NavLink>
                    </li>
                  )
                })}
              </ul>
            </div>
          ))}
        </nav>

        {/* User card */}
        <div className="relative shrink-0 border-t border-white/10 p-3">
          <div className={`flex items-center gap-3 rounded-lg p-2 ${rail ? 'lg:justify-center' : ''}`}>
            <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-accent-400 to-accent-600 text-sm font-semibold text-white ring-2 ring-white/10" aria-hidden="true">
              {initials(me.user.full_name)}
            </span>
            <p className="sr-only">
              {me.user.full_name}
              {roleLabel ? ` · ${roleLabel}` : ''}
            </p>
            <div className={`min-w-0 ${rail ? 'lg:hidden' : ''}`} aria-hidden="true">
              <p className="truncate text-sm font-medium text-white">{me.user.full_name}</p>
              <p className="truncate text-xs text-white/55">{roleLabel ?? 'No organization'}</p>
            </div>
          </div>
          <div className={`mt-1 flex gap-1 ${rail ? 'lg:flex-col' : ''}`}>
            <Link
              to="/account"
              title="Account"
              className="flex min-h-10 flex-1 items-center justify-center gap-2 rounded-lg text-xs font-medium text-white/75 hover:bg-white/10 hover:text-white"
            >
              <UserRound className="size-4" aria-hidden="true" />
              <span className={rail ? 'lg:sr-only' : ''}>Account</span>
            </Link>
            <button
              type="button"
              title="Sign out"
              onClick={() => logout.mutate()}
              disabled={logout.isPending}
              className="flex min-h-10 flex-1 items-center justify-center gap-2 rounded-lg text-xs font-medium text-white/75 hover:bg-white/10 hover:text-white disabled:opacity-50"
            >
              <LogOut className="size-4" aria-hidden="true" />
              <span className={rail ? 'lg:sr-only' : ''}>Sign out</span>
            </button>
          </div>
          <button
            type="button"
            onClick={() => setCollapsed(!collapsed)}
            className="mt-1 hidden min-h-9 w-full items-center justify-center gap-2 rounded-lg text-xs text-white/45 hover:bg-white/5 hover:text-white/90 lg:flex"
            aria-pressed={collapsed}
          >
            {collapsed ? <ChevronsRight className="size-4" aria-hidden="true" /> : <ChevronsLeft className="size-4" aria-hidden="true" />}
            <span className={rail ? 'sr-only' : ''}>{collapsed ? 'Expand sidebar' : 'Collapse sidebar'}</span>
          </button>
        </div>
      </aside>

      <div className={`flex min-h-screen flex-col transition-[padding] duration-200 ${collapsed ? 'lg:pl-[4.75rem]' : 'lg:pl-64'}`}>
        {/* Top bar */}
        <header className="sticky top-0 z-20 border-b border-slate-200 bg-surface/85 backdrop-blur-md">
          <div className="flex h-16 items-center gap-3 px-4 sm:px-6">
            <button
              ref={menuButton}
              type="button"
              className="flex min-h-11 items-center gap-2 rounded-lg border border-slate-300 px-3 text-sm font-medium text-slate-700 hover:bg-slate-100 lg:hidden"
              aria-expanded={menuOpen}
              aria-controls="main-nav-panel"
              onClick={() => setMenuOpen((o) => !o)}
            >
              <MenuIcon className="size-4" aria-hidden="true" />
              {menuOpen ? 'Close menu' : 'Menu'}
            </button>

            <div className="flex min-w-0 items-center gap-2">
              {me.memberships.length > 1 ? (
                <label className="flex items-center gap-2 text-sm">
                  <span className="sr-only text-slate-500 sm:not-sr-only">Organization</span>
                  <select
                    className="min-h-10 max-w-[12rem] rounded-lg border border-slate-300 px-2 py-1 text-sm font-medium sm:max-w-none"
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
                <span data-testid="org-name" className="hidden truncate text-sm font-semibold text-slate-900 sm:block">
                  {org?.organization_name ?? 'No organization'}
                </span>
              )}
              {org?.is_demo && (
                <span className="hidden shrink-0 items-center gap-1 rounded-full bg-accent-50 px-2.5 py-0.5 text-xs font-medium text-accent-700 ring-1 ring-accent-500/30 ring-inset md:inline-flex dark:bg-accent-500/10 dark:text-accent-300">
                  Demo data (fictional)
                </span>
              )}
            </div>

            <div className="ml-auto flex items-center gap-2">
              <button
                type="button"
                onClick={() => setPaletteOpen(true)}
                className="flex min-h-10 items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 text-sm text-slate-500 hover:border-slate-300 hover:text-slate-700 sm:w-64"
              >
                <Search className="size-4" aria-hidden="true" />
                <span className="hidden sm:inline">Search or jump to…</span>
                <span className="sr-only sm:hidden">Search</span>
                <kbd className="ml-auto hidden rounded border border-slate-300 bg-surface px-1.5 text-[10px] font-medium text-slate-500 sm:block">⌘K</kbd>
              </button>
              <div className="hidden md:block">
                <ThemeSwitch />
              </div>
              {org && <NotificationBell />}
            </div>
          </div>
          {(logout.isError || switchOrg.isError) && (
            <p role="alert" className="px-4 pb-2 text-sm text-red-700 sm:px-6">
              {logout.isError ? `Sign-out failed: ${logout.error.message} Please retry.` : `Could not switch organization: ${switchOrg.error?.message}`}
            </p>
          )}
        </header>

        {outage && (
          <div role="alert" className="border-b border-amber-300 bg-amber-50">
            <p className="px-4 py-2 text-sm text-amber-900 sm:px-6">{OUTAGE_MESSAGE} Pages will refresh when you retry.</p>
          </div>
        )}

        <main id="main-content" ref={main} tabIndex={-1} className="mx-auto w-full max-w-[90rem] min-w-0 flex-1 px-4 py-6 focus:outline-none sm:px-6 lg:px-8 lg:py-8">
          {/* On phones the theme switch lives at the top of the content. */}
          <div className="mb-4 flex justify-end md:hidden">
            <ThemeSwitch />
          </div>
          {org ? (
            <Outlet />
          ) : (
            <p className="rounded-xl border border-slate-200 bg-surface p-4 shadow-card">
              Your account is not a member of any active organization. Ask an administrator for access.
            </p>
          )}
        </main>
      </div>

      {paletteOpen && <CommandPalette onClose={() => setPaletteOpen(false)} groups={groups} permissions={permissions} />}
    </div>
  )
}
