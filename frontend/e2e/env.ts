/** Browser tests run against their own database, recreated by `make e2e` before each run. */
export const E2E_DATABASE_URL =
  process.env.E2E_DATABASE_URL ?? 'postgresql+psycopg://postgres:postgres@localhost:5433/construction_ops_e2e'
export const API_PORT = 8010
export const WEB_PORT = 5180
// LLM_PROVIDER=mock: browser tests never spend AI calls.
export const E2E_ENV = { DATABASE_URL: E2E_DATABASE_URL, LLM_PROVIDER: 'mock' }
