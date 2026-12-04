/// <reference lib="dom" />
import { expect, test, type Page } from '@playwright/test'

// UI/UX regression checks from the QA round: phone navigation, no sideways
// page scrolling, 404 page, in-app confirmation dialog, manual invoice entry and correction,
// and price columns hidden for site supervisors.
const PASSWORD = process.env.SEED_DEMO_PASSWORD ?? 'demo-password-2026'

async function signIn(page: Page, email: string) {
  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
}

async function pageOverflow(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
}

async function invoiceId(page: Page, number: string): Promise<string> {
  return page.evaluate(async (n) => {
    const r = await fetch(`/api/v1/invoices?q=${encodeURIComponent(n)}&limit=5`)
    const body = (await r.json()) as { items: { id: string; invoice_number: string }[] }
    return body.items.find((i) => i.invoice_number === n)!.id
  }, number)
}

test('phone: navigation collapses behind Menu (Esc closes) and pages never scroll sideways (UI-01, UI-02)', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 })
  await signIn(page, 'olivia.owner@abc-construction.example')
  const nav = page.getByRole('navigation', { name: 'Main' })
  await expect(nav).toBeHidden()
  const menu = page.getByRole('button', { name: 'Menu' })
  await menu.click()
  await expect(nav).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(nav).toBeHidden()
  await expect(page.getByRole('button', { name: 'Menu' })).toBeFocused()

  await page.getByRole('button', { name: 'Menu' }).click()
  await nav.getByRole('link', { name: 'Exceptions' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Exceptions' })).toBeVisible()
  await expect(nav).toBeHidden() // closes on navigation
  await expect(page).toHaveTitle('Exceptions | Construction Ops') // UI-06

  const id = await invoiceId(page, 'INV-ABC-1048')
  for (const path of ['/', '/purchase-orders/new', '/exceptions', `/invoices/${id}`, '/deliveries', '/requisitions/new', '/invoices/new']) {
    await page.goto(path)
    await page.waitForLoadState('networkidle')
    expect(await pageOverflow(page), path).toBeLessThanOrEqual(0)
  }
})

test('unknown address shows a 404 page with a way back (UI-14)', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await page.goto('/no-such-page')
  await expect(page.getByRole('heading', { level: 1, name: 'Page not found' })).toBeVisible()
  await page.getByRole('link', { name: 'Go to Overview' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
})

test('confirmation dialog names the action and Escape cancels it (UI-07)', async ({ page }) => {
  await signIn(page, 'olivia.owner@abc-construction.example')
  await page.getByRole('link', { name: 'Approval policies' }).click()
  const first = page.getByRole('listitem').filter({ has: page.getByRole('button', { name: 'Deactivate' }) }).first()
  const name = (await first.locator('strong').first().textContent()) ?? ''
  await first.getByRole('button', { name: 'Deactivate' }).click()
  const dialog = page.getByRole('alertdialog')
  await expect(dialog).toContainText(`Deactivate “${name}”?`)
  await expect(dialog.getByRole('button', { name: 'Deactivate policy' })).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused() // destructive: safe default
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(page.getByText(name, { exact: true }).first()).toBeVisible()
})

test('AP enters a paper invoice by hand, then corrects it; success is announced (INV-04, INV-08, UI-05)', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await page.getByRole('link', { name: 'Invoices', exact: true }).click()
  await page.getByRole('link', { name: 'New invoice' }).click()
  await page.getByRole('button', { name: 'Create invoice' }).click()
  await expect(page.getByText('Invoice number is required')).toBeVisible() // client-side check, no round trip
  const number = `E2E-MANUAL-${Date.now().toString(36)}`
  await page.getByLabel('Invoice number *').fill(number)
  await page.getByLabel('Vendor *').selectOption({ label: 'Citywide Plumbing Supply' })
  await page.getByLabel('Line 1 description').fill('Copper fittings (e2e)')
  await page.getByLabel('Line 1 quantity').fill('4')
  await page.getByLabel('Line 1 unit price').fill('25.50')
  await page.getByLabel('Total as printed *').fill('102.00')
  await expect(page.getByTestId('invoice-computed-total')).toContainText('$102.00')
  await page.getByRole('button', { name: 'Create invoice' }).click()
  await expect(page.getByRole('heading', { level: 1, name: `Invoice ${number}` })).toBeVisible()
  await expect(page.getByRole('status', { name: 'Notifications from recent actions' })).toContainText(`Invoice ${number} created`)
  // No PO was given, so nothing is guessed: the missing-PO exception opens the correction form.
  await expect(page.getByRole('heading', { name: 'Fix vendor / purchase order' })).toBeVisible()
  await page.getByLabel('Total as printed *').fill('103.00')
  await page.getByRole('button', { name: 'Save and re-match' }).click()
  await expect(page.getByRole('status', { name: 'Notifications from recent actions' })).toContainText('Invoice corrected and re-matched')
  await expect(page.getByRole('heading', { level: 1 })).toContainText(number)
})

test('site supervisor sees quantities but no price columns on a purchase order (SEC-06)', async ({ page }) => {
  await signIn(page, 'sam.site@abc-construction.example')
  await page.getByRole('link', { name: 'Purchase orders' }).click()
  await expect(page.getByRole('columnheader', { name: 'Total' })).toHaveCount(0)
  await page.getByRole('table').getByRole('link').first().click()
  await expect(page.getByRole('columnheader', { name: 'Remaining' })).toBeVisible()
  await expect(page.getByRole('columnheader', { name: 'Unit price' })).toHaveCount(0)
  await expect(page.getByRole('columnheader', { name: 'Line total' })).toHaveCount(0)
})
