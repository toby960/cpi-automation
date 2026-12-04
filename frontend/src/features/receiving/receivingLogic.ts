import { isDecimal } from '../../lib/formatting/decimal'

export interface LineEntry {
  delivered: string
  accepted: string
  damaged: string
  rejected: string
  notes: string
}

export const EMPTY_ENTRY: LineEntry = { delivered: '', accepted: '', damaged: '', rejected: '', notes: '' }

const SCALE = 4
const FACTOR = 10n ** BigInt(SCALE)

function scaled(value: string): bigint | null {
  const v = value.trim() || '0'
  if (!isDecimal(v, SCALE) || v.startsWith('-')) return null
  const [whole = '0', frac = ''] = v.split('.')
  return BigInt(whole) * FACTOR + BigInt(frac.padEnd(SCALE, '0'))
}

function unscaled(value: bigint): string {
  const whole = value / FACTOR
  const frac = (value % FACTOR).toString().padStart(SCALE, '0').replace(/0+$/, '')
  return frac ? `${whole}.${frac}` : `${whole}`
}

/**
 * Accepted quantity when the field is left blank: delivered − damaged − rejected (UI-09),
 * computed exactly. Null when the inputs are not valid numbers or the result would be negative.
 */
export function defaultAccepted(e: LineEntry): string | null {
  if (!e.delivered.trim()) return null
  const d = scaled(e.delivered)
  const dm = scaled(e.damaged)
  const r = scaled(e.rejected)
  if (d === null || dm === null || r === null) return null
  const rest = d - dm - r
  return rest < 0n ? null : unscaled(rest)
}

/** First problem on a line that has a delivered quantity, naming the field to fix. */
export function validateEntry(e: LineEntry): { field: keyof LineEntry; message: string } | null {
  const fields: [keyof LineEntry, string][] = [
    ['delivered', 'Delivered'],
    ['accepted', 'Accepted'],
    ['damaged', 'Damaged'],
    ['rejected', 'Rejected'],
  ]
  for (const [f, label] of fields) {
    if (scaled(e[f]) === null) return { field: f, message: `${label} must be a number of 0 or more (up to 4 decimals).` }
  }
  const delivered = scaled(e.delivered)!
  const damaged = scaled(e.damaged)!
  const rejected = scaled(e.rejected)!
  if (damaged + rejected > delivered) {
    return { field: 'damaged', message: 'Damaged + rejected cannot be more than delivered.' }
  }
  if (e.accepted.trim()) {
    const accepted = scaled(e.accepted)!
    if (accepted + damaged + rejected > delivered) {
      return { field: 'accepted', message: 'Accepted + damaged + rejected cannot exceed the delivered quantity.' }
    }
  }
  return null
}
