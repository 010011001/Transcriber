/**
 * The widget as a visitor actually meets it, on the customer's real site.
 *
 * Everything before this drove the HTTP API directly, which cannot see what a
 * visitor does: the shadow-DOM markup, the chooser, whether the text box is
 * really hidden, whether a refused microphone leaves a dead panel.
 *
 * Run:  node widget.spec.mjs <mode> <screenshot-dir>
 *       mode = both | chat | voice
 */
import { chromium } from 'playwright';

const SITE = 'https://dental-clinic-homepage.lovable.app/';
const MODE = process.argv[2] || 'both';
const SHOTS = process.argv[3] || '.';

const results = [];
function check(name, pass, detail) {
  results.push({ name, pass });
  console.log('  ' + (pass ? 'PASS' : 'FAIL') + '  ' + name + (detail ? '  -- ' + detail : ''));
}

// Replies come from a reasoning model: 6-8s is normal, so be generous.
const REPLY_MS = 90000;

const HOST_SEL = 'div[data-soundinked-widget]';

function agentCount(page) {
  return page.evaluate((sel) => {
    const host = document.querySelector(sel);
    const root = host && host.shadowRoot;
    return root ? root.querySelectorAll('.m.a').length : 0;
  }, HOST_SEL);
}

async function lastReply(page, before) {
  await page.waitForFunction(
    ({ sel, n }) => {
      const host = document.querySelector(sel);
      const root = host && host.shadowRoot;
      return !!root && root.querySelectorAll('.m.a').length > n;
    },
    { sel: HOST_SEL, n: before },
    { timeout: REPLY_MS },
  );
  return page.evaluate((sel) => {
    const nodes = document.querySelector(sel).shadowRoot.querySelectorAll('.m.a');
    return nodes.length ? nodes[nodes.length - 1].textContent.trim() : '';
  }, HOST_SEL);
}

async function say(page, text) {
  const before = await agentCount(page);
  await page.locator('.panel textarea').fill(text);
  await page.locator('.panel .send').click();
  return lastReply(page, before);
}

const visible = (page, sel) => page.locator(sel).isVisible().catch(() => false);
const textOf = (page, sel) => page.locator(sel).textContent().catch(() => '');

