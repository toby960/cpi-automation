import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Link, Route, Routes } from 'react-router'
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

  it('blocks a page by URL when the permission is missing, with a heading and a way home (UI-15)', () => {
    const me = makeMe({ role: 'site_supervisor', permissions: ['org:read'] })
    renderWithProviders(<AppRoutes />, { me, route: '/settings/members' })
    expect(screen.getByRole('alert')).toHaveTextContent('You do not have access to this page.')
    expect(screen.getByRole('heading', { level: 1, name: 'Access restricted' })).toBeInTheDocument()
    expect(screen.getByText(/Your role \(Site Supervisor\)/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to Overview' })).toHaveAttribute('href', '/')
  })

  it('shows a 404 page for unknown routes instead of redirecting (UI-14) and sets the tab title (UI-06)', async () => {
    const me = makeMe()
    renderWithProviders(<AppRoutes />, { me, route: '/no-such-page' })
    expect(screen.getByRole('heading', { level: 1, name: 'Page not found' })).toBeInTheDocument()
    await waitFor(() => expect(document.title).toBe('Page not found | Construction Ops'))
  })

  it('collapses navigation behind a Menu button that closes on Escape and on navigation (UI-01)', async () => {
    const user = userEvent.setup()
    const me = makeMe()
    renderWithProviders(
      <Routes>
        <Route element={<AppShell me={me} />}>
          <Route index element={<Link to="/other">go</Link>} />
          <Route path="other" element={<p>other page</p>} />
        </Route>
      </Routes>,
      { me },
    )
    const menu = screen.getByRole('button', { name: 'Menu' })
    const nav = document.getElementById('main-nav-panel')!
    expect(menu).toHaveAttribute('aria-expanded', 'false')
    expect(menu.getAttribute('aria-controls')).toContain('main-nav')
    expect(nav.className).toMatch(/(^| )hidden( |$)/)
    await user.click(menu)
    expect(screen.getByRole('button', { name: 'Close menu' })).toHaveAttribute('aria-expanded', 'true')
    expect(nav.className).not.toMatch(/(^| )hidden( |$)/)
    await user.keyboard('{Escape}')
    expect(screen.getByRole('button', { name: 'Menu' })).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByRole('button', { name: 'Menu' })).toHaveFocus()
    await user.click(screen.getByRole('button', { name: 'Menu' }))
    await user.click(screen.getByRole('link', { name: 'go' }))
    expect(screen.getByText('other page')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Menu' })).toHaveAttribute('aria-expanded', 'false')
    expect(document.getElementById('main-content')).toHaveFocus() // focus moves to the new page (UI-19)
  })

  it('offers a skip link to the main content and groups navigation (UI-19, §8.1)', () => {
    const me = makeMe({ permissions: ['org:read', 'members:read', 'invoices:read'] })
    renderWithProviders(
      <Routes>
        <Route element={<AppShell me={me} />}>
          <Route index element={<p>home</p>} />
        </Route>
      </Routes>,
      { me },
    )
    expect(screen.getByRole('link', { name: 'Skip to main content' })).toHaveAttribute('href', '#main-content')
    expect(screen.getByRole('list', { name: 'Accounts payable' })).toContainElement(screen.getByRole('link', { name: 'Invoices' }))
    expect(screen.getByRole('list', { name: 'Settings' })).toContainElement(screen.getByRole('link', { name: 'Members' }))
  })

  it('puts "Record a delivery" first for site supervisors (UI-16)', () => {
    const me = makeMe({ role: 'site_supervisor', permissions: ['org:read', 'receiving:create', 'receiving:read'] })
    renderWithProviders(
      <Routes>
        <Route element={<AppShell me={me} />}>
          <Route index element={<p>home</p>} />
        </Route>
      </Routes>,
      { me },
    )
    const links = screen.getAllByRole('link').map((a) => a.textContent)
    expect(links.indexOf('Record a delivery')).toBeLessThan(links.indexOf('Deliveries'))
  })

  it('redirects signed-out users to the login page', () => {
    renderWithProviders(<AppRoutes />, { me: null, route: '/settings/members' })
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
  })
})
