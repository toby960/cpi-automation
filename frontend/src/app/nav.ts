import {
  BarChart3,
  Boxes,
  Building2,
  ClipboardCheck,
  ClipboardList,
  FileStack,
  FolderKanban,
  Hash,
  History,
  Landmark,
  LayoutDashboard,
  type LucideIcon,
  ReceiptText,
  Settings2,
  ShieldCheck,
  ShoppingCart,
  TriangleAlert,
  Truck,
  Users,
} from 'lucide-react'

export interface NavItem {
  to: string
  label: string
  icon: LucideIcon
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
      { to: '/', label: 'Overview', icon: LayoutDashboard },
      { to: '/projects', label: 'Projects', icon: FolderKanban, permission: 'projects:read' },
    ],
  },
  {
    heading: 'Procurement',
    items: [
      { to: '/requisitions', label: 'Requisitions', icon: ClipboardList, permission: 'requisitions:read' },
      { to: '/purchase-orders', label: 'Purchase orders', icon: ShoppingCart, permission: 'purchase_orders:read' },
      { to: '/deliveries', label: 'Deliveries', icon: Truck, permission: 'receiving:read' },
    ],
  },
  {
    heading: 'Accounts payable',
    items: [
      { to: '/documents', label: 'Documents', icon: FileStack, permission: ['documents:read', 'documents:upload'] },
      { to: '/invoices', label: 'Invoices', icon: ReceiptText, permission: 'invoices:read' },
      { to: '/exceptions', label: 'Exceptions', icon: TriangleAlert, permission: 'exceptions:read' },
      { to: '/approvals', label: 'Approvals', icon: ClipboardCheck, permission: 'approvals:read' },
      { to: '/accounting', label: 'Accounting', icon: Landmark, permission: 'accounting:read' },
    ],
  },
  {
    heading: 'Vendors and catalogue',
    items: [
      { to: '/vendors', label: 'Vendors', icon: Building2, permission: 'vendors:read' },
      { to: '/materials', label: 'Materials', icon: Boxes, permission: 'materials:read' },
      { to: '/cost-codes', label: 'Cost codes', icon: Hash, permission: 'cost_codes:read' },
    ],
  },
  {
    heading: 'Oversight',
    items: [
      { to: '/reports', label: 'Reports', icon: BarChart3, permission: 'reports:read' },
      { to: '/audit-log', label: 'Audit log', icon: History, permission: 'audit:read' },
    ],
  },
  {
    heading: 'Settings',
    items: [
      { to: '/settings/members', label: 'Members', icon: Users, permission: 'members:read' },
      { to: '/settings/approval-policies', label: 'Approval policies', icon: ShieldCheck, permission: 'approvals:read' },
      { to: '/settings/organization', label: 'Organization settings', icon: Settings2, permission: 'org:read' },
    ],
  },
]

/** Roles whose main job is receiving (foremen) get the task first in the menu (UI-16). */
const RECEIVE_ITEM: NavItem = { to: '/receiving/new', label: 'Record a delivery', icon: Truck, permission: 'receiving:create' }

export function visibleNav(permissions: Set<string>, role: string | undefined): NavGroup[] {
  const allowed = (item: NavItem) => !item.permission || [item.permission].flat().some((p) => permissions.has(p))
  const groups = NAV_GROUPS.map((g) => ({ ...g, items: g.items.filter(allowed) })).filter((g) => g.items.length > 0)
  if (role === 'site_supervisor' && allowed(RECEIVE_ITEM)) {
    const [first, ...rest] = groups
    return [{ items: [first!.items[0]!, RECEIVE_ITEM, ...first!.items.slice(1)] }, ...rest]
  }
  return groups
}

