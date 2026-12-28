import { defineConfig, devices } from '@playwright/test';

/**
 * E2E against the real backend with mock providers. Start these first (see README):
 *   backend API  : uv run uvicorn app.main:app --port 8000
 *   worker       : uv run python -m app.worker.main
 * The Vite dev server (which proxies /api to :8000) is started automatically.
 *
 * Env: E2E_LOGIN_ID / E2E_PASSWORD (default: the development admin), FFMPEG_PATH (default: ffmpeg),
 * PW_CHANNEL (e.g. "msedge" or "chrome" to use an installed browser with H.264 playback).
 */
export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/global-setup.ts',
  timeout: 180_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: 'http://localhost:5173',
    locale: 'ja-JP',
    timezoneId: 'Asia/Tokyo',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], channel: process.env.PW_CHANNEL || undefined },
    },
  ],
  webServer: {
    command: 'npm run dev',
    url: 'http://localhost:5173',
    reuseExistingServer: true,
    timeout: 60_000,
  },
});
