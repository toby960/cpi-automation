import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Search, X } from 'lucide-react'
import { type ReactNode, useId, useState } from 'react'
import { Link } from 'react-router'

import { api } from '../lib/api/client'
import type { Page } from '../lib/api/types'
import { usePermission } from '../lib/auth/session'
import { EntityForm, type FieldSpec, type FormValues, Select } from './forms'
import { CONTROL_CLASS, toPayload } from './formLogic'
import { useToast } from './toastContext'
import { Button, Empty, ErrorState, type IconType, PageHeader, Pagination, Skeleton, TableScroll } from './ui'

export interface Column<T> {
  header: string
  cell: (row: T) => ReactNode
  /** Codes, amounts and statuses should not wrap mid-token (UI-11). */
  nowrap?: boolean
  /** Amounts and quantities are right-aligned. */
  align?: 'right'
  /** Hide lower-priority columns on small screens so phones rarely scroll sideways. */
  hideBelow?: 'sm' | 'md' | 'lg'
}

/* Shared table styling for list and detail tables (one look everywhere). */
export const TABLE_CLASS = 'min-w-full text-left text-sm'
export const THEAD_CLASS = 'border-b border-slate-200 bg-slate-50/80'
export const TH_CLASS = 'px-4 py-3 font-semibold whitespace-nowrap first:pl-5 last:pr-5'
export const TD_CLASS = 'px-4 py-3 align-middle first:pl-5 last:pr-5'
export const TBODY_CLASS = 'divide-y divide-slate-100'
export const TABLE_SURFACE = 'overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-card animate-fade-in'
export const LINK_CLASS = 'font-medium text-brand-700 underline-offset-4 hover:underline dark:text-brand-300'
/** Hide a table cell below a breakpoint (use on both the th and the td). */
export const HIDE_SM = 'hidden sm:table-cell'
export const HIDE_MD = 'hidden md:table-cell'
export const HIDE_LG = 'hidden lg:table-cell'
const HIDE_BELOW: Record<'sm' | 'md' | 'lg', string> = { sm: HIDE_SM, md: HIDE_MD, lg: HIDE_LG }

function capitalize(s: string) {
  return s.charAt(0).toUpperCase() + s.slice(1)
}

const PAGE_SIZE = 25

/** The filter bar above a list: search, selects, and an optional result summary on the right. */
export function ListToolbar({ children, summary }: { children: ReactNode; summary?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-col gap-3 rounded-xl border border-slate-200 bg-surface p-3 shadow-card sm:flex-row sm:flex-wrap sm:items-end sm:p-4">
      {children}
      {summary !== undefined && summary !== null && (
        <p className="text-sm text-slate-500 tabular-nums sm:ml-auto sm:self-center" aria-live="polite">
          {summary}
        </p>
      )}
    </div>
  )
}

/** Search input with a leading icon and a small label above. */
export function SearchField({
  label,
  value,
  onChange,
  placeholder,
  className = 'sm:w-72',
}: {
  label: string
  value: string
  onChange: (value: string) => void
  placeholder?: string
  className?: string
}) {
  const id = useId()
  return (
    <div className={`min-w-0 ${className}`}>
      <label htmlFor={id} className="mb-1 block text-xs font-medium tracking-wide text-slate-500 uppercase">
        {label}
      </label>
      <div className="relative">
        <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
        <input
          id={id}
          type="search"
          value={value}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          className={`${CONTROL_CLASS} pl-9`}
        />
      </div>
    </div>
  )
}

/** Labelled filter select ("All" first). */
export function FilterSelect({
  label,
  value,
  onChange,
  options,
  allLabel = 'All',
  className = 'sm:w-48',
}: {
  label: string
  value: string
  onChange: (value: string) => void
  options: { value: string; label: string }[]
  allLabel?: string
  className?: string
}) {
  const id = useId()
  return (
    <div className={`min-w-0 ${className}`}>
      <label htmlFor={id} className="mb-1 block text-xs font-medium tracking-wide text-slate-500 uppercase">
        {label}
      </label>
      <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{allLabel}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </Select>
    </div>
  )
}

/** Table-shaped shimmer while a list loads. */
export function TableSkeleton({ rows = 6, label = 'Loading…' }: { rows?: number; label?: string }) {
  return (
    <div role="status" className={`${TABLE_SURFACE} p-0`}>
      <span className="sr-only">{label}</span>
      <div className="border-b border-slate-200 bg-slate-50/80 px-5 py-3.5">
        <Skeleton className="h-3 w-1/3" />
      </div>
      <div className="divide-y divide-slate-100">
        {Array.from({ length: rows }, (_, i) => (
          <div key={i} className="flex items-center gap-6 px-5 py-4">
            <Skeleton className="h-4 w-1/4" />
            <Skeleton className="h-4 w-16 rounded-full" />
            <Skeleton className="hidden h-4 w-1/5 sm:block" />
            <Skeleton className="ml-auto h-4 w-20" />
          </div>
        ))}
      </div>
    </div>
  )
}

/**
 * A searchable, paginated list with an optional create form. Server-side
 * permission checks remain authoritative; the UI only hides what the role
 * cannot do.
 */
