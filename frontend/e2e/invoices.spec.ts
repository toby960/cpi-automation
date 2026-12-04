import { expect, test, type Page } from '@playwright/test'

// Read-only checks against the seeded demo invoices (mutating flows are covered by
// backend integration tests, so running these never "uses up" the demo scenarios).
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

test('demo story invoice: 100 billed, 75 accepted, 25-unit exception; AP cannot accept it', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await openInvoice(page, 'INV-ABC-1048')
  await expect(page.getByTestId('invoice-status')).toHaveText('Exception')
  await expect(page.getByTestId('over-1')).toHaveText('25')
  const card = page.getByRole('article', { name: 'Billed more than received on PO line 1' })
  await expect(card).toContainText('$3,000.00')
  await expect(card.getByRole('combobox', { name: 'Resolution' })).not.toContainText('Accept variance')
})

test('controller is offered variance acceptance on the price-variance invoice', async ({ page }) => {
  await signIn(page, 'frank.finance@abc-construction.example')
  await openInvoice(page, 'INV-BPE-3310')
  const card = page.getByRole('article', { name: /Unit price above PO/ })
  await expect(card).toContainText('+4.76%')
  await expect(card.getByRole('combobox', { name: 'Resolution' })).toContainText('Accept variance (finance)')
})

test('duplicate and missing-PO invoices are flagged, nothing is guessed', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await openInvoice(page, 'INV MCM 2201')
  await expect(page.getByRole('article', { name: 'Possible duplicate invoice' })).toBeVisible()
  await openInvoice(page, 'INV-CPS-5520')
  await expect(page.getByRole('article', { name: 'No purchase order' })).toContainText('No PO was guessed')
  await expect(page.getByRole('heading', { name: 'Fix vendor / purchase order' })).toBeVisible()
})

test('clean invoice passes matching and waits for approval', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await openInvoice(page, 'INV-MCM-2201')
  await expect(page.getByTestId('invoice-status')).toHaveText('Pending approval')
  await expect(page.getByText('Matching passed')).toBeVisible()
})

test('exception queue filters by type', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await page.getByRole('link', { name: 'Exceptions' }).click()
  await page.getByLabel('Type').selectOption('price_variance')
  await expect(page.getByRole('article')).toHaveCount(1)
  await expect(page.getByRole('article')).toContainText('INV-BPE-3310')
})

test('AP assigns the quantity exception and asks the supplier for a corrected invoice', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await openInvoice(page, 'INV-ABC-1048')
  const card = page.getByRole('article', { name: 'Billed more than received on PO line 1' })
  await card.getByLabel('Assign Billed more than received on PO line 1').selectOption({ label: 'Alex AP (AP Specialist)' })
  await expect(card).toContainText('assigned to Alex AP')
  await card.getByRole('button', { name: 'Request clarification from supplier' }).click()
  await expect(card.getByLabel('Subject')).toHaveValue(/INV-ABC-1048/)
  await expect(card.getByRole('textbox', { name: /^Message/ })).toHaveValue(/corrected invoice/)
  await card.getByRole('button', { name: 'Send to supplier' }).click()
  await expect(card.getByRole('list', { name: 'Messages to supplier' })).toContainText('Question about invoice INV-ABC-1048')
  await expect(card).toContainText('Waiting external')
  await expect(page.getByTestId('invoice-status')).toHaveText('Exception') // still blocked
})
