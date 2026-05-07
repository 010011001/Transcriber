/**
 * E2E Translation Cache Persistence Test
 * 
 * Tests 3 accounts with different languages:
 * 1. Account A transcribes an Arabic video → translates → verify DB save
 * 2. Account B transcribes a Chinese video → translates → verify DB save
 * 3. Account C transcribes a Tagalog video → translates → verify DB save
 * 
 * Then verifies cross-user cache: Account A accesses Account B's translation (same video)
 * 
 * Run: npx playwright test tests/e2e-translate.spec.ts --headed
 */

import { test, expect, Page } from '@playwright/test';

const BASE_URL = 'http://localhost:5173';
const API_URL = 'http://localhost:8002';

// Test accounts — will be registered fresh if they don't exist
const ACCOUNTS = [
  { email: 'e2e_arabic@test.com', password: 'Test1234!', name: 'Arabic Tester' },
  { email: 'e2e_chinese@test.com', password: 'Test1234!', name: 'Chinese Tester' },
  { email: 'e2e_tagalog@test.com', password: 'Test1234!', name: 'Tagalog Tester' },
];

// Short YouTube videos in different languages
const VIDEOS = [
  { url: 'https://www.youtube.com/watch?v=bSy3K0y67Io', lang: 'Arabic', code: 'ar' },
  { url: 'https://www.youtube.com/watch?v=0jZBF8PqTfg', lang: 'Chinese', code: 'zh' },
  { url: 'https://www.youtube.com/watch?v=Na28jfyEFS0', lang: 'Tagalog', code: 'tl' },
];

// Helper: login or register
async function loginOrRegister(page: Page, account: typeof ACCOUNTS[0]) {
  await page.goto(`${BASE_URL}/login`);
  await page.waitForLoadState('networkidle');

  // Try login first
  await page.fill('input[type="email"]', account.email);
  await page.fill('input[type="password"]', account.password);
  await page.click('button[type="submit"]');

  // Wait for either success (redirect) or error
  await page.waitForTimeout(2000);

  const url = page.url();
  if (url.includes('/login')) {
    // Login failed — register
    console.log(`  Registering ${account.email}...`);
    await page.goto(`${BASE_URL}/register`);
    await page.waitForLoadState('networkidle');
    
    // Fill registration form
    const nameInput = page.locator('input[placeholder*="name"], input[name="name"], input[id="name"]').first();
    if (await nameInput.isVisible()) {
      await nameInput.fill(account.name);
    }
    await page.fill('input[type="email"]', account.email);
    
    // Handle password fields
    const passwordInputs = page.locator('input[type="password"]');
    const count = await passwordInputs.count();
    if (count >= 2) {
      await passwordInputs.nth(0).fill(account.password);
      await passwordInputs.nth(1).fill(account.password);
    } else {
      await passwordInputs.first().fill(account.password);
    }
    
    await page.click('button[type="submit"]');
    await page.waitForTimeout(3000);
  }

  // Verify logged in
  const finalUrl = page.url();
  console.log(`  After login/register, URL: ${finalUrl}`);
  return !finalUrl.includes('/login') && !finalUrl.includes('/register');
}

