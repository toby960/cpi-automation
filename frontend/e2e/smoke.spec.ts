import { expect, test, type Page } from '@playwright/test'

const PASSWORD = process.env.SEED_DEMO_PASSWORD ?? 'demo-password-2026'

async function signIn(page: Page, email: string, password = PASSWORD) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test('owner signs in, sees org context and only their own members, then signs out', async ({ page }) => {
  await signIn(page, 'olivia.owner@abc-construction.example')

  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
  await expect(page.getByTestId('org-name')).toHaveText('ABC Construction Group')
  await expect(page.getByText('Demo data (fictional)')).toBeVisible()

  await page.getByRole('link', { name: 'Members' }).click()
  // The 7 seeded ABC users are listed (other specs may invite more into this test database).
  for (const name of ['Olivia Owner', 'Frank Finance', 'Alex AP', 'Priya Procurement', 'Morgan PM', 'Sam Site', 'Ari Auditor']) {
    await expect(page.getByRole('cell', { name }).first()).toBeVisible()
  }
  await expect(page.getByText('Casey Admin')).toHaveCount(0) // other tenant

  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  await page.goto('/settings/members')
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
})

test('site supervisor does not see or reach member administration', async ({ page }) => {
  await signIn(page, 'sam.site@abc-construction.example')
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Members' })).toHaveCount(0)
  await page.goto('/settings/members')
  await expect(page.getByRole('alert')).toHaveText('You do not have access to this page.')
})

test('wrong password shows a generic error', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example', 'definitely-wrong')
  await expect(page.getByRole('alert')).toHaveText('Invalid email or password')
})
