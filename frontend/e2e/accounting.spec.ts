import { expect, test, type Page } from '@playwright/test'

// Read-only against the seeded accounting state (seed: INV-ABC-1051 exported to the mock,
// INV-PSF-0907 ready for export). The export/retry/reconciliation flows themselves are
// covered by backend integration tests (scenario 9), so the demo invoice is not used up.
const PASSWORD = process.env.SEED_DEMO_PASSWORD ?? 'demo-password-2026'

async function signIn(page: Page, email: string) {
  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
}

async function openInvoice(page: Page, number: string) {
  await page.getByRole('link', { name: 'Invoices', exact: true }).click()
  await page.getByLabel('Search number or vendor').fill(number)
  await page.getByRole('link', { name: number, exact: true }).click()
  await expect(page.getByRole('heading', { name: `Invoice ${number}` })).toBeVisible()
}

test('exported invoice shows the accounting reference and is locked', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await openInvoice(page, 'INV-ABC-1051')
  await expect(page.getByTestId('invoice-status')).toHaveText('Exported')
  const card = page.getByRole('region', { name: 'Accounting export' })
  await expect(card.getByTestId('export-event')).toContainText('Confirmed')
  await expect(card.getByTestId('external-id')).toHaveText(/^MOCK-BILL-/)
  await expect(card).toContainText('no payment is made')
  await expect(card.getByRole('button', { name: /Export/ })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Re-run matching' })).toHaveCount(0)
})

test('ready invoice offers export with a mapped bill preview', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await openInvoice(page, 'INV-PSF-0907')
  await expect(page.getByTestId('invoice-status')).toHaveText('Ready for export')
  const card = page.getByRole('region', { name: 'Accounting export' })
  await expect(card.getByRole('button', { name: 'Export to accounting' })).toBeEnabled()
  await card.getByText('Bill preview (what will be sent)').click()
  await expect(card).toContainText('MOCK-V-1006')
  await expect(card.getByRole('cell', { name: 'unmapped' })).toHaveCount(0)
})

test('accounting page: mock banner, history, mappings editable by finance only', async ({ page }) => {
  await signIn(page, 'frank.finance@abc-construction.example')
  await page.getByRole('link', { name: 'Accounting', exact: true }).click()
  await expect(page.getByTestId('accounting-connection')).toContainText('Mock')
  await expect(page.getByText('Demo mode: bills go to a built-in mock')).toBeVisible()
  const history = page.getByRole('region', { name: 'Export history' })
  await expect(history.getByRole('link', { name: 'INV-ABC-1051' })).toBeVisible()
  const mappings = page.getByRole('region', { name: 'Mappings' })
  await expect(mappings.getByLabel(/Mapping for 31-000/)).toHaveValue('')
  await expect(mappings.getByLabel(/Mapping for 05-120/)).toHaveValue('5050')

  await signIn(page, 'alex.ap@abc-construction.example')
  await page.getByRole('link', { name: 'Accounting', exact: true }).click()
  await expect(page.getByText('Only finance can change mappings.')).toBeVisible()
  await expect(page.getByRole('textbox', { name: /Mapping for/ })).toHaveCount(0)

  await signIn(page, 'sam.site@abc-construction.example')
  await expect(page.getByRole('link', { name: 'Accounting', exact: true })).toHaveCount(0)
})

test('audit trail: invoice timeline for AP, full log for finance only', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await openInvoice(page, 'INV-ABC-1051')
  const timeline = page.getByRole('region', { name: 'Audit timeline' })
  await expect(timeline).toContainText('Invoice exported')
  await expect(timeline).toContainText('by Accounting integration')
  await expect(timeline).toContainText('Invoice approved')
  await expect(page.getByRole('link', { name: 'Audit log', exact: true })).toHaveCount(0)

  await signIn(page, 'frank.finance@abc-construction.example')
  await page.getByRole('link', { name: 'Audit log', exact: true }).click()
  await page.getByLabel('Action starts with').fill('invoice.exported')
  // INV-ABC-1051 (accounting seed) and INV-ABC-2050-R (complete story).
  await expect(page.getByTestId('audit-row')).toHaveCount(2)
})

test('complete demo story: original invoice superseded, corrected invoice exported with its history', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await openInvoice(page, 'INV-ABC-2050')
  await expect(page.getByTestId('invoice-status')).toHaveText('Rejected')
  await expect(page.getByText(/Superseded by corrected invoice INV-ABC-2050-R/).first()).toBeVisible()
  await openInvoice(page, 'INV-ABC-2050-R')
  await expect(page.getByTestId('invoice-status')).toHaveText('Exported')
  const timeline = page.getByRole('region', { name: 'Audit timeline' })
  for (const step of ['Document uploaded', 'Invoice created', 'Approval requested', 'Invoice approved', 'Invoice exported']) {
    await expect(timeline).toContainText(step)
  }
})
