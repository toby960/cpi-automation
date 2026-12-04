/**
 * Display formatting. Money arrives from the API as decimal strings; it is
 * formatted by string manipulation so no value ever passes through a float.
 */

export function formatMoney(value: string | null | undefined, currency = 'USD'): string {
  if (value === null || value === undefined || value === '') return '—'
  const match = /^(-)?(\d+)(?:\.(\d+))?$/.exec(value.trim())
  if (!match) return value
  const [, sign = '', whole = '0', fraction = ''] = match
  const cents = (fraction + '00').slice(0, 2)
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const symbol = currency === 'USD' ? '$' : `${currency} `
  return `${sign}${symbol}${grouped}.${cents}`
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  // Date-only values (YYYY-MM-DD) are calendar dates: do not shift by timezone.
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value)
  const d = dateOnly ? new Date(`${value}T00:00:00`) : new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' })
}

export function humanize(value: string): string {
  const text = value.replace(/_/g, ' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** Trim a 4-decimal quantity for display ("40.0000" -> "40", "2.5000" -> "2.5"). */
export function qty(value: string): string {
  return value.includes('.') ? value.replace(/\.?0+$/, '') : value
}

/** Timestamp with time of day, in the browser's timezone (audit trails). */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleString('en-US', { year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

/**
 * Normalise amounts and quantities inside server-built sentences (notifications, exception
 * text) to the app's display formats: "USD 9000.00" -> "$9,000.00", "100.0000" -> "100".
 */
export function prettyText(text: string): string {
  return text
    .replace(/\b([A-Z]{3}) (-?\d+\.\d{2})\b/g, (_m, currency: string, amount: string) => formatMoney(amount, currency))
    .replace(/(^|[^\d.,$])(\d+)\.(\d{4})(?![\d.])/g, (_m, pre: string, whole: string, frac: string) => `${pre}${qty(`${whole}.${frac}`)}`)
}

const PROVIDER_LABELS: Record<string, string> = { csv: 'CSV', mock: 'Mock push (demo)', quickbooks: 'QuickBooks Online', qbo: 'QuickBooks Online' }

/** Accounting provider names as people write them ("CSV", not "Csv"; ACC-06). */
export function providerLabel(provider: string): string {
  return PROVIDER_LABELS[provider] ?? humanize(provider)
}

/** Unit prices keep up to 4 decimals (0.335 stays $0.335), at least 2 (INV-21). */
export function formatUnitPrice(value: string | null | undefined, currency = 'USD'): string {
  if (value === null || value === undefined || value === '') return '—'
  const match = /^(-)?(\d+)(?:\.(\d+))?$/.exec(value.trim())
  if (!match) return value
  const [, sign = '', whole = '0', fraction = ''] = match
  const frac = fraction.replace(/0+$/, '').padEnd(2, '0')
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const symbol = currency === 'USD' ? '$' : `${currency} `
  return `${sign}${symbol}${grouped}.${frac}`
}
