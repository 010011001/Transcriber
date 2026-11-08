const { credential } = require('../private-credentials.cjs');
const { chromium } = require('@playwright/test');

async function login(page, email, password) {
  await page.goto('http://localhost:5173/login'); // Assuming frontend runs on localhost:5173
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', password);
  await page.click('button[type="submit"]');
  await page.waitForURL('**/dashboard');
  console.log(`Logged in as ${email}`);
}

async function transcribeAndGenerate(page, url) {
  console.log(`Transcribing URL: ${url}`);
  await page.goto('http://localhost:5173/dashboard');
  await page.fill('input[placeholder="Paste YouTube, Google Drive, or audio/video URL here..."]', url);
  await page.click('button:has-text("Transcribe")');
  
  // Wait for transcription to complete (wait for URL to change to /transcript)
  await page.waitForURL('**/transcript/*');
  console.log(`Transcription page loaded: ${page.url()}`);
  
  // Wait a bit for cards to appear
  await page.waitForTimeout(5000);
  
  // Let's find all cards
  const generateButtons = await page.$$('button:has-text("Generate")');
  console.log(`Found ${generateButtons.length} "Generate" buttons initially (might be hidden)`);
  
  // Expand all cards if they are not already expanded
  // We need to click the header of the cards. Let's look for the expand icons or card titles
  const cardHeaders = await page.$$('div.flex.items-center.justify-between.w-full');
  console.log(`Found ${cardHeaders.length} card headers. Expanding them...`);
  
  for (const header of cardHeaders) {
    await header.click();
    await page.waitForTimeout(1000); // Wait for expand animation
  }
  
  // Now click all Generate buttons
  const visibleGenerateButtons = await page.$$('button:has-text("Generate")');
  console.log(`Found ${visibleGenerateButtons.length} visible "Generate" buttons after expanding.`);
  
  for (let i = 0; i < visibleGenerateButtons.length; i++) {
    console.log(`Clicking Generate button ${i + 1}...`);
    await visibleGenerateButtons[i].click();
    await page.waitForTimeout(2000); // wait for generation to start
  }
  
  console.log('Waiting for generation to finish...');
  await page.waitForTimeout(15000); // Adjust this if needed
  
  // Check results
  const contents = await page.$$('.prose'); // Or however the content is rendered
  console.log(`Found ${contents.length} rendered contents.`);
}

async function runTest() {
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext();
  const page = await context.newPage();
  
  try {
    // User 1
    await login(page, credential('SOUNDINK_TEST_PRIMARY_EMAIL'), credential('SOUNDINK_TEST_PRIMARY_PASSWORD'));
    await transcribeAndGenerate(page, 'https://www.youtube.com/watch?v=M-NTwkM3VwM');
    
    // Logout
    await page.goto('http://localhost:5173/dashboard'); // Go back to dashboard to find logout
    // Assuming there's a logout button, or we can just clear context
    await context.clearCookies();
    console.log('Logged out User 1');
    
    // User 2
    const context2 = await browser.newContext();
    const page2 = await context2.newPage();
    await login(page2, credential('SOUNDINK_TEST_SECONDARY_EMAIL'), credential('SOUNDINK_TEST_SECONDARY_PASSWORD'));
    await transcribeAndGenerate(page2, 'https://www.youtube.com/watch?v=M-NTwkM3VwM');
    
  } catch (err) {
    console.error("Error during test:", err);
  } finally {
    await browser.close();
  }
}

runTest();
