import { chromium } from 'playwright';
const HOST = 'div[data-soundinked-widget]';
const browser = await chromium.launch();

for (const [label, opts] of [['default context', {}], ['permissions: []', { permissions: [] }]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  await page.goto('https://dental-clinic-homepage.lovable.app/', { waitUntil: 'domcontentloaded' });
  await page.locator('.launcher').click();
  await page.waitForTimeout(5000);
  const out = await page.evaluate((sel) => {
    const root = document.querySelector(sel).shadowRoot;
    const pick = root.querySelector('.pick');
    return {
      mediaDevices: !!navigator.mediaDevices,
      AudioWorklet: typeof window.AudioWorklet !== 'undefined',
      pickClasses: pick ? pick.className : '-',
    };
  }, HOST);
  console.log('  %-16s mediaDevices=%s AudioWorklet=%s pick="%s"',
    label, out.mediaDevices, out.AudioWorklet, out.pickClasses);
  await ctx.close();
}
await browser.close();
