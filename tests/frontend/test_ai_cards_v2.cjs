const { credential } = require('../private-credentials.cjs');
const { chromium } = require('@playwright/test');
const path = require('path');
const fs = require('fs');

const BASE_URL = 'https://soundinked.com';
const SCREENSHOT_DIR = path.join(__dirname, '..', 'screenshots_debug');

// Ensure screenshot directory exists
if (!fs.existsSync(SCREENSHOT_DIR)) {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
}

async function screenshot(page, name) {
  const filePath = path.join(SCREENSHOT_DIR, `${name}.png`);
  await page.screenshot({ path: filePath, fullPage: false });
  console.log(`  📸 Screenshot saved: ${filePath}`);
}

async function login(page, email, password) {
  console.log(`\n🔑 Logging in as ${email}...`);
  await page.goto(`${BASE_URL}/login`);
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', password);
  await page.click('button[type="submit"]');
  try {
    await page.waitForURL(/.*\/transcripts/, { timeout: 15000 });
    console.log(`✅ Logged in successfully`);
  } catch (e) {
    console.log(`❌ Login failed. Current URL: ${page.url()}`);
    await screenshot(page, 'login_failed');
    throw e;
  }
}

async function transcribeUrl(page, url) {
  console.log(`\n📝 Transcribing: ${url}`);
  await page.goto(`${BASE_URL}/transcripts`);
  await page.waitForSelector('input[placeholder="Paste YouTube or drive link..."]');
  await page.fill('input[placeholder="Paste YouTube or drive link..."]', url);
  await page.click('button:has-text("Transcribe")');

  try {
    console.log('  ⏳ Waiting for transcription (up to 3 min)...');
    await page.waitForURL('**/transcript/*', { timeout: 180000 });
    console.log(`  ✅ Transcript page: ${page.url()}`);
  } catch (e) {
    console.log(`  ❌ Transcription timed out. Current URL: ${page.url()}`);
    await screenshot(page, 'transcription_timeout');
    throw e;
  }

  // Wait for the page to fully load and detect-type to complete
  console.log('  ⏳ Waiting for AI cards to load (detect-type + restore-state)...');
  await page.waitForTimeout(10000);
}

