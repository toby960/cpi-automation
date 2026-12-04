import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ApiError } from '../lib/api/client'
import { renderWithProviders } from '../test/utils'
import { EntityForm, type FieldSpec } from './forms'

const FIELDS: FieldSpec[] = [
  { name: 'vendor_code', label: 'Vendor code', required: true },
  { name: 'display_name', label: 'Display name', required: true, maxLength: 200 },
]

describe('EntityForm (UI-04)', () => {
  it('checks untouched required fields on the client and focuses the first one', async () => {
    const user = userEvent.setup()
    const onSubmit = vi.fn()
    renderWithProviders(<EntityForm fields={FIELDS} initial={{}} submitLabel="Create" pending={false} error={null} onSubmit={onSubmit} />)
    await user.click(screen.getByRole('button', { name: 'Create' }))
    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByText('Vendor code is required')).toBeInTheDocument()
    expect(screen.getByText('Display name is required')).toBeInTheDocument()
    expect(screen.getByLabelText(/Vendor code/)).toHaveFocus()
  })

  it('shows server errors in plain language and drops a stale one once the field is edited', async () => {
    const user = userEvent.setup()
    const error = new ApiError(422, 'validation_error', 'Request validation failed', null, [
      { loc: ['body', 'vendor_code'], msg: 'Field required' },
      { loc: ['body', 'display_name'], msg: 'String should have at most 200 characters' },
    ])
    renderWithProviders(<EntityForm fields={FIELDS} initial={{ vendor_code: '', display_name: 'x' }} submitLabel="Create" pending={false} error={error} onSubmit={vi.fn()} />)
    expect(screen.getByText('Vendor code is required')).toBeInTheDocument()
    expect(screen.getByText('Max 200 characters')).toBeInTheDocument()
    await user.type(screen.getByLabelText(/Vendor code/), 'V-1')
    expect(screen.queryByText('Vendor code is required')).not.toBeInTheDocument()
    expect(screen.getByText('Max 200 characters')).toBeInTheDocument()
  })
})
