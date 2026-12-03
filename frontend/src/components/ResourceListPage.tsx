import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useState } from 'react'
import { Link } from 'react-router'

import { api } from '../lib/api/client'
import type { Page } from '../lib/api/types'
import { usePermission } from '../lib/auth/session'
import { EntityForm, type FieldSpec, type FormValues } from './forms'
import { toPayload } from './formLogic'
import { Button, Empty, ErrorState, Loading, PageHeader, Pagination } from './ui'

export interface Column<T> {
  header: string
  cell: (row: T) => ReactNode
}

const PAGE_SIZE = 25

/**
 * A searchable, paginated list with an optional create form. Server-side
 * permission checks remain authoritative; the UI only hides what the role
 * cannot do.
 */
export function ResourceListPage<T extends { id: string }>(props: {
  title: string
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
}) {
  const qc = useQueryClient()
  const canManage = usePermission(props.managePermission)
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const [creating, setCreating] = useState(false)

  const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), ...props.extraParams })
  if (q.trim()) params.set('q', q.trim())

  const list = useQuery({
    queryKey: [props.resource, 'list', params.toString()],
    queryFn: () => api.get<Page<T>>(`/${props.resource}?${params}`),
  })

  const create = useMutation({
    mutationFn: (values: FormValues) => api.post<T>(`/${props.resource}`, toPayload(props.createFields, values, 'create')),
    onSuccess: () => {
      setCreating(false)
      return qc.invalidateQueries({ queryKey: [props.resource] })
    },
  })

  return (
    <section>
      <PageHeader
        title={props.title}
        actions={
          canManage && !creating ? (
            <Button
              onClick={() => {
                create.reset()
                setCreating(true)
              }}
            >
              New
            </Button>
          ) : null
        }
      />

      {creating && (
        <div className="mb-4 rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-3 text-lg font-semibold">New {props.title.replace(/s$/, '').toLowerCase()}</h2>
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
      )}

      <div className="mb-3 flex flex-wrap items-end gap-3">
        <label className="text-sm">
          <span className="block font-medium text-slate-700">{props.searchLabel}</span>
          <input
            type="search"
            value={q}
            onChange={(e) => {
              setQ(e.target.value)
              setOffset(0)
            }}
            className="mt-1 w-64 rounded border border-slate-300 px-2 py-1.5"
          />
        </label>
        {props.filters}
      </div>

      {list.isPending && <Loading />}
      {list.isError && <ErrorState error={list.error} onRetry={() => list.refetch()} />}
      {list.data && list.data.items.length === 0 && <Empty>{props.emptyText}</Empty>}
      {list.data && list.data.items.length > 0 && (
        <>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  {props.columns.map((c) => (
                    <th key={c.header} scope="col" className="px-4 py-2 font-medium">
                      {c.header}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((row) => (
                  <tr key={row.id} className="border-t border-slate-100">
                    {props.columns.map((c, i) => (
                      <td key={c.header} className="px-4 py-2">
                        {i === 0 && props.detailPath ? (
                          <Link to={props.detailPath(row)} className="text-blue-800 underline">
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
          </div>
          <Pagination total={list.data.total} limit={list.data.limit} offset={list.data.offset} onChange={setOffset} />
        </>
      )}
    </section>
  )
}
