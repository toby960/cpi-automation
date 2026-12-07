import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Building2, CircleCheck, FileSearch, History, LockKeyhole, Receipt, RotateCcw, Save, Scale, Settings2, Truck } from 'lucide-react'
import { type FormEvent, type ReactNode, useState } from 'react'

import { AiFeaturesCard } from '../ai/AiPanels'
import { Button, ErrorState, Loading, PageHeader, type IconType } from '../../components/ui'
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

type Unit = 'percent' | 'money' | 'score'
const FIELDS: { section: Section; key: string; label: string; help: string; step: string; unit: Unit }[] = [
  { section: 'matching', key: 'price_tolerance_pct', label: 'Unit price tolerance (%)', help: 'An invoice unit price may exceed the PO price by this percentage before a price-variance exception.', step: '0.01', unit: 'percent' },
  { section: 'matching', key: 'price_tolerance_amount', label: 'Unit price tolerance (amount)', help: 'Or by this absolute amount per unit, whichever is larger.', step: '0.01', unit: 'money' },
  { section: 'matching', key: 'quantity_tolerance_pct', label: 'Quantity tolerance (%)', help: 'Billed quantity may exceed accepted quantity by this percentage.', step: '0.01', unit: 'percent' },
  { section: 'matching', key: 'rounding_tolerance', label: 'Invoice total rounding tolerance', help: 'Allowed difference between the printed total and lines + tax + shipping − discount.', step: '0.01', unit: 'money' },
  { section: 'receiving', key: 'over_receipt_tolerance_pct', label: 'Over-receipt tolerance (%)', help: 'Accepting more than ordered beyond this needs an authorized override.', step: '0.01', unit: 'percent' },
  { section: 'extraction', key: 'critical_threshold', label: 'Extraction confidence threshold (0.5–1)', help: 'Below this confidence on a critical field (vendor, number, total, PO), the document goes to review.', step: '0.01', unit: 'score' },
  { section: 'extraction', key: 'rounding_tolerance', label: 'Extraction arithmetic tolerance', help: 'Allowed rounding when checking extracted totals.', step: '0.01', unit: 'money' },
]

const SECTIONS: { id: string; section?: Section; title: string; description: string; icon: IconType }[] = [
  { id: 'settings-details', title: 'Organization details', description: 'Name, legal name and timezone used across the workspace.', icon: Building2 },
  { id: 'settings-matching', section: 'matching', title: 'Invoice matching', description: 'Tolerances for two- and three-way matching. Variances beyond them raise an exception.', icon: Scale },
  { id: 'settings-receiving', section: 'receiving', title: 'Receiving', description: 'Limits for accepting more material than was ordered.', icon: Truck },
  { id: 'settings-extraction', section: 'extraction', title: 'Document extraction', description: 'When AI-extracted invoice data must be reviewed by a person.', icon: FileSearch },
]

const INPUT =
  'block min-h-11 w-full rounded-lg border border-slate-300 bg-surface px-3 py-2 text-sm text-slate-900 shadow-sm placeholder:text-slate-400 hover:border-slate-400 focus:border-brand-500 focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-0 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-600 disabled:hover:border-slate-300 md:min-h-10'

function SectionCard({ id, title, description, icon: Icon, children, aside }: { id: string; title: string; description: string; icon: IconType; children: ReactNode; aside?: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="scroll-mt-24 overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-card animate-fade-in">
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
        <div className="flex min-w-0 items-start gap-3">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300">
            <Icon className="size-4.5" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <h2 id={`${id}-title`} className="text-base font-semibold text-slate-900">
              {title}
            </h2>
            <p className="mt-0.5 text-sm text-slate-500">{description}</p>
          </div>
        </div>
        {aside}
      </header>
      <div className="px-5 py-5">{children}</div>
    </section>
  )
}

