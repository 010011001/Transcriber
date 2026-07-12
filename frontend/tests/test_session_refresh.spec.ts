import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';

// Test accounts are read from a local-only fixture file at runtime so that
// plaintext passwords never enter source control. See README in tests/secrets/
// for how to create the fixture.
const FIXTURE_PATH = path.resolve(
  __dirname,
  '..',        // frontend/
  '..',        // repo root
  'tests', 'secrets', 'refresh_test_accounts.json'
);

interface TestAccount {
  email: string;
  password: string;
}

function loadAccounts(): TestAccount[] {
  if (!fs.existsSync(FIXTURE_PATH)) {
    throw new Error(
      `[test_session_refresh] Missing fixture: ${FIXTURE_PATH}\n` +
      `Create it with:\n` +
      `  [\n` +
      `    { "email": "you@example.com", "password": "***" },\n` +
      `    { "email": "other@example.com", "password": "***" }\n` +
      `  ]\n` +
      `The file is gitignored (tests/secrets/).`
    );
  }
  const raw = fs.readFileSync(FIXTURE_PATH, 'utf-8');
  const parsed = JSON.parse(raw);
  if (!Array.isArray(parsed) || parsed.length === 0) {
    throw new Error(`[test_session_refresh] Fixture is empty or not an array: ${FIXTURE_PATH}`);
  }
  for (const a of parsed) {
    if (!a.email || !a.password) {
      throw new Error(`[test_session_refresh] Each fixture entry needs email and password: ${FIXTURE_PATH}`);
    }
  }
  return parsed as TestAccount[];
}

const accounts: TestAccount[] = loadAccounts();

test.describe('Session and Refresh Token Tests', () => {
  for (const account of accounts) {
    test(`Test session and refresh flow for ${account.email}`, async ({ page }) => {
      // 1. Listen for console logs
      const consoleLogs: string[] = [];
      page.on('console', msg => {
        consoleLogs.push(msg.text());
        console.log(`[Browser Console]: ${msg.text()}`);
      });

      // Go to login page (auth redesign: 2-step signin)
      await page.goto('/signin');

      // 2. Perform Login
      await page.getByTestId('signin-email').fill(account.email);
      await page.getByTestId('signin-continue').click();
      await page.getByTestId('signin-password').waitFor({ timeout: 10000 });
      await page.getByTestId('signin-password').fill(account.password);
      await page.getByTestId('signin-submit').click();

      // Wait for navigation after login (e.g., to /transcripts)
      await page.waitForURL('**/transcripts');

      // 3. Test 1: Verify token storage and console log
      const hasCorrectConsoleLog = consoleLogs.some(log => log.includes('tokens on login'));
      console.log('Found correct console log?', hasCorrectConsoleLog);
      // Extract refresh token
      const refreshToken = await page.evaluate(() => localStorage.getItem('soundink_refresh_token'));
      expect(refreshToken).toBeTruthy();

      // Trigger the refresh endpoint manually via fetch
      const result = await page.evaluate(async (rt) => {
        try {
          const res = await window.fetch('/auth/refresh', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ refresh_token: rt })
          });
          const data = await res.json();
          return { status: res.status, data };
        } catch (e) {
          return { error: e.toString() };
        }
      }, refreshToken);

      console.log('Refresh result:', result);
      expect(result.status).toBe(200);
      expect(result.data.access_token).toBeTruthy();
      expect(result.data.refresh_token).toBeTruthy();
      console.log('Refresh token flow is fully functional!');

      // Clean up by logging out
      await page.goto('/transcripts');
      await page.waitForURL('**/transcripts');
      await page.click('button[title="Sign out"]').catch(() => {});
      await page.waitForURL('**/');
      console.log(`Finished test for ${account.email}`);
    });
  }
});
