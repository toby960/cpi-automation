import { expect, test, type Page } from '@playwright/test'

// Read-only against seeded data. Totals that other specs can change (POs created by the
// purchasing spec) are not asserted; approved AP is stable: $2,550 (INV-ABC-1051) + $1,900 (INV-PSF-0907)
// + $9,000 (INV-ABC-2050-R, the corrected invoice of the complete story) = $13,450.
const PASSWORD = process.env.SEED_DEMO_PASSWORD ?? 'demo-password-2026'

async function signIn(page: Page, email: string) {
  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
}

test('overview shows AP, exceptions, aging and spend, labelled as demo data', async ({ page }) => {
  await signIn(page, 'frank.finance@abc-construction.example')
  await expect(page.getByTestId('demo-label')).toBeVisible()
  await expect(page.getByTestId('metric-ready_to_export')).toHaveText('1')
  await expect(page.getByRole('region', { name: 'AP aging (approved bills)' })).toContainText('$13,450.00')
  await expect(page.getByRole('meter', { name: 'DOB-2026 budget used' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Recent activity' })).toBeVisible()
})

test('reports: aging reconciles, tabs load, CSV downloads', async ({ page }) => {
  await signIn(page, 'frank.finance@abc-construction.example')
  await page.getByRole('link', { name: 'Reports', exact: true }).click()
  await expect(page.getByTestId('aging-total')).toHaveText('$13,450.00')
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download CSV' }).click()
  expect((await download).suggestedFilename()).toBe('ap-aging.csv')

  await page.getByRole('tab', { name: 'Project spend' }).click()
  await expect(page.getByRole('link', { name: 'DOB-2026' }).first()).toBeVisible()
  await page.getByRole('tab', { name: 'PO fulfillment' }).click()
  await expect(page.getByRole('link', { name: 'PO-2026-0001' })).toBeVisible()
  await page.getByRole('tab', { name: 'Processing & AI' }).click()
  await expect(page.getByTestId('ai-usage')).toContainText('Paid AI calls')
  await page.getByRole('tab', { name: 'Vendor performance' }).click()
  await expect(page.getByTestId('vendor-V-ABCSTL')).toBeVisible()
  await expect(page.getByTestId('vendor-V-METRO')).toContainText('Not enough data')
  await page.getByRole('tab', { name: 'Operations' }).click()
  await expect(page.getByTestId('ops-oldest')).toBeVisible()
})

test('project manager sees project reports only; site supervisor has none', async ({ page }) => {
  await signIn(page, 'morgan.pm@abc-construction.example')
  await page.getByRole('link', { name: 'Reports', exact: true }).click()
  await expect(page.getByRole('tab', { name: 'Project spend' })).toBeVisible()
  await expect(page.getByRole('tab', { name: 'Processing & AI' })).toHaveCount(0)
  await expect(page.getByText('You see the projects assigned to you.')).toBeVisible()

  await signIn(page, 'sam.site@abc-construction.example')
  await expect(page.getByRole('link', { name: 'Reports', exact: true })).toHaveCount(0)
  await expect(page.getByRole('region', { name: 'Accounts payable' })).toHaveCount(0)
})
