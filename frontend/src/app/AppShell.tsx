import { Link, NavLink, Outlet } from 'react-router'

import { NotificationBell } from '../features/notifications/NotificationBell'
import { ROLE_LABELS, type Me } from '../lib/api/types'
import { useLogout, useSwitchOrganization } from '../lib/auth/session'

interface NavItem {
  to: string
  label: string
  /** Shown only if the active role has this permission. */
  permission?: string | string[]
}

// Only implemented areas appear here (CLAUDE.md §8.1: no dead navigation).
const NAV: NavItem[] = [
  { to: '/', label: 'Overview' },
  { to: '/projects', label: 'Projects', permission: 'projects:read' },
  { to: '/requisitions', label: 'Requisitions', permission: 'requisitions:read' },
  { to: '/purchase-orders', label: 'Purchase orders', permission: 'purchase_orders:read' },
  { to: '/deliveries', label: 'Deliveries', permission: 'receiving:read' },
  { to: '/vendors', label: 'Vendors', permission: 'vendors:read' },
  { to: '/materials', label: 'Materials', permission: 'materials:read' },
  { to: '/cost-codes', label: 'Cost codes', permission: 'cost_codes:read' },
  { to: '/documents', label: 'Documents', permission: ['documents:read', 'documents:upload'] },
  { to: '/invoices', label: 'Invoices', permission: 'invoices:read' },
  { to: '/exceptions', label: 'Exceptions', permission: 'exceptions:read' },
  { to: '/approvals', label: 'Approvals', permission: 'approvals:read' },
  { to: '/accounting', label: 'Accounting', permission: 'accounting:read' },
  { to: '/reports', label: 'Reports', permission: 'reports:read' },
  { to: '/audit-log', label: 'Audit log', permission: 'audit:read' },
  { to: '/settings/members', label: 'Members', permission: 'members:read' },
  { to: '/settings/approval-policies', label: 'Approval policies', permission: 'approvals:read' },
  { to: '/settings/organization', label: 'Organization settings', permission: 'org:read' },
]

export function AppShell({ me }: { me: Me }) {
  const logout = useLogout()
  const switchOrg = useSwitchOrganization()
  const org = me.active_organization
  const permissions = new Set(org?.permissions ?? [])
  const nav = NAV.filter(
    (item) => !item.permission || [item.permission].flat().some((p) => permissions.has(p)),
  )

  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <span className="font-semibold">Construction Ops</span>
            {org?.is_demo && (
              <span className="rounded bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900">
                Demo data (fictional)
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-3 text-sm">
            {me.memberships.length > 1 ? (
              <label className="flex items-center gap-2">
                <span className="text-slate-600">Organization</span>
                <select
                  className="rounded border border-slate-300 px-2 py-1"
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
            {org && <NotificationBell />}
            <Link to="/account" className="rounded border border-slate-300 px-3 py-1 hover:bg-slate-100">Account</Link>
            <button
              type="button"
              onClick={() => logout.mutate()}
              disabled={logout.isPending}
              className="rounded border border-slate-300 px-3 py-1 hover:bg-slate-100"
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

      <div className="mx-auto flex max-w-7xl flex-col gap-6 px-4 py-6 md:flex-row">
        <nav aria-label="Main" className="md:w-48">
          <ul className="flex flex-wrap gap-2 md:flex-col">
            {nav.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={item.to === '/'}
                  className={({ isActive }) =>
                    `block rounded px-3 py-2 text-sm ${isActive ? 'bg-blue-50 font-medium text-blue-800' : 'text-slate-700 hover:bg-slate-100'}`
                  }
                >
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <main className="min-w-0 flex-1">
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
