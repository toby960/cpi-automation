/**
 * Hand-built SVG charts (no chart library). Rules from docs/DESIGN_SYSTEM.md:
 * one hue (brand) for magnitude, status colours only for status, values as text labels,
 * a hover/focus tooltip, and a text/table alternative next to every chart.
 * Geometry may use floats; every number a person reads comes from the API's decimal strings.
 */
import { type ReactNode, useState } from 'react'

import { useWidth } from './chartUtils'

export interface Datum {
  key: string
  label: string
  /** Numeric magnitude for geometry only. */
  value: number
  /** Exact text shown in the tooltip, e.g. "$13,450.00" or "12 invoices". */
  display: string
  /** Short label printed on the mark ("$13.4k"); omitted when there is no room. */
  short?: string
}

function ChartTooltip({ x, y, children, width }: { x: number; y: number; children: ReactNode; width: number }) {
  // Keep the bubble inside the chart: anchor left/right near the edges.
  const anchor = x < 80 ? 'translate(0,-100%)' : x > width - 80 ? 'translate(-100%,-100%)' : 'translate(-50%,-100%)'
  return (
    <div
      role="presentation"
      className="pointer-events-none absolute z-10 rounded-lg bg-ink-950 px-2.5 py-1.5 text-xs whitespace-nowrap text-white shadow-overlay ring-1 ring-white/10 animate-fade-in"
      style={{ left: x, top: y - 8, transform: anchor }}
    >
      {children}
    </div>
  )
}

/**
 * Vertical columns, one hue. Each column is focusable and named, so keyboard and screen-reader
 * users get the same value the tooltip shows.
 */
export function ColumnChart({
  data,
  label,
  height = 190,
  emptyText = 'No data',
}: {
  data: Datum[]
  label: string
  height?: number
  emptyText?: string
}) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [active, setActive] = useState<string | null>(null)
  const top = 24
  const bottom = 26
  const plotH = height - top - bottom
  const max = Math.max(0, ...data.map((d) => d.value))
  const band = data.length ? width / data.length : 0
  const barW = Math.max(4, Math.min(44, band * 0.62))
  const labelEvery = band >= 56 ? 1 : Math.ceil(56 / Math.max(1, band))
  const showValues = band >= 34
  const act = data.findIndex((d) => d.key === active)
  return (
    <div ref={ref} className="relative w-full" style={{ height }}>
      {width > 0 && (
        <svg width={width} height={height} role="group" aria-label={label} className="block overflow-visible">
          {[0, 0.5, 1].map((f) => (
            <line
              key={f}
              x1={0}
              x2={width}
              y1={top + plotH * (1 - f)}
              y2={top + plotH * (1 - f)}
              className={f === 0 ? 'stroke-slate-300' : 'stroke-slate-200'}
              strokeDasharray={f === 0 ? undefined : '3 4'}
              strokeWidth={1}
            />
          ))}
          {max === 0 && (
            <text x={width / 2} y={top + plotH / 2} textAnchor="middle" className="fill-slate-500 text-xs">
              {emptyText}
            </text>
          )}
          {data.map((d, i) => {
            const h = max > 0 ? Math.max(d.value > 0 ? 3 : 0, (d.value / max) * plotH) : 0
            const cx = band * i + band / 2
            const x = cx - barW / 2
            const y = top + plotH - h
            const r = Math.min(4, barW / 2, h)
            const on = active === d.key
            return (
              <g
                key={d.key}
                role="img"
                tabIndex={0}
                aria-label={`${d.label}: ${d.display}`}
                onMouseEnter={() => setActive(d.key)}
                onMouseLeave={() => setActive(null)}
                onFocus={() => setActive(d.key)}
                onBlur={() => setActive(null)}
                className="cursor-default outline-none"
              >
                <rect x={band * i} y={top} width={band} height={plotH} className={on ? 'fill-brand-500/[0.06]' : 'fill-transparent'} />
                {h > 0 && (
                  <path
                    d={`M${x},${top + plotH}V${y + r}Q${x},${y} ${x + r},${y}H${x + barW - r}Q${x + barW},${y} ${x + barW},${y + r}V${top + plotH}Z`}
                    className={`transition-colors duration-150 ${on ? 'fill-brand-700 dark:fill-brand-300' : 'fill-brand-600 dark:fill-brand-400'}`}
                  />
                )}
                {on && <rect x={x - 3} y={top - 2} width={barW + 6} height={plotH + 4} rx={6} fill="none" className="stroke-brand-500" strokeWidth={1.5} />}
                {showValues && d.value > 0 && (
                  <text x={cx} y={y - 6} textAnchor="middle" className="fill-slate-700 text-[11px] font-medium tabular-nums">
                    {d.short ?? d.display}
                  </text>
                )}
                {i % labelEvery === 0 && (
                  <text x={cx} y={height - 8} textAnchor="middle" className="fill-slate-500 text-[11px]">
                    {d.label}
                  </text>
                )}
              </g>
            )
          })}
        </svg>
      )}
      {act >= 0 && width > 0 && (
        <ChartTooltip x={band * act + band / 2} y={top + plotH - (max > 0 ? (data[act]!.value / max) * plotH : 0)} width={width}>
          <span className="block text-white/65">{data[act]!.label}</span>
          <span className="font-semibold tabular-nums">{data[act]!.display}</span>
        </ChartTooltip>
      )}
    </div>
  )
}

