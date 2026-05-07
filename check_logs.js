const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext();
  
  // Set local storage to log in as test user if needed, or maybe just go there and see if we can login.
  const page = await context.newPage();
  
  // Capture console logs
  page.on('console', msg => {
    if (msg.text().includes('[LangDetect]')) {
      console.log('BROWSER CONSOLE:', msg.text());
    }
  });

  await page.goto('http://localhost:5173/login');
  
  // Try to login
  try {
    await page.fill('input[type="email"]', 'test@example.com'); // guess
    await page.fill('input[type="password"]', 'password');
    await page.click('button[type="submit"]');
    await page.waitForTimeout(2000);
  } catch (e) {
    console.log("Login failed or not needed", e);
  }

  await page.goto('http://localhost:5173/transcripts');
  await page.waitForTimeout(2000);
  
  // Click first transcript
  const transcriptLinks = await page.$$('a[href^="/transcripts/"]');
  if (transcriptLinks.length > 0) {
    await transcriptLinks[0].click();
    await page.waitForTimeout(5000); // wait for load and logs
  } else {
    console.log("No transcripts found");
  }

  await browser.close();
})();
