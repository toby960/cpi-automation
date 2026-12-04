import { useQuery } from '@tanstack/react-query'
import { Building2, ClipboardList, CornerDownLeft, type LucideIcon, ReceiptText, Search, ShoppingCart } from 'lucide-react'
import { useEffect, useId, useMemo, useState } from 'react'
import { useNavigate } from 'react-router'

import type { NavGroup } from '../app/nav'
import { api } from '../lib/api/client'
import type { InvoiceSummary, Page, POSummary, RequisitionSummary, Vendor } from '../lib/api/types'
import { humanize } from '../lib/formatting/format'

interface Result {
  id: string
  label: string
  hint: string
  to: string
  icon: LucideIcon
  group: string
}

/** Debounced value so typing does not fire a request per keystroke. */
function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms)
    return () => window.clearTimeout(t)
  }, [value, ms])
  return v
}

async function searchRecords(q: string, permissions: Set<string>): Promise<Result[]> {
  const enc = encodeURIComponent(q)
  const tasks: Promise<Result[]>[] = []
  const safe = <T,>(p: Promise<T>, map: (v: T) => Result[]) => p.then(map).catch(() => [])
  if (permissions.has('invoices:read')) {
    tasks.push(
      safe(api.get<Page<InvoiceSummary>>(`/invoices?q=${enc}&limit=5`), (r) =>
        r.items.map((i) => ({ id: `inv-${i.id}`, label: i.invoice_number, hint: `${i.vendor_name ?? 'Unknown vendor'} · ${humanize(i.status)}`, to: `/invoices/${i.id}`, icon: ReceiptText, group: 'Invoices' })),
      ),
    )
  }
  if (permissions.has('purchase_orders:read')) {
    tasks.push(
      safe(api.get<Page<POSummary>>(`/purchase-orders?q=${enc}&limit=5`), (r) =>
        r.items.map((p) => ({ id: `po-${p.id}`, label: p.po_number, hint: `${p.vendor.label} · ${humanize(p.status)}`, to: `/purchase-orders/${p.id}`, icon: ShoppingCart, group: 'Purchase orders' })),
      ),
    )
  }
  if (permissions.has('requisitions:read')) {
    tasks.push(
      safe(api.get<Page<RequisitionSummary>>(`/requisitions?q=${enc}&limit=5`), (r) =>
        r.items.map((x) => ({ id: `req-${x.id}`, label: x.requisition_number, hint: humanize(x.status), to: `/requisitions/${x.id}`, icon: ClipboardList, group: 'Requisitions' })),
      ),
    )
  }
  if (permissions.has('vendors:read')) {
    tasks.push(
      safe(api.get<Page<Vendor>>(`/vendors?q=${enc}&limit=5`), (r) =>
        r.items.map((v) => ({ id: `ven-${v.id}`, label: v.display_name, hint: v.vendor_code, to: `/vendors/${v.id}`, icon: Building2, group: 'Vendors' })),
      ),
    )
  }
  return (await Promise.all(tasks)).flat()
}

/**
 * ⌘K / Ctrl+K: jump to any permitted page or search records (invoices, POs, requisitions,
 * vendors). Combobox + listbox pattern: arrows move, Enter opens, Esc closes.
 */
export function CommandPalette({ onClose, groups, permissions }: { onClose: () => void; groups: NavGroup[]; permissions: Set<string> }) {
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const listId = useId()
  const q = useDebounced(query.trim(), 200)

  const records = useQuery({
    queryKey: ['command-palette', q, [...permissions].sort().join(',')],
    queryFn: () => searchRecords(q, permissions),
    enabled: q.length >= 2,
    staleTime: 30_000,
  })

  const pages = useMemo<Result[]>(() => {
    const needle = query.trim().toLowerCase()
    return groups
      .flatMap((g) => g.items.map((item) => ({ item, group: g.heading ?? 'General' })))
      .filter(({ item }) => !needle || item.label.toLowerCase().includes(needle))
      .map(({ item, group }) => ({ id: `page-${item.to}`, label: item.label, hint: group, to: item.to, icon: item.icon, group: 'Pages' }))
  }, [groups, query])

  const results = [...pages.slice(0, query ? 6 : 12), ...(records.data ?? [])]

  const go = (r: Result | undefined) => {
    if (!r) return
    onClose()
    navigate(r.to)
  }

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((a) => Math.min(a + 1, results.length - 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((a) => Math.max(a - 1, 0))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      go(results[active])
    } else if (e.key === 'Escape') {
      e.preventDefault()
      onClose()
    }
  }

  let lastGroup = ''
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-ink-950/50 px-4 pt-[12vh] backdrop-blur-sm animate-fade-in" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Search and jump to"
        className="w-full max-w-xl overflow-hidden rounded-2xl border border-slate-200 bg-surface-raised shadow-overlay animate-slide-up"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-3 border-b border-slate-200 px-4">
          <Search className="size-5 text-slate-400" aria-hidden="true" />
          <input
            // eslint-disable-next-line jsx-a11y/no-autofocus -- a command palette exists to take focus
            autoFocus
            role="combobox"
            aria-expanded="true"
            aria-controls={listId}
            aria-activedescendant={results[active] ? `${listId}-${results[active].id}` : undefined}
            aria-label="Search pages and records"
            placeholder="Search pages, invoices, POs, vendors…"
            className="h-14 w-full bg-transparent text-base text-slate-900 placeholder:text-slate-400 focus:outline-none"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setActive(0)
            }}
            onKeyDown={onKeyDown}
          />
          <kbd className="hidden rounded border border-slate-300 px-1.5 py-0.5 text-[10px] font-medium text-slate-500 sm:block">ESC</kbd>
        </div>
        <ul id={listId} role="listbox" aria-label="Results" className="max-h-[50vh] overflow-y-auto p-2">
          {results.length === 0 && (
            <li className="px-3 py-8 text-center text-sm text-slate-500">
              {records.isFetching ? 'Searching…' : query.trim().length >= 2 ? 'No matches.' : 'Type to search records.'}
            </li>
          )}
          {results.map((r, i) => {
            const header = r.group !== lastGroup ? r.group : null
            lastGroup = r.group
            const Icon = r.icon
            return (
              <li key={r.id} role="presentation">
                {header && <p className="px-3 pt-3 pb-1 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">{header}</p>}
                <div
                  id={`${listId}-${r.id}`}
                  role="option"
                  aria-selected={i === active}
                  className={`flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2.5 text-sm ${i === active ? 'bg-brand-600 text-white' : 'text-slate-800 hover:bg-slate-100'}`}
                  onMouseEnter={() => setActive(i)}
                  onClick={() => go(r)}
                >
                  <Icon className={`size-4 shrink-0 ${i === active ? 'text-white' : 'text-slate-400'}`} aria-hidden="true" />
                  <span className="truncate font-medium">{r.label}</span>
                  <span className={`ml-auto truncate text-xs ${i === active ? 'text-brand-100' : 'text-slate-500'}`}>{r.hint}</span>
                  {i === active && <CornerDownLeft className="size-3.5 shrink-0" aria-hidden="true" />}
                </div>
              </li>
            )
          })}
        </ul>
        <div className="flex items-center gap-4 border-t border-slate-200 px-4 py-2 text-xs text-slate-500">
          <span>↑↓ to move</span>
          <span>↵ to open</span>
          <span>esc to close</span>
        </div>
      </div>
    </div>
  )
}
