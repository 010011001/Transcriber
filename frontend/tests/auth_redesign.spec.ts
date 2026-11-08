import { credential } from './privateCredentials';
/**
 * Auth redesign E2E (master plan Phase 5).
 *
 * Needs: vite dev server (BASE_URL, default http://localhost:5173) proxying
 * /auth → the local API, and the shared Supabase fixtures:
 *   - idor_test_owner@example.com (completed profile — also the f001 fixture)
 *   - authredesign_incomplete@example.com (confirmed, profile_completed=false)
 *   - authredesign_googleonly@example.com (app_metadata.providers=["google"])
 *
 * The signup flow creates ONE unconfirmed authredesign_e2e_<ts>@example.com
 * user per run — clean up with the python snippet in the EOD (admin delete).
 */
import { test, expect, Page } from '@playwright/test';

const OWNER_EMAIL = 'idor_test_owner@example.com';
const OWNER_PASS = credential('SOUNDINK_TEST_OWNER_PASSWORD');
const INCOMPLETE_EMAIL = 'authredesign_incomplete@example.com';
const INCOMPLETE_PASS = credential('SOUNDINK_TEST_INCOMPLETE_PASSWORD');
const GOOGLE_ONLY_EMAIL = 'authredesign_googleonly@example.com';

async function signinViaUi(page: Page, email: string, password: string) {
  await page.goto('/signin');
  await page.getByTestId('signin-email').fill(email);
  await page.getByTestId('signin-continue').click();
  await expect(page.getByTestId('signin-password')).toBeVisible();
  await page.getByTestId('signin-password').fill(password);
  await page.getByTestId('signin-submit').click();
}

// ── /signup step 1 ─────────────────────────────────────────────────────────────

test('signup action box has a visible boundary and no GitHub button', async ({ page }) => {
  await page.goto('/signup');
  const box = page.getByTestId('signup-action-box');
  await expect(box).toBeVisible();
  const borderWidth = await box.evaluate((el) => getComputedStyle(el).borderTopWidth);
  expect(parseFloat(borderWidth)).toBeGreaterThan(0);
  await expect(page.getByText('Continue with GitHub')).toHaveCount(0);
});

test('signup continue button is disabled until terms are checked', async ({ page }) => {
  await page.goto('/signup');
  await page.getByTestId('signup-email').fill('someone@example.com');
  await expect(page.getByTestId('signup-continue')).toBeDisabled();
  await page.getByTestId('terms-checkbox').check();
  await expect(page.getByTestId('signup-continue')).toBeEnabled();
});

test('signup google button is disabled until terms are checked', async ({ page }) => {
  await page.goto('/signup');
  await expect(page.getByTestId('google-signin-btn')).toBeDisabled();
  await page.getByTestId('terms-checkbox').check();
  // NOTE: stays disabled while GOOGLE_AUTH_READY=false (Phase 4 pending) —
  // then this asserts the launch-flag note instead of enablement.
  const note = page.getByTestId('google-unavailable-note');
  if (await note.count()) {
    await expect(note).toBeVisible();
  } else {
    await expect(page.getByTestId('google-signin-btn')).toBeEnabled();
  }
});

test('signup terms and privacy links open in a new tab', async ({ page }) => {
  await page.goto('/signup');
  await expect(page.getByTestId('terms-link')).toHaveAttribute('target', '_blank');
  await expect(page.getByTestId('privacy-link')).toHaveAttribute('target', '_blank');
  await expect(page.getByTestId('terms-link')).toHaveAttribute('href', '/terms');
});

test('signup terms checkbox sits outside the action box', async ({ page }) => {
  await page.goto('/signup');
  const inside = await page
    .getByTestId('signup-action-box')
    .locator('[data-testid="terms-checkbox"]')
    .count();
  expect(inside).toBe(0);
  await expect(page.getByTestId('terms-checkbox')).toBeVisible();
});

test('signup and signin have no horizontal scroll at 375x667', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  for (const path of ['/signup', '/signin']) {
    await page.goto(path);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth
    );
    expect(overflow, `${path} overflows horizontally`).toBeLessThanOrEqual(0);
  }
});

// ── /signup full flow + check-email screen (one signup, serial) ───────────────

