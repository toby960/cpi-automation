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

test('seeded demo PO shows 75 of 100 beams accepted and 25 remaining', async ({ page }) => {
  await signIn(page, 'alex.ap@abc-construction.example')
  await page.getByRole('link', { name: 'Purchase orders' }).click()
  // Target the seeded demo PO by number (earlier test runs leave other ABC Steel POs).
  await page.getByLabel('Search PO number').fill('PO-2026-0001')
  await page.getByRole('link', { name: 'PO-2026-0001', exact: true }).click()
  await expect(page.getByTestId('accepted-1')).toHaveText('75')
  await expect(page.getByTestId('remaining-1')).toHaveText('25')
  await expect(page.getByRole('region', { name: 'Deliveries' }).getByRole('listitem')).toHaveCount(2)
})

test('create, approve, send and partially receive a purchase order', async ({ page }) => {
  // Procurement drafts and submits a $500 PO (one approval from PM/procurement/owner tier).
  await signIn(page, 'priya.procurement@abc-construction.example')
  await page.getByRole('link', { name: 'Purchase orders' }).click()
  await page.getByRole('link', { name: 'New purchase order' }).click()
  await page.getByLabel('Project *').selectOption({ label: 'DOB-2026 · Downtown Office Building' })
  await page.getByLabel('Vendor * (active, approved)').selectOption({ label: 'ABC Steel Supply' })
  await page.getByLabel('Line 1 material').selectOption({ label: 'STL-HSS4X4' })
  await page.getByLabel('Line 1 quantity').fill('10')
  await page.getByLabel('Line 1 unit price').fill('50')
  await page.getByLabel('Line 1 cost code').selectOption({ label: '05-120 · Structural steel framing' })
  await expect(page.getByTestId('po-total-preview')).toHaveText('$500.00')
  await page.getByRole('button', { name: 'Save draft' }).click()
  const heading = page.getByRole('heading', { level: 1 })
  await expect(heading).toHaveText(/^PO-\d{4}-\d{4}$/)
  const poNumber = (await heading.textContent()) ?? ''
  const poUrl = page.url()
  await page.getByRole('button', { name: 'Submit for approval' }).click()
  await page.getByTestId('confirm-dialog-confirm').click() // in-app confirmation dialog (UI-07)
  await expect(page.getByTestId('po-status')).toHaveText('Pending approval')
  await expect(page.getByRole('button', { name: 'Approve' })).toHaveCount(0) // creator cannot approve

  // The project manager approves.
  await signIn(page, 'morgan.pm@abc-construction.example')
  await page.goto(poUrl)
  await page.getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByRole('alertdialog')).toContainText('$500.00')
  await page.getByTestId('confirm-dialog-confirm').click() // in-app confirmation dialog (UI-07)
  await expect(page.getByTestId('po-status')).toHaveText('Approved')

  // Procurement marks it sent.
  await signIn(page, 'priya.procurement@abc-construction.example')
  await page.goto(poUrl)
  await page.getByRole('button', { name: 'Mark as sent' }).click()
  await page.getByTestId('confirm-dialog-confirm').click() // in-app confirmation dialog (UI-07)
  await expect(page.getByTestId('po-status')).toHaveText('Sent')

  // Site supervisor receives 4 of 10 on a phone-sized screen.
  await page.setViewportSize({ width: 390, height: 844 })
  await signIn(page, 'sam.site@abc-construction.example')
  await page.goto('/receiving/new')
  await page.getByRole('button', { name: new RegExp(poNumber) }).click()
  await page.getByLabel('Line 1 delivered').fill('4')
  // A unique 1x1 PNG (a phone photo of the delivery ticket), so the upload is never a duplicate.
  const png = Buffer.concat([
    Buffer.from('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63f80f000001010005180d8a0000000049454e44ae426082', 'hex'),
    Buffer.from(String(Date.now())),
  ])
  await page.getByLabel(/Delivery ticket or photo/).setInputFiles({ name: 'ticket.png', mimeType: 'image/png', buffer: png })
  await expect(page.getByTestId('ticket-attached')).toContainText('ticket.png')
  await page.getByRole('button', { name: 'Confirm delivery' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(/^DLV-/)
  await expect(page.getByRole('link', { name: 'View attachment' })).toBeVisible()
  await page.getByRole('link', { name: `← ${poNumber}` }).click()
  await expect(page.getByTestId('accepted-1')).toHaveText('4')
  await expect(page.getByTestId('remaining-1')).toHaveText('6')

  // Accepting more than ordered is blocked for a site supervisor.
  await page.goto(`/receiving/new?po=${poUrl.split('/').pop()}`)
  await page.getByLabel('Line 1 delivered').fill('7')
  await page.getByRole('button', { name: 'Confirm delivery' }).click()
  await expect(page.getByRole('alert')).toContainText('exceed the ordered quantity')
  await expect(page.getByRole('alert')).toContainText('Ask procurement or finance')
})
