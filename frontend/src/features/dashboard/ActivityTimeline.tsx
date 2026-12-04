import {
  Activity,
  ClipboardCheck,
  ClipboardList,
  FileText,
  FolderKanban,
  Landmark,
  type LucideIcon,
  ReceiptText,
  ShoppingCart,
  TriangleAlert,
  Truck,
  Users,
} from 'lucide-react'
import { Link } from 'react-router'

import type { Dashboard } from '../../lib/api/types'
import { useMe } from '../../lib/auth/session'
import { formatDateTime, humanize } from '../../lib/formatting/format'
import { relativeTime } from '../notifications/relativeTime'

type Item = NonNullable<Dashboard['recent_activity']>[number]

type Kind = { icon: LucideIcon; tone: string; path?: string; permission?: string }
const ENTITY: Record<string, Kind> = {
  invoice: { icon: ReceiptText, tone: 'bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300', path: '/invoices', permission: 'invoices:read' },
  purchase_order: { icon: ShoppingCart, tone: 'bg-violet-50 text-violet-700', path: '/purchase-orders', permission: 'purchase_orders:read' },
  delivery_record: { icon: Truck, tone: 'bg-green-50 text-green-700', path: '/deliveries', permission: 'receiving:read' },
  requisition: { icon: ClipboardList, tone: 'bg-blue-50 text-blue-700', path: '/requisitions', permission: 'requisitions:read' },
  document: { icon: FileText, tone: 'bg-slate-100 text-slate-600', path: '/documents', permission: 'documents:read' },
  exception: { icon: TriangleAlert, tone: 'bg-amber-50 text-amber-700' },
  approval_request: { icon: ClipboardCheck, tone: 'bg-amber-50 text-amber-700' },
  project: { icon: FolderKanban, tone: 'bg-slate-100 text-slate-600' },
  vendor: { icon: Users, tone: 'bg-slate-100 text-slate-600' },
  integration_connection: { icon: Landmark, tone: 'bg-slate-100 text-slate-600' },
}
const FALLBACK: Kind = { icon: Activity, tone: 'bg-slate-100 text-slate-600' }

/** Recent business events as a vertical timeline; the record links where the user may open it. */
export function ActivityTimeline({ items }: { items: Item[] }) {
  const { data: me } = useMe()
  const granted = new Set(me?.active_organization?.permissions ?? [])
  if (items.length === 0) return <p className="text-sm text-slate-600">No recent activity.</p>
  return (
    <ol className="relative">
      {items.map((a, i) => {
        const kind = a.action.startsWith('accounting.') ? ENTITY.integration_connection! : (ENTITY[a.entity_type] ?? FALLBACK)
        const Icon = kind.icon
        const text = humanize(a.action.replace('.', ' '))
        const canOpen = kind.path && a.entity_id && kind.permission && granted.has(kind.permission)
        const last = i === items.length - 1
        return (
          <li key={`${a.created_at}-${i}`} className="relative flex gap-3 pb-4 last:pb-0">
            {!last && <span aria-hidden="true" className="absolute top-9 bottom-0 left-4 w-px bg-slate-200" />}
            <span className={`relative flex size-8 shrink-0 items-center justify-center rounded-full ring-4 ring-surface ${kind.tone}`}>
              <Icon className="size-4" aria-hidden="true" />
            </span>
            <div className="min-w-0 flex-1 pt-1">
              <p className="text-sm text-slate-900">
                {canOpen ? (
                  <Link to={`${kind.path}/${a.entity_id}`} className="font-medium hover:text-brand-700 hover:underline dark:hover:text-brand-300">
                    {text}
                  </Link>
                ) : (
                  <span className="font-medium">{text}</span>
                )}
              </p>
              <p className="mt-0.5 text-xs text-slate-500">
                by {a.actor_name ?? humanize(a.actor_type)} ·{' '}
                <time dateTime={a.created_at} title={formatDateTime(a.created_at)}>
                  {relativeTime(a.created_at)}
                </time>
              </p>
            </div>
          </li>
        )
      })}
    </ol>
  )
}
