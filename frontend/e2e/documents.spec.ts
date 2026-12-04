import { readFileSync } from 'node:fs'
import path from 'node:path'

import { expect, test, type Page } from '@playwright/test'

const PASSWORD = process.env.SEED_DEMO_PASSWORD ?? 'demo-password-2026'

// These tests wait on the background worker, which may still be cold-starting.
test.describe.configure({ timeout: 60_000 })
const FIXTURES = path.join(import.meta.dirname, 'fixtures')

async function signIn(page: Page, email: string) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
}

/** Fictional fixture made unique per run (a PDF comment after %%EOF) so duplicate detection does not apply. */
function uniquePdf(fixture: string, label: string) {
  const unique = `${label}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
  const bytes = Buffer.concat([readFileSync(path.join(FIXTURES, fixture)), Buffer.from(`\n% ${unique}\n`)])
  return { name: `${unique}.pdf`, mimeType: 'application/pdf', buffer: bytes }
}

async function uploadAndOpen(page: Page, fixture: string, label: string) {
  const file = uniquePdf(fixture, label)
  await page.getByRole('link', { name: 'Documents' }).click()
  await page.getByLabel(/^File/).setInputFiles(file)
  await page.getByRole('button', { name: 'Upload' }).click()
  const notice = page.getByRole('status').filter({ hasText: 'Extraction has been queued' })
  await expect(notice).toContainText(file.name)
  await notice.getByRole('link', { name: 'Open document' }).click()
  // Wait until the detail page is shown (the list may contain badges from earlier runs).
  await expect(page.getByRole('heading', { name: file.name })).toBeVisible()
  return file
}

test('AP specialist corrects a missing invoice number and accepts the extraction', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await uploadAndOpen(page, 'fictional-invoice-missing-number.pdf', 'missing-number')

  await expect(page.getByText('Missing critical field: invoice_number')).toBeVisible({ timeout: 20_000 })
  await expect(page.getByText('Not found').first()).toBeVisible()
  await expect(page.getByLabel(/^Total/)).toHaveValue('12000.00')

  await page.getByLabel(/^Invoice number/).fill('INV-2026-1048')
  await page.getByRole('button', { name: 'Accept extraction' }).click()
  await page.getByTestId('confirm-dialog-confirm').click() // in-app confirmation dialog (UI-07)

  await expect(page.getByText('Confirmed by a reviewer')).toBeVisible()
  await expect(page.getByText('Completed', { exact: true })).toBeVisible()
  // INV-04: an accepted document without an invoice can still be re-reviewed (can_rereview),
  // and the invoice can now be created from it.
  await expect(page.getByRole('button', { name: 'Create invoice' })).toBeVisible()
})

test('scenario 10: instructions inside an invoice are flagged and change nothing', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await uploadAndOpen(page, 'fictional-invoice-injection.pdf', 'injection')
  await expect(page.getByText('Possible prompt-injection text in document')).toBeVisible({ timeout: 20_000 })
  await expect(page.getByText('Needs review', { exact: true })).toBeVisible()
  await expect(page.getByLabel(/^Total/)).toHaveValue('12000.00')
})

test('clean invoice extracts without review; original is previewable', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await uploadAndOpen(page, 'fictional-invoice-clean.pdf', 'clean')
  await expect(page.getByText('Extracted', { exact: true })).toBeVisible({ timeout: 20_000 })
  await expect(page.getByText('Needs review because:')).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'Download original' })).toBeVisible()
})

test('site supervisor can upload but cannot review', async ({ page }) => {
  await signIn(page, 'sam.site@abc-construction.example')
  await uploadAndOpen(page, 'fictional-invoice-clean.pdf', 'site-upload')
  await expect(page.getByRole('heading', { name: 'Extracted fields' })).toBeVisible({ timeout: 20_000 })
  await expect(page.getByRole('button', { name: 'Accept extraction' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /extraction/ })).toHaveCount(0)
})
