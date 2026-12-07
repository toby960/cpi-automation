/**
 * AI assistance (docs/AI_OPPORTUNITIES_PLAN.md): types and hooks.
 * Every feature is behind an organization switch; the UI hides controls when it is off,
 * and the server refuses them anyway.
 */
import { useMutation, useQuery } from '@tanstack/react-query'

import { api } from '../../lib/api/client'

export type AiFeature =
  | 'line_matching'
  | 'vendor_po_candidates'
  | 'exception_summary'
  | 'requisition_check'
  | 'email_polish'
  | 'ask_data'
  | 'anomaly_flags'

export interface AiFeatures {
  features: { name: AiFeature; label: string; enabled: boolean }[]
  provider: string
  calls_today: number
  daily_limit: number
}

export type SuggestionSource = 'rules' | 'alias' | 'ai'

export interface Candidate {
  id: string
  label: string
  score: number
  reason: string
  facts: Record<string, string | number | null>
}

export interface Suggestion {
  id: string
  feature: AiFeature
  entity_type: 'invoice' | 'quotation'
  entity_id: string
  target_key: string
  source: SuggestionSource
  status: string
  provider: string | null
  model: string | null
  prompt_version: string | null
  output: {
    // line matching
    line_id?: string
    line_number?: number
    line_description?: string
    target_id?: string
    target_number?: number
    target_description?: string
    reason?: string
    score?: number
    // vendor / PO candidates
    kind?: 'vendor' | 'purchase_order'
    candidates?: Candidate[]
  }
  created_at: string
}

export interface SuggestionsResult {
  suggestions: Suggestion[]
  notes: string[]
}

export interface Advice<T> {
  data: T | null
  note: string | null
  source: 'ai' | 'cached' | 'none'
  suggestion_id: string | null
}

export interface AskAnswer {
  question: string
  tool: string | null
  answer: string
  rows: Record<string, unknown>[]
  citations: { type: string; id: string; label: string; link?: string; filters?: string[] }[]
  note: string | null
}

export function useAiFeatures() {
  return useQuery({
    queryKey: ['ai', 'features'],
    queryFn: () => api.get<AiFeatures>('/ai/features'),
    staleTime: 60_000,
  })
}

/** True when the organization has switched this feature on. */
export function useAiEnabled(feature: AiFeature): boolean {
  const { data } = useAiFeatures()
  return Boolean(data?.features.find((f) => f.name === feature)?.enabled)
}

export const SOURCE_LABEL: Record<SuggestionSource, string> = {
  rules: 'Rule suggestion',
  alias: 'Learned wording',
  ai: 'AI suggestion',
}

export const SOURCE_HINT: Record<SuggestionSource, string> = {
  rules: 'Found by the matching rules (no AI call).',
  alias: 'This supplier used this wording before and a person confirmed it.',
  ai: 'Suggested by the AI model; it only chose among this PO’s lines.',
}

/** Supplier message: optional rewrite of the template (§2.5). Returns the new draft. */
export function usePolishedMessage(excId: string) {
  const on = useAiEnabled('email_polish')
  const polish = useMutation({
    mutationFn: () => api.post<Advice<{ recipient: string | null; subject: string; body: string; polished: boolean }>>(`/ai/exceptions/${excId}/polished-message`, {}),
  })
  return { on, polish }
}
