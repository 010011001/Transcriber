/**
 * Tier + URL cache E2E (frontend).
 * Run one tier at a time via E2E_TIER=free|basic|pro
 */
import { test, expect, Page } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const TIER = process.env.E2E_TIER || 'free';
const BASE_URL = process.env.BASE_URL || 'https://soundinked.com';
const API_URL = process.env.E2E_API_URL || 'https://api.soundinked.com';
const TEST_URL =
  process.env.E2E_TEST_URL || 'https://www.youtube.com/watch?v=jNQXAC9IVRw';

const accountPath = path.join(__dirname, 'e2e_accounts', `${TIER}.json`);

interface TierAccount {
  email: string;
  password: string;
  tier: string;
  total_credits: number;
}

interface RunLog {
  tier: string;
  email: string;
  testUrl: string;
  creditsStart: number;
  creditsAfterMiss: number | null;
  creditsAfterHit: number | null;
  missDurationSec: number | null;
  hitDurationSec: number | null;
  missFromCache: boolean | null;
  hitFromCache: boolean | null;
  missStatus: string;
  hitStatus: string;
  bugs: string[];
}

function loadAccount(): TierAccount {
  if (!fs.existsSync(accountPath)) {
    throw new Error(`Missing account file: ${accountPath}. Run e2e_prepare_tier_account.py ${TIER} first.`);
  }
  return JSON.parse(fs.readFileSync(accountPath, 'utf-8'));
}

function ts(): string {
  return new Date().toISOString().substring(11, 19);
}

function log(msg: string) {
  console.log(`[${ts()}] [${TIER}] ${msg}`);
}

async function parseCredits(page: Page): Promise<number> {
  const link = page.getByRole('link', { name: /credits/i }).first();
  await link.waitFor({ timeout: 15000 });
  const text = await link.innerText();
  const m = text.match(/([\d.]+)\s*credits/i);
  if (!m) throw new Error(`Could not parse credits from: ${text}`);
  return parseFloat(m[1]);
}

async function login(page: Page, acc: TierAccount): Promise<void> {
  // Auth redesign: 2-step signin (email → password screen)
  await page.goto(`${BASE_URL}/signin`);
  await page.getByTestId('signin-email').fill(acc.email);
  await page.getByTestId('signin-continue').click();
  await page.getByTestId('signin-password').waitFor({ timeout: 10000 });
  await page.getByTestId('signin-password').fill(acc.password);
  await page.getByTestId('signin-submit').click();
  await page.waitForURL('**/transcripts', { timeout: 30000 });
  log(`Logged in as ${acc.email}`);
}

