// Frame capture + mux for the "Website assistant" guide.
//
// Run from the repo root:  node scripts/guide_website_assistant/render.mjs
// (render.py drives this; it owns narration, which needs the app's Orpheus.)
//
// WHY IT IS SHAPED LIKE THIS
//
// ffmpeg.wasm is browser-only — under Node its package entry resolves to a stub
// and the real ESM build dies on `Worker is not defined`. There is no system
// ffmpeg on this machine either. So the mux runs INSIDE the Playwright Chromium
// we already need for screenshots, served over a local HTTP origin (module
// imports and COOP/COEP need a real origin, not file://).
//
// Each scene is a still, so the video is built with ffmpeg's concat demuxer
// holding 7 images for their narration durations — rather than writing ~1,200
// duplicate PNGs and feeding them as an image sequence.

import { createServer } from 'http';
import { readFile, writeFile, mkdir, copyFile } from 'fs/promises';
import path from 'path';
import { fileURLToPath, pathToFileURL } from 'url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '..', '..');

// ESM resolves bare imports from THIS FILE's directory, and node_modules lives
// under frontend/ — so playwright is loaded by absolute path rather than name.
const pw = await import(
  pathToFileURL(path.join(REPO, 'frontend', 'node_modules', 'playwright', 'index.js')).href
);
const chromium = pw.chromium || pw.default.chromium;
const WORK = path.join(HERE, 'build');
const OUT = path.join(REPO, 'frontend', 'public', 'guides');
const NAME = 'website-assistant';

const timings = JSON.parse(await readFile(path.join(WORK, 'timings.json'), 'utf8'));

// ── 1. One screenshot per scene ──────────────────────────────────────────
const browser = await chromium.launch();
// 960x540: ffmpeg.wasm's single-threaded core runs out of heap encoding 720p
// x264, and a help video gains nothing from the extra pixels. The storyboard is
// authored at 1280x720 and scaled down, so the layout stays one source of truth.
const page = await browser.newPage({ viewport: { width: 960, height: 540 } });
await page.goto(pathToFileURL(path.join(HERE, 'storyboard.html')).href);
await page.addStyleTag({ content: 'body{transform:scale(.75);transform-origin:top left}' });

for (const { scene } of timings) {
  await page.evaluate((n) => window.showScene(n), scene);
  await page.waitForTimeout(150);          // let layout and fonts settle
  await page.screenshot({ path: path.join(WORK, `scene${scene}.png`) });
}
await copyFile(path.join(WORK, 'scene1.png'), path.join(WORK, 'poster.png'));
console.log(`  captured ${timings.length} scenes`);

// concat demuxer playlist. The final entry is repeated deliberately: the
// demuxer ignores the duration of the last file otherwise and clips it.
const list = timings
  .map(({ scene, seconds }) => `file 'scene${scene}.png'\nduration ${seconds}`)
  .join('\n') + `\nfile 'scene${timings[timings.length - 1].scene}.png'\n`;
await writeFile(path.join(WORK, 'list.txt'), list);

