import { spawn } from 'node:child_process'
import path from 'node:path'

import { E2E_ENV } from './env.js'

/**
 * Starts a background extraction worker for the browser tests and waits until it
 * reports `worker_started`, so no test races a cold-starting worker. Returns the
 * teardown. Extra workers are safe: jobs are claimed with FOR UPDATE SKIP LOCKED.
 */
export default async function globalSetup() {
  const backend = path.resolve(import.meta.dirname, '../../backend')
  const worker = spawn('uv', ['run', 'python', '-m', 'app.workers.runner'], {
    cwd: backend,
    // Same dedicated database as the test API; LLM_PROVIDER=mock: no AI calls.
    env: { ...process.env, ...E2E_ENV, WORKER_POLL_SECONDS: '0.5' },
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  await new Promise<void>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Worker did not start within 120 s')), 120_000)
    const onData = (chunk: Buffer) => {
      if (chunk.toString().includes('"worker_started"')) {
        clearTimeout(timer)
        resolve()
      }
    }
    worker.stdout.on('data', onData)
    worker.stderr.on('data', onData)
    worker.on('exit', (code) => {
      clearTimeout(timer)
      reject(new Error(`Worker exited early with code ${code}`))
    })
  })
  // Keep draining output so the pipe never fills and blocks the worker.
  worker.stdout.resume()
  worker.stderr.resume()
  return async () => {
    worker.kill('SIGTERM')
  }
}
