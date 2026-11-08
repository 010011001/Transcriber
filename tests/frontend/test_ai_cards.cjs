const { credential } = require('../private-credentials.cjs');
const { chromium } = require('@playwright/test');

async function login(page, email, password) {
  console.log(`Navigating to login...`);
  await page.goto('https://soundinked.com/login'); 
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', password);
  await page.click('button[type="submit"]');
  try {
    await page.waitForURL(/.*\/transcripts/, { timeout: 15000 });
    console.log(`Logged in as ${email}`);
  } catch(e) {
    console.log(`Failed to login as ${email}. Current URL: ${page.url()}`);
    throw e;
  }
}

async function transcribeAndCheckCards(page, url, isFirstUser) {
  console.log(`Transcribing URL: ${url}`);
  await page.goto('https://soundinked.com/transcripts');
  
  await page.waitForSelector('input[placeholder="Paste YouTube or drive link..."]');
  await page.fill('input[placeholder="Paste YouTube or drive link..."]', url);
  await page.click('button:has-text("Transcribe")');
  
  try {
    console.log('Waiting for transcription to finish (up to 3 mins)...');
    await page.waitForURL('**/transcript/*', { timeout: 180000 });
    console.log(`Transcription page loaded: ${page.url()}`);
  } catch(e) {
    console.log(`Failed to reach transcription page. Current URL: ${page.url()}`);
    throw e;
  }
  
  await page.waitForTimeout(8000); // Give time for UI to settle
  
  // Look for card buttons by finding elements containing text of common cards (e.g. "Document summary", "Key clauses") or finding the expand button
  // Let's find all buttons that have the ChevronDown icon, or simply the buttons that toggle the cards
  const cardHeaders = await page.$$('button.w-full.flex.items-center.justify-between.p-4');
  console.log(`Found ${cardHeaders.length} card headers.`);
  
  // Before clicking any Generate, check if cards are already expanded and populated
  let autoPopulated = 0;
  
  // Expand them
  for (const header of cardHeaders) {
    try {
      await header.click();
      await page.waitForTimeout(500); 
    } catch(e) {}
  }
  
  // Wait to see what is rendered inside the expanded cards
  await page.waitForTimeout(2000);
  
  const generateButtons = await page.$$('button:has-text("Generate")');
  const proseContents = await page.$$('.prose');
  
  console.log(`Status: ${generateButtons.length} "Generate" buttons visible.`);
  console.log(`Status: ${proseContents.length} AI contents auto-populated.`);
  
  if (!isFirstUser) {
      if (proseContents.length > 0) {
          console.log(`❌ BUG FOUND: For User 2, ${proseContents.length} cards were auto-populated from cache without clicking Generate!`);
      } else {
          console.log(`✅ SUCCESS: For User 2, no cards were auto-populated.`);
      }
  }

  // If this is user 1, generate them so user 2 can see the bug
  if (isFirstUser) {
      console.log('Generating all cards for User 1...');
      for (const btn of generateButtons) {
          try {
              await btn.click();
              await page.waitForTimeout(1000);
          } catch(e) {}
      }
      console.log('Waiting for generation to finish...');
      await page.waitForTimeout(30000);
      const newProse = await page.$$('.prose');
      console.log(`User 1 now has ${newProse.length} generated contents.`);
  }
}

async function runTest() {
  const browser = await chromium.launch({ headless: true });
  try {
    // User 1
    const context1 = await browser.newContext();
    const page1 = await context1.newPage();
    console.log('--- STARTING USER 1 TEST ---');
    await login(page1, credential('SOUNDINK_TEST_PRIMARY_EMAIL'), credential('SOUNDINK_TEST_PRIMARY_PASSWORD'));
    await transcribeAndCheckCards(page1, 'https://www.youtube.com/watch?v=M-NTwkM3VwM', true);
    await context1.close();
    console.log('Logged out User 1');
    
    // User 2
    const context2 = await browser.newContext();
    const page2 = await context2.newPage();
    console.log('--- STARTING USER 2 TEST ---');
    await login(page2, credential('SOUNDINK_TEST_SECONDARY_EMAIL'), credential('SOUNDINK_TEST_SECONDARY_PASSWORD'));
    await transcribeAndCheckCards(page2, 'https://www.youtube.com/watch?v=M-NTwkM3VwM', false);
    await context2.close();
    
  } catch (err) {
    console.error("Error during test:", err);
  } finally {
    await browser.close();
  }
}

runTest();
