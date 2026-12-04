import { useMutation } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import type { ReactNode } from 'react'

import { Button, ErrorState, type IconType } from '../../components/ui'
import { apiBlob } from '../../lib/api/client'
import type { AgingBuckets, DurationStat, Rate } from '../../lib/api/types'
import { formatMoney } from '../../lib/formatting/format'
import { ColumnChart } from './charts'
import { compactMoney } from './chartUtils'
import { AGING_LABELS } from './reportFormat'

/** A headline number: label, optional icon, large tabular value, optional context line. */
export function StatTile({
  label,
  value,
  hint,
  testId,
  icon: Icon,
  tone = 'brand',
}: {
  label: string
  value: ReactNode
  hint?: ReactNode
  testId?: string
  icon?: IconType
  tone?: 'brand' | 'amber' | 'red' | 'green' | 'slate'
}) {
  return (
    <div className="group relative min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-surface p-4 shadow-card transition-shadow duration-150 hover:shadow-raised">
      <div className="flex items-start justify-between gap-2">
        <dt className="text-[13px] leading-snug font-medium text-slate-600">{label}</dt>
        {Icon && (
          <span className={`flex size-8 shrink-0 items-center justify-center rounded-lg ${TILE_TONES[tone]}`}>
            <Icon className="size-4" aria-hidden="true" />
          </span>
        )}
      </div>
      <dd className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-900 tabular-nums" data-testid={testId}>{value}</dd>
      {hint ? <dd className="mt-1 text-xs text-slate-500">{hint}</dd> : null}
    </div>
  )
}

const TILE_TONES = {
  brand: 'bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300',
  amber: 'bg-amber-50 text-amber-700',
  red: 'bg-red-50 text-red-700',
  green: 'bg-green-50 text-green-700',
  slate: 'bg-slate-100 text-slate-600',
} as const

/** A rate, or an explicit "not enough data" when the sample is too small to mean anything. */
export function RateText({ rate }: { rate: Rate }) {
  if (rate.percent === null) {
    return <span className="text-sm font-normal text-slate-500">Not enough data ({rate.denominator})</span>
  }
  return <span>{rate.percent}% <span className="text-sm font-normal text-slate-500">({rate.numerator} of {rate.denominator})</span></span>
}

export function DurationText({ d }: { d: DurationStat }) {
  if (!d.sufficient_data || d.median_hours === null) {
    return <span className="text-sm font-normal text-slate-500">Not enough data ({d.count})</span>
  }
  const h = Number(d.median_hours)
  return <span>{h >= 48 ? `${(h / 24).toFixed(1)} days` : `${d.median_hours} h`} <span className="text-sm font-normal text-slate-500">median · {d.count}</span></span>
}

/** Single-series meter: budget used. One hue for magnitude; "over budget" is stated in text. */
export function BudgetMeter({ percent, label, wide = false }: { percent: string | null; label: string; wide?: boolean }) {
  const value = percent === null ? null : Number(percent)
  const width = value === null ? 0 : Math.min(100, value)
  const over = value !== null && value > 100
  return (
    <div className={`flex items-center gap-2 ${wide ? 'w-full' : ''}`} title={`${label}: ${percent === null ? 'no budget' : `${percent}% of budget`}`}>
      <div
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value ?? 0}
        aria-valuetext={value === null ? 'No budget set' : `${percent}% of budget used${over ? ', over budget' : ''}`}
        className={`h-2 overflow-hidden rounded-full bg-slate-200 ${wide ? 'min-w-0 flex-1' : 'w-28'}`}
      >
        <div className={`h-full rounded-full transition-[width] duration-500 ${over ? 'bg-red-600' : 'bg-brand-600 dark:bg-brand-400'}`} style={{ width: `${width}%` }} />
      </div>
      <span className={`shrink-0 text-xs tabular-nums text-slate-700 ${wide ? 'w-28 text-right' : 'w-24'}`}>
        {value === null ? 'No budget' : `${percent}%`}
        {over && <strong className="ml-1 text-red-800">▲ over</strong>}
      </span>
    </div>
  )
}

/**
 * AP aging: a single-hue column chart (magnitude) plus the exact amounts as text below it,
 * which is also the accessible alternative to the chart.
 */
export function AgingBars({ buckets }: { buckets: AgingBuckets }) {
  const data = AGING_LABELS.map(([k, label]) => ({
    key: k,
    label: SHORT_AGING[k],
    value: Number(buckets[k]),
    display: `${label}: ${formatMoney(buckets[k])}`,
    short: compactMoney(buckets[k]),
  }))
  return (
    <div>
      <ColumnChart data={data} label="Approved payables by days past due" emptyText="No approved payables" />
      <dl aria-label="Approved payables by days past due" className="mt-4 grid gap-x-8 gap-y-2 border-t border-slate-100 pt-3 sm:grid-cols-2 xl:grid-cols-3">
        {AGING_LABELS.map(([k, label]) => (
          <div key={k} className="flex min-w-0 items-baseline justify-between gap-2 text-sm">
            <dt className="truncate text-slate-600">{label}</dt>
            <dd className="font-medium text-slate-900 tabular-nums" data-testid={`aging-${k}`}>{formatMoney(buckets[k])}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

const SHORT_AGING: Record<keyof AgingBuckets, string> = {
  current: 'Not due',
  days_1_30: '1–30',
  days_31_60: '31–60',
  days_61_90: '61–90',
  days_over_90: '90+',
  no_due_date: 'No date',
}

/** Download a report as CSV (formula-safe on the server; the download is audited). */
export function CsvButton({ path, filename }: { path: string; filename: string }) {
  const download = useMutation({
    mutationFn: () => apiBlob(path),
    onSuccess: (blob) => {
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      a.click()
      URL.revokeObjectURL(url)
    },
  })
  return (
    <span className="inline-flex flex-col items-end gap-2">
      <Button variant="secondary" icon={Download} loading={download.isPending} onClick={() => download.mutate()}>Download CSV</Button>
      {download.isError && <ErrorState error={download.error} />}
    </span>
  )
}
