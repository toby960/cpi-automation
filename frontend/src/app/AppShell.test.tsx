import { screen } from '@testing-library/react'
import { Route, Routes } from 'react-router'
import { describe, expect, it } from 'vitest'

import { makeMe, renderWithProviders } from '../test/utils'
import { AppRoutes } from './App'
import { AppShell } from './AppShell'

describe('AppShell', () => {
  it('shows organization context, demo label and permitted navigation', () => {
    const me = makeMe()
    renderWithProviders(
      <Routes>
        <Route element={<AppShell me={me} />}>
          <Route index element={<p>home</p>} />
        </Route>
      </Routes>,
      { me },
    )
    expect(screen.getByTestId('org-name')).toHaveTextContent('ABC Construction Group')
    expect(screen.getByText('Demo data (fictional)')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Members' })).toBeInTheDocument()
    expect(screen.getByText(/Olivia Owner · Owner/)).toBeInTheDocument()
  })

  it('hides navigation the role cannot use', () => {
    const me = makeMe({ role: 'site_supervisor', permissions: ['org:read', 'projects:read'] })
    renderWithProviders(
      <Routes>
        <Route element={<AppShell me={me} />}>
          <Route index element={<p>home</p>} />
        </Route>
      </Routes>,
      { me },
    )
    expect(screen.queryByRole('link', { name: 'Members' })).not.toBeInTheDocument()
  })

  it('shows an organization switcher for multi-org users', () => {
    const me = makeMe({}, 2)
    renderWithProviders(
      <Routes>
        <Route element={<AppShell me={me} />}>
          <Route index element={<p>home</p>} />
        </Route>
      </Routes>,
      { me },
    )
    expect(screen.getByRole('combobox', { name: 'Organization' })).toHaveValue('org-1')
  })

  it('blocks a page by URL when the permission is missing', () => {
    const me = makeMe({ role: 'site_supervisor', permissions: ['org:read'] })
    renderWithProviders(<AppRoutes />, { me, route: '/settings/members' })
    expect(screen.getByRole('alert')).toHaveTextContent('You do not have access to this page.')
  })

  it('redirects signed-out users to the login page', () => {
    renderWithProviders(<AppRoutes />, { me: null, route: '/settings/members' })
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
  })
})
