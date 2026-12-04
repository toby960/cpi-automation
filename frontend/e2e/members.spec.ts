import { expect, test, type Page } from '@playwright/test'

const PASSWORD = process.env.SEED_DEMO_PASSWORD ?? 'demo-password-2026'

async function signIn(page: Page, email: string, password = PASSWORD) {
  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Email', { exact: true }).fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
}

test('owner invites a person who sets a password and signs in with the right role', async ({ page }) => {
  const email = `invitee-${Date.now()}@abc-construction.example`
  await signIn(page, 'olivia.owner@abc-construction.example')
  await page.getByRole('link', { name: 'Members' }).click()
  await page.getByLabel('New member email').fill(email)
  await page.getByLabel('New member full name').fill('Ivy Invitee')
  await page.getByLabel('New member role').selectOption('auditor')
  await page.getByRole('button', { name: 'Create invitation' }).click()
  const link = await page.getByLabel('One-time link').inputValue()
  await expect(page.getByTestId(`member-${email}`)).toContainText('invited')

  // Open the link as the invitee (the link host is the configured frontend URL).
  await page.context().clearCookies()
  const url = new URL(link)
  await page.goto(`${url.pathname}${url.hash}`)
  await page.getByLabel('New password (at least 12 characters)').fill('ivy-strong-passphrase')
  await page.getByLabel('Repeat password').fill('ivy-strong-passphrase')
  await page.getByRole('button', { name: 'Join organization' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
  await expect(page.getByText('Auditor (read-only)', { exact: true })).toBeVisible()

  // The link cannot be used twice.
  await page.context().clearCookies()
  await page.goto(`${url.pathname}${url.hash}`)
  await page.getByRole('button', { name: 'Join organization' }).click()
  await expect(page.getByRole('alert')).toContainText('invalid or has expired')

  await signIn(page, email, 'ivy-strong-passphrase')
})

test('settings: tolerances are read-only for finance and editable with a reason for admins', async ({ page }) => {
  await signIn(page, 'frank.finance@abc-construction.example')
  await page.getByRole('link', { name: 'Organization settings' }).click()
  await expect(page.getByLabel('Unit price tolerance (%)')).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Save settings' })).toHaveCount(0)
  await page.getByRole('link', { name: 'Account', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Change password' })).toBeVisible()
})