test.describe.serial('signup email flow', () => {
  let page: Page;
  const e2eEmail = `authredesign_e2e_${Date.now()}@example.com`;

  test.beforeAll(async ({ browser }) => {
    page = await browser.newPage();
  });
  test.afterAll(async () => {
    await page.close();
  });

  test('signup email full flow reaches the check-email screen', async () => {
    await page.goto('/signup');
    await page.getByTestId('signup-email').fill(e2eEmail);
    await page.getByTestId('terms-checkbox').check();
    await page.getByTestId('signup-continue').click();
    await expect(page.getByTestId('check-email-screen')).toBeVisible({ timeout: 20000 });
    await expect(page.getByTestId('check-email-screen')).toContainText(e2eEmail);
  });

  test('resend button has a 30s cooldown', async () => {
    const resend = page.getByTestId('resend-btn');
    // cooldown starts right after the verification email is first sent
    await expect(resend).toBeDisabled();
    await expect(resend).toContainText(/Resend in \d+s/);
    // it re-enables once the countdown ends…
    await expect(resend).toBeEnabled({ timeout: 35000 });
    // …and clicking re-arms the cooldown immediately
    await resend.click();
    await expect(resend).toBeDisabled();
    await expect(resend).toContainText(/Resend in \d+s/);
  });

  test('help text with support mailto is visible below the resend button', async () => {
    await expect(page.getByTestId('resend-help-text')).toBeVisible();
    await expect(page.getByTestId('contact-support-link')).toHaveAttribute(
      'href',
      /^mailto:support@soundinked\.com/
    );
  });

  test('change email returns to step 1', async () => {
    await page.getByTestId('change-email-link').click();
    await expect(page.getByTestId('signup-email')).toBeVisible();
    await expect(page.getByTestId('signup-email')).toHaveValue(e2eEmail);
  });
});

// ── /signin ────────────────────────────────────────────────────────────────────

test('signin shows no terms checkbox', async ({ page }) => {
  await page.goto('/signin');
  await expect(page.getByTestId('signin-action-box')).toBeVisible();
  await expect(page.getByTestId('terms-checkbox')).toHaveCount(0);
});

test('signin full flow: password step then app (onboarding skipped when complete)', async ({ page }) => {
  await page.goto('/signin');
  await page.getByTestId('signin-email').fill(OWNER_EMAIL);
  await page.getByTestId('signin-continue').click();
  // password screen: email pre-filled and disabled
  const disabledEmail = page.getByTestId('signin-email-disabled');
  await expect(disabledEmail).toBeVisible();
  await expect(disabledEmail).toBeDisabled();
  await expect(disabledEmail).toHaveValue(OWNER_EMAIL);
  await page.getByTestId('signin-password').fill(OWNER_PASS);
  await page.getByTestId('signin-submit').click();
  // completed profile → straight to the app, NOT /signup/onboarding
  await page.waitForURL('**/transcripts', { timeout: 30000 });
  expect(page.url()).not.toContain('/signup/onboarding');
});

test('signin with unknown email shows the sign-up prompt', async ({ page }) => {
  await page.goto('/signin');
  await page.getByTestId('signin-email').fill(`ghost_${Date.now()}@example.com`);
  await page.getByTestId('signin-continue').click();
  await expect(page.getByTestId('needs-signup-notice')).toBeVisible();
  await expect(page.getByTestId('needs-signup-notice').locator('a[href="/signup"]')).toBeVisible();
});

test('signin with a google-only account prompts to use Google', async ({ page }) => {
  await page.goto('/signin');
  await page.getByTestId('signin-email').fill(GOOGLE_ONLY_EMAIL);
  await page.getByTestId('signin-continue').click();
  await expect(page.getByTestId('use-google-notice')).toBeVisible();
});

test('go back returns from the password step to the email step', async ({ page }) => {
  await page.goto('/signin');
  await page.getByTestId('signin-email').fill(OWNER_EMAIL);
  await page.getByTestId('signin-continue').click();
  await expect(page.getByTestId('signin-password')).toBeVisible();
  await page.getByTestId('go-back-link').click();
  await expect(page.getByTestId('signin-email')).toBeVisible();
  await expect(page.getByTestId('signin-email')).toHaveValue(OWNER_EMAIL);
});

// ── legacy routes + route guard ────────────────────────────────────────────────

test('old /login and /register routes redirect to the new pages', async ({ page }) => {
  await page.goto('/login');
  await page.waitForURL('**/signin');
  await expect(page.getByTestId('signin-action-box')).toBeVisible();
  await page.goto('/register');
  await page.waitForURL('**/signup');
  await expect(page.getByTestId('signup-action-box')).toBeVisible();
});

