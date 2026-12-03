/// <reference lib="dom" />
import { expect, test, type Page } from '@playwright/test'

// Structural accessibility checks on every main page (CLAUDE.md §8.6). This is not a full
// WCAG audit (no colour-contrast engine without adding a dependency); see docs/TEST_PLAN.md.
const PASSWORD = process.env.SEED_DEMO_PASSWORD ?? 'demo-password-2026'
const PAGES = [
  '/', '/projects', '/requisitions', '/requisitions/new', '/purchase-orders', '/purchase-orders/new',
  '/deliveries', '/receiving/new', '/vendors', '/materials', '/cost-codes', '/documents', '/invoices',
  '/exceptions', '/approvals', '/accounting', '/reports', '/audit-log', '/settings/members',
  '/settings/approval-policies', '/settings/organization', '/account',
]

async function signIn(page: Page, email: string) {
  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
}

async function problems(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = []
    const named = (el: Element) =>
      Boolean(el.getAttribute('aria-label')?.trim() || el.getAttribute('aria-labelledby') || el.getAttribute('title')?.trim())
    if (!document.documentElement.lang) out.push('<html> has no lang')
    const h1 = document.querySelectorAll('h1').length
    if (h1 !== 1) out.push(`${h1} <h1> elements`)
    document.querySelectorAll('input:not([type=hidden]), select, textarea').forEach((el) => {
      const labelled = (el as HTMLInputElement).labels?.length || named(el)
      if (!labelled) out.push(`unlabelled ${el.tagName.toLowerCase()} ${el.getAttribute('name') ?? el.outerHTML.slice(0, 80)}`)
    })
    document.querySelectorAll('button, a[href]').forEach((el) => {
      if (!(el.textContent?.trim() || named(el))) out.push(`unnamed ${el.tagName.toLowerCase()} ${el.outerHTML.slice(0, 80)}`)
    })
    document.querySelectorAll('img').forEach((el) => {
      if (!el.hasAttribute('alt')) out.push(`img without alt ${el.getAttribute('src')}`)
    })
    document.querySelectorAll('[role=tab]').forEach((el) => {
      if (!el.hasAttribute('aria-selected')) out.push('tab without aria-selected')
    })
    return out
  })
}

test('main pages have labelled controls, named buttons/links, one h1 and a language', async ({ page }) => {
  await signIn(page, 'olivia.owner@abc-construction.example')
  const found: string[] = []
  for (const path of PAGES) {
    await page.goto(path)
    await page.waitForLoadState('networkidle')
    for (const p of await problems(page)) found.push(`${path}: ${p}`)
  }
  expect(found).toEqual([])

  // The checker itself must catch a planted problem (guards against a vacuous pass).
  await page.evaluate(() => {
    document.body.insertAdjacentHTML('beforeend', '<input id="planted"><button></button>')
  })
  const planted = await problems(page)
  expect(planted.some((p) => p.startsWith('unlabelled input'))).toBe(true)
  expect(planted.some((p) => p.startsWith('unnamed button'))).toBe(true)
})

test('sign-in works with the keyboard alone', async ({ page }) => {
  await page.goto('/login')
  await page.getByLabel('Email').focus()
  await page.keyboard.type('sam.site@abc-construction.example')
  await page.keyboard.press('Tab')
  await page.keyboard.type(PASSWORD)
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
})
