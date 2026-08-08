/**
 * A customer books by VOICE and types their email into the box.
 *
 * The point of the feature is that speech-to-text cannot be trusted with an
 * email address, so the only test that means anything is one where the address
 * really is spoken-word-adjacent: a real browser, a real microphone stream, the
 * real assistant, and a real booking at the end of it.
 *
 * The microphone is synthetic but the audio is not. getUserMedia is replaced
 * with a WebAudio stream this script feeds pre-synthesized speech into, so
 * AssemblyAI hears actual words. Everything downstream — the socket, the model,
 * the tools, Cal.com — is production.
 *
 * ADAPTIVE. The assistant does not reply the same way twice, so each turn is
 * read and answered with whichever line a person would say next.
 *
 * Running it (Playwright lives under frontend/, the speech is made on the box
 * that holds the TTS keys):
 *
 *   docker exec -e PYTHONPATH=/app transcriber_api python tests/e2e/make_customer_audio.py
 *   # copy /tmp/customer_audio.json back, then:
 *   cd frontend && node ../tests/e2e/voice-typed-details.mjs /path/to/customer_audio.json
 *
 * It books a REAL appointment. Cancel it afterwards.
 */
import { chromium } from '@playwright/test';
import { readFileSync, mkdirSync } from 'fs';
import { fileURLToPath } from 'url';

const SITE = 'https://dental-clinic-homepage.lovable.app/';
const HOST = 'div[data-soundinked-widget]';
const AUDIO = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const ART = fileURLToPath(new URL('./artifacts/', import.meta.url));
mkdirSync(ART, { recursive: true });

// The address the owner asked for. Typed, never spoken - that is the whole
// point. The phone is typed for the same reason.
const ME = { email: 'REDACTED_PRIVATE_CREDENTIAL', phone: '09171234567' };