export interface Slice {
  key: string
  label: string
  value: number
  /** Tailwind stroke class (status colour) for the arc. */
  stroke: string
  /** Matching background class for the legend dot. */
  dot: string
}

/** Donut for a part-to-whole of a handful of status categories; the legend carries the numbers. */
export function Donut({
  slices,
  label,
  centerLabel,
  legend,
}: {
  slices: Slice[]
  label: string
  centerLabel: string
  legend: (slice: Slice, active: boolean, setActive: (k: string | null) => void) => ReactNode
}) {
  const [active, setActive] = useState<string | null>(null)
  const size = 168
  const stroke = 20
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const total = slices.reduce((s, x) => s + x.value, 0)
  const visible = slices.filter((s) => s.value > 0)
  const gap = visible.length > 1 ? 3 : 0
  const offsets = visible.map((_, i) => visible.slice(0, i).reduce((acc, x) => acc + (x.value / total) * c, 0))
  const shown = slices.find((s) => s.key === active)
  return (
    <div className="flex flex-col items-center gap-5 sm:flex-row sm:items-center">
      <div className="relative shrink-0" style={{ width: size, height: size }}>
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label}>
          <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} className="stroke-slate-100" />
          <g transform={`rotate(-90 ${size / 2} ${size / 2})`}>
            {visible.map((s, i) => {
              const len = (s.value / total) * c
              const dash = Math.max(0.5, len - gap)
              return (
                <circle
                  key={s.key}
                  cx={size / 2}
                  cy={size / 2}
                  r={r}
                  fill="none"
                  strokeWidth={active === s.key ? stroke + 4 : stroke}
                  strokeDasharray={`${dash} ${c - dash}`}
                  strokeDashoffset={-offsets[i]!}
                  className={`${s.stroke} transition-[stroke-width,opacity] duration-150 ${active && active !== s.key ? 'opacity-35' : ''}`}
                  onMouseEnter={() => setActive(s.key)}
                  onMouseLeave={() => setActive(null)}
                />
              )
            })}
          </g>
        </svg>
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center" aria-hidden="true">
          <span className="text-3xl font-semibold tracking-tight text-slate-900 tabular-nums">{shown ? shown.value : total}</span>
          <span className="max-w-24 text-xs text-slate-500">{shown ? shown.label : centerLabel}</span>
        </div>
      </div>
      <div className="w-full min-w-0 flex-1">{slices.map((s) => legend(s, active === s.key, setActive))}</div>
    </div>
  )
}

/** Small circular progress ring for a percentage (single hue). */
export function Ring({ percent, size = 44 }: { percent: number | null; size?: number }) {
  const stroke = 5
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const p = percent === null ? 0 : Math.max(0, Math.min(100, percent))
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true" className="shrink-0 -rotate-90">
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} className="stroke-slate-200" />
      {percent !== null && (
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={`${(p / 100) * c} ${c}`}
          className="stroke-brand-600 dark:stroke-brand-400"
        />
      )}
    </svg>
  )
}
