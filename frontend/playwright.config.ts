import { defineConfig, devices } from '@playwright/test'

import { API_PORT, E2E_ENV, WEB_PORT } from './e2e/env.js'

/**
 * Browser tests against a real API, worker and a dedicated database (`construction_ops_e2e`),
 * recreated and seeded by `make e2e` before every run. They use their own ports so they can
 * never reuse a development server (and so never write to the development database).
 */
export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/worker.setup.ts',
  fullyParallel: false,
  retries: 0,
  reporter: 'list',
  use: { baseURL: `http://localhost:${WEB_PORT}`, trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      // Browser tests never spend AI calls: force the deterministic mock provider.
      command: `cd ../backend && uv run uvicorn app.main:app --port ${API_PORT}`,
      env: E2E_ENV,
      url: `http://localhost:${API_PORT}/api/v1/health`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: 'pnpm dev --strictPort',
      env: { WEB_PORT: String(WEB_PORT), API_TARGET: `http://localhost:${API_PORT}` },
      url: `http://localhost:${WEB_PORT}`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
})
