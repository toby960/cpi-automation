import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { jsonResponse, makeMe, mockFetch } from '../../test/utils'
import { ME_QUERY_KEY, useLogout, useMe, useSwitchOrganization } from './session'

function Probe() {
  const me = useMe()
  const logout = useLogout()
  const switchOrg = useSwitchOrganization()
  return (
    <div>
      <p data-testid="who">{me.data ? me.data.active_organization?.organization_name : 'signed-out'}</p>
      <button type="button" onClick={() => logout.mutate()}>out</button>
      <button type="button" onClick={() => switchOrg.mutate('org-2')}>switch</button>
    </div>
  )
}

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(ME_QUERY_KEY, makeMe({}, 2))
  render(
    <QueryClientProvider client={client}>
      <Probe />
    </QueryClientProvider>,
  )
  return client
}

describe('session mutations update mounted observers', () => {
  it('logout switches the UI to signed-out', async () => {
    mockFetch(jsonResponse(200, { status: 'signed_out' }))
    setup()
    expect(screen.getByTestId('who')).toHaveTextContent('ABC Construction Group')
    await userEvent.click(screen.getByText('out'))
    expect(await screen.findByText('signed-out')).toBeInTheDocument()
  })

  it('switching organization updates the UI and resets other cached data', async () => {
    const switched = makeMe({ organization_id: 'org-2', organization_name: 'Other Org 2' }, 2)
    mockFetch(jsonResponse(200, switched))
    const client = setup()
    client.setQueryData(['members'], { items: ['from-previous-org'] })

    await userEvent.click(screen.getByText('switch'))

    expect(await screen.findByText('Other Org 2')).toBeInTheDocument()
    await act(async () => {})
    expect(client.getQueryData(['members'])).toBeUndefined()
  })
})