async function submitUrlAndWait(
  page: Page,
  url: string,
  maxWaitMs: number
): Promise<{ durationSec: number; taskId: string | null; fromCache: boolean | null; status: string }> {
  await page.goto(`${BASE_URL}/transcripts`);
  const urlInput = page.locator('input[type="url"]');
  await urlInput.waitFor({ timeout: 10000 });
  await urlInput.fill(url);
  const start = Date.now();
  await page.click('button:has-text("Transcribe")');
  await page.waitForURL('**/processing/**', { timeout: 60000 });

  const taskIdMatch = page.url().match(/\/processing\/([^/]+)/);
  const taskId = taskIdMatch?.[1] && taskIdMatch[1] !== 'uploading' ? taskIdMatch[1] : null;

  // Wait for redirect to transcript view or failure UI
  try {
    await page.waitForURL('**/transcript/**', { timeout: maxWaitMs });
    const finalId = page.url().match(/\/transcript\/([^/]+)/)?.[1] ?? taskId;
    const durationSec = (Date.now() - start) / 1000;
    let fromCache: boolean | null = null;
    if (finalId) {
      const token = await page.evaluate(() => localStorage.getItem('soundink_token'));
      const statusRes = await page.request.get(`${API_URL}/status/${finalId}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (statusRes.ok()) {
        const body = await statusRes.json();
        fromCache = body.from_cache ?? null;
      }
    }
    return { durationSec, taskId: finalId ?? taskId, fromCache, status: 'completed' };
  } catch {
    const errVisible = await page.locator('text=Transcription Failed').isVisible().catch(() => false);
    return {
      durationSec: (Date.now() - start) / 1000,
      taskId,
      fromCache: null,
      status: errVisible ? 'failed_ui' : 'timeout',
    };
  }
}

test.describe('Tier cache E2E', () => {
  test(`Tier ${TIER} — cache miss then cache hit`, async ({ page }) => {
    test.setTimeout(900000);

    const acc = loadAccount();
    const runLog: RunLog = {
      tier: TIER,
      email: acc.email,
      testUrl: TEST_URL,
      creditsStart: 0,
      creditsAfterMiss: null,
      creditsAfterHit: null,
      missDurationSec: null,
      hitDurationSec: null,
      missFromCache: null,
      hitFromCache: null,
      missStatus: 'pending',
      hitStatus: 'pending',
      bugs: [],
    };

    await login(page, acc);
    runLog.creditsStart = await parseCredits(page);
    log(`Credits start: ${runLog.creditsStart}`);
    expect(runLog.creditsStart).toBeGreaterThanOrEqual(99);

    log('Test 1 — cache MISS (first transcription of URL)');
    const miss = await submitUrlAndWait(page, TEST_URL, 600000);
    runLog.missDurationSec = miss.durationSec;
    runLog.missFromCache = miss.fromCache;
    runLog.missStatus = miss.status;
    log(`Miss: status=${miss.status} duration=${miss.durationSec}s from_cache=${miss.fromCache}`);

    if (miss.status !== 'completed') {
      runLog.bugs.push(`Cache miss run did not complete: ${miss.status}`);
    }
    if (miss.fromCache === true) {
      runLog.bugs.push('First run reported from_cache=true (expected false on global first transcribe for this URL in test window)');
    }

    await page.goto(`${BASE_URL}/transcripts`);
    await page.waitForTimeout(2000);
    runLog.creditsAfterMiss = await parseCredits(page);
    log(`Credits after miss: ${runLog.creditsAfterMiss}`);

    const missDeduction = runLog.creditsStart - (runLog.creditsAfterMiss ?? runLog.creditsStart);
    if (miss.status === 'completed' && missDeduction <= 0) {
      runLog.bugs.push('No credits deducted after successful cache-miss transcription');
    }

    log('Test 2 — cache HIT (same URL)');
    const hit = await submitUrlAndWait(page, TEST_URL, 120000);
    runLog.hitDurationSec = hit.durationSec;
    runLog.hitFromCache = hit.fromCache;
    runLog.hitStatus = hit.status;
    log(`Hit: status=${hit.status} duration=${hit.durationSec}s from_cache=${hit.fromCache}`);

    if (hit.status !== 'completed') {
      runLog.bugs.push(`Cache hit run did not complete: ${hit.status}`);
    }
    if (hit.durationSec && miss.durationSec && hit.durationSec >= miss.durationSec * 0.5) {
      runLog.bugs.push(
        `Cache hit not significantly faster than miss (hit=${hit.durationSec}s vs miss=${miss.durationSec}s)`
      );
    }

    await page.goto(`${BASE_URL}/transcripts`);
    await page.waitForTimeout(2000);
    runLog.creditsAfterHit = await parseCredits(page);
    log(`Credits after hit: ${runLog.creditsAfterHit}`);

    const hitDeduction = (runLog.creditsAfterMiss ?? 0) - (runLog.creditsAfterHit ?? 0);
    if (hit.status === 'completed' && hitDeduction <= 0) {
      runLog.bugs.push('No credits deducted after cache-hit transcription (web UI should still bill on cache hit)');
    }

    const reportDir = path.join(__dirname, 'e2e_reports');
    fs.mkdirSync(reportDir, { recursive: true });
    const reportPath = path.join(reportDir, `${TIER}_${Date.now()}.json`);
    fs.writeFileSync(reportPath, JSON.stringify(runLog, null, 2));
    log(`Report written: ${reportPath}`);

    if (runLog.bugs.length > 0) {
      console.log('BUGS:', runLog.bugs.join('; '));
    }

    expect(runLog.missStatus).toBe('completed');
    expect(runLog.hitStatus).toBe('completed');
  });
});
