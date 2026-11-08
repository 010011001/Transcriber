import { credential } from './privateCredentials';
/**
 * PR 1 — first-time-user hints. These ARE the acceptance criteria.
 *
 * Run against the local dev server (proxying to the local API stack):
 *   cd frontend && npm run dev &
 *   npx playwright test tests/onboarding_hints.spec.ts
 * Or against the api-served SPA / prod:
 *   BASE_URL=http://localhost:8002 npx playwright test tests/onboarding_hints.spec.ts
 *
 * Proves, in a real browser:
 *   1. a hint renders the first time its moment is reached
 *   2. X dismisses it, writes soundink_hints_seen, and it never comes back
 *   3. Esc dismisses it (keyboard accessibility)
 *   4. auto-dismiss triggers work (submit a URL; processing status change)
 *   5. the Transcripts empty state reads as "here's how to get started"
 *   6. on a 375x667 phone the hint does not cover the primary action
 */
import { test, expect, Page } from '@playwright/test';

const EMAIL = process.env.F001_EMAIL || 'idor_test_owner@example.com';
const PASSWORD = process.env.F001_PASSWORD || credential('SOUNDINK_TEST_OWNER_PASSWORD');
// Where the API lives relative to the page. '' = same origin (local stack);
// in prod the SPA is at soundinked.com and the API at api.soundinked.com,
// so pass F001_API_BASE=https://api.soundinked.com (auth cookies are
// cross-subdomain in prod, so a login against the API host authenticates
// the SPA host too).
const API_BASE = process.env.F001_API_BASE || '';

const SEEN_KEY = 'soundink_hints_seen';
const ALL_HINTS = ['url_upload', 'processing', 'ai_cards', 'voice_ai'];

/** Cookie login via the API directly — page.request shares the cookie jar
 *  with the page, and the app's checkAuth() (/auth/me) rides the cookie.
 *  This works against both the phase-2 and phase-3 auth response shapes. */
async function login(page: Page) {
  const res = await page.request.post(`${API_BASE}/auth/login`, {
    data: { email: EMAIL, password: PASSWORD },
  });
  if (res.status() !== 200) throw new Error(`login failed: ${res.status()}`);
}

async function resetSeen(page: Page) {
  await page.evaluate((key) => localStorage.removeItem(key), SEEN_KEY);
}

async function seenList(page: Page): Promise<string[]> {
  return page.evaluate(
    (key) => JSON.parse(localStorage.getItem(key) || '[]'),
    SEEN_KEY,
  );
}

/** Stub the transcript-view data endpoints so the AI-cards rail renders
 *  without needing a real completed transcript on the test account. */
async function stubTranscriptView(page: Page, taskId: string) {
  await page.route(`**/status/${taskId}`, (route) =>
    route.fulfill({
      json: {
        task_id: taskId,
        status: 'completed',
        source_name: 'hint-test.mp3',
        source_type: 'file',
        transcript: 'Hello world. This is a stub transcript for the hint test.',
        duration: 60,
        completed_at: Math.floor(Date.now() / 1000),
      },
    }),
  );
  await page.route(`**/generate/detect-type/${taskId}`, (route) =>
    route.fulfill({
      json: {
        content_type: 'meeting',
        confidence: 0.9,
        cards: [{ id: 'summary', label: 'Summary' }],
      },
    }),
  );
  await page.route(`**/generate/restore-state/${taskId}`, (route) =>
    route.fulfill({ json: {} }),
  );
  await page.route(`**/generate/detect-language/${taskId}`, (route) =>
    route.fulfill({ json: { language: 'english', is_english: true } }),
  );
}

