import { useMutation } from '@tanstack/react-query'
import type { ReactNode } from 'react'

import { Button, ErrorState } from '../../components/ui'
import { apiBlob } from '../../lib/api/client'
import type { AgingBuckets, DurationStat, Rate } from '../../lib/api/types'
import { formatMoney } from '../../lib/formatting/format'
import { AGING_LABELS } from './reportFormat'

/** A headline number. Text ink only; the label names the metric. */
export function StatTile({ label, value, hint, testId }: { label: string; value: ReactNode; hint?: ReactNode; testId?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <dt className="text-sm text-slate-600">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tabular-nums text-slate-900" data-testid={testId}>{value}</dd>
      {hint ? <dd className="mt-1 text-xs text-slate-500">{hint}</dd> : null}
    </div>
  )
}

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
export function BudgetMeter({ percent, label }: { percent: string | null; label: string }) {
  const value = percent === null ? null : Number(percent)
  const width = value === null ? 0 : Math.min(100, value)
  const over = value !== null && value > 100
  return (
    <div className="flex items-center gap-2" title={`${label}: ${percent === null ? 'no budget' : `${percent}% of budget`}`}>
      <div
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value ?? 0}
        aria-valuetext={value === null ? 'No budget set' : `${percent}% of budget used${over ? ', over budget' : ''}`}
        className="h-2 w-28 overflow-hidden rounded bg-slate-200 dark:bg-slate-700"
      >
        <div className={`h-full rounded ${over ? 'bg-red-700' : 'bg-blue-700'}`} style={{ width: `${width}%` }} />
      </div>
      <span className="w-24 text-xs tabular-nums text-slate-700">
        {value === null ? 'No budget' : `${percent}%`}
        {over && <strong className="ml-1 text-red-800">▲ over</strong>}
      </span>
    </div>
  )
}

/** AP aging totals as labelled horizontal bars (one hue; the table view is the report itself). */
export function AgingBars({ buckets }: { buckets: AgingBuckets }) {
  const values = AGING_LABELS.map(([k, label]) => ({ k, label, v: Number(buckets[k]) }))
  const max = Math.max(1, ...values.map((x) => x.v))
  return (
    <ul className="space-y-1.5" aria-label="Approved payables by days past due">
      {values.map(({ k, label, v }) => (
        <li key={k} className="grid grid-cols-[7rem_1fr_7rem] items-center gap-2 text-sm" title={`${label}: ${formatMoney(buckets[k])}`}>
          <span className="text-slate-700">{label}</span>
          <span className="h-3 rounded bg-slate-100 dark:bg-slate-800">
            {v > 0 && <span className="block h-full rounded bg-blue-700" style={{ width: `${Math.max(2, (v / max) * 100)}%` }} />}
          </span>
          <span className="text-right tabular-nums text-slate-900" data-testid={`aging-${k}`}>{formatMoney(buckets[k])}</span>
        </li>
      ))}
    </ul>
  )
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
    <span>
      <Button variant="secondary" disabled={download.isPending} onClick={() => download.mutate()}>Download CSV</Button>
      {download.isError && <ErrorState error={download.error} />}
    </span>
  )
}
