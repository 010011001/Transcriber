const { credential } = require('../private-credentials.cjs');
const { chromium } = require('@playwright/test');

const BASE_URL = 'https://soundinked.com';
const USER1_EMAIL = credential('SOUNDINK_TEST_PRIMARY_EMAIL');
const USER1_PASS = credential('SOUNDINK_TEST_PRIMARY_PASSWORD');
const USER2_EMAIL = credential('SOUNDINK_TEST_SECONDARY_EMAIL');
const USER2_PASS = credential('SOUNDINK_TEST_SECONDARY_PASSWORD');
const YOUTUBE_URL = 'https://www.youtube.com/watch?v=M-NTwkM3VwM';

async function login(page, email, password) {
  console.log(`🔑 Logging in as ${email}...`);
  await page.goto(`${BASE_URL}/login`);
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', password);
  await page.click('button[type="submit"]');
  await page.waitForURL(/.*\/transcripts/, { timeout: 15000 });
  console.log(`✅ Logged in as ${email}`);
}

async function runTest() {
  const browser = await chromium.launch({ headless: true });

  try {
    // ═══════════════════════════════════════════════════
    // STEP 1: User 1 Setup
    // ═══════════════════════════════════════════════════
    console.log('\n--- STEP 1: User 1 generates AI card ---');
    const ctx1 = await browser.newContext();
    const page1 = await ctx1.newPage();
    await login(page1, USER1_EMAIL, USER1_PASS);

    await page1.goto(`${BASE_URL}/transcripts`);
    await page1.waitForSelector('input[placeholder="Paste YouTube or drive link..."]');
    await page1.fill('input[placeholder="Paste YouTube or drive link..."]', YOUTUBE_URL);
    await page1.click('button:has-text("Transcribe")');
    console.log('⏳ User 1 waiting for transcription...');
    await page1.waitForURL('**/transcript/*', { timeout: 180000 });
    const user1TranscriptUrl = page1.url();
    console.log(`✅ User 1 Transcript: ${user1TranscriptUrl}`);
    
    await page1.waitForTimeout(5000); // wait for detect-type
    
    // Expand summary and generate
    const headers1 = await page1.$$('button.w-full.flex.items-center.justify-between');
    if (headers1.length > 0) {
      await headers1[0].click();
      await page1.waitForTimeout(1000);
      const genBtn = await page1.$('button:has-text("Generate")');
      if (genBtn) {
        console.log('🚀 User 1 generating Summary card...');
        await genBtn.click();
        await page1.waitForTimeout(20000); // wait for generation
      } else {
         console.log('ℹ️ User 1 already has generated content');
      }
    }
    await ctx1.close();

    // ═══════════════════════════════════════════════════
    // STEP 2: User 2 Setup
    // ═══════════════════════════════════════════════════
    console.log('\n--- STEP 2: User 2 generates AI card ---');
    const ctx2 = await browser.newContext();
    const page2 = await ctx2.newPage();
    await login(page2, USER2_EMAIL, USER2_PASS);

    await page2.goto(`${BASE_URL}/transcripts`);
    await page2.waitForSelector('input[placeholder="Paste YouTube or drive link..."]');
    await page2.fill('input[placeholder="Paste YouTube or drive link..."]', YOUTUBE_URL);
    await page2.click('button:has-text("Transcribe")');
    console.log('⏳ User 2 waiting for transcription...');
    await page2.waitForURL('**/transcript/*', { timeout: 180000 });
    const user2TranscriptUrl = page2.url();
    console.log(`✅ User 2 Transcript: ${user2TranscriptUrl}`);
    
    await page2.waitForTimeout(5000);
    
    // Expand summary and generate
    const headers2 = await page2.$$('button.w-full.flex.items-center.justify-between');
    if (headers2.length > 0) {
      await headers2[0].click();
      await page2.waitForTimeout(1000);
      const genBtn = await page2.$('button:has-text("Generate")');
      if (genBtn) {
        console.log('🚀 User 2 generating Summary card...');
        await genBtn.click();
        await page2.waitForTimeout(10000); // Wait for global cache fetch
      } else {
        console.log('ℹ️ User 2 already has generated content');
      }
    }

    // Verify User 2 has content
    const contentBlocks2 = await page2.$$('div.text-\\[14px\\].text-on-surface.leading-relaxed');
    console.log(`📊 User 2 content blocks: ${contentBlocks2.length}`);
    await ctx2.close();

    // ═══════════════════════════════════════════════════
    // STEP 3: User 1 Deletes Transcript
    // ═══════════════════════════════════════════════════
    console.log('\n--- STEP 3: User 1 deletes their transcript ---');
    const ctx3 = await browser.newContext();
    const page3 = await ctx3.newPage();
    await login(page3, USER1_EMAIL, USER1_PASS);

    await page3.goto(`${BASE_URL}/transcripts`);
    await page3.waitForSelector('.group.relative');
    
    // Find the transcript card containing our URL or title
    console.log('🗑️ Deleting transcript...');
    // We'll click the first delete button we find (assuming we just created it)
    const deleteBtns = await page3.$$('button[title="Delete"]');
    if (deleteBtns.length > 0) {
       await deleteBtns[0].click();
       await page3.waitForTimeout(500);
       await page3.click('button:has-text("Delete")');
       await page3.waitForTimeout(3000);
       console.log('✅ User 1 transcript deleted');
    }
    await ctx3.close();

    // ═══════════════════════════════════════════════════
    // STEP 4: User 2 verifies their transcript + cards
    // ═══════════════════════════════════════════════════
    console.log('\n--- STEP 4: User 2 verifies persistence ---');
    const ctx4 = await browser.newContext();
    const page4 = await ctx4.newPage();
    await login(page4, USER2_EMAIL, USER2_PASS);

    await page4.goto(user2TranscriptUrl);
    console.log(`📄 Navigating to User 2 transcript: ${user2TranscriptUrl}`);
    await page4.waitForTimeout(8000); // wait for detect-type + restore-state
    
    // Check if transcript is accessible
    const title = await page4.title();
    console.log(`Title: ${title}`);
    if (title.includes('Not Found') || title.includes('Error')) {
       console.log('❌ User 2 transcript is GONE (404)');
    } else {
       console.log('✅ User 2 transcript is STILL ACCESSIBLE');
    }

    const finalContentBlocks = await page4.$$('div.text-\\[14px\\].text-on-surface.leading-relaxed');
    console.log(`📊 User 2 final AI content blocks: ${finalContentBlocks.length}`);
    
    if (finalContentBlocks.length > 0) {
       console.log('✅ User 2 AI Cards persisted perfectly after User 1 deleted theirs!');
    } else {
       console.log('❌ User 2 AI Cards are missing after User 1 deletion!');
    }
    await ctx4.close();

  } catch (err) {
    console.error('\n💥 ERROR:', err.message);
  } finally {
    await browser.close();
  }
}

runTest();
