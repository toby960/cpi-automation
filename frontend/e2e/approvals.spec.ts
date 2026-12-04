import { expect, test, type Page } from '@playwright/test'

// Read-only against seeded data; the approve-through-the-panel flow runs in purchasing.spec.
const PASSWORD = process.env.SEED_DEMO_PASSWORD ?? 'demo-password-2026'

async function signIn(page: Page, email: string) {
  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
}

test('project manager sees invoices waiting for them, with notifications', async ({ page }) => {
  await signIn(page, 'morgan.pm@abc-construction.example')
  await expect(page.getByTestId('unread-count')).toBeVisible()
  await page.getByRole('link', { name: 'Approvals', exact: true }).click()
  await expect(page.getByRole('link', { name: 'Invoice INV-MCM-2201' })).toBeVisible()
  await page.getByRole('link', { name: 'Invoice INV-MCM-2201' }).click()
  const panel = page.getByRole('region', { name: 'Approval' })
  await expect(panel.getByTestId('approval-step')).toHaveCount(2)
  await expect(panel.getByRole('button', { name: 'Approve' })).toBeVisible()
})

test('controller waits for step 1 and AP cannot decide', async ({ page }) => {
  await signIn(page, 'frank.finance@abc-construction.example')
  await page.getByRole('link', { name: 'Approvals', exact: true }).click()
  await expect(page.getByRole('link', { name: 'Invoice INV-MCM-2201' })).toHaveCount(0)
  await page.getByRole('tab', { name: 'All pending' }).click()
  await expect(page.getByRole('link', { name: 'Invoice INV-MCM-2201' })).toBeVisible()

  await signIn(page, 'alex.ap@abc-construction.example')
  await page.getByRole('link', { name: 'Invoices', exact: true }).click()
  await page.getByLabel('Search number or vendor').fill('INV-MCM-2201')
  await page.getByRole('link', { name: 'INV-MCM-2201', exact: true }).click()
  const panel = page.getByRole('region', { name: 'Approval' })
  await expect(panel).toContainText('You cannot decide')
  await expect(panel.getByRole('button', { name: 'Approve' })).toHaveCount(0)
})

test('approval policies are visible; only owners/admins can edit', async ({ page }) => {
  await signIn(page, 'frank.finance@abc-construction.example')
  await page.getByRole('link', { name: 'Approval policies' }).click()
  await expect(page.getByText('Invoice $5,000-$14,999.99')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Edit' })).toHaveCount(0)
  await signIn(page, 'olivia.owner@abc-construction.example')
  await page.getByRole('link', { name: 'Approval policies' }).click()
  await expect(page.getByRole('button', { name: 'Edit' }).first()).toBeVisible()
})

test('owner creates a policy with a two-approver step, sees it described, then deactivates it', async ({ page }) => {
  await signIn(page, 'olivia.owner@abc-construction.example')
  await page.getByRole('link', { name: 'Approval policies' }).click()
  const poCard = page.getByRole('region', { name: 'Purchase orders' })
  await poCard.getByRole('button', { name: 'New policy' }).click()
  const editor = poCard.getByTestId('policy-editor')
  await editor.getByLabel('Name').fill('E2E very large POs')
  await editor.getByLabel('Priority (lower is checked first)').fill('5')
  await editor.getByLabel('From amount (inclusive)').fill('9999999')
  await editor.getByLabel('Slot 1 approvals needed').fill('2')
  await editor.getByLabel('Owner').check()
  await editor.getByRole('button', { name: 'Create policy' }).click()
  await page.getByTestId('confirm-dialog-confirm').click() // in-app confirmation dialog (UI-07)
  const item = poCard.getByRole('listitem').filter({ hasText: 'E2E very large POs' })
  await expect(item).toContainText('2 of Project manager or Owner')
  await expect(page.getByRole('region', { name: 'Requisitions' })).toBeVisible()
  await item.getByRole('button', { name: 'Deactivate' }).click()
  await page.getByTestId('confirm-dialog-confirm').click() // in-app confirmation dialog (UI-07)
  await expect(poCard.getByText('E2E very large POs')).toHaveCount(0)
})
