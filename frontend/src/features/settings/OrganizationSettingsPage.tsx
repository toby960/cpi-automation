import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'

import { Button, Card, ErrorState, Loading, PageHeader } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { api } from '../../lib/api/client'
import { usePermission } from '../../lib/auth/session'

type Section = 'matching' | 'receiving' | 'extraction'
type Settings = Record<Section, Record<string, string>>
interface SettingsView {
  settings: Settings
  defaults: Settings
  matching_policy_version: string
}
interface Org {
  id: string
  name: string
  legal_name: string | null
  timezone: string
  default_currency: string
}

const FIELDS: { section: Section; key: string; label: string; help: string; step: string }[] = [
  { section: 'matching', key: 'price_tolerance_pct', label: 'Unit price tolerance (%)', help: 'An invoice unit price may exceed the PO price by this percentage before a price-variance exception.', step: '0.01' },
  { section: 'matching', key: 'price_tolerance_amount', label: 'Unit price tolerance (amount)', help: 'Or by this absolute amount per unit, whichever is larger.', step: '0.01' },
  { section: 'matching', key: 'quantity_tolerance_pct', label: 'Quantity tolerance (%)', help: 'Billed quantity may exceed accepted quantity by this percentage.', step: '0.01' },
  { section: 'matching', key: 'rounding_tolerance', label: 'Invoice total rounding tolerance', help: 'Allowed difference between the printed total and lines + tax + shipping − discount.', step: '0.01' },
  { section: 'receiving', key: 'over_receipt_tolerance_pct', label: 'Over-receipt tolerance (%)', help: 'Accepting more than ordered beyond this needs an authorized override.', step: '0.01' },
  { section: 'extraction', key: 'critical_threshold', label: 'Extraction confidence threshold (0.5–1)', help: 'Below this confidence on a critical field (vendor, number, total, PO), the document goes to review.', step: '0.01' },
  { section: 'extraction', key: 'rounding_tolerance', label: 'Extraction arithmetic tolerance', help: 'Allowed rounding when checking extracted totals.', step: '0.01' },
]

export function OrganizationSettingsPage() {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const canManage = usePermission('org:manage')
  const org = useQuery({ queryKey: ['organization'], queryFn: () => api.get<Org>('/organizations/current') })
  const view = useQuery({ queryKey: ['organization', 'settings'], queryFn: () => api.get<SettingsView>('/organizations/current/settings') })
  const [saved, setSaved] = useState<string | null>(null)
  const saveOrg = useMutation({
    mutationFn: (body: Partial<Org>) => api.patch<Org>('/organizations/current', body),
    onSuccess: (o) => {
      qc.setQueryData(['organization'], o)
      void qc.invalidateQueries({ queryKey: ['me'] })
      setSaved('Organization details saved.')
    },
  })
  const saveSettings = useMutation({
    mutationFn: (body: Settings & { reason: string }) => api.put<SettingsView>('/organizations/current/settings', body),
    onSuccess: (v) => {
      qc.setQueryData(['organization', 'settings'], v)
      setSaved('Control settings saved. New matches use the new policy version; past matches keep theirs.')
    },
  })

  function onOrg(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    saveOrg.mutate({ name: String(f.get('name')).trim(), legal_name: String(f.get('legal_name')).trim(), timezone: String(f.get('timezone')).trim() })
  }

  async function onSettings(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!view.data) return
    const f = new FormData(e.currentTarget)
    const next: Settings = { matching: { ...view.data.settings.matching }, receiving: { ...view.data.settings.receiving }, extraction: { ...view.data.settings.extraction } }
    for (const fd of FIELDS) next[fd.section][fd.key] = String(f.get(`${fd.section}.${fd.key}`)).trim()
    const reason = String(f.get('reason')).trim()
    const ok = await confirm({
      title: 'Change control settings?',
      body: 'This changes how future invoices and deliveries are checked (tolerances and review thresholds). Past matches keep the policy version they used.',
      confirmLabel: 'Save control settings',
    })
    if (ok) saveSettings.mutate({ ...next, reason })
  }

  return (
    <section className="space-y-4">
      <PageHeader title="Organization settings" subtitle={canManage ? 'Changes are audited with before and after values.' : 'Read-only: only owners and administrators can change these.'} />
      {saved && <p role="status" className="rounded border border-green-300 bg-green-50 p-2 text-sm">{saved}</p>}
      {org.isPending && <Loading />}
      {org.isError && <ErrorState error={org.error} onRetry={() => org.refetch()} />}
      {org.data && (
        <Card title="Organization details">
          <form className="flex flex-wrap items-end gap-3" onSubmit={onOrg}>
            <label className="text-sm"><span className="block text-slate-700">Name</span><input name="name" defaultValue={org.data.name} disabled={!canManage} required minLength={2} className="mt-1 w-56 rounded border border-slate-300 px-2 py-1.5" /></label>
            <label className="text-sm"><span className="block text-slate-700">Legal name</span><input name="legal_name" defaultValue={org.data.legal_name ?? ''} disabled={!canManage} className="mt-1 w-64 rounded border border-slate-300 px-2 py-1.5" /></label>
            <label className="text-sm"><span className="block text-slate-700">Timezone (IANA)</span><input name="timezone" defaultValue={org.data.timezone} disabled={!canManage} className="mt-1 w-48 rounded border border-slate-300 px-2 py-1.5" /></label>
            <span className="text-sm text-slate-600">Currency: {org.data.default_currency}</span>
            {canManage && <Button type="submit" disabled={saveOrg.isPending}>Save details</Button>}
          </form>
          {saveOrg.isError && <ErrorState error={saveOrg.error} />}
        </Card>
      )}
      {view.isPending && <Loading />}
      {view.isError && <ErrorState error={view.error} onRetry={() => view.refetch()} />}
      {view.data && (
        <Card title="Control settings (tolerances)">
          <p className="mb-3 text-sm text-slate-600">Current matching policy version: <code>{view.data.matching_policy_version}</code></p>
          <form className="space-y-3" onSubmit={onSettings}>
            {FIELDS.map((fd) => (
              <label key={`${fd.section}.${fd.key}`} className="grid gap-1 text-sm sm:grid-cols-[18rem_8rem_1fr] sm:items-center">
                <span className="font-medium text-slate-700">{fd.label}</span>
                <input
                  name={`${fd.section}.${fd.key}`}
                  type="number"
                  min="0"
                  step={fd.step}
                  defaultValue={view.data.settings[fd.section][fd.key]}
                  disabled={!canManage}
                  className="rounded border border-slate-300 px-2 py-1"
                />
                <span className="text-xs text-slate-500">{fd.help} Default {view.data.defaults[fd.section][fd.key]}.</span>
              </label>
            ))}
            {canManage && (
              <div className="flex flex-wrap items-end gap-3">
                <label className="text-sm"><span className="block text-slate-700">Reason for the change</span><input name="reason" required minLength={3} className="mt-1 w-80 rounded border border-slate-300 px-2 py-1.5" /></label>
                <Button type="submit" disabled={saveSettings.isPending}>Save settings</Button>
              </div>
            )}
          </form>
          {saveSettings.isError && <ErrorState error={saveSettings.error} />}
        </Card>
      )}
    </section>
  )
}
