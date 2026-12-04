import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { renderWithProviders } from '../test/utils'
import { useToast } from './toastContext'

function Harness() {
  const toast = useToast()
  return <button type="button" onClick={() => toast('Vendor V-1 created.')}>Save</button>
}

describe('Toast (UI-05)', () => {
  it('announces confirmed outcomes in a polite live region and can be dismissed', async () => {
    const user = userEvent.setup()
    renderWithProviders(<Harness />)
    const region = screen.getByRole('status', { name: 'Notifications from recent actions' })
    expect(region).toHaveAttribute('aria-live', 'polite')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(region).toHaveTextContent('Vendor V-1 created.')
    await user.click(screen.getByRole('button', { name: 'Dismiss message' }))
    expect(region).not.toHaveTextContent('Vendor V-1 created.')
  })
})
