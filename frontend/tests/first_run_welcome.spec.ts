import { credential } from './privateCredentials';
/**
 * PR 3 — first-time welcome. Acceptance criteria as tests.
 *
 * Run against the local dev server:
 *   cd frontend && npm run dev &
 *   npx playwright test tests/first_run_welcome.spec.ts
 *
 * Proves, in a real browser:
 *   1. header greets a brand-new user (zero transcripts) with "Welcome",
 *      not "Welcome back"
 *   2. header greets a returning user (has transcripts) with "Welcome back"
 *   3. the first-run banner shows on /transcripts only when the list is
 *      empty, X-dismisses into localStorage soundink_first_run_seen, and
 *      stays gone after reload
 *   4. the banner never shows for users who already have transcripts
 */
import { test, expect, Page } from '@playwright/test';

const EMAIL = process.env.F001_EMAIL || 'idor_test_owner@example.com';
const PASSWORD = process.env.F001_PASSWORD || credential('SOUNDINK_TEST_OWNER_PASSWORD');
const API_BASE = process.env.F001_API_BASE || '';

const FIRST_RUN_KEY = 'soundink_first_run_seen';
const HAS_TRANSCRIPTS_KEY = 'soundink_has_transcripts';

async function login(page: Page) {
  const res = await page.request.post(`${API_BASE}/auth/login`, {
    data: { email: EMAIL, password: PASSWORD },
  });
  if (res.status() !== 200) throw new Error(`login failed: ${res.status()}`);
}

async function clearFirstRunState(page: Page) {
  await page.evaluate(
    ([a, b]) => {
      localStorage.removeItem(a);
      localStorage.removeItem(b);
    },
    [FIRST_RUN_KEY, HAS_TRANSCRIPTS_KEY],
  );
}

/** Stub the dashboard data endpoints to a fixed transcript count. */
async function stubDashboard(page: Page, transcriptCount: number) {
  const tasks =
    transcriptCount > 0
      ? Array.from({ length: Math.min(transcriptCount, 3) }, (_, i) => ({
          task_id: `stub-task-${i}`,
          id: `stub-task-${i}`,
          status: 'completed',
          source_name: `stub-${i}.mp3`,
          source_type: 'file',
          time: Math.floor(Date.now() / 1000) - i * 3600,
          credits_cost: 1,
        }))
      : [];
  await page.route('**/api/recent*', (route) => route.fulfill({ json: { tasks } }));
  await page.route('**/dashboard-stats', (route) =>
    route.fulfill({
      json: { active_tasks: [], total_transcripts: transcriptCount, total_minutes: transcriptCount * 10 },
    }),
  );
}

test.describe('first-time welcome', () => {
  test('new user (zero transcripts): header says Welcome, banner shows', async ({ page }) => {
    await login(page);
    await stubDashboard(page, 0);
    await page.goto('/transcripts');
    await clearFirstRunState(page);
    await page.reload();

    const banner = page.getByTestId('first-run-banner');
    await expect(banner).toBeVisible();
    await expect(banner).toContainText(/welcome to soundinked/i);

    const greeting = page.getByTestId('header-greeting');
    await expect(greeting).toHaveText('Welcome');
  });

  test('returning user (has transcripts): header says Welcome back, no banner', async ({ page }) => {
    await login(page);
    await stubDashboard(page, 5);
    await page.goto('/transcripts');
    await clearFirstRunState(page);
    await page.reload();

    // Once the dashboard learns the user has transcripts, the greeting flips.
    await expect(page.getByTestId('header-greeting')).toHaveText('Welcome back');
    await expect(page.getByTestId('first-run-banner')).toHaveCount(0);
  });

  test('X dismisses the banner, persists to localStorage, gone after reload', async ({ page }) => {
    await login(page);
    await stubDashboard(page, 0);
    await page.goto('/transcripts');
    await clearFirstRunState(page);
    await page.reload();

    const banner = page.getByTestId('first-run-banner');
    await expect(banner).toBeVisible();
    await banner.getByRole('button', { name: /dismiss/i }).click();
    await expect(banner).toHaveCount(0);

    const seen = await page.evaluate((k) => localStorage.getItem(k), FIRST_RUN_KEY);
    expect(seen).toBeTruthy();

    await page.reload();
    await expect(page.getByTestId('first-run-banner')).toHaveCount(0);
  });

  test('banner suppressed for users with transcripts even when never dismissed', async ({ page }) => {
    await login(page);
    await stubDashboard(page, 2);
    await page.goto('/transcripts');
    await clearFirstRunState(page);
    await page.reload();

    // The feed rendered with items — the banner must not be in the page.
    await expect(page.getByText('stub-0.mp3')).toBeVisible();
    await expect(page.getByTestId('first-run-banner')).toHaveCount(0);
  });
});
