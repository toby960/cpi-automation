/**
 * Exact decimal arithmetic on strings (BigInt), for *previews* only.
 * The server recomputes and is authoritative for every stored amount.
 */

const DEC_RE = /^-?\d+(\.\d+)?$/

function toScaled(value: string, scale: number): bigint | null {
  const v = value.trim()
  if (!DEC_RE.test(v)) return null
  const negative = v.startsWith('-')
  const [whole = '0', frac = ''] = v.replace('-', '').split('.')
  if (frac.length > scale) return null
  const digits = BigInt(whole + frac.padEnd(scale, '0'))
  return negative ? -digits : digits
}

function fromScaled(value: bigint, scale: number): string {
  const negative = value < 0n
  const digits = (negative ? -value : value).toString().padStart(scale + 1, '0')
  const out = `${digits.slice(0, -scale)}.${digits.slice(-scale)}`
  return negative ? `-${out}` : out
}

/** quantity x unit price, rounded half-up to cents (mirrors the server's line_total). */
export function lineTotal(quantity: string, unitPrice: string): string | null {
  const q = toScaled(quantity, 4)
  const p = toScaled(unitPrice, 4)
  if (q === null || p === null) return null
  const product = q * p // scale 8
  const negative = product < 0n
  const abs = negative ? -product : product
  const cents = (abs + 500_000n) / 1_000_000n // round half up from scale 8 to 2
  return fromScaled(negative ? -cents : cents, 2)
}

export function sumAmounts(values: (string | null | undefined)[]): string {
  let total = 0n
  for (const v of values) {
    const scaled = v ? toScaled(v, 2) : 0n
    if (scaled !== null) total += scaled
  }
  return fromScaled(total, 2)
}

export function isDecimal(value: string, maxScale: number): boolean {
  return toScaled(value, maxScale) !== null
}
