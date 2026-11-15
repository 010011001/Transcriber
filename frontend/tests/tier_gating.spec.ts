/**
 * Per-tier UI gating (frontend). Drives the REAL page components (no mocking of
 * the gate itself) with a fully stubbed /auth/me, so it catches the class of bug
 * where the UI gates on the wrong access_summary key and a locked tier gets the
 * live UI + a backend error instead of a clean lock screen.
 *
 * Self-contained: needs only the vite dev server (no backend). Every API call is
 * intercepted, so the app is "logged in" purely from the stubbed /auth/me.
 *
 *   cd frontend && npm run dev &
 *   npx playwright test tests/tier_gating.spec.ts
 *
 * access_summary values mirror app/services/access_control.py SERVICE_POLICY:
 *   tts_translator — creator/pro (+trial)     voice_agent — pro (+trial)
 */
import { test, expect, Page } from '@playwright/test';

type Tier = 'starter' | 'creator' | 'pro';

// One key per Service (user_access_summary), per the backend policy table.
const ACCESS: Record<Tier, Record<string, boolean>> = {
  starter: { studio_ai_cards: true, live_transcription: true, live_coach: true,  credit_bundles: true, api_access: false, tts_translator: false, voice_agent: false },
  creator: { studio_ai_cards: true, live_transcription: true, live_coach: true,  credit_bundles: true, api_access: true,  tts_translator: true,  voice_agent: false },
  pro:     { studio_ai_cards: true, live_transcription: true, live_coach: true,  credit_bundles: true, api_access: true,  tts_translator: true,  voice_agent: true  },
};

function profileFor(tier: Tier) {
  return {
    id: `test-${tier}`,
    email: `${tier}@example.com`,
    full_name: 'Test User',
    subscription_tier: tier,
    sub_status: 'active',
    free_credits: 0, sub_credits: 500, addon_credits: 0, trial_credits: 0,
    coach_previews_used: 0, ai_cards_used_today: 0,
    profile_completed: true, terms_accepted: true, provider: 'email',
    access_summary: ACCESS[tier],
  };
}

/** Authenticate the SPA offline: /auth/me returns the tier profile, and the
 *  handful of data endpoints the gated pages touch return benign payloads. */
async function stubTier(page: Page, tier: Tier) {
  await page.route('**/auth/me', (route) => route.fulfill({ json: profileFor(tier) }));
  await page.route('**/api/assistant/profiles', (route) => route.fulfill({ json: { profiles: [] } }));
}

test.describe('per-tier UI gating', () => {
  // ── Voice AI: Pro-only (voice_agent) ───────────────────────────────────
  test('Starter sees the Voice AI lock (not the live UI) and Upgrade → /pricing', async ({ page }) => {
    await stubTier(page, 'starter');
    await page.goto('/voice-agent');

    await expect(page.getByRole('heading', { name: 'Chat Assistant is available on the Pro plan.' })).toBeVisible();
    // The live conversation UI must NOT render for a locked tier.
    await expect(page.getByText(/Press Start to begin/i)).toHaveCount(0);

    await page.getByRole('button', { name: /Upgrade to Pro/i }).click();
    await expect(page).toHaveURL(/\/pricing$/);
  });

  test('Creator is still locked out of Voice AI (Pro-only, not all paid tiers)', async ({ page }) => {
    await stubTier(page, 'creator');
    await page.goto('/voice-agent');
    await expect(page.getByRole('heading', { name: 'Chat Assistant is available on the Pro plan.' })).toBeVisible();
  });

  test('Pro gets the live Voice AI UI, no lock', async ({ page }) => {
    await stubTier(page, 'pro');
    await page.goto('/voice-agent');
    await expect(page.getByRole('heading', { name: 'Chat Assistant is available on the Pro plan.' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Create Chat Assistant', exact: true })).toBeVisible();
  });

  // ── TTS Translator: Creator/Pro (tts_translator) ───────────────────────
  test('Starter sees the TTS Translator lock and Upgrade → /pricing', async ({ page }) => {
    await stubTier(page, 'starter');
    await page.goto('/tts-translator');

    await expect(page.getByText(/TTS Translator is available on the Creator plan and Pro/i)).toBeVisible();
    // The Record control must NOT render for a locked tier.
    await expect(page.getByRole('button', { name: /^Record$/ })).toHaveCount(0);

    await page.getByRole('button', { name: /Upgrade to Creator/i }).click();
    await expect(page).toHaveURL(/\/pricing$/);
  });

  test('Creator gets the live TTS Translator UI, no lock', async ({ page }) => {
    await stubTier(page, 'creator');
    await page.goto('/tts-translator');
    await expect(page.getByText(/TTS Translator is available on the Creator plan and Pro/i)).toHaveCount(0);
    await expect(page.getByRole('button', { name: /^Record$/ })).toBeVisible();
  });
});