(async () => {
  console.log('\n=== widget mode: ' + MODE + ' ===\n');
  const browser = await chromium.launch();
  // No microphone permission granted anywhere: for voice-only that IS the
  // case under test, and it must not leave a dead panel.
  const context = await browser.newContext({ permissions: [] });
  const page = await context.newPage();
  const consoleErrors = [];
  page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });

  // Capture what the server told the widget. Without this, a chooser that
  // never appears is indistinguishable from a chooser the widget was right
  // not to show — voice being at capacity is a legitimate reason to skip it.
  let session = null;
  page.on('response', async (r) => {
    if (r.url().includes('/api/widget/session')) {
      try { session = await r.json(); } catch { /* not json */ }
    }
  });

  await page.goto(SITE, { waitUntil: 'domcontentloaded', timeout: 60000 });

  await page.locator('.launcher').waitFor({ state: 'visible', timeout: 30000 });
  check('the launcher appears on the customer site', true);

  // Click, and click again if it did not take. The widget attaches its
  // listeners in the same tick it paints, so a click can land on a launcher
  // that is visible but not yet wired — which a real person would simply
  // repeat rather than give up on.
  let opened = false;
  for (let i = 0; i < 4 && !opened; i++) {
    await page.locator('.launcher').click({ force: i > 0 }).catch(() => {});
    opened = await page.locator('.panel').isVisible().catch(() => false);
    if (!opened) await page.waitForTimeout(1500);
  }
  check('the panel opens', opened, opened ? '' : 'after 4 attempts');
  if (!opened) { await browser.close(); process.exitCode = 1; return; }

  // ── branding ────────────────────────────────────────────────────────────
  const brandText = (await textOf(page, '.panel .brand')) || '';
  check('"Powered by SoundInked" is shown',
    /powered by\s*soundinked/i.test(brandText), JSON.stringify(brandText.trim()));
  const href = await page.locator('.panel .brand a').getAttribute('href').catch(() => null);
  check('the branding links to soundinked.com', href === 'https://soundinked.com', String(href));

  // ── the shape the owner asked for ───────────────────────────────────────
  // The widget only knows its mode after POST /session returns, so the panel
  // opens BEFORE the chooser can exist. Wait for whichever this mode produces.
  //
  // Playwright's own visibility check, NOT offsetParent: the widget host is
  // position:fixed, and offsetParent is null for fixed elements whether or not
  // they are on screen — a hand-rolled check on it called a visible chooser
  // hidden and reported a failure on a widget that was fine.
  await page.waitForFunction(() => true, null, { timeout: 1000 }).catch(() => {});
  for (let i = 0; i < 60 && !session; i++) await page.waitForTimeout(250);
  console.log('  [session] mode=' + (session && session.mode) +
              ' voice_available=' + (session && session.voice_available));

  // A chooser is only right when voice could actually start. If the server
  // says voice is unavailable, "both" correctly collapses to typing, and
  // asserting a chooser would be asserting a bug.
  const caps = await page.evaluate((sel) => {
    const root = document.querySelector(sel).shadowRoot;
    const pick = root.querySelector('.pick');
    return {
      mediaDevices: !!navigator.mediaDevices,
      audioWorklet: typeof window.AudioWorklet !== 'undefined',
      pickClasses: pick ? pick.className : '(none)',
    };
  }, HOST_SEL);
  console.log('  [browser] mediaDevices=' + caps.mediaDevices +
              ' AudioWorklet=' + caps.audioWorklet +
              ' pick="' + caps.pickClasses + '"');

  const voiceOffered = !!(session && session.voice_available);
  const expectChooser = MODE === 'both' && voiceOffered;
  const settle = expectChooser ? '.panel .pick' : '.panel textarea';
  await page.locator(settle).waitFor({ state: 'visible', timeout: 30000 });

  const pickVisible = await visible(page, '.panel .pick');
  const micVisible = await visible(page, '.panel .mic');
  const inputVisible = await visible(page, '.panel textarea');

  if (MODE === 'both' && !voiceOffered) {
    check('voice unavailable, so it goes straight to typing', inputVisible && !pickVisible,
      'server said voice_available=false');
  }

  if (expectChooser) {
    check('the visitor is asked how to talk', pickVisible);
    check('the composer is hidden until they choose', !inputVisible);
    check('both ways are offered',
      (await visible(page, '.panel .pick-voice')) && (await visible(page, '.panel .pick-chat')));
    await page.locator('.panel .pick-chat').click();
    await page.locator('.panel textarea').waitFor({ state: 'visible', timeout: 15000 });
    check('choosing Type reveals the text box', true);
    check('choosing Type hides the microphone', !(await visible(page, '.panel .mic')));
    check('the chooser does not come back', !(await visible(page, '.panel .pick')));
  }

  if (MODE === 'chat') {
    check('no chooser in type-only mode', !pickVisible);
    check('the text box is ready', inputVisible);
    check('no microphone is offered', !micVisible);
  }

  if (MODE === 'voice') {
    check('no chooser in talk-only mode', !pickVisible);
    await page.waitForTimeout(8000);   // let the mic request be refused
    check('a refused microphone falls back to typing',
      await visible(page, '.panel textarea'));
    const note = (await textOf(page, '.panel .vstate')) || '';
    check('and says why', /microphone|voice/i.test(note), JSON.stringify(note.trim()));
  }

  // ── it actually answers ─────────────────────────────────────────────────
  const greeting = (await textOf(page, '.panel .msgs')) || '';
  check('a greeting is shown', greeting.trim().length > 10);

  const r1 = await say(page, 'What are your opening hours?');
  check('it answers a question', r1.length > 10, r1.slice(0, 80));

  const r2 = await say(page, 'I would like a cleaning tomorrow at 2pm. My name is E2E Test.');
  check('it handles a booking request', r2.length > 5, r2.slice(0, 80));

  // The exact turn that used to close the session mid-booking.
  const r3 = await say(page, 'none');
  check('"none" does not end the session',
    (await page.locator('.panel textarea').isEnabled().catch(() => false)) && r3.length > 0,
    r3.slice(0, 80));
  check('no "start a new chat" button appeared', !(await visible(page, '.panel .restart')));

  // The loop that started all this.
  const apologies = [r1, r2, r3].filter((r) => /didn.t catch that/i.test(r)).length;
  check('no "did not catch that" loop', apologies === 0, apologies + ' of 3');

  await page.screenshot({ path: SHOTS + '/widget-' + MODE + '.png' });

  const realErrors = consoleErrors.filter((e) => !/favicon|net::ERR_|third-party/i.test(e));
  check('no console errors from the widget', realErrors.length === 0,
    realErrors.slice(0, 2).join(' | '));

  await browser.close();

  const failed = results.filter((r) => !r.pass);
  console.log('\n  ' + (results.length - failed.length) + '/' + results.length + ' passed');
  if (failed.length) {
    console.log('  FAILED: ' + failed.map((f) => f.name).join('; '));
    process.exitCode = 1;
  }
})();