const results = [];
const check = (name, ok, detail = '') => {
  results.push({ name, ok });
  console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`);
};
const transcript = [];

const browser = await chromium.launch({
  args: ['--use-fake-ui-for-media-stream', '--autoplay-policy=no-user-gesture-required'],
});
const ctx = await browser.newContext({ permissions: ['microphone'] });

// A microphone the test can speak through.
await ctx.addInitScript(() => {
  const AC = window.AudioContext || window.webkitAudioContext;
  const mic = new AC({ sampleRate: 48000 });
  const dest = mic.createMediaStreamDestination();
  navigator.mediaDevices.getUserMedia = async () => dest.stream;

  window.__say = async (b64) => {
    // The context is built before any click, so it starts suspended and would
    // silently play nothing.
    if (mic.state === 'suspended') await mic.resume();
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    return new Promise((resolve) => {
      mic.decodeAudioData(bytes.buffer, (buf) => {
        const src = mic.createBufferSource();
        src.buffer = buf;
        src.connect(dest);
        src.onended = () => resolve(buf.duration);
        src.start();
      }, () => resolve(0));
    });
  };
});

// widget.js sits behind a four-hour browser cache; force the deployed build.
await ctx.route('**/widget.js*', async (route) => {
  const url = new URL(route.request().url());
  url.searchParams.set('__e2e', Date.now().toString());
  const fresh = await route.fetch({ url: url.toString(),
    headers: { ...route.request().headers(), 'cache-control': 'no-cache' } });
  await route.fulfill({ response: fresh });
});

const page = await ctx.newPage();
page.on('console', (m) => {
  if (/SoundInked|mic|voice/i.test(m.text())) console.log('    [browser]', m.text());
});

await page.goto(SITE, { waitUntil: 'domcontentloaded', timeout: 60000 });
await page.locator('.launcher').click();
await page.locator('.panel').waitFor({ state: 'visible', timeout: 20000 });
await page.waitForFunction(
  (s) => !!document.querySelector(s).getAttribute('data-mode'), HOST, { timeout: 30000 });

const talk = page.locator('.panel .pick-voice');
if (await talk.isVisible().catch(() => false)) await talk.click();
else await page.locator('.panel .mic').click({ timeout: 15000 });

await page.waitForFunction(
  (s) => /listening/i.test(document.querySelector(s).shadowRoot
    .querySelector('.vstate').textContent), HOST, { timeout: 45000 });
console.log('  call is live\n');

const box = page.locator('.panel .details');
const agentLines = () => page.evaluate((s) => [...document.querySelector(s).shadowRoot
  .querySelectorAll('.m.a')].map((n) => n.textContent.trim()), HOST);

/** Wait until the assistant has stopped talking and the mic is open again. */
const waitForMyTurn = (ms = 120000) => page.waitForFunction(
  (s) => /listening/i.test(document.querySelector(s).shadowRoot
    .querySelector('.vstate').textContent), HOST, { timeout: ms });

/** Speak one line and wait for the reply it produces. */
async function speak(key) {
  const line = AUDIO[key];
  console.log(`  CUSTOMER: ${line.text}`);
  transcript.push(`CUSTOMER: ${line.text}`);
  const before = (await agentLines()).length;
  await page.evaluate((b64) => window.__say(b64), line.wav_b64);
  // AssemblyAI finalises on silence, so the pause after the words is part of
  // the utterance, not dead time.
  await page.waitForTimeout(2500);
  await page.waitForFunction(
    ({ s, n }) => document.querySelector(s).shadowRoot
      .querySelectorAll('.m.a').length > n, { s: HOST, n: before }, { timeout: 120000 });
  await waitForMyTurn().catch(() => {});
  const lines = await agentLines();
  const reply = lines[lines.length - 1];
  console.log(`  ROBIN   : ${reply.slice(0, 160)}`);
  transcript.push(`ROBIN: ${reply}`);
  return reply;
}

/** What a person would say next, given what was just asked. */
function answerFor(reply) {
  const r = reply.toLowerCase();
  if (/\b(booked|confirmed|reserved|all set)\b/.test(r) && !/shall|would you like|should i/.test(r))
    return null;
  if (/anything else/.test(r)) return 'no';
  if (/shall i|should i|would you like me to|go ahead|confirm|is that correct|right\?/.test(r))
    return 'yes';
  if (/note|concern|medication/.test(r)) return 'notes';
  if (/name/.test(r)) return 'name';
  if (/what (type|kind)|service|check.?up or|cleaning/.test(r)) return 'service';
  if (/time|day|when|slot|available/.test(r)) return 'when';
  return 'yes';
}

let boxAppeared = false;
let boxFields = null;
let askedFor = null;
let reply = await speak('opener');

for (let turn = 0; turn < 9; turn++) {
  // The assertion. When the assistant asks for contact details on a SPOKEN
  // call, the box has to be there — that is the entire feature.
  if (await box.isVisible().catch(() => false)) {
    boxAppeared = true;
    askedFor = reply;
    boxFields = {
      email: await box.locator('.d-email').isVisible(),
      phone: await box.locator('.d-phone').isVisible(),
    };
    console.log('\n  >>> the box appeared. Typing the address instead of saying it.\n');
    await page.screenshot({ path: ART + 'voice-box-open.png' });
    if (boxFields.email) await box.locator('.d-email').fill(ME.email);
    if (boxFields.phone) await box.locator('.d-phone').fill(ME.phone);
    transcript.push(`CUSTOMER (typed): ${ME.email} / ${ME.phone}`);
    const before = (await agentLines()).length;
    await box.locator('.d-send').click();
    await page.waitForFunction(
      ({ s, n }) => document.querySelector(s).shadowRoot
        .querySelectorAll('.m.a').length > n, { s: HOST, n: before }, { timeout: 120000 });
    await waitForMyTurn().catch(() => {});
    const lines = await agentLines();
    reply = lines[lines.length - 1];
    console.log(`  ROBIN   : ${reply.slice(0, 160)}`);
    transcript.push(`ROBIN: ${reply}`);
    continue;
  }
  const next = answerFor(reply);
  if (next === null) break;
  reply = await speak(next);
}

await page.screenshot({ path: ART + 'voice-typed-details.png' });

const userLines = await page.evaluate((s) => [...document.querySelector(s).shadowRoot
  .querySelectorAll('.m.u')].map((n) => n.textContent.trim()), HOST);

check('the box appeared when the assistant asked for contact details', boxAppeared,
  boxAppeared ? JSON.stringify(askedFor.slice(0, 110)) : 'never shown');
if (boxAppeared) {
  check('it offered the field that was asked for',
    !!(boxFields.email || boxFields.phone), JSON.stringify(boxFields));
  check('the typed address reached the conversation exactly as entered',
    userLines.some((l) => l.includes(ME.email)),
    JSON.stringify(userLines.filter((l) => /@/.test(l))));
}
const said = (re) => transcript.some((l) => l.startsWith('ROBIN') && re.test(l.toLowerCase()));
check('the assistant confirmed a booking', said(/\b(booked|confirmed|reserved|all set)\b/));

console.log('\n--- transcript ---');
transcript.forEach((l) => console.log('  ' + l));

await browser.close();
const bad = results.filter((r) => !r.ok);
console.log('\n' + '='.repeat(64));
console.log(`  ${results.length - bad.length}/${results.length} passed`);
if (bad.length) process.exitCode = 1;
