import { test, expect, BrowserContext, Page } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import * as dotenv from 'dotenv';

dotenv.config({ path: '.env.test' });

const USER1_EMAIL = process.env.USER1_EMAIL || '';
const USER1_PASSWORD = process.env.USER1_PASSWORD || '';
const USER2_EMAIL = process.env.USER2_EMAIL || '';
const USER2_PASSWORD = process.env.USER2_PASSWORD || '';
const USER1_URL = 'https://www.youtube.com/watch?v=jNQXAC9IVRw'; // 19s video
const USER2_URL = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'; // Rick Roll
const BASE_URL = process.env.BASE_URL || 'http://localhost:5173';

function ts(): string {
  return new Date().toISOString().substring(11, 19);
}

function logCheck(user: string, description: string, status: 'PASS' | 'FAIL', detail?: string) {
  const extra = detail ? ` | ${detail}` : '';
  console.log(`[${ts()}] [${user}] CHECK: ${description} → ${status}${extra}`);
}

async function login(page: Page, email: string, password: string, label: string): Promise<void> {
  if (!email || !password) {
    throw new Error(`${label}: credentials not set. Provide USER1_EMAIL, USER1_PASSWORD, USER2_EMAIL, USER2_PASSWORD env vars.`);
  }
  // Auth redesign: 2-step signin (email → password screen)
  await page.goto(`${BASE_URL}/signin`);
  await page.getByTestId('signin-email').waitFor({ timeout: 10000 });
  await page.getByTestId('signin-email').fill(email);
  await page.getByTestId('signin-continue').click();
  await page.getByTestId('signin-password').waitFor({ timeout: 10000 });
  await page.getByTestId('signin-password').fill(password);
  await page.getByTestId('signin-submit').click();

  // Wait for navigation OR error message
  const result = await Promise.race([
    page.waitForURL('**/transcripts', { timeout: 20000 }).then(() => 'navigated'),
    page.locator('.text-error').waitFor({ timeout: 20000 }).then(() => 'error'),
  ]);

  if (result === 'error') {
    const errText = await page.locator('.text-error').textContent();
    throw new Error(`${label}: Login failed — ${errText}`);
  }

  logCheck(label, `Logged in as ${email}`, 'PASS');
}

async function getTranscriptTitles(page: Page): Promise<string[]> {
  // Wait for the list to load
  await page.waitForTimeout(3000);
  const rows = page.locator('[class*="grid-cols-12"]');
  const count = await rows.count();
  const titles: string[] = [];
  for (let i = 0; i < count; i++) {
    const title = await rows.nth(i).locator('.truncate').first().textContent();
    if (title) titles.push(title.trim());
  }
  return titles;
}

