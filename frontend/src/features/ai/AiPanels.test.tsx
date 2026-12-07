import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { InvoiceDetail } from '../../lib/api/types'
import { jsonResponse, makeMe, renderWithProviders } from '../../test/utils'
import { AskData, InvoiceAiPanel } from './AiPanels'

const FEATURES = {
  provider: 'mock',
  calls_today: 0,
  daily_limit: 25,
  features: [
    { name: 'line_matching', label: 'Lines', enabled: true },
    { name: 'vendor_po_candidates', label: 'Candidates', enabled: false },
    { name: 'ask_data', label: 'Ask', enabled: true },
  ],
}

const SUGGESTION = {
  id: 's-1',
  feature: 'line_matching',
  entity_type: 'invoice',
  entity_id: 'inv-1',
  target_key: 'l-1',
  source: 'rules',
  status: 'proposed',
  provider: null,
  model: null,
  prompt_version: null,
  created_at: '2026-12-07T10:00:00Z',
  output: {
    line_id: 'l-1',
    line_number: 1,
    line_description: "W8x31 beam 20'",
    target_id: 'pl-1',
    target_number: 1,
    target_description: 'Steel beam W8x31, 20 ft',
    reason: 'Same item attributes: 20ft, beam, w8x31.',
    score: 0.83,
  },
}

/** Route fetches by URL so the order of queries does not matter. */
function routeFetch(routes: Record<string, () => Response>) {
  const fn = vi.fn<typeof fetch>(async (input) => {
    const url = String(input)
    const key = Object.keys(routes).find((k) => url.includes(k))
    if (!key) throw new Error(`unexpected fetch ${url}`)
    return routes[key]!()
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

const invoice = {
  id: 'inv-1',
  vendor_id: 'v-1',
  purchase_order_id: 'po-1',
  non_po_confirmed: false,
  lines: [{ id: 'l-1', purchase_order_line_id: null }],
} as unknown as InvoiceDetail

afterEach(() => vi.unstubAllGlobals())

describe('InvoiceAiPanel', () => {
  it('labels the source, explains why, and accepts through the API', async () => {
    const fetchMock = routeFetch({
      '/ai/features': () => jsonResponse(200, FEATURES),
      '/ai/suggestions?': () => jsonResponse(200, { suggestions: [SUGGESTION], notes: [] }),
      '/ai/suggestions/s-1/accept': () => jsonResponse(200, { suggestion: { ...SUGGESTION, status: 'accepted' }, entity_type: 'invoice', entity_id: 'inv-1' }),
    })
    const onChanged = vi.fn()
    renderWithProviders(<InvoiceAiPanel inv={invoice} editable onChanged={onChanged} />, { me: makeMe() })

    expect(await screen.findByText('Rule suggestion')).toBeInTheDocument()
    expect(screen.getByText(/Same item attributes/)).toBeInTheDocument()
    expect(screen.getByText(/Advice only: nothing changes until you accept/)).toBeInTheDocument()
    // Vendor/PO candidates are switched off, so that button is not offered.
    expect(screen.queryByRole('button', { name: 'Find vendor / PO' })).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Accept match' }))
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    const accept = fetchMock.mock.calls.find(([u]) => String(u).includes('/accept'))
    expect(accept?.[1]?.method).toBe('POST')
  })

  it('renders nothing when the features are off', async () => {
    const fetchMock = routeFetch({
      '/ai/features': () => jsonResponse(200, { ...FEATURES, features: FEATURES.features.map((f) => ({ ...f, enabled: false })) }),
    })
    renderWithProviders(<InvoiceAiPanel inv={invoice} editable onChanged={() => undefined} />, { me: makeMe() })
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 0))
    expect(screen.queryByRole('region', { name: 'Suggestions' })).not.toBeInTheDocument()
    expect(fetchMock.mock.calls.every(([u]) => String(u).includes('/ai/features'))).toBe(true)
  })
})

describe('AskData', () => {
  it('shows the answer with its report as a source', async () => {
    routeFetch({
      '/ai/features': () => jsonResponse(200, FEATURES),
      '/ai/ask': () =>
        jsonResponse(200, {
          question: 'How many open exceptions?',
          tool: 'open_exceptions',
          answer: '2 open exception(s): 2 medium.',
          rows: [],
          citations: [{ type: 'report', id: 'open_exceptions', label: 'Open exceptions by severity', link: '/exceptions', filters: [] }],
          note: null,
        }),
    })
    renderWithProviders(<AskData />, { me: makeMe() })
    await userEvent.type(await screen.findByRole('textbox', { name: 'Question' }), 'How many open exceptions?')
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }))
    expect(await screen.findByText('2 open exception(s): 2 medium.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open exceptions by severity' })).toHaveAttribute('href', '/exceptions')
  })
})
