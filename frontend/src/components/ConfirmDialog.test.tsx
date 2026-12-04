import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { renderWithProviders } from '../test/utils'
import { type ConfirmOptions, useConfirm } from './confirmContext'

let result: boolean | null = null

function Harness(options: Partial<ConfirmOptions>) {
  const confirm = useConfirm()
  return (
    <button
      type="button"
      onClick={async () => {
        result = await confirm({ title: 'Approve INV-1?', body: 'For $9,000.00', confirmLabel: 'Approve $9,000.00', ...options })
      }}
    >
      Open
    </button>
  )
}

describe('ConfirmDialog (UI-07)', () => {
  it('names the action, resolves true on confirm and returns focus', async () => {
    result = null
    const user = userEvent.setup()
    renderWithProviders(<Harness />)
    const opener = screen.getByRole('button', { name: 'Open' })
    await user.click(opener)
    const dialog = screen.getByRole('alertdialog', { name: 'Approve INV-1?' })
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(dialog).toHaveAccessibleDescription('For $9,000.00')
    const confirmButton = screen.getByRole('button', { name: 'Approve $9,000.00' })
    expect(confirmButton).toHaveFocus()
    await user.click(confirmButton)
    expect(result).toBe(true)
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(opener).toHaveFocus()
  })

  it('Escape cancels; destructive dialogs focus Cancel first; Tab stays inside', async () => {
    result = null
    const user = userEvent.setup()
    renderWithProviders(<Harness destructive confirmLabel="Reject invoice" />)
    await user.click(screen.getByRole('button', { name: 'Open' }))
    const cancel = screen.getByRole('button', { name: 'Cancel' })
    expect(cancel).toHaveFocus()
    await user.tab()
    expect(screen.getByRole('button', { name: 'Reject invoice' })).toHaveFocus()
    await user.tab()
    expect(cancel).toHaveFocus() // wrapped, never left the dialog
    await user.keyboard('{Escape}')
    expect(result).toBe(false)
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })
})
