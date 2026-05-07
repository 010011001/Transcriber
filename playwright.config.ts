import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  timeout: 600000, // 10 min per test
  expect: { timeout: 30000 },
  fullyParallel: false, // Run sequentially to avoid race conditions
  retries: 0,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: 'http://localhost:5173',
    headless: true,
    screenshot: 'only-on-failure',
    video: 'on-first-retry',
    trace: 'on-first-retry',
  },
  projects: [
    {
      name: 'chromium',
      use: { browserName: 'chromium' },
    },
  ],
});
