import { credential } from './privateCredentials';
/**
 * F-001 Phase 2 proof tests — these ARE the acceptance criteria.
 *
 * Run against the local api-served SPA (real backend, real Supabase):
 *   cd frontend && BASE_URL=http://localhost:8002 npx playwright test tests/f001_cookie_auth.spec.ts
 * Or against prod, where the SPA host and API host differ:
 *   BASE_URL=https://soundinked.com F001_API_BASE=https://api.soundinked.com npx playwright test tests/f001_cookie_auth.spec.ts
 *
 * Proves, in a real browser:
 *   1. after login, NO JWT in any localStorage key
 *   2. the token is unreadable by JS (document.cookie doesn't show it)
 *   3. an authenticated API call still succeeds (the cookie rode automatically)
 *   4. /ws/live connects via a single-use ticket
 *   5. the ticket is single-use (second redemption fails)
 */
import { test, expect, Page } from '@playwright/test';

const EMAIL = process.env.F001_EMAIL || 'idor_test_owner@example.com';
const PASSWORD = process.env.F001_PASSWORD || credential('SOUNDINK_TEST_OWNER_PASSWORD');
// Where the API lives relative to the page. '' = same origin (local stack);
// in prod the SPA is baked with VITE_API_URL=https://api.soundinked.com.
const API_BASE = process.env.F001_API_BASE || '';

async function login(page: Page) {
  // Auth redesign: 2-step signin (email → password screen)
  await page.goto('/signin');
  await page.locator('input[type="email"]').first().fill(EMAIL);
  await page.locator('button[type="submit"]').first().click();
  await page.locator('input[type="password"]').first().fill(PASSWORD);
  await page.locator('button[type="submit"]').first().click();
  // Login success = we navigate away from /signin
  await page.waitForURL((url) => !url.pathname.includes('/signin'), { timeout: 30000 });
}

test.describe('F-001: httpOnly cookie auth', () => {
  test('login stores no JWT anywhere JS can read, cookie authenticates API', async ({ page }) => {
    await login(page);

    // 1. No JWT in ANY localStorage key (not just the legacy names): JWTs are
    //    three dot-separated base64url segments starting with 'eyJ'.
    const localStorageDump = await page.evaluate(() => JSON.stringify(localStorage));
    expect(localStorageDump).not.toContain('soundink_token');
    expect(localStorageDump).not.toContain('soundink_refresh_token');
    expect(localStorageDump).not.toMatch(/eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\./);

    // 2. httpOnly: document.cookie must not expose the session cookies.
    const documentCookie = await page.evaluate(() => document.cookie);
    expect(documentCookie).not.toContain('si_access');
    expect(documentCookie).not.toContain('si_refresh');
    expect(documentCookie).not.toMatch(/eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\./);

    // ...but the browser DOES hold them (they rode the login response).
    const cookies = await page.context().cookies();
    const names = cookies.map((c) => c.name);
    expect(names).toContain('si_access');
    expect(names).toContain('si_refresh');
    const siAccess = cookies.find((c) => c.name === 'si_access')!;
    expect(siAccess.httpOnly).toBe(true);
    expect(siAccess.sameSite).toBe('Strict');

    // 3. Authenticated API call succeeds purely on the cookie.
    const meStatus = await page.evaluate(async (apiBase) => {
      const r = await fetch(`${apiBase}/auth/me`, { credentials: 'include' });
      return r.status;
    }, API_BASE);
    expect(meStatus).toBe(200);
  });

  test('WS connects via single-use ticket; replay is rejected', async ({ page }) => {
    await login(page);

    // 4. Mint a ticket (cookie-authed XHR), open /ws/live with it.
    const result = await page.evaluate(async (apiBase) => {
      const tr = await fetch(`${apiBase}/auth/ws-ticket`, { method: 'POST', credentials: 'include' });
      if (tr.status !== 200) return { minted: false as const, status: tr.status };
      const { ticket } = await tr.json();

      // Same host derivation as the app's WS hooks: the API host if set,
      // else the page's own host.
      const wsHost = apiBase ? new URL(apiBase).host : location.host;
      const wsUrl = (u: string) =>
        (location.protocol === 'https:' ? 'wss://' : 'ws://') + wsHost + u;

      const tryOpen = (t: string) =>
        new Promise<boolean>((resolve) => {
          const ws = new WebSocket(wsUrl(`/ws/live?ticket=${encodeURIComponent(t)}`));
          const to = setTimeout(() => { try { ws.close(); } catch {} resolve(false); }, 8000);
          ws.onopen = () => { clearTimeout(to); try { ws.close(); } catch {} resolve(true); };
          ws.onerror = () => { clearTimeout(to); resolve(false); };
        });

      const first = await tryOpen(ticket);   // fresh ticket → handshake succeeds
      const replay = await tryOpen(ticket);  // same ticket → must be rejected
      return { minted: true as const, first, replay };
    }, API_BASE);

    expect(result.minted).toBe(true);
    if (result.minted) {
      expect(result.first).toBe(true);   // 4. ticket authenticates the WS
      expect(result.replay).toBe(false); // 5. single-use: replay rejected
    }
  });

  test('logout expires the session cookies', async ({ page }) => {
    await login(page);
    // Trigger logout via the API the app uses (UI menus vary by viewport).
    await page.evaluate(async (apiBase) => {
      await fetch(`${apiBase}/auth/logout`, { method: 'POST', credentials: 'include' });
    }, API_BASE);
    const names = (await page.context().cookies()).map((c) => c.name);
    expect(names).not.toContain('si_access');
    expect(names).not.toContain('si_refresh');

    const meStatus = await page.evaluate(async (apiBase) => {
      const r = await fetch(`${apiBase}/auth/me`, { credentials: 'include' });
      return r.status;
    }, API_BASE);
    expect(meStatus).toBe(401);
  });
});
