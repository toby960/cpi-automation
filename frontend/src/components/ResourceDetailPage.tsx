import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useState } from 'react'
import { useParams } from 'react-router'

import { ApiError, api } from '../lib/api/client'
import { usePermission } from '../lib/auth/session'
import { EntityForm, type FieldSpec, type FormValues } from './forms'
import { toPayload } from './formLogic'
import { useToast } from './toastContext'
import { BackLink, Button, Card, DefinitionList, ErrorState, Loading, PageHeader } from './ui'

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

  if (query.isPending) return <Loading />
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
    <div className="space-y-4">
      {back}
      <PageHeader
        title={props.title(row)}
        subtitle={props.subtitle?.(row)}
        actions={
          canManage && !editing ? (
            <Button
              variant="secondary"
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
      <Card title={editing ? 'Edit details' : 'Details'}>
        {editing ? (
          <>
            {conflict && (
              <div role="alert" className="mb-3 rounded border border-amber-300 bg-amber-50 p-3 text-sm">
                Someone else changed this record.{' '}
                <button
                  type="button"
                  className="underline"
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
