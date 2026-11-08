const { credential } = require('../private-credentials.cjs');
const { chromium } = require('@playwright/test');
const path = require('path');
const fs = require('fs');

const BASE_URL = 'https://soundinked.com';
const SCREENSHOT_DIR = path.join(__dirname, '..', 'screenshots_debug');

if (!fs.existsSync(SCREENSHOT_DIR)) {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
}

async function screenshot(page, name) {
  const filePath = path.join(SCREENSHOT_DIR, `${name}.png`);
  await page.screenshot({ path: filePath, fullPage: false });
  console.log(`  📸 ${name}.png`);
}

async function login(page, email, password) {
  console.log(`🔑 Logging in as ${email}...`);
  await page.goto(`${BASE_URL}/login`);
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', password);
  await page.click('button[type="submit"]');
  await page.waitForURL(/.*\/transcripts/, { timeout: 15000 });
  console.log(`✅ Logged in`);
}

async function runTest() {
  const browser = await chromium.launch({ headless: true });
  const youtubeUrl = 'https://www.youtube.com/watch?v=M-NTwkM3VwM';

  try {
    // ═══════════════════════════════════════════════════
    // STEP 1: Login, transcribe, generate all cards
    // ═══════════════════════════════════════════════════
    console.log('\n' + '═'.repeat(60));
    console.log('STEP 1: Generate cards');
    console.log('═'.repeat(60));

    const ctx1 = await browser.newContext();
    const page1 = await ctx1.newPage();

    // Intercept API calls
    const apiCalls1 = [];
    page1.on('response', async (response) => {
      const url = response.url();
      if (url.includes('/generate/card/') || url.includes('/card-preference/')) {
        const status = response.status();
        let body = null;
        try { body = await response.json(); } catch (e) {}
        apiCalls1.push({ url: url.replace(/https:\/\/api\.soundinked\.com/, ''), status, body });
      }
    });

    await login(page1, credential('SOUNDINK_TEST_PRIMARY_EMAIL'), credential('SOUNDINK_TEST_PRIMARY_PASSWORD'));

    // Navigate to transcripts, transcribe
    await page1.goto(`${BASE_URL}/transcripts`);
    await page1.waitForSelector('input[placeholder="Paste YouTube or drive link..."]');
    await page1.fill('input[placeholder="Paste YouTube or drive link..."]', youtubeUrl);
    await page1.click('button:has-text("Transcribe")');
    console.log('⏳ Waiting for transcription...');
    await page1.waitForURL('**/transcript/*', { timeout: 180000 });
    const transcriptUrl = page1.url();
    console.log(`✅ Transcript: ${transcriptUrl}`);

    await page1.waitForTimeout(10000); // Wait for detect-type + restore-state

    // Expand all cards
    const cardHeaders = await page1.$$('button.w-full.flex.items-center.justify-between');
    console.log(`📋 Found ${cardHeaders.length} cards`);

    for (const header of cardHeaders) {
      await header.click();
      await page1.waitForTimeout(500);
    }

    // Click all Generate buttons
    const genButtons = await page1.$$('button:has-text("Generate")');
    console.log(`🚀 Clicking ${genButtons.length} Generate buttons...`);
    for (const btn of genButtons) {
      await btn.click();
      await page1.waitForTimeout(3000);
    }

    console.log('⏳ Waiting 60s for generation...');
    await page1.waitForTimeout(60000);

    // Count generated content
    const contentAfterGen = await page1.$$('div.text-\\[14px\\].text-on-surface.leading-relaxed');
    console.log(`📊 Content blocks after generation: ${contentAfterGen.length}`);

    await screenshot(page1, 'step1_after_generate');

    // Print API calls to check if card-preference was saved
    console.log('\n📡 API calls:');
    for (const call of apiCalls1) {
      console.log(`  ${call.status} ${call.url}`);
    }

    // Close session (logout)
    await ctx1.close();
    console.log('🔒 Session closed (logged out)');

    // ═══════════════════════════════════════════════════
    // STEP 2: Login again, go to SAME transcript, check if cards persist
    // ═══════════════════════════════════════════════════
    console.log('\n' + '═'.repeat(60));
    console.log('STEP 2: Re-login and check persistence');
    console.log('═'.repeat(60));

    const ctx2 = await browser.newContext();
    const page2 = await ctx2.newPage();

    const apiCalls2 = [];
    page2.on('response', async (response) => {
      const url = response.url();
      if (url.includes('/restore-state/') || url.includes('/detect-type/')) {
        const status = response.status();
        let body = null;
        try { body = await response.json(); } catch (e) {}
        apiCalls2.push({ url: url.replace(/https:\/\/api\.soundinked\.com/, ''), status, body });
      }
    });

    await login(page2, credential('SOUNDINK_TEST_PRIMARY_EMAIL'), credential('SOUNDINK_TEST_PRIMARY_PASSWORD'));

    // Go directly to the same transcript
    console.log(`📄 Navigating to: ${transcriptUrl}`);
    await page2.goto(transcriptUrl);
    await page2.waitForTimeout(12000); // Wait for detect-type + restore-state

    await screenshot(page2, 'step2_after_relogin');

    // Check if cards are auto-populated
    const autoExpandedContent = await page2.$$('div.text-\\[14px\\].text-on-surface.leading-relaxed');
    const genButtonsAfterRelogin = await page2.$$('button:has-text("Generate")');
    const expandedCards = await page2.$$('button.w-full.flex.items-center.justify-between');

    console.log(`\n📊 After re-login:`);
    console.log(`  - Card headers: ${expandedCards.length}`);
    console.log(`  - Auto-populated content blocks: ${autoExpandedContent.length}`);
    console.log(`  - Generate buttons visible: ${genButtonsAfterRelogin.length}`);

    if (autoExpandedContent.length > 0) {
      console.log(`\n✅ SUCCESS: ${autoExpandedContent.length} cards persisted after re-login!`);
      for (let i = 0; i < autoExpandedContent.length; i++) {
        const text = await autoExpandedContent[i].textContent();
        console.log(`  Card ${i+1}: "${text?.substring(0, 80)}..."`);
      }
    } else {
      console.log(`\n❌ BUG STILL PRESENT: Cards did NOT persist after re-login.`);
      console.log(`  User sees ${genButtonsAfterRelogin.length} Generate buttons instead of cached content.`);
    }

    // Print restore-state API response
    console.log('\n📡 API calls:');
    for (const call of apiCalls2) {
      console.log(`  ${call.status} ${call.url}`);
      if (call.url.includes('restore-state') && call.body?.cards) {
        const cardKeys = Object.keys(call.body.cards);
        const withVersions = cardKeys.filter(k => call.body.cards[k]?.versions?.length > 0);
        console.log(`    → Cards returned: ${cardKeys.length}, with versions: ${withVersions.length}`);
        for (const k of withVersions) {
          console.log(`      ${k}: ${call.body.cards[k].versions.length} versions, user_last_version=${call.body.cards[k].user_last_version}`);
        }
      }
    }

    await ctx2.close();

    console.log('\n' + '═'.repeat(60));
    console.log('TEST COMPLETE');
    console.log('═'.repeat(60));

  } catch (err) {
    console.error('\n💥 ERROR:', err.message);
  } finally {
    await browser.close();
  }
}

runTest();
