import type { FieldSpec, FormValues } from '../../components/forms'
import { ResourceDetailPage } from '../../components/ResourceDetailPage'
import { ResourceListPage } from '../../components/ResourceListPage'
import { StatusBadge } from '../../components/ui'
import type { Material } from '../../lib/api/types'

const FIELDS: FieldSpec[] = [
  { name: 'sku_or_code', label: 'SKU / code', required: true, maxLength: 40 },
  { name: 'name', label: 'Name', required: true, maxLength: 200 },
  { name: 'default_unit', label: 'Unit of measure', required: true, maxLength: 20, help: 'e.g. ea, cy, roll' },
  { name: 'category', label: 'Category', maxLength: 100 },
  { name: 'active', label: 'Active', type: 'checkbox' },
  { name: 'description', label: 'Description', type: 'textarea', maxLength: 5000 },
]

const toValues = (m: Material): FormValues => ({
  sku_or_code: m.sku_or_code,
  name: m.name,
  default_unit: m.default_unit,
  category: m.category ?? '',
  active: m.active,
  description: m.description ?? '',
})

export function MaterialsPage() {
  return (
    <ResourceListPage<Material>
      title="Materials"
      itemLabel="material"
      rowLabel={(m) => m.sku_or_code}
      resource="materials"
      searchLabel="Search code or name"
      managePermission="materials:manage"
      createFields={FIELDS}
      createDefaults={{ active: true }}
      detailPath={(m) => `/materials/${m.id}`}
      emptyText="No materials match."
      columns={[
        { header: 'Code', cell: (m) => m.sku_or_code, nowrap: true },
        { header: 'Name', cell: (m) => m.name },
        { header: 'Category', cell: (m) => m.category ?? '—' },
        { header: 'Unit', cell: (m) => m.default_unit },
        { header: 'Status', nowrap: true, cell: (m) => <StatusBadge status={m.active ? 'active' : 'inactive'} /> },
      ]}
    />
  )
}

export function MaterialDetailPage() {
  return (
    <ResourceDetailPage<Material>
      resource="materials"
      backLabel="Materials"
      title={(m) => m.name}
      subtitle={(m) => m.sku_or_code}
      managePermission="materials:manage"
      editFields={FIELDS}
      toFormValues={toValues}
      details={(m) => [
        ['Category', m.category],
        ['Unit of measure', m.default_unit],
        ['Status', <StatusBadge key="s" status={m.active ? 'active' : 'inactive'} />],
        ['Description', m.description],
      ]}
    />
  )
}
