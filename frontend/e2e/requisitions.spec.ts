import { expect, test, type Page } from '@playwright/test'

const PASSWORD = process.env.SEED_DEMO_PASSWORD ?? 'demo-password-2026'

async function signIn(page: Page, email: string) {
  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
}

test('seeded story: three quotes compared, on-time ABC recommended over cheaper late Prairie', async ({ page }) => {
  await signIn(page, 'priya.procurement@abc-construction.example')
  await page.getByRole('link', { name: 'Requisitions' }).click()
  await page.getByLabel('Status').selectOption('sourcing')
  // The seeded story request (est. 100 x $120); other runs may leave more sourcing requests.
  await page.getByRole('listitem').filter({ hasText: 'est. $12,000.00' }).first().getByRole('link').click()
  await expect(page.getByTestId('quote-row')).toHaveCount(3)
  const recommended = page.getByTestId('quote-row').filter({ hasText: 'Recommended' })
  await expect(recommended).toContainText('ABC Steel Supply')
  const reasons = page.getByRole('list', { name: 'Recommendation reasons' })
  await expect(reasons).toContainText('Prairie Steel Fabricators is cheaper by 600.00 but delivers after the needed-by date')
  await expect(reasons).toContainText('recommendation only')
})

test('request on a phone, approve, RFQ, quote, select and convert to a draft PO', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await signIn(page, 'sam.site@abc-construction.example')
  await page.goto('/requisitions/new')
  await page.getByLabel('Project').selectOption({ label: 'DOB-2026 · Downtown Office Building' })
  const inTwoWeeks = new Date(Date.now() + 14 * 86_400_000).toISOString().slice(0, 10)
  await page.getByLabel('Needed by').fill(inTwoWeeks)
  await page.getByLabel(/Deliver to/).fill('Gate 2 laydown yard')
  await page.getByLabel('Item 1 description').fill('Anchor bolts 3/4 in x 12 in (e2e)')
  await page.getByLabel('Item 1 quantity').fill('200')
  await page.getByLabel('Item 1 unit').fill('ea')
  await page.getByRole('button', { name: 'Save request' }).click()
  await expect(page.getByTestId('req-status')).toHaveText('Draft')
  const url = page.url()
  await page.getByRole('button', { name: 'Submit for approval' }).click()
  await expect(page.getByTestId('req-status')).toHaveText('Pending approval')

  await page.setViewportSize({ width: 1280, height: 900 })
  await signIn(page, 'morgan.pm@abc-construction.example')
  await page.goto(url)
  await page.getByRole('region', { name: 'Approval' }).getByRole('button', { name: 'Approve' }).click()
  await page.getByTestId('confirm-dialog-confirm').click() // in-app confirmation dialog (UI-07)
  await expect(page.getByTestId('req-status')).toHaveText('Approved')

  await signIn(page, 'priya.procurement@abc-construction.example')
  await page.goto(url)
  await page.getByRole('checkbox', { name: 'ABC Steel Supply' }).check()
  await page.getByRole('checkbox', { name: 'Prairie Steel Fabricators' }).check()
  await page.getByRole('button', { name: 'Draft RFQ' }).click()
  await page.getByRole('button', { name: 'Send RFQ' }).click()
  await page.getByTestId('confirm-dialog-confirm').click() // in-app confirmation dialog (UI-07)
  await expect(page.getByTestId('req-status')).toHaveText('Sourcing')

  for (const [vendor, price, days] of [['ABC Steel Supply', '2.10', '5'], ['Prairie Steel Fabricators', '1.95', '6']]) {
    await page.getByLabel('Quote vendor').selectOption({ label: vendor })
    await page.getByLabel(/Unit price/).fill(price)
    await page.getByLabel('Lead time (days)').fill(days)
    await page.getByRole('button', { name: 'Add quote' }).click()
    await expect(page.getByTestId('quote-row').filter({ hasText: vendor })).toBeVisible()
  }
  const best = page.getByTestId('quote-row').filter({ hasText: 'Recommended' })
  await expect(best).toContainText('Prairie Steel Fabricators')
  await best.getByRole('button', { name: 'Select' }).click()
  await page.getByTestId('confirm-dialog-confirm').click() // in-app confirmation dialog (UI-07)
  await expect(best).toContainText('Selected')
  await page.getByRole('button', { name: 'Create draft purchase order' }).click()
  await page.getByTestId('confirm-dialog-confirm').click() // in-app confirmation dialog (UI-07)
  await expect(page.getByTestId('req-status')).toHaveText('Converted')
  await page.getByRole('link', { name: 'purchase order', exact: true }).click()
  await expect(page.getByTestId('po-status')).toHaveText('Draft')
})