test('email-confirmation hash on /auth/callback exchanges via the callback endpoint and lands on onboarding', async ({ page, context }) => {
  // The Supabase email-confirmation link lands on /auth/callback with the
  // session in the URL hash (#access_token=…&refresh_token=…&type=signup) —
  // the same shape as the OAuth implicit redirect. This asserts the whole
  // landing works: AuthCallback exchanges the hash via POST /auth/callback,
  // no "Sign-in didn't complete" error shows, and an incomplete profile is
  // routed to onboarding.
  //
  // Scope note: AuthContext's own hash consumer is guarded off on this route
  // (window.location.pathname === '/auth/callback') so AuthCallback is the
  // sole owner — belt-and-braces against a mount-order race between the two
  // consumers. That guard is defensive: in this harness AuthCallback already
  // reads the hash before AuthContext could scrub it, so this test asserts the
  // correct OUTCOME rather than trying to force the (timing-dependent) race.
  const res = await page.request.post('/auth/signin/email/complete', {
    data: { email: INCOMPLETE_EMAIL, password: INCOMPLETE_PASS },
  });
  expect(res.ok()).toBeTruthy();
  const refresh = (await context.cookies()).find((c) => c.name === 'si_refresh')?.value;
  expect(refresh).toBeTruthy();
  await context.clearCookies(); // arrive unauthenticated, like a fresh email click

  let calledCallback = false;
  page.on('request', (r) => {
    if (r.method() === 'POST' && new URL(r.url()).pathname === '/auth/callback') calledCallback = true;
  });

  await page.goto(`/auth/callback#access_token=stub&refresh_token=${refresh}&type=signup`);
  // incomplete profile → cookies minted server-side → straight to onboarding
  await page.waitForURL('**/signup/onboarding', { timeout: 30000 });
  await expect(page.getByTestId('onboarding-form')).toBeVisible();
  await expect(page.getByTestId('callback-error')).toHaveCount(0);
  expect(calledCallback, 'AuthCallback did not POST /auth/callback').toBe(true);
});

test('route guard funnels incomplete profiles to onboarding on direct URL entry', async ({ page }) => {
  await signinViaUi(page, INCOMPLETE_EMAIL, INCOMPLETE_PASS);
  // login itself routes incomplete signups to onboarding…
  await page.waitForURL('**/signup/onboarding', { timeout: 30000 });
  await expect(page.getByTestId('onboarding-form')).toBeVisible();
  // …and URL-bar entry to a protected route bounces back (the guard)
  await page.goto('/transcripts');
  await page.waitForURL('**/signup/onboarding', { timeout: 15000 });
  await expect(page.getByTestId('onboarding-form')).toBeVisible();
  // email users see name + password + birthdate
  await expect(page.getByTestId('onboarding-fullname')).toBeVisible();
  await expect(page.getByTestId('onboarding-password')).toBeVisible();
  await expect(page.getByTestId('onboarding-birthdate')).toBeVisible();
});

// ── 401 interceptor allowlist (regression) ───────────────────────────────────
// A wrong password 401 on /auth/signin/email/complete is an auth *action*, not
// a session-expiry. The axios interceptor must let Signin render it inline —
// NOT silent-refresh → forceLogout → window.location.href = '/signin', which
// hard-reloads the page, destroys the in-progress form, and eats the error.
test('wrong password on /signin step 2 shows inline error, no hard reload', async ({ page }) => {
  await page.goto('/signin');
  await page.getByTestId('signin-email').fill(OWNER_EMAIL);
  await page.getByTestId('signin-continue').click();
  await expect(page.getByTestId('signin-password')).toBeVisible();

  // Marker survives an inline React re-render but is wiped by a full page reload.
  await page.evaluate(() => { (window as any).__noReload = true; });

  await page.getByTestId('signin-password').fill('definitely-wrong-password');
  await page.getByTestId('signin-submit').click();

  // Inline error appears (backend 401 detail "Invalid email or password").
  await expect(page.getByText(/invalid email or password/i)).toBeVisible({ timeout: 5000 });
  // The password field is still on screen — the form was not torn down.
  await expect(page.getByTestId('signin-password')).toBeVisible();
  // No hard navigation happened.
  expect(page.url()).toContain('/signin');
  expect(await page.evaluate(() => (window as any).__noReload === true)).toBe(true);
});
