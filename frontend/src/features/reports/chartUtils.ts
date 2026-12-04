import { useEffect, useRef, useState } from 'react'

/** Width of an element, tracked with ResizeObserver (jsdom has none: falls back to 480). */
export function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const measure = () => setWidth(el.clientWidth || 480)
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, width]
}

/** Compact money for chart labels ("$13.4k"); the exact amount is in the tooltip and table. */
export function compactMoney(value: string | number): string {
  const n = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(n)) return String(value)
  const abs = Math.abs(n)
  const sign = n < 0 ? '-' : ''
  if (abs >= 1_000_000) return `${sign}$${(abs / 1_000_000).toFixed(abs >= 10_000_000 ? 0 : 1)}M`
  if (abs >= 1_000) return `${sign}$${(abs / 1_000).toFixed(abs >= 100_000 ? 0 : 1)}k`
  return `${sign}$${abs.toFixed(0)}`
}

/** Adds decimal money strings exactly (integer cents via BigInt), returns "1234.50". */
export function sumMoney(values: (string | null | undefined)[]): string {
  let cents = 0n
  for (const v of values) {
    if (!v) continue
    const m = /^(-)?(\d+)(?:\.(\d+))?$/.exec(v.trim())
    if (!m) continue
    const c = BigInt(m[2]!) * 100n + BigInt(((m[3] ?? '') + '00').slice(0, 2))
    cents += m[1] ? -c : c
  }
  const neg = cents < 0n
  const abs = neg ? -cents : cents
  return `${neg ? '-' : ''}${abs / 100n}.${(abs % 100n).toString().padStart(2, '0')}`
}

