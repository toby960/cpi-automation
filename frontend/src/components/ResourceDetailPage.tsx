import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Info, Pencil } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { useParams } from 'react-router'

import { ApiError, api } from '../lib/api/client'
import { usePermission } from '../lib/auth/session'
import { EntityForm, type FieldSpec, type FormValues } from './forms'
import { toPayload } from './formLogic'
import { useToast } from './toastContext'
import { BackLink, Button, Card, DefinitionList, ErrorState, type IconType, Loading, PageHeader, Skeleton } from './ui'

/**
 * View + edit page for a versioned resource. Edits send the loaded `version`;
 * if someone else saved first the server answers 409 and we ask the user to reload.
 */
export function ResourceDetailPage<T extends { id: string; version: number }>(props: {
  resource: string
  backLabel: string
  title: (row: T) => string
  subtitle?: (row: T) => ReactNode
  details: (row: T) => [string, ReactNode][]
  managePermission: string
  /** Fields can depend on the record (e.g. allowed status transitions). */
  editFields: FieldSpec[] | ((row: T) => FieldSpec[])
  toFormValues: (row: T) => FormValues
  children?: (row: T) => ReactNode
  /** Header decoration (optional): lucide icon and a section name above the title. */
  icon?: IconType
  eyebrow?: string
  /** Key facts or stat tiles shown between the header and the details card. */
  summary?: (row: T) => ReactNode
  /** Title of the details card (default "Details"). */
  detailsTitle?: string
}) {
  const { id = '' } = useParams()
  const qc = useQueryClient()
  const toast = useToast()
  const canManage = usePermission(props.managePermission)
  const [editing, setEditing] = useState(false)

  const query = useQuery({
    queryKey: [props.resource, 'detail', id],
    queryFn: () => api.get<T>(`/${props.resource}/${id}`),
  })

  const update = useMutation({
    mutationFn: (values: FormValues) =>
      api.patch<T>(`/${props.resource}/${id}`, {
        ...toPayload(fieldsFor(query.data), values, 'edit'),
        version: query.data?.version,
      }),
    onSuccess: (row) => {
      qc.setQueryData([props.resource, 'detail', id], row)
      setEditing(false)
      toast(`Changes to ${props.title(row)} saved.`)
      return qc.invalidateQueries({ queryKey: [props.resource, 'list'] })
    },
  })

  function fieldsFor(row: T | undefined): FieldSpec[] {
    if (typeof props.editFields !== 'function') return props.editFields
    return row ? props.editFields(row) : []
  }

  const back = <BackLink to={`/${props.resource}`}>{props.backLabel}</BackLink>

  if (query.isPending)
    return (
      <div className="space-y-4" role="status">
        <span className="sr-only">Loading…</span>
        <Skeleton className="h-4 w-24" />
        <div className="flex items-center gap-3">
          <Skeleton className="size-11 rounded-xl" />
          <div className="flex-1 space-y-2">
            <Skeleton className="h-3 w-20" />
            <Skeleton className="h-7 w-1/3" />
          </div>
        </div>
        <Loading />
      </div>
    )
  if (query.isError)
    return (
      <div className="space-y-3">
        {back}
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      </div>
    )

  const row = query.data
  const conflict = update.error instanceof ApiError && update.error.status === 409 && update.error.details

  return (
    <div className="space-y-6">
      <div>
        {back}
        <PageHeader
          title={props.title(row)}
          subtitle={props.subtitle?.(row)}
          icon={props.icon}
          eyebrow={props.eyebrow}
          actions={
            canManage && !editing ? (
              <Button
                variant="secondary"
                icon={Pencil}
                onClick={() => {
                  update.reset()
                  setEditing(true)
                }}
              >
                Edit
              </Button>
            ) : null
          }
        />
      </div>
      {!editing && props.summary?.(row)}
      <Card
        title={editing ? 'Edit details' : (props.detailsTitle ?? 'Details')}
        icon={editing ? Pencil : Info}
        description={editing ? 'Changes are version-checked and recorded in the audit log.' : undefined}
        className={editing ? 'shadow-raised ring-1 ring-brand-500/20' : ''}
      >
        {editing ? (
          <>
            {conflict && (
              <div role="alert" className="mb-4 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
                Someone else changed this record.{' '}
                <button
                  type="button"
                  className="font-medium underline"
                  onClick={async () => {
                    setEditing(false)
                    await query.refetch()
                  }}
                >
                  Reload the latest version
                </button>
              </div>
            )}
            <EntityForm
              key={row.version}
              fields={fieldsFor(row)}
              initial={props.toFormValues(row)}
              submitLabel="Save changes"
              pending={update.isPending}
              error={conflict ? null : update.error}
              onSubmit={(v) => update.mutate(v)}
              onCancel={() => setEditing(false)}
            />
          </>
        ) : (
          <DefinitionList items={props.details(row)} />
        )}
      </Card>
      {props.children?.(row)}
    </div>
  )
}
