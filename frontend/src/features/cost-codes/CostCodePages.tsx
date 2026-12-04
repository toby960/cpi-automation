import type { FieldSpec, FormValues } from '../../components/forms'
import { ResourceDetailPage } from '../../components/ResourceDetailPage'
import { ResourceListPage } from '../../components/ResourceListPage'
import { StatusBadge } from '../../components/ui'
import type { CostCode } from '../../lib/api/types'

const FIELDS: FieldSpec[] = [
  { name: 'code', label: 'Code', required: true, maxLength: 40, help: 'e.g. 05-120' },
  { name: 'name', label: 'Name', required: true, maxLength: 200 },
  { name: 'category', label: 'Category', maxLength: 100 },
  { name: 'active', label: 'Active', type: 'checkbox' },
  { name: 'description', label: 'Description', type: 'textarea', maxLength: 5000 },
]

const toValues = (c: CostCode): FormValues => ({
  code: c.code,
  name: c.name,
  category: c.category ?? '',
  active: c.active,
  description: c.description ?? '',
})

export function CostCodesPage() {
  return (
    <ResourceListPage<CostCode>
      title="Cost codes"
      itemLabel="cost code"
      rowLabel={(c) => c.code}
      resource="cost-codes"
      searchLabel="Search code or name"
      managePermission="cost_codes:manage"
      createFields={FIELDS}
      createDefaults={{ active: true }}
      detailPath={(c) => `/cost-codes/${c.id}`}
      emptyText="No cost codes match."
      columns={[
        { header: 'Code', cell: (c) => c.code, nowrap: true },
        { header: 'Name', cell: (c) => c.name },
        { header: 'Category', cell: (c) => c.category ?? '—' },
        { header: 'Status', nowrap: true, cell: (c) => <StatusBadge status={c.active ? 'active' : 'inactive'} /> },
      ]}
    />
  )
}

export function CostCodeDetailPage() {
  return (
    <ResourceDetailPage<CostCode>
      resource="cost-codes"
      backLabel="Cost codes"
      title={(c) => `${c.code} · ${c.name}`}
      managePermission="cost_codes:manage"
      editFields={FIELDS}
      toFormValues={toValues}
      details={(c) => [
        ['Category', c.category],
        ['Status', <StatusBadge key="s" status={c.active ? 'active' : 'inactive'} />],
        ['Description', c.description],
      ]}
    />
  )
}