function UnitInput({ unit, currency, children }: { unit: Unit; currency: string; children: ReactNode }) {
  const symbol = currency === 'USD' ? '$' : currency
  return (
    <div className="relative self-start">
      {unit === 'money' && <span aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-sm text-slate-500">{symbol}</span>}
      {children}
      {unit !== 'money' && (
        <span aria-hidden="true" className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-sm text-slate-500">
          {unit === 'percent' ? '%' : 'score'}
        </span>
      )}
    </div>
  )
}

function ToleranceField({
  fd,
  value,
  fallback,
  currency,
  disabled,
}: {
  fd: (typeof FIELDS)[number]
  value: string
  fallback: string
  currency: string
  disabled: boolean
}) {
  const id = `setting-${fd.section}-${fd.key}`
  const isDefault = Number(value) === Number(fallback)
  return (
    <div className="grid gap-x-6 gap-y-2 py-4 first:pt-0 last:pb-0 sm:grid-cols-[minmax(0,1fr)_11rem]">
      <div className="min-w-0">
        <label htmlFor={id} className="text-sm font-medium text-slate-900">
          {fd.label}
        </label>
        <p id={`${id}-help`} className="mt-0.5 text-xs leading-relaxed text-slate-500">
          {fd.help}{' '}
          <span className="whitespace-nowrap">
            Default {fallback}
            {!isDefault && <span className="ml-1.5 rounded-full bg-amber-50 px-1.5 py-px text-[11px] font-medium text-amber-800 ring-1 ring-amber-600/20 ring-inset">Customised</span>}
          </span>
        </p>
      </div>
      <UnitInput unit={fd.unit} currency={currency}>
        <input
          id={id}
          name={`${fd.section}.${fd.key}`}
          type="number"
          min="0"
          step={fd.step}
          inputMode="decimal"
          defaultValue={value}
          disabled={disabled}
          aria-describedby={`${id}-help`}
          className={`${INPUT} text-right tabular-nums ${fd.unit === 'money' ? 'pl-8' : 'pr-14'}`}
        />
      </UnitInput>
    </div>
  )
}

export function OrganizationSettingsPage() {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const canManage = usePermission('org:manage')
  const org = useQuery({ queryKey: ['organization'], queryFn: () => api.get<Org>('/organizations/current') })
  const view = useQuery({ queryKey: ['organization', 'settings'], queryFn: () => api.get<SettingsView>('/organizations/current/settings') })
  const [saved, setSaved] = useState<string | null>(null)
  const [dirty, setDirty] = useState(false)
  const [formKey, setFormKey] = useState(0)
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
      setDirty(false)
      setFormKey((k) => k + 1)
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

  function jump(id: string) {
    const el = document.getElementById(id)
    if (!el) return
    el.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' })
    el.querySelector<HTMLElement>('input:not([disabled]), h2')?.focus({ preventScroll: true })
  }

  const currency = org.data?.default_currency ?? 'USD'

  return (
    <section className="space-y-5">
      <PageHeader
        title="Organization settings"
        icon={Settings2}
        eyebrow="Settings"
        subtitle={canManage ? 'Changes are audited with before and after values.' : 'Read-only: only owners and administrators can change these.'}
      />
      {saved && (
        <p role="status" className="flex items-start gap-2 rounded-xl border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-900 animate-slide-up">
          <CircleCheck className="mt-0.5 size-4 shrink-0 text-green-700" aria-hidden="true" />
          {saved}
        </p>
      )}
      {!canManage && (
        <p className="flex items-start gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-700">
          <LockKeyhole className="mt-0.5 size-4 shrink-0 text-slate-500" aria-hidden="true" />
          You can view these controls. Ask an owner or administrator to change them.
        </p>
      )}

      <div className="grid items-start gap-6 lg:grid-cols-[13rem_minmax(0,1fr)] xl:grid-cols-[15rem_minmax(0,1fr)]">
        <nav aria-label="Settings sections" className="hidden lg:sticky lg:top-20 lg:block">
          <ul className="space-y-0.5">
            {SECTIONS.map((s) => (
              <li key={s.id}>
                <a
                  href={`#${s.id}`}
                  onClick={(e) => {
                    e.preventDefault()
                    jump(s.id)
                  }}
                  className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium text-slate-600 transition-colors hover:bg-surface hover:text-slate-900 hover:shadow-card"
                >
                  <s.icon className="size-4 text-slate-400" aria-hidden="true" />
                  {s.title}
                </a>
              </li>
            ))}
          </ul>
          <div className="mt-5 rounded-xl border border-slate-200 bg-surface p-3.5 text-xs leading-relaxed text-slate-600 shadow-card">
            <p className="flex items-center gap-1.5 font-semibold text-slate-800">
              <History className="size-3.5" aria-hidden="true" />
              Changes are audited
            </p>
            <p className="mt-1">Every save records who changed what, the before and after values and your reason. Past matches keep the policy version they used.</p>
          </div>
        </nav>

        <div className="min-w-0 space-y-6">
          {org.isPending && <Loading />}
          {org.isError && <ErrorState error={org.error} onRetry={() => org.refetch()} />}
          {org.data && (
            <SectionCard {...SECTIONS[0]!}>
              <form onSubmit={onOrg}>
                <div className="grid gap-4 sm:grid-cols-2">
                  <label className="block min-w-0">
                    <span className="block text-sm font-medium text-slate-700">Name</span>
                    <input name="name" defaultValue={org.data.name} disabled={!canManage} required minLength={2} className={`mt-1.5 ${INPUT}`} />
                  </label>
                  <label className="block min-w-0">
                    <span className="block text-sm font-medium text-slate-700">Legal name</span>
                    <input name="legal_name" defaultValue={org.data.legal_name ?? ''} disabled={!canManage} className={`mt-1.5 ${INPUT}`} />
                  </label>
                  <label className="block min-w-0">
                    <span className="block text-sm font-medium text-slate-700">Timezone (IANA)</span>
                    <input name="timezone" defaultValue={org.data.timezone} disabled={!canManage} className={`mt-1.5 font-mono ${INPUT}`} />
                    <span className="mt-1 block text-xs text-slate-500">For example America/Chicago. Dates display in this timezone.</span>
                  </label>
                  <div className="min-w-0">
                    <span className="block text-sm font-medium text-slate-700">Currency</span>
                    <p className="mt-1.5 flex min-h-11 items-center gap-2 rounded-lg border border-dashed border-slate-300 px-3 text-sm text-slate-700 md:min-h-10">
                      <span className="font-semibold tabular-nums">{org.data.default_currency}</span>
                      <span className="text-xs text-slate-500">· fixed for this organization</span>
                    </p>
                  </div>
                </div>
                {canManage && (
                  <div className="mt-5 flex justify-end border-t border-slate-100 pt-4">
                    <Button type="submit" icon={Save} loading={saveOrg.isPending}>
                      Save details
                    </Button>
                  </div>
                )}
              </form>
              {saveOrg.isError && (
                <div className="mt-3">
                  <ErrorState error={saveOrg.error} />
                </div>
              )}
            </SectionCard>
          )}

          {view.isPending && <Loading />}
          {view.isError && <ErrorState error={view.error} onRetry={() => view.refetch()} />}
          {view.data && (
            <form key={formKey} className="space-y-6" onSubmit={onSettings} onInput={() => setDirty(true)} aria-label="Control settings (tolerances)">
              {SECTIONS.slice(1).map((s) => (
                <SectionCard
                  key={s.id}
                  {...s}
                  aside={
                    s.section === 'matching' ? (
                      <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-600">
                        <Receipt className="size-3.5" aria-hidden="true" />
                        Current matching policy version: <code className="font-mono font-semibold text-slate-900">{view.data.matching_policy_version}</code>
                      </span>
                    ) : undefined
                  }
                >
                  <div className="divide-y divide-slate-100">
                    {FIELDS.filter((fd) => fd.section === s.section).map((fd) => (
                      <ToleranceField
                        key={`${fd.section}.${fd.key}`}
                        fd={fd}
                        value={view.data.settings[fd.section][fd.key] ?? ''}
                        fallback={view.data.defaults[fd.section][fd.key] ?? ''}
                        currency={currency}
                        disabled={!canManage}
                      />
                    ))}
                  </div>
                </SectionCard>
              ))}

              {canManage && (
                <div className="z-10 rounded-xl md:sticky md:bottom-3 border border-slate-200 bg-surface-raised/95 p-4 shadow-overlay backdrop-blur supports-[backdrop-filter]:bg-surface-raised/85">
                  <div className="flex flex-col gap-3 md:flex-row md:items-end">
                    <label className="block min-w-0 flex-1">
                      <span className="flex items-center gap-2 text-sm font-medium text-slate-700">
                        Reason for the change
                        {dirty && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-px text-[11px] font-medium text-amber-800 ring-1 ring-amber-600/20 ring-inset">
                            <span aria-hidden="true" className="size-1.5 rounded-full bg-amber-500" />
                            Unsaved changes
                          </span>
                        )}
                      </span>
                      <input name="reason" required minLength={3} placeholder="e.g. Steel supplier price volatility, agreed with controller" className={`mt-1.5 ${INPUT}`} />
                    </label>
                    <div className="flex gap-2">
                      {dirty && (
                        <Button variant="ghost" icon={RotateCcw} onClick={() => { setDirty(false); setFormKey((k) => k + 1) }}>
                          Discard
                        </Button>
                      )}
                      <Button type="submit" icon={Save} loading={saveSettings.isPending} className="flex-1 md:flex-none">
                        Save settings
                      </Button>
                    </div>
                  </div>
                  <p className="mt-2 flex items-center gap-1.5 text-xs text-slate-500">
                    <History className="size-3.5 shrink-0" aria-hidden="true" />
                    Changes are audited with before and after values and apply to new matches only.
                  </p>
                </div>
              )}
              {saveSettings.isError && <ErrorState error={saveSettings.error} />}
            </form>
          )}
          <AiFeaturesCard canManage={canManage} />
        </div>
      </div>
    </section>
  )
}
