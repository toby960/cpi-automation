export interface NavItem {
  to: string
  label: string
  /** Shown only if the active role has this permission. */
  permission?: string | string[]
}

export interface NavGroup {
  heading?: string
  items: NavItem[]
}

// Only implemented areas appear here (CLAUDE.md §8.1: no dead navigation), grouped as in §8.1.
export const NAV_GROUPS: NavGroup[] = [
  {
    items: [
      { to: '/', label: 'Overview' },
      { to: '/projects', label: 'Projects', permission: 'projects:read' },
    ],
  },
  {
    heading: 'Procurement',
    items: [
      { to: '/requisitions', label: 'Requisitions', permission: 'requisitions:read' },
      { to: '/purchase-orders', label: 'Purchase orders', permission: 'purchase_orders:read' },
      { to: '/deliveries', label: 'Deliveries', permission: 'receiving:read' },
    ],
  },
  {
    heading: 'Accounts payable',
    items: [
      { to: '/documents', label: 'Documents', permission: ['documents:read', 'documents:upload'] },
      { to: '/invoices', label: 'Invoices', permission: 'invoices:read' },
      { to: '/exceptions', label: 'Exceptions', permission: 'exceptions:read' },
      { to: '/approvals', label: 'Approvals', permission: 'approvals:read' },
      { to: '/accounting', label: 'Accounting', permission: 'accounting:read' },
    ],
  },
  {
    heading: 'Vendors and catalogue',
    items: [
      { to: '/vendors', label: 'Vendors', permission: 'vendors:read' },
      { to: '/materials', label: 'Materials', permission: 'materials:read' },
      { to: '/cost-codes', label: 'Cost codes', permission: 'cost_codes:read' },
    ],
  },
  {
    heading: 'Oversight',
    items: [
      { to: '/reports', label: 'Reports', permission: 'reports:read' },
      { to: '/audit-log', label: 'Audit log', permission: 'audit:read' },
    ],
  },
  {
    heading: 'Settings',
    items: [
      { to: '/settings/members', label: 'Members', permission: 'members:read' },
      { to: '/settings/approval-policies', label: 'Approval policies', permission: 'approvals:read' },
      { to: '/settings/organization', label: 'Organization settings', permission: 'org:read' },
    ],
  },
]

/** Roles whose main job is receiving (foremen) get the task first in the menu (UI-16). */
const RECEIVE_ITEM: NavItem = { to: '/receiving/new', label: 'Record a delivery', permission: 'receiving:create' }

export function visibleNav(permissions: Set<string>, role: string | undefined): NavGroup[] {
  const allowed = (item: NavItem) => !item.permission || [item.permission].flat().some((p) => permissions.has(p))
  const groups = NAV_GROUPS.map((g) => ({ ...g, items: g.items.filter(allowed) })).filter((g) => g.items.length > 0)
  if (role === 'site_supervisor' && allowed(RECEIVE_ITEM)) {
    const [first, ...rest] = groups
    return [{ items: [first!.items[0]!, RECEIVE_ITEM, ...first!.items.slice(1)] }, ...rest]
  }
  return groups
}

