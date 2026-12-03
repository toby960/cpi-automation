import type { AgingBuckets } from '../../lib/api/types'
import { humanize } from '../../lib/formatting/format'

export const AGING_LABELS: [keyof AgingBuckets, string][] = [
  ['current', 'Not yet due'],
  ['days_1_30', '1–30 days'],
  ['days_31_60', '31–60 days'],
  ['days_61_90', '61–90 days'],
  ['days_over_90', 'Over 90 days'],
  ['no_due_date', 'No due date'],
]

export function countsText(counts: Record<string, number>): string {
  const entries = Object.entries(counts).filter(([, n]) => n > 0)
  return entries.length ? entries.map(([k, n]) => `${humanize(k)} ${n}`).join(' · ') : 'None'
}