test.describe('first-time-user hints', () => {
  test('URL/upload hint: shows fresh, X dismisses, persists across reload', async ({ page }) => {
    await login(page);
    await page.goto('/transcripts');
    await resetSeen(page);
    await page.reload();

    const hint = page.getByTestId('hint-url_upload');
    await expect(hint).toBeVisible();
    await expect(hint).toContainText(/paste a youtube link/i);

    await hint.getByRole('button', { name: /dismiss/i }).click();
    await expect(hint).toHaveCount(0);
    expect(await seenList(page)).toContain('url_upload');

    await page.reload();
    await expect(page.getByTestId('hint-url_upload')).toHaveCount(0);
  });

  test('hint does NOT render when already in the seen list', async ({ page }) => {
    await login(page);
    await page.goto('/transcripts');
    await page.evaluate(
      ([key, ids]) => localStorage.setItem(key as string, JSON.stringify(ids)),
      [SEEN_KEY, ALL_HINTS] as const,
    );
    await page.reload();
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
    for (const id of ALL_HINTS) {
      await expect(page.getByTestId(`hint-${id}`)).toHaveCount(0);
    }
  });

  test('Esc dismisses the hint and marks it seen', async ({ page }) => {
    await login(page);
    await page.goto('/transcripts');
    await resetSeen(page);
    await page.reload();

    const hint = page.getByTestId('hint-url_upload');
    await expect(hint).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(hint).toHaveCount(0);
    expect(await seenList(page)).toContain('url_upload');
  });

  test('URL hint auto-dismisses when the user submits a URL; processing hint shows then auto-dismisses on completion', async ({ page }) => {
    const taskId = 'hint-e2e-task';
    await login(page);

    // Stub the submit + a status endpoint that reports processing twice, then completed.
    await page.route('**/transcribe/url', (route) =>
      route.fulfill({ json: { task_id: taskId, status: 'processing' } }),
    );
    let statusCalls = 0;
    await page.route(`**/status/${taskId}`, (route) => {
      statusCalls += 1;
      if (statusCalls <= 2) {
        return route.fulfill({
          json: { task_id: taskId, status: 'processing', step: 'transcribing', source_name: 'stub.mp3' },
        });
      }
      return route.fulfill({
        json: {
          task_id: taskId,
          status: 'completed',
          source_name: 'stub.mp3',
          transcript: 'done',
          completed_at: Math.floor(Date.now() / 1000),
        },
      });
    });
    await page.route(`**/generate/detect-type/${taskId}`, (route) =>
      route.fulfill({ json: { content_type: 'meeting', confidence: 0.9, cards: [] } }),
    );
    await page.route(`**/generate/restore-state/${taskId}`, (route) => route.fulfill({ json: {} }));
    await page.route(`**/generate/detect-language/${taskId}`, (route) =>
      route.fulfill({ json: { language: 'english', is_english: true } }),
    );

    await page.goto('/transcripts');
    await resetSeen(page);
    await page.reload();
    await expect(page.getByTestId('hint-url_upload')).toBeVisible();

    await page.locator('input[type="url"]').fill('https://www.youtube.com/watch?v=hint_test');
    await page.getByRole('button', { name: /^transcribe$/i }).click();

    // Auto-dismiss: submitting counts as "made a selection and moved on".
    await page.waitForURL(`**/processing/${taskId}`);
    expect(await seenList(page)).toContain('url_upload');

    // Processing hint appears while status is processing…
    const processingHint = page.getByTestId('hint-processing');
    await expect(processingHint).toBeVisible();
    await expect(processingHint).toContainText(/1–3 minutes/);

    // …and auto-dismisses (is marked seen) once the status leaves processing.
    await expect
      .poll(async () => seenList(page), { timeout: 20000 })
      .toContain('processing');
  });

  test('AI-cards hint shows on the transcript view and dismisses when a card is opened', async ({ page }) => {
    const taskId = 'hint-cards-task';
    await login(page);
    await stubTranscriptView(page, taskId);

    await page.goto(`/transcript/${taskId}`);
    await resetSeen(page);
    await page.reload();

    const hint = page.getByTestId('hint-ai_cards');
    await expect(hint).toBeVisible();
    await expect(hint).toContainText(/summaries and insights/i);

    // Clicking any card counts as "got it" — the hint goes away for good.
    await page.getByRole('button', { name: /summary/i }).first().click();
    await expect(hint).toHaveCount(0);
    expect(await seenList(page)).toContain('ai_cards');
  });

  test('Voice AI hint shows on first open and X dismisses it', async ({ page }) => {
    await login(page);

    // Force the Pro gate open and give the page an empty profile list so the
    // panel renders regardless of the test account's tier. Voice AI gates on
    // access_summary.voice_agent (Service.VOICE_AGENT), NOT live_coach.
    await page.route('**/auth/me', async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      body.access_summary = { ...(body.access_summary || {}), voice_agent: true };
      await route.fulfill({ response, json: body });
    });
    await page.route('**/api/assistant/profiles', (route) =>
      route.fulfill({ json: { profiles: [] } }),
    );

    await page.goto('/voice-agent');
    await resetSeen(page);
    await page.reload();

    const hint = page.getByTestId('hint-voice_ai');
    await expect(hint).toBeVisible();
    await expect(hint).toContainText(/back-and-forth conversation/i);

    await hint.getByRole('button', { name: /dismiss/i }).click();
    await expect(hint).toHaveCount(0);
    expect(await seenList(page)).toContain('voice_ai');
  });

  test('empty Transcripts feed explains how to get started', async ({ page }) => {
    await login(page);
    await page.route('**/api/recent*', (route) => route.fulfill({ json: { tasks: [] } }));
    await page.route('**/dashboard-stats', (route) =>
      route.fulfill({ json: { active_tasks: [], total_transcripts: 0, total_minutes: 0 } }),
    );

    await page.goto('/transcripts');
    await expect(page.getByText('No transcripts yet')).toBeVisible();
    await expect(
      page.getByText(/paste a youtube link .* or upload an audio file/i),
    ).toBeVisible();
    await expect(page.getByText(/finished transcripts will appear here/i)).toBeVisible();
  });

  test('mobile 375x667: hint does not cover the primary actions', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 667 });
    await login(page);
    await page.goto('/transcripts');
    await resetSeen(page);
    await page.reload();

    const hint = page.getByTestId('hint-url_upload');
    await expect(hint).toBeVisible();

    const hintBox = (await hint.boundingBox())!;
    const targets = [
      page.locator('input[type="url"]'),
      page.getByRole('button', { name: /^transcribe$/i }),
      page.getByText('Drop audio or video here'),
    ];
    for (const target of targets) {
      const box = await target.boundingBox();
      if (!box) continue; // element may be off-screen (scrolled) — fine, not covered
      const overlaps =
        hintBox.x < box.x + box.width &&
        hintBox.x + hintBox.width > box.x &&
        hintBox.y < box.y + box.height &&
        hintBox.y + hintBox.height > box.y;
      expect(overlaps).toBe(false);
    }
  });
});
