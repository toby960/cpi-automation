import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router'
import { vi } from 'vitest'

import { ConfirmProvider } from '../components/ConfirmDialog'
import { ToastProvider } from '../components/Toast'
import type { Me } from '../lib/api/types'

export function renderWithProviders(ui: ReactElement, { route = '/', me }: { route?: string; me?: Me | null } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  if (me !== undefined) client.setQueryData(['me'], me)
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <ConfirmProvider>
          <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
        </ConfirmProvider>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

export function jsonResponse(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

export function mockFetch(...responses: Response[]) {
  const fn = vi.fn<typeof fetch>()
  for (const r of responses) fn.mockResolvedValueOnce(r)
  vi.stubGlobal('fetch', fn)
  return fn
}

export function makeMe(overrides: Partial<Me['active_organization']> = {}, memberships = 1): Me {
  const active = {
    organization_id: 'org-1',
    organization_name: 'ABC Construction Group',
    role: 'owner' as const,
    is_demo: true,
    permissions: ['org:read', 'members:read'],
    ...overrides,
  }
  return {
    user: { id: 'u-1', email: 'olivia.owner@abc-construction.example', full_name: 'Olivia Owner' },
    active_organization: active,
    memberships: Array.from({ length: memberships }, (_, i) => ({
      organization_id: i === 0 ? active.organization_id : `org-${i + 1}`,
      organization_name: i === 0 ? active.organization_name : `Other Org ${i + 1}`,
      role: active.role,
      is_demo: true,
    })),
  }
}