async function testUserCards(page, userLabel, isFirstUser) {
  console.log(`\n===== ${userLabel}: Card State Check =====`);

  // Setup API interception
  const apiCalls = [];
  page.on('response', async (response) => {
    const url = response.url();
    if (url.includes('/generate/') || url.includes('/restore-state/')) {
      const status = response.status();
      let body = null;
      try {
        body = await response.json();
      } catch (e) {
        body = '(could not parse)';
      }
      apiCalls.push({ url, status, body });
    }
  });

  await screenshot(page, `${userLabel}_initial_page`);

  // Find card header buttons using the exact selector from the component
  const cardHeaders = await page.$$('button.w-full.flex.items-center.justify-between');
  console.log(`\n📋 Found ${cardHeaders.length} card headers`);

  if (cardHeaders.length === 0) {
    console.log('  ⚠️ No card headers found! Checking page content...');
    const bodyText = await page.textContent('body');
    console.log('  Page snippet:', bodyText?.substring(0, 500));
    await screenshot(page, `${userLabel}_no_cards`);
    return;
  }

  // Read card labels
  for (let i = 0; i < cardHeaders.length; i++) {
    const text = await cardHeaders[i].textContent();
    console.log(`  Card ${i + 1}: "${text?.trim()}"`);
  }

  // Check initial state BEFORE expanding — are any cards already expanded?
  const initialExpandedCards = await page.$$('button.w-full.flex.items-center.justify-between ~ div.p-4');
  console.log(`\n🔍 Initially expanded card bodies: ${initialExpandedCards.length}`);

  // Check for auto-populated content before any interaction
  const initialContent = await page.$$('div.text-\\[13px\\].text-on-surface.leading-relaxed');
  console.log(`🔍 Initially auto-populated content blocks: ${initialContent.length}`);

  if (!isFirstUser && initialContent.length > 0) {
    console.log(`  ❌ BUG: User 2 has ${initialContent.length} auto-populated content blocks on page load!`);
  }

  await screenshot(page, `${userLabel}_before_expand`);

  // Expand ALL cards
  console.log('\n📂 Expanding all cards...');
  for (let i = 0; i < cardHeaders.length; i++) {
    await cardHeaders[i].click();
    await page.waitForTimeout(800);
  }

  await screenshot(page, `${userLabel}_after_expand`);

  // After expanding, check content state
  // The MarkdownContent renders inside: div.text-[14px].text-on-surface.leading-relaxed > div.text-[13px]...
  // Actually from line 1157: <div className="text-[14px] text-on-surface leading-relaxed">
  const contentDivs = await page.$$('div.text-\\[14px\\].text-on-surface.leading-relaxed');
  const generateButtons = await page.$$('button:has-text("Generate")');
  const generatingSpinners = await page.$$('text=Generating...');

  console.log(`\n📊 After expanding all cards:`);
  console.log(`  - Content blocks (MarkdownContent): ${contentDivs.length}`);
  console.log(`  - Generate buttons: ${generateButtons.length}`);
  console.log(`  - Generating spinners: ${generatingSpinners.length}`);

  if (!isFirstUser) {
    if (contentDivs.length > 0) {
      console.log(`\n  ❌ BUG CONFIRMED: User 2 has ${contentDivs.length} AI card content auto-populated from global cache!`);
      console.log(`  This means restore-state is returning User 1's cached content to User 2.`);
    } else if (generateButtons.length === cardHeaders.length) {
      console.log(`\n  ✅ CORRECT: User 2 sees ${generateButtons.length} Generate buttons, no auto-populated content.`);
    } else {
      console.log(`\n  ⚠️ UNEXPECTED: Content=${contentDivs.length}, Generate=${generateButtons.length}, Cards=${cardHeaders.length}`);
    }
  }

  // If User 1, click all Generate buttons and wait for content
  if (isFirstUser && generateButtons.length > 0) {
    console.log(`\n🚀 Generating all ${generateButtons.length} cards for User 1...`);
    
    for (let i = 0; i < generateButtons.length; i++) {
      const btnText = await generateButtons[i].textContent();
      console.log(`  Clicking Generate ${i + 1}: "${btnText?.trim()}"`);
      try {
        await generateButtons[i].click();
        // Wait between clicks to let API calls settle
        await page.waitForTimeout(3000);
      } catch (e) {
        console.log(`  ⚠️ Failed to click: ${e.message}`);
      }
    }

    console.log('  ⏳ Waiting for all generations to complete (60s)...');
    await page.waitForTimeout(60000);

    await screenshot(page, `${userLabel}_after_generate`);

    const newContentDivs = await page.$$('div.text-\\[14px\\].text-on-surface.leading-relaxed');
    const remainingGenBtns = await page.$$('button:has-text("Generate")');
    const errorVersions = await page.$$('text=Error:');
    const limitVersions = await page.$$('text=⚠️');

    console.log(`\n📊 After generation:`);
    console.log(`  - Content blocks: ${newContentDivs.length}`);
    console.log(`  - Remaining Generate buttons: ${remainingGenBtns.length}`);
    console.log(`  - Error versions: ${errorVersions.length}`);
    console.log(`  - Limit warning versions: ${limitVersions.length}`);

    // Try to read any generated content snippets
    for (let i = 0; i < Math.min(newContentDivs.length, 4); i++) {
      const text = await newContentDivs[i].textContent();
      console.log(`  Content ${i + 1} snippet: "${text?.substring(0, 100)}..."`);
    }
  }

  // If User 2, click Generate and check the behavior
  if (!isFirstUser && generateButtons.length > 0) {
    console.log(`\n🚀 User 2: Clicking Generate on first card to test...`);
    await generateButtons[0].click();
    await page.waitForTimeout(30000);

    await screenshot(page, `${userLabel}_after_first_generate`);

    const u2Content = await page.$$('div.text-\\[14px\\].text-on-surface.leading-relaxed');
    console.log(`  Content blocks after first generate: ${u2Content.length}`);
    if (u2Content.length > 0) {
      const text = await u2Content[0].textContent();
      console.log(`  Content snippet: "${text?.substring(0, 150)}..."`);
    }
  }

  // Print all intercepted API calls
  console.log(`\n📡 API calls intercepted:`);
  for (const call of apiCalls) {
    console.log(`  ${call.status} ${call.url.replace(BASE_URL, '')}`);
    if (call.url.includes('restore-state') && typeof call.body === 'object') {
      const cardKeys = call.body.cards ? Object.keys(call.body.cards) : [];
      const cardsWithVersions = cardKeys.filter(k => 
        call.body.cards[k]?.versions?.length > 0
      );
      console.log(`    → Cards returned: ${cardKeys.length}, Cards with versions: ${cardsWithVersions.length}`);
      for (const k of cardsWithVersions) {
        console.log(`      - ${k}: ${call.body.cards[k].versions.length} versions, user_last_version=${call.body.cards[k].user_last_version}`);
      }
      if (call.body.translation) {
        console.log(`    → Translation available: ${call.body.translation.available}`);
      }
    }
    if (call.url.includes('/card/') && typeof call.body === 'object') {
      console.log(`    → Versions: ${call.body.versions?.length || 0}, new_version_generated: ${call.body.new_version_generated}`);
    }
  }
}

async function runTest() {
  const browser = await chromium.launch({ headless: true });
  const youtubeUrl = 'https://www.youtube.com/watch?v=M-NTwkM3VwM';

  try {
    // ═══════════════════════════════════════════════════
    // USER 1
    // ═══════════════════════════════════════════════════
    console.log('\n' + '═'.repeat(60));
    console.log('USER 1: private-test-account@example.com');
    console.log('═'.repeat(60));

    const ctx1 = await browser.newContext();
    const page1 = await ctx1.newPage();
    await login(page1, credential('SOUNDINK_TEST_PRIMARY_EMAIL'), credential('SOUNDINK_TEST_PRIMARY_PASSWORD'));
    await transcribeUrl(page1, youtubeUrl);
    await testUserCards(page1, 'user1', true);
    await ctx1.close();
    console.log('\n✅ User 1 session closed.');

    // ═══════════════════════════════════════════════════
    // USER 2
    // ═══════════════════════════════════════════════════
    console.log('\n' + '═'.repeat(60));
    console.log('USER 2: private-test-account@example.com');
    console.log('═'.repeat(60));

    const ctx2 = await browser.newContext();
    const page2 = await ctx2.newPage();
    await login(page2, credential('SOUNDINK_TEST_SECONDARY_EMAIL'), credential('SOUNDINK_TEST_SECONDARY_PASSWORD'));
    await transcribeUrl(page2, youtubeUrl);
    await testUserCards(page2, 'user2', false);
    await ctx2.close();
    console.log('\n✅ User 2 session closed.');

    console.log('\n' + '═'.repeat(60));
    console.log('TEST COMPLETE');
    console.log('═'.repeat(60));

  } catch (err) {
    console.error('\n💥 FATAL ERROR:', err.message);
    console.error(err.stack);
  } finally {
    await browser.close();
  }
}

runTest();