test.describe('Multi-User Transcription Bugs', () => {

  test('Test 1 — Recent transcripts stay visible during processing', async ({ page }) => {
    await login(page, USER1_EMAIL, USER1_PASSWORD, 'USER1');

    // Record current transcripts
    const titlesBefore = await getTranscriptTitles(page);
    logCheck('USER1', `Found ${titlesBefore.length} recent transcripts before submit`, 'PASS', titlesBefore.slice(0, 3).join(', '));

    // Submit a URL for transcription
    await page.fill('input[type="url"]', USER1_URL);
    await page.click('button:has-text("Transcribe")');
    await page.waitForURL('**/processing/**', { timeout: 30000 });
    logCheck('USER1', 'Navigated to processing page', 'PASS');

    // Navigate back to transcripts while processing
    await page.goto(`${BASE_URL}/transcripts`);
    await page.waitForTimeout(5000);

    const titlesAfter = await getTranscriptTitles(page);
    logCheck('USER1', `Found ${titlesAfter.length} recent transcripts DURING processing`, titlesAfter.length > 0 ? 'PASS' : 'FAIL');

    if (titlesAfter.length === 0 && titlesBefore.length > 0) {
      logCheck('USER1', 'BUG CONFIRMED: Recent transcripts disappeared during processing', 'FAIL');
      await page.screenshot({ path: 'tests/screenshots/test1_transcripts_gone.png', fullPage: true });
    } else if (titlesAfter.length < titlesBefore.length) {
      logCheck('USER1', `Partial loss: had ${titlesBefore.length}, now ${titlesAfter.length}`, 'FAIL');
      await page.screenshot({ path: 'tests/screenshots/test1_partial_loss.png', fullPage: true });
    } else {
      logCheck('USER1', 'Recent transcripts intact during processing', 'PASS');
    }

    // Check that original titles are still there
    for (const title of titlesBefore.slice(0, 5)) {
      const found = titlesAfter.includes(title);
      logCheck('USER1', `Title "${title}" still present`, found ? 'PASS' : 'FAIL');
    }
  });

  test('Test 2 & 3 — User isolation and no logout during simultaneous transcription', async ({ browser }) => {
    // Completely separate browser contexts — no shared cookies/storage
    const ctx1: BrowserContext = await browser.newContext();
    const ctx2: BrowserContext = await browser.newContext();
    const page1: Page = await ctx1.newPage();
    const page2: Page = await ctx2.newPage();

    // Login both users
    await login(page1, USER1_EMAIL, USER1_PASSWORD, 'USER1');
    await login(page2, USER2_EMAIL, USER2_PASSWORD, 'USER2');

    // Record initial transcript lists
    const u1TitlesBefore = await getTranscriptTitles(page1);
    const u2TitlesBefore = await getTranscriptTitles(page2);
    logCheck('USER1', `Initial transcripts: ${u1TitlesBefore.length}`, 'PASS');
    logCheck('USER2', `Initial transcripts: ${u2TitlesBefore.length}`, 'PASS');

    // Track intercepted data
    const u1AuthStatuses: number[] = [];
    const u2AuthStatuses: number[] = [];
    const u1ActiveTaskIds: string[] = [];
    const u2ActiveTaskIds: string[] = [];
    const u1RecentCounts: number[] = [];
    const u2RecentCounts: number[] = [];
    let u1TaskId = '';
    let u2TaskId = '';

    // Setup response interception for User 1
    page1.on('response', async (res) => {
      const url = res.url();
      try {
        if (url.includes('/auth/me') || url.includes('/api/v1/auth/me')) {
          u1AuthStatuses.push(res.status());
          if (res.status() === 401 || res.status() === 404) {
            logCheck('USER1', `/auth/me returned ${res.status()}`, 'FAIL');
            await page1.screenshot({ path: 'tests/screenshots/user1_auth_fail.png' });
          }
        }
        if (url.includes('/dashboard-stats')) {
          const json = await res.json().catch(() => null);
          if (json?.active_tasks) {
            for (const t of json.active_tasks) {
              u1ActiveTaskIds.push(t.id);
              if (u2TaskId && t.id === u2TaskId) {
                logCheck('USER1', `CROSS-CONTAMINATION: User 2's task ${t.id} in User 1's dashboard-stats`, 'FAIL');
                await page1.screenshot({ path: 'tests/screenshots/user1_cross_contamination.png' });
              }
            }
          }
        }
        if (url.includes('/api/recent')) {
          const json = await res.json().catch(() => null);
          if (json?.transcriptions) {
            u1RecentCounts.push(json.transcriptions.length);
            if (json.transcriptions.length === 0 && u1TitlesBefore.length > 0) {
              logCheck('USER1', `/api/recent returned EMPTY during processing (had ${u1TitlesBefore.length} before)`, 'FAIL');
              await page1.screenshot({ path: 'tests/screenshots/user1_recent_empty.png' });
            }
          }
        }
      } catch (_) { /* ignore parse errors from consumed bodies */ }
    });

    // Setup response interception for User 2
    page2.on('response', async (res) => {
      const url = res.url();
      try {
        if (url.includes('/auth/me') || url.includes('/api/v1/auth/me')) {
          u2AuthStatuses.push(res.status());
          if (res.status() === 401 || res.status() === 404) {
            logCheck('USER2', `/auth/me returned ${res.status()}`, 'FAIL');
            await page2.screenshot({ path: 'tests/screenshots/user2_auth_fail.png' });
          }
        }
        if (url.includes('/dashboard-stats')) {
          const json = await res.json().catch(() => null);
          if (json?.active_tasks) {
            for (const t of json.active_tasks) {
              u2ActiveTaskIds.push(t.id);
              if (u1TaskId && t.id === u1TaskId) {
                logCheck('USER2', `CROSS-CONTAMINATION: User 1's task ${t.id} in User 2's dashboard-stats`, 'FAIL');
                await page2.screenshot({ path: 'tests/screenshots/user2_cross_contamination.png' });
              }
            }
          }
        }
        if (url.includes('/api/recent')) {
          const json = await res.json().catch(() => null);
          if (json?.transcriptions) {
            u2RecentCounts.push(json.transcriptions.length);
            if (json.transcriptions.length === 0 && u2TitlesBefore.length > 0) {
              logCheck('USER2', `/api/recent returned EMPTY during processing (had ${u2TitlesBefore.length} before)`, 'FAIL');
              await page2.screenshot({ path: 'tests/screenshots/user2_recent_empty.png' });
            }
          }
        }
      } catch (_) { /* ignore parse errors from consumed bodies */ }
    });

    // Submit URLs simultaneously
    async function submitUrl(page: Page, url: string, label: string): Promise<string> {
      await page.fill('input[type="url"]', url);
      await page.click('button:has-text("Transcribe")');
      await page.waitForURL('**/processing/**', { timeout: 30000 });
      const pageUrl = page.url();
      const taskId = pageUrl.split('/processing/')[1]?.split('?')[0] || '';
      logCheck(label, `Submitted URL, task_id=${taskId}`, 'PASS');
      return taskId;
    }

    const [tid1, tid2] = await Promise.all([
      submitUrl(page1, USER1_URL, 'USER1'),
      submitUrl(page2, USER2_URL, 'USER2'),
    ]);
    u1TaskId = tid1;
    u2TaskId = tid2;

    logCheck('USER1', `Task ID: ${u1TaskId}`, 'PASS');
    logCheck('USER2', `Task ID: ${u2TaskId}`, 'PASS');

    // Poll /auth/me for both users for 60 seconds while processing
    const pollEnd = Date.now() + 60000;
    let pollCount = 0;
    while (Date.now() < pollEnd) {
      pollCount++;

      const token1 = await page1.evaluate(() => localStorage.getItem('token'));
      const token2 = await page2.evaluate(() => localStorage.getItem('token'));

      if (!token1) {
        logCheck('USER1', `Token became null at poll #${pollCount}`, 'FAIL');
        await page1.screenshot({ path: `tests/screenshots/user1_token_null_${pollCount}.png` });
      }
      if (!token2) {
        logCheck('USER2', `Token became null at poll #${pollCount}`, 'FAIL');
        await page2.screenshot({ path: `tests/screenshots/user2_token_null_${pollCount}.png` });
      }

      console.log(`[${ts()}] Poll #${pollCount} — U1 token=${token1 ? 'OK' : 'NULL'}, U2 token=${token2 ? 'OK' : 'NULL'}`);

      await page1.waitForTimeout(5000);
    }

    // Final assertions
    console.log('\n=== FINAL SUMMARY ===');

    const u1AuthFails = u1AuthStatuses.filter(s => s === 401 || s === 404);
    const u2AuthFails = u2AuthStatuses.filter(s => s === 401 || s === 404);
    logCheck('USER1', `Auth /me calls: ${u1AuthStatuses.length} total, ${u1AuthFails.length} failures`, u1AuthFails.length === 0 ? 'PASS' : 'FAIL');
    logCheck('USER2', `Auth /me calls: ${u2AuthStatuses.length} total, ${u2AuthFails.length} failures`, u2AuthFails.length === 0 ? 'PASS' : 'FAIL');

    // Cross-contamination check
    const u1HasU2Tasks = u1ActiveTaskIds.includes(u2TaskId);
    const u2HasU1Tasks = u2ActiveTaskIds.includes(u1TaskId);
    logCheck('USER1', `Dashboard contained User 2's task`, u1HasU2Tasks ? 'FAIL' : 'PASS');
    logCheck('USER2', `Dashboard contained User 1's task`, u2HasU1Tasks ? 'FAIL' : 'PASS');

    // Recent transcripts emptied check
    const u1EverEmpty = u1RecentCounts.some(c => c === 0);
    const u2EverEmpty = u2RecentCounts.some(c => c === 0);
    logCheck('USER1', `Recent transcripts ever returned empty: ${u1EverEmpty}`, !u1EverEmpty ? 'PASS' : 'FAIL');
    logCheck('USER2', `Recent transcripts ever returned empty: ${u2EverEmpty}`, !u2EverEmpty ? 'PASS' : 'FAIL');

    logCheck('SUMMARY', `All /api/recent counts for U1: [${u1RecentCounts.join(', ')}]`, 'PASS');
    logCheck('SUMMARY', `All /api/recent counts for U2: [${u2RecentCounts.join(', ')}]`, 'PASS');

    await ctx1.close();
    await ctx2.close();
  });
});