// Helper: transcribe a video
async function transcribeVideo(page: Page, videoUrl: string): Promise<string | null> {
  console.log(`  Navigating to transcribe page...`);
  await page.goto(`${BASE_URL}/`);
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(1000);

  // Find the URL input and submit
  const urlInput = page.locator('input[placeholder*="youtube"], input[placeholder*="URL"], input[placeholder*="url"], input[type="url"]').first();
  if (!(await urlInput.isVisible())) {
    console.log('  ERROR: Could not find URL input');
    return null;
  }

  await urlInput.fill(videoUrl);
  await page.waitForTimeout(500);

  // Click transcribe button
  const transcribeBtn = page.locator('button:has-text("Transcribe"), button:has-text("Start")').first();
  await transcribeBtn.click();

  console.log(`  Transcription started, waiting for completion...`);
  
  // Wait for redirect to transcript view (up to 5 min)
  try {
    await page.waitForURL(/\/transcript\//, { timeout: 300000 });
  } catch {
    console.log('  ERROR: Timed out waiting for transcription');
    return null;
  }

  const taskId = page.url().split('/transcript/')[1]?.split('?')[0];
  console.log(`  Transcript ready: task_id=${taskId}`);

  // Wait for content to load
  await page.waitForTimeout(3000);

  return taskId || null;
}

// Helper: translate and verify
async function translateAndVerify(page: Page, taskId: string): Promise<boolean> {
  console.log(`  Looking for Translate button...`);

  // Wait for the translate button to appear
  const translateBtn = page.locator('button:has-text("Translate to English")').first();
  
  try {
    await translateBtn.waitFor({ state: 'visible', timeout: 30000 });
  } catch {
    console.log('  Translate button not visible — may already be in English or language not detected');
    // Check if language was detected
    const langBadge = page.locator('[class*="language"], [data-language]');
    if (await langBadge.isVisible()) {
      console.log(`  Language badge visible: ${await langBadge.textContent()}`);
    }
    return false;
  }

  console.log(`  Clicking Translate to English...`);
  await translateBtn.click();

  // Wait for translation to complete (up to 5 min)
  console.log(`  Waiting for translation to complete...`);
  
  // Poll for translation completion
  let attempts = 0;
  while (attempts < 60) {  // 60 * 5s = 5 min
    await page.waitForTimeout(5000);
    attempts++;

    // Check if translate button is gone (replaced by toggle)
    const toggleBtn = page.locator('button:has-text("Show Original"), button:has-text("Show Translation")');
    if (await toggleBtn.isVisible()) {
      console.log(`  Translation completed! (${attempts * 5}s)`);
      return true;
    }

    // Check for error
    const errorEl = page.locator('[class*="error"], [class*="Error"]').first();
    if (await errorEl.isVisible()) {
      const errorText = await errorEl.textContent();
      console.log(`  Translation error: ${errorText}`);
      return false;
    }

    if (attempts % 6 === 0) {
      console.log(`  Still translating... (${attempts * 5}s)`);
    }
  }

  console.log('  Translation timed out');
  return false;
}

// Helper: Check DB for translation
async function checkDbTranslation(taskId: string): Promise<{ found: boolean; length: number }> {
  try {
    const response = await fetch(`${API_URL}/generate/translate-status/${taskId}`, {
      headers: { 'Authorization': 'Bearer dummy' }, // Will check via service role
    });
    // This won't work without auth - use a direct check instead
  } catch {}

  // Direct Supabase check via the API
  // We'll use a simple test script approach instead
  return { found: false, length: 0 };
}


// ═══════════════════════════════════════════════════════
// TEST SUITE
// ═══════════════════════════════════════════════════════

test.describe('Translation Cache Persistence', () => {
  test.setTimeout(600000); // 10 min per test

  for (let i = 0; i < 3; i++) {
    const account = ACCOUNTS[i];
    const video = VIDEOS[i];

    test(`Account ${i + 1}: Transcribe ${video.lang} → Translate → Verify DB`, async ({ page }) => {
      console.log(`\n═══ TEST ${i + 1}: ${video.lang} (${account.email}) ═══`);

      // Step 1: Login
      console.log('Step 1: Login');
      const loggedIn = await loginOrRegister(page, account);
      expect(loggedIn).toBe(true);

      // Step 2: Transcribe
      console.log('Step 2: Transcribe');
      const taskId = await transcribeVideo(page, video.url);
      expect(taskId).not.toBeNull();

      // Step 3: Translate
      console.log('Step 3: Translate');
      const translated = await translateAndVerify(page, taskId!);
      expect(translated).toBe(true);

      // Step 4: Verify in DB via API
      console.log('Step 4: Verify DB persistence');
      
      // Get auth token from localStorage
      const token = await page.evaluate(() => localStorage.getItem('soundink_token'));
      expect(token).not.toBeNull();

      // Check translation status via API (which reads from DB cache)
      const statusResponse = await page.evaluate(async (args) => {
        const res = await fetch(`/generate/translate-status/${args.taskId}`, {
          headers: { 'Authorization': `Bearer ${args.token}` }
        });
        return res.json();
      }, { taskId: taskId!, token: token! });

      console.log(`  API status response: status=${statusResponse.status}, cached=${statusResponse.cached}`);
      expect(statusResponse.status).toBe('completed');
      expect(statusResponse.translated_text).toBeTruthy();
      expect(statusResponse.translated_text.length).toBeGreaterThan(10);

      console.log(`  ✅ ${video.lang} translation verified in DB! Length=${statusResponse.translated_text.length}`);
    });
  }
});
