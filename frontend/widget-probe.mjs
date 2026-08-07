/** What does the widget actually see in this browser? */
import { chromium } from 'playwright';

const HOST = 'div[data-soundinked-widget]';
const browser = await chromium.launch();
const page = await browser.newPage();

const sessions = [];
page.on('response', async (r) => {
  if (r.url().includes('/api/widget/session')) {
    try { sessions.push(await r.json()); } catch { /* ignore */ }
  }
});

await page.goto('https://dental-clinic-homepage.lovable.app/', { waitUntil: 'domcontentloaded' });
await page.locator('.launcher').click();
await page.waitForTimeout(6000);

console.log('session payload   :', JSON.stringify(sessions[0] || {}, null, 0).slice(0, 200));
console.log(await page.evaluate((sel) => {
  const root = document.querySelector(sel).shadowRoot;
  const pick = root.querySelector('.pick');
  const ta = root.querySelector('textarea');
  const mic = root.querySelector('.mic');
  const shown = (el) => !!el && !!el.offsetParent;
  return [
    'mediaDevices      : ' + !!navigator.mediaDevices,
    'AudioWorklet      : ' + (typeof window.AudioWorklet !== 'undefined'),
    'isSecureContext   : ' + window.isSecureContext,
    'pick in DOM       : ' + !!pick + '   classes=' + (pick ? pick.className : '-'),
    'pick visible      : ' + shown(pick),
    'textarea visible  : ' + shown(ta),
    'mic classes       : ' + (mic ? mic.className : '-'),
  ].join('\n');
}, HOST));

await browser.close();
