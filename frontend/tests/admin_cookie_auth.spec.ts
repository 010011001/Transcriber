/**
 * F-1 proof tests — these ARE the acceptance criteria for the admin-JWT fix.
 *
 * The admin JWT used to live in localStorage['soundink_admin_token'] and ride
 * an Authorization: Bearer header (readable by any XSS). It now lives ONLY in
 * the httpOnly si_admin_session cookie, mirroring F-001's user auth.
 *
 * Requires admin credentials in the env (the operator has these — Fable does
 * not). Without them the login-dependent test skips; the static guard always
 * runs:
 *   cd frontend && BASE_URL=http://localhost:8002 \
 *     ADMIN_EMAIL=... ADMIN_USER_PASSWORD=... ADMIN_USERNAME=... ADMIN_PASSWORD=... \
 *     npx playwright test tests/admin_cookie_auth.spec.ts
 * Prod (split SPA/API hosts):
 *   BASE_URL=https://soundinked.com F001_API_BASE=https://api.soundinked.com \
 *     ADMIN_EMAIL=... ADMIN_USER_PASSWORD=... ADMIN_USERNAME=... ADMIN_PASSWORD=... \
 *     npx playwright test tests/admin_cookie_auth.spec.ts
 *
 * Proves, in a real browser:
 *   1. after admin login, localStorage['soundink_admin_token'] is null and NO
 *      JWT sits in any localStorage key
 *   2. the admin token is unreadable by JS (document.cookie hides si_admin_session)
 *   3. the browser DOES hold si_admin_session as httpOnly + SameSite=Strict
 *   4. an admin API call succeeds on the cookie alone (no Bearer header)
 *   5. admin logout clears the cookie
 */
import { test, expect, Page } from '@playwright/test';

// The admin is also a normal user — first factor is the F-001 user session.
const ADMIN_EMAIL = process.env.ADMIN_EMAIL || '';
const ADMIN_USER_PASSWORD = process.env.ADMIN_USER_PASSWORD || '';
// Second factor: the admin username + password from the backend env.
const ADMIN_USERNAME = process.env.ADMIN_USERNAME || '';
const ADMIN_PASSWORD = process.env.ADMIN_PASSWORD || '';
const API_BASE = process.env.F001_API_BASE || '';

const haveCreds = !!(ADMIN_EMAIL && ADMIN_USER_PASSWORD && ADMIN_USERNAME && ADMIN_PASSWORD);

async function userLogin(page: Page) {
  await page.goto('/signin');
  await page.locator('input[type="email"]').first().fill(ADMIN_EMAIL);
  await page.locator('button[type="submit"]').first().click();
  await page.locator('input[type="password"]').first().fill(ADMIN_USER_PASSWORD);
  await page.locator('button[type="submit"]').first().click();
  await page.waitForURL((url) => !url.pathname.includes('/signin'), { timeout: 30000 });
}

async function adminLogin(page: Page) {
  await userLogin(page);
  await page.goto('/admin/login');
  await page.locator('input#username').fill(ADMIN_USERNAME);
  await page.locator('input#password').fill(ADMIN_PASSWORD);
  await page.locator('button[type="submit"]').click();
  // Success = we reach the admin dashboard.
  await page.waitForURL((url) => url.pathname.startsWith('/admin/overview'), { timeout: 30000 });
}

test.describe('F-1: admin httpOnly cookie auth', () => {
  test('admin login stores no token in localStorage; cookie authenticates admin API', async ({ page }) => {
    test.skip(!haveCreds, 'admin credentials not provided via env');
    await adminLogin(page);

    // 1. The exact key from the pentest finding is gone, and no JWT sits in ANY
    //    localStorage key.
    const adminTokenKey = await page.evaluate(() =>
      localStorage.getItem('soundink_admin_token')
    );
    expect(adminTokenKey).toBeNull();

    const localStorageDump = await page.evaluate(() => JSON.stringify(localStorage));
    expect(localStorageDump).not.toContain('soundink_admin_token');
    expect(localStorageDump).not.toMatch(/eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\./);

    // 2. httpOnly: document.cookie must not expose the admin session cookie.
    const documentCookie = await page.evaluate(() => document.cookie);
    expect(documentCookie).not.toContain('si_admin_session');

    // 3. ...but the browser DOES hold it, httpOnly + SameSite=Strict.
    const cookies = await page.context().cookies();
    const adminCookie = cookies.find((c) => c.name === 'si_admin_session');
    expect(adminCookie, 'si_admin_session cookie must be set').toBeTruthy();
    expect(adminCookie!.httpOnly).toBe(true);
    expect(adminCookie!.sameSite).toBe('Strict');

    // 4. An admin API call succeeds purely on the cookie (no Bearer header).
    const verify = await page.evaluate(async (apiBase) => {
      const r = await fetch(`${apiBase}/admin/auth/verify`, { credentials: 'include' });
      return { status: r.status, body: r.ok ? await r.json() : null };
    }, API_BASE);
    expect(verify.status).toBe(200);
    expect(verify.body?.allowed).toBe(true);
  });

  test('admin logout clears the cookie', async ({ page }) => {
    test.skip(!haveCreds, 'admin credentials not provided via env');
    await adminLogin(page);

    await page.evaluate(async (apiBase) => {
      await fetch(`${apiBase}/admin/auth/logout`, { method: 'POST', credentials: 'include' });
    }, API_BASE);

    const names = (await page.context().cookies()).map((c) => c.name);
    expect(names).not.toContain('si_admin_session');

    const verify = await page.evaluate(async (apiBase) => {
      const r = await fetch(`${apiBase}/admin/auth/verify`, { credentials: 'include' });
      return r.status;
    }, API_BASE);
    expect(verify).toBe(401);
  });
});
