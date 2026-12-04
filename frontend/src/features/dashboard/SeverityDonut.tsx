import { Donut, type Slice } from '../reports/charts'

/** Status colours (severity is a status), always paired with the severity name and count. */
const SEVERITIES: Slice[] = [
  { key: 'critical', label: 'Critical', value: 0, stroke: 'stroke-red-700', dot: 'bg-red-700' },
  { key: 'high', label: 'High', value: 0, stroke: 'stroke-red-500', dot: 'bg-red-500' },
  { key: 'medium', label: 'Medium', value: 0, stroke: 'stroke-amber-500', dot: 'bg-amber-500' },
  { key: 'low', label: 'Low', value: 0, stroke: 'stroke-blue-500', dot: 'bg-blue-500' },
  { key: 'info', label: 'Info', value: 0, stroke: 'stroke-slate-400', dot: 'bg-slate-400' },
]

export function SeverityDonut({ counts }: { counts: Record<string, number> }) {
  const slices = SEVERITIES.map((s) => ({ ...s, value: counts[s.key] ?? 0 }))
  const total = slices.reduce((a, s) => a + s.value, 0)
  return (
    <Donut
      slices={slices}
      label={`${total} open exceptions: ${slices.map((s) => `${s.label} ${s.value}`).join(', ')}`}
      centerLabel="open"
      legend={(s, active, setActive) => (
        <div
          key={s.key}
          onMouseEnter={() => setActive(s.key)}
          onMouseLeave={() => setActive(null)}
          className={`flex items-center gap-3 rounded-lg px-2 py-1.5 text-sm transition-colors ${active ? 'bg-slate-100' : ''}`}
        >
          <span aria-hidden="true" className={`size-2.5 shrink-0 rounded-full ${s.dot}`} />
          <span className="flex-1 text-slate-700">{s.label}</span>
          <span className="w-16 text-right text-xs text-slate-500 tabular-nums" aria-hidden="true">
            {total > 0 ? `${Math.round((s.value / total) * 100)}%` : '—'}
          </span>
          <span className="w-8 text-right font-semibold text-slate-900 tabular-nums" data-testid={`severity-${s.key}`}>
            {s.value}
          </span>
        </div>
      )}
    />
  )
}