// ── 2. Serve the working dir so the page can fetch its inputs ────────────
const ffmpegDir = path.join(REPO, 'frontend', 'node_modules', '@ffmpeg');
const server = createServer(async (req, res) => {
  try {
    const url = decodeURIComponent(req.url.split('?')[0]);
    let file;
    if (url.startsWith('/ffmpeg/')) file = path.join(ffmpegDir, url.slice(8));
    else if (url === '/' ) file = null;
    else file = path.join(WORK, url.slice(1));

    const headers = {
      // ffmpeg.wasm wants a cross-origin-isolated context.
      'Cross-Origin-Opener-Policy': 'same-origin',
      'Cross-Origin-Embedder-Policy': 'require-corp',
      'Cross-Origin-Resource-Policy': 'cross-origin',
    };
    if (!file) {
      res.writeHead(200, { ...headers, 'Content-Type': 'text/html' });
      return res.end('<!doctype html><meta charset="utf-8"><title>render</title>');
    }
    const body = await readFile(file);
    const ext = path.extname(file);
    const types = {
      '.js': 'text/javascript', '.mjs': 'text/javascript', '.wasm': 'application/wasm',
      '.png': 'image/png', '.wav': 'audio/wav', '.txt': 'text/plain', '.json': 'application/json',
    };
    res.writeHead(200, { ...headers, 'Content-Type': types[ext] || 'application/octet-stream' });
    res.end(body);
  } catch {
    res.writeHead(404).end('not found');
  }
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const origin = `http://127.0.0.1:${server.address().port}`;

// ── 3. Mux inside the page ───────────────────────────────────────────────
const muxPage = await browser.newPage();
muxPage.on('console', (m) => {
  const t = m.text();
  if (/error|Error|failed/i.test(t)) console.log('   page:', t.slice(0, 200));
});
await muxPage.goto(origin + '/');

const sceneFiles = timings.map((t) => `scene${t.scene}.png`);
const b64 = await muxPage.evaluate(async ({ origin, sceneFiles, scenes }) => {
  const { FFmpeg } = await import(origin + '/ffmpeg/ffmpeg/dist/esm/index.js');
  const ffmpeg = new FFmpeg();
  await ffmpeg.load({
    coreURL: origin + '/ffmpeg/core/dist/esm/ffmpeg-core.js',
    wasmURL: origin + '/ffmpeg/core/dist/esm/ffmpeg-core.wasm',
  });

  const grab = async (name) =>
    new Uint8Array(await (await fetch(origin + '/' + name)).arrayBuffer());

  for (const f of sceneFiles) await ffmpeg.writeFile(f, await grab(f));
  await ffmpeg.writeFile('vo.wav', await grab('narration.wav'));

  // THREE LIGHT PASSES, not one heavy one. Encoding the concatenated slides and
  // the audio in a single exec runs the wasm heap out of bounds; each of these
  // steps individually stays well inside it.
  //
  // 1. Each slide becomes its own short silent clip.
  const clips = [];
  for (const { scene, seconds } of scenes) {
    const clip = `c${scene}.mp4`;
    await ffmpeg.exec([
      '-loop', '1', '-i', `scene${scene}.png`,
      '-t', String(seconds),
      '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'ultrafast',
      '-crf', '28', '-r', '15',
      clip,
    ]);
    clips.push(clip);
  }

  // 2. Stitch them with stream copy — no re-encode, so this is nearly free.
  await ffmpeg.writeFile(
    'clips.txt',
    new TextEncoder().encode(clips.map((c) => `file '${c}'`).join('\n') + '\n')
  );
  await ffmpeg.exec(['-f', 'concat', '-safe', '0', '-i', 'clips.txt', '-c', 'copy', 'silent.mp4']);

  // 3. Lay the narration over the top; video is copied, only audio is encoded.
  await ffmpeg.exec([
    '-i', 'silent.mp4', '-i', 'vo.wav',
    '-c:v', 'copy', '-c:a', 'aac', '-b:a', '96k',
    '-shortest', '-movflags', '+faststart',
    'out.mp4',
  ]);
  const data = await ffmpeg.readFile('out.mp4');

  // Poster as JPEG, matching the other guides.
  await ffmpeg.exec(['-i', 'scene1.png', '-q:v', '4', 'poster.jpg']);
  const poster = await ffmpeg.readFile('poster.jpg');

  const toB64 = (u8) => {
    let s = '';
    for (let i = 0; i < u8.length; i += 8192) {
      s += String.fromCharCode.apply(null, u8.subarray(i, i + 8192));
    }
    return btoa(s);
  };
  return { mp4: toB64(data), jpg: toB64(poster) };
}, { origin, sceneFiles, scenes: timings });

await browser.close();
server.close();

await mkdir(OUT, { recursive: true });
await writeFile(path.join(OUT, `${NAME}.mp4`), Buffer.from(b64.mp4, 'base64'));
await writeFile(path.join(OUT, `${NAME}.jpg`), Buffer.from(b64.jpg, 'base64'));
console.log(`  wrote ${NAME}.mp4 and ${NAME}.jpg`);
process.exit(0);
