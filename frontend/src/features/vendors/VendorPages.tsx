import { useState } from 'react'

import type { FieldSpec, FormValues } from '../../components/forms'
import { ResourceDetailPage } from '../../components/ResourceDetailPage'
import { ResourceListPage } from '../../components/ResourceListPage'
import { StatusBadge } from '../../components/ui'
import type { Vendor } from '../../lib/api/types'
import { formatDate } from '../../lib/formatting/format'

const STATUS_OPTIONS = ['pending', 'active', 'suspended', 'archived'].map((s) => ({
  value: s,
  label: s.charAt(0).toUpperCase() + s.slice(1),
}))

const FIELDS: FieldSpec[] = [
  { name: 'vendor_code', label: 'Vendor code', required: true, maxLength: 40 },
  { name: 'display_name', label: 'Display name', required: true, maxLength: 200 },
  { name: 'legal_name', label: 'Legal name', required: true, maxLength: 300 },
  { name: 'status', label: 'Status', type: 'select', required: true, options: STATUS_OPTIONS },
  { name: 'contact_name', label: 'Contact name', maxLength: 200 },
  { name: 'contact_email', label: 'Contact email', type: 'email', maxLength: 320 },
  { name: 'contact_phone', label: 'Contact phone', maxLength: 50 },
  { name: 'payment_terms', label: 'Payment terms', maxLength: 50, help: 'e.g. Net 30' },
  { name: 'approved_vendor', label: 'Approved vendor', type: 'checkbox' },
  { name: 'external_accounting_id', label: 'Accounting system ID', maxLength: 200 },
  { name: 'remit_to_address', label: 'Remit-to address', type: 'textarea', maxLength: 5000 },
]

function toValues(v: Vendor): FormValues {
  return {
    vendor_code: v.vendor_code,
    display_name: v.display_name,
    legal_name: v.legal_name,
    status: v.status,
    contact_name: v.contact_name ?? '',
    contact_email: v.contact_email ?? '',
    contact_phone: v.contact_phone ?? '',
    payment_terms: v.payment_terms ?? '',
    approved_vendor: v.approved_vendor,
    external_accounting_id: v.external_accounting_id ?? '',
    remit_to_address: v.remit_to_address ?? '',
  }
}

export function VendorsPage() {
  const [status, setStatus] = useState('')
  return (
    <ResourceListPage<Vendor>
      title="Vendors"
      resource="vendors"
      searchLabel="Search code or name"
      managePermission="vendors:manage"
      createFields={FIELDS}
      createDefaults={{ status: 'pending', approved_vendor: false }}
      detailPath={(v) => `/vendors/${v.id}`}
      extraParams={status ? { status } : undefined}
      emptyText="No vendors match."
      filters={
        <label className="text-sm">
          <span className="block font-medium text-slate-700">Status</span>
          <select
            className="mt-1 rounded border border-slate-300 px-2 py-1.5"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            <option value="">All</option>
            {STATUS_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
      }
      columns={[
        { header: 'Vendor', cell: (v) => v.display_name },
        { header: 'Code', cell: (v) => v.vendor_code },
        { header: 'Status', cell: (v) => <StatusBadge status={v.status} /> },
        { header: 'Approved', cell: (v) => (v.approved_vendor ? 'Yes' : 'No') },
        { header: 'Terms', cell: (v) => v.payment_terms ?? '—' },
      ]}
    />
  )
}

export function VendorDetailPage() {
  return (
    <ResourceDetailPage<Vendor>
      resource="vendors"
      backLabel="Vendors"
      title={(v) => v.display_name}
      subtitle={(v) => (
        <span className="flex items-center gap-2">
          {v.vendor_code} <StatusBadge status={v.status} />
        </span>
      )}
      managePermission="vendors:manage"
      editFields={FIELDS}
      toFormValues={toValues}
      details={(v) => [
        ['Legal name', v.legal_name],
        ['Approved vendor', v.approved_vendor ? 'Yes' : 'No'],
        ['Contact', v.contact_name],
        ['Email', v.contact_email],
        ['Phone', v.contact_phone],
        ['Payment terms', v.payment_terms],
        ['Currency', v.default_currency],
        ['Accounting system ID', v.external_accounting_id],
        ['Remit-to address', v.remit_to_address],
        ['Last updated', formatDate(v.updated_at)],
      ]}
    />
  )
}