export function ResourceListPage<T extends { id: string }>(props: {
  title: string
  /** Singular noun for buttons and messages, e.g. "vendor". */
  itemLabel: string
  /** Human label of a created record for the confirmation message. */
  rowLabel?: (row: T) => string
  resource: string // e.g. 'vendors' -> /api/v1/vendors
  columns: Column<T>[]
  searchLabel: string
  managePermission: string
  createFields: FieldSpec[]
  createDefaults: FormValues
  detailPath?: (row: T) => string
  filters?: ReactNode
  extraParams?: Record<string, string>
  emptyText: string
  /** Page header decoration (optional). */
  icon?: IconType
  subtitle?: ReactNode
  eyebrow?: string
  /** Text shown under the create form title. */
  createDescription?: ReactNode
}) {
  const qc = useQueryClient()
  const toast = useToast()
  const canManage = usePermission(props.managePermission)
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const [creating, setCreating] = useState(false)

  const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), ...props.extraParams })
  if (q.trim()) params.set('q', q.trim())
  const filtered = Boolean(q.trim()) || Boolean(props.extraParams && Object.keys(props.extraParams).length > 0)

  const list = useQuery({
    queryKey: [props.resource, 'list', params.toString()],
    queryFn: () => api.get<Page<T>>(`/${props.resource}?${params}`),
  })

  const create = useMutation({
    mutationFn: (values: FormValues) => api.post<T>(`/${props.resource}`, toPayload(props.createFields, values, 'create')),
    onSuccess: (row) => {
      setCreating(false)
      const name = props.rowLabel?.(row)
      toast(`${capitalize(props.itemLabel)} ${name ? `${name} ` : ''}created.`)
      return qc.invalidateQueries({ queryKey: [props.resource] })
    },
  })

  const Icon = props.icon
  const total = list.data?.total
  const noun = total === 1 ? props.itemLabel : `${props.itemLabel}s`

  return (
    <section>
      <PageHeader
        title={props.title}
        subtitle={props.subtitle}
        icon={props.icon}
        eyebrow={props.eyebrow}
        actions={
          canManage && !creating ? (
            <Button
              icon={Plus}
              onClick={() => {
                create.reset()
                setCreating(true)
              }}
            >
              New {props.itemLabel}
            </Button>
          ) : null
        }
      />

      {creating && (
        <div className="mb-6 overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-raised animate-slide-up">
          <div className="flex items-start justify-between gap-3 border-b border-slate-200 bg-slate-50/70 px-5 py-4">
            <div className="flex min-w-0 items-start gap-3">
              {Icon && (
                <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300">
                  <Icon className="size-4" aria-hidden="true" />
                </span>
              )}
              <div className="min-w-0">
                <h2 className="text-base font-semibold text-slate-900">New {props.itemLabel}</h2>
                <p className="mt-0.5 text-sm text-slate-500">{props.createDescription ?? 'Saved records are audited and can be edited later.'}</p>
              </div>
            </div>
            <button
              type="button"
              aria-label="Close form"
              onClick={() => setCreating(false)}
              className="flex size-11 shrink-0 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-800 md:size-9"
            >
              <X className="size-4" aria-hidden="true" />
            </button>
          </div>
          <div className="p-5">
            <EntityForm
              fields={props.createFields}
              initial={props.createDefaults}
              submitLabel="Create"
              pending={create.isPending}
              error={create.error}
              onSubmit={(v) => create.mutate(v)}
              onCancel={() => setCreating(false)}
            />
          </div>
        </div>
      )}

      <ListToolbar summary={total !== undefined ? `${total} ${noun}` : null}>
        <SearchField
          label={props.searchLabel}
          value={q}
          placeholder="Type to filter…"
          onChange={(v) => {
            setQ(v)
            setOffset(0)
          }}
        />
        {props.filters}
      </ListToolbar>

      {list.isPending && <TableSkeleton />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && (
        <Empty
          art={filtered ? 'search' : 'clipboard'}
          title={filtered ? 'No matches' : `No ${props.itemLabel}s yet`}
          action={
            q.trim() ? (
              <Button variant="secondary" size="sm" onClick={() => setQ('')}>
                Clear search
              </Button>
            ) : null
          }
        >
          {props.emptyText}
        </Empty>
      )}
      {list.data && list.data.items.length > 0 && (
        <>
          <div className={TABLE_SURFACE}>
            <TableScroll label={`${props.title} table`}>
              <table className={TABLE_CLASS}>
                <thead className={THEAD_CLASS}>
                  <tr>
                    {props.columns.map((c) => (
                      <th
                        key={c.header}
                        scope="col"
                        className={`${TH_CLASS} ${c.align === 'right' ? 'text-right' : ''} ${c.hideBelow ? HIDE_BELOW[c.hideBelow] : ''}`}
                      >
                        {c.header}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className={TBODY_CLASS}>
                  {list.data.items.map((row) => (
                    <tr key={row.id}>
                      {props.columns.map((c, i) => (
                        <td
                          key={c.header}
                          className={`${TD_CLASS} ${i === 0 ? 'min-w-40' : 'text-slate-700'} ${c.nowrap ? 'whitespace-nowrap' : ''} ${c.align === 'right' ? 'text-right tabular-nums' : ''} ${c.hideBelow ? HIDE_BELOW[c.hideBelow] : ''}`}
                        >
                          {i === 0 && props.detailPath ? (
                            <Link to={props.detailPath(row)} className={LINK_CLASS}>
                              {c.cell(row)}
                            </Link>
                          ) : (
                            c.cell(row)
                          )}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableScroll>
          </div>
          <Pagination total={list.data.total} limit={list.data.limit} offset={list.data.offset} onChange={setOffset} />
        </>
      )}
    </section>
  )
}
