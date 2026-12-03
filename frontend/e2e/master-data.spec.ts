import { expect, test, type Page } from '@playwright/test'

const PASSWORD = process.env.SEED_DEMO_PASSWORD ?? 'demo-password-2026'

async function signIn(page: Page, email: string) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
}

test('dashboard shows live seeded counts', async ({ page }) => {
  await signIn(page, 'olivia.owner@abc-construction.example')
  await expect(page.getByTestId('metric-total_projects')).toHaveText('4')
  await expect(page.getByTestId('metric-active_materials')).toHaveText('20')
})

test('procurement manager creates a vendor, then edits it with version checks', async ({ page }) => {
  // Unique code: this runs against the development database.
  const code = `V-E2E-${Date.now().toString(36).toUpperCase()}`
  await signIn(page, 'priya.procurement@abc-construction.example')
  await page.getByRole('link', { name: 'Vendors' }).click()
  await page.getByRole('button', { name: 'New' }).click()
  await page.getByLabel('Vendor code').fill(code)
  await page.getByLabel('Display name').fill('E2E Fasteners')
  await page.getByLabel('Legal name').fill('E2E Fasteners LLC (fictional)')
  await page.getByRole('button', { name: 'Create' }).click()
  // Wait until the server confirmed the create (the form closes) before searching.
  await expect(page.getByLabel('Vendor code')).toHaveCount(0)

  await page.getByLabel('Search code or name').fill(code)
  await page.getByRole('link', { name: 'E2E Fasteners' }).click()
  await page.getByRole('button', { name: 'Edit' }).click()
  await page.getByLabel('Payment terms').fill('Net 45')
  await page.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByText('Net 45')).toBeVisible()

  // Duplicate code is refused by the server and explained to the user.
  await page.getByRole('link', { name: '← Vendors' }).click()
  await page.getByRole('button', { name: 'New' }).click()
  await page.getByLabel('Vendor code').fill(code.toLowerCase())
  await page.getByLabel('Display name').fill('Dup')
  await page.getByLabel('Legal name').fill('Dup')
  await page.getByRole('button', { name: 'Create' }).click()
  await expect(page.getByRole('alert')).toContainText('already exists')
})

test('owner sees project budget with total; project manager sees only managed projects', async ({ page }) => {
  await signIn(page, 'olivia.owner@abc-construction.example')
  await page.getByRole('link', { name: 'Projects' }).click()
  await page.getByRole('link', { name: 'Downtown Office Building' }).click()
  const budget = page.getByRole('region', { name: 'Budget' })
  await expect(budget.getByText('05-120 · Structural steel framing')).toBeVisible()
  await expect(budget.getByRole('row', { name: /Total/ })).toContainText('$')
  await page.getByRole('button', { name: 'Sign out' }).click()

  await signIn(page, 'morgan.pm@abc-construction.example')
  await page.getByRole('link', { name: 'Projects' }).click()
  await expect(page.getByRole('link', { name: 'Downtown Office Building' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Westside Medical Center' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Riverside Retail Development' })).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'Vendors' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'New' })).toHaveCount(0)
})

test('site supervisor sees only the assigned project and no vendor data', async ({ page }) => {
  await signIn(page, 'sam.site@abc-construction.example')
  await expect(page.getByRole('link', { name: 'Vendors' })).toHaveCount(0)
  await page.getByRole('link', { name: 'Projects' }).click()
  await expect(page.getByRole('row')).toHaveCount(2) // header + Downtown
  await expect(page.getByRole('link', { name: 'Downtown Office Building' })).toBeVisible()
})

test('second tenant cannot see the first tenant’s records', async ({ page }) => {
  await signIn(page, 'casey.admin@summit-builders.example')
  await page.getByRole('link', { name: 'Vendors' }).click()
  await expect(page.getByRole('link', { name: 'Rocky Ridge Aggregates' })).toBeVisible()
  await expect(page.getByText('ABC Steel Supply')).toHaveCount(0)
})
