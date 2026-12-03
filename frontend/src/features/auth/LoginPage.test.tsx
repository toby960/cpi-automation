import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { jsonResponse, mockFetch, renderWithProviders } from '../../test/utils'
import { LoginPage } from './LoginPage'

describe('LoginPage', () => {
  it('validates required fields before calling the server', async () => {
    const fetchMock = mockFetch()
    renderWithProviders(<LoginPage />, { me: null })

    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(screen.getByText('Enter your email address')).toBeInTheDocument()
    expect(screen.getByText('Enter your password')).toBeInTheDocument()
    expect(screen.getByLabelText('Email')).toHaveAttribute('aria-invalid', 'true')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('shows the server error message on failed sign-in', async () => {
    mockFetch(
      jsonResponse(401, {
        error: { code: 'unauthenticated', message: 'Invalid email or password', request_id: 'r' },
      }),
    )
    renderWithProviders(<LoginPage />, { me: null })

    await userEvent.type(screen.getByLabelText('Email'), 'alex.ap@abc-construction.example')
    await userEvent.type(screen.getByLabelText('Password'), 'wrong-password')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid email or password')
  })
})
