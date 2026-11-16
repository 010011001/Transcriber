import { test, expect } from '@playwright/test';
import catalog from '../src/data/helpGuides.json' with { type: 'json' };

test.beforeEach(async ({ page }) => {
  await page.route('**/auth/me', route => route.fulfill({ status: 401, json: { detail: 'Not authenticated' } }));
  await page.route('**/auth/refresh', route => route.fulfill({ status: 401, json: { detail: 'Not authenticated' } }));
});

test('public help shows current guides with one paused player and no eager movie downloads', async ({ page }) => {
  const movies: string[] = [];
  page.on('request', request => { if (request.url().endsWith('.mp4')) movies.push(request.url()); });
  await page.goto('/help');
  await expect(page.getByRole('heading', { name: 'Help & guides', exact: true })).toBeVisible();
  await expect(page.locator('video')).toHaveCount(1);
  await expect(page.locator('video')).toHaveAttribute('preload', 'none');
  expect(await page.locator('video').evaluate((video: HTMLVideoElement) => video.paused)).toBe(true);
  expect(movies).toEqual([]);
  await expect(page.getByRole('group', { name: 'Video guide results' }).getByRole('button')).toHaveCount(catalog.guides.length);
  await expect(page.getByLabel('Choose a video guide').locator('option')).toHaveCount(catalog.guides.length);
  await expect(page.getByText(/talk only|let them choose.*chat box|your own voice sessions/)).toHaveCount(0);
});

test('guide categories, text search and an empty-results reset work', async ({ page }) => {
  await page.goto('/help');
  const results = page.getByRole('group', { name: 'Video guide results' });
  await page.getByRole('button', { name: 'Chat & knowledge', exact: true }).click();
  await expect(results.getByRole('button')).toHaveCount(3);
  await page.getByLabel('Search video guides').fill('scanned');
  await expect(results.getByRole('button')).toHaveCount(1);
  await expect(results).toContainText('Add project files and workflows');
  await page.getByLabel('Search video guides').fill('no-such-guide');
  await expect(page.getByText('No matching video guides.', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click();
  await expect(results.getByRole('button')).toHaveCount(catalog.guides.length);
});

test('deep links select the right walkthrough and keep written instructions available', async ({ page }) => {
  await page.goto('/help?guide=cv-projects#guides');
  await expect(page.getByRole('heading', { name: 'Upload your CV and add projects', exact: true }).first()).toBeVisible();
  await expect(page.locator('video source')).toHaveAttribute('src', /cv-projects-20261116\.mp4$/);
  await expect(page.getByRole('link', { name: 'Open assistant settings', exact: true })).toHaveAttribute('href', '/chat-assistant?tab=settings');
  await page.getByText('Read the full walkthrough', { exact: true }).click();
  await expect(page.getByText(/Uploading alone does not apply the preview/)).toBeVisible();
  const download = await page.request.get(catalog.guides.find(guide => guide.id === 'cv-projects')!.transcript);
  expect(download.ok()).toBe(true);
  expect(await download.text()).toContain('Apply Selected');
  await page.getByLabel('Choose a video guide').selectOption('studio-ai');
  await expect(page).toHaveURL(/guide=studio-ai/);
  await expect(page.locator('video source')).toHaveAttribute('src', /studio-ai-20261116\.mp4$/);
});

test('every shipped movie decodes and plays with working English captions', async ({ page }) => {
  test.setTimeout(120000);
  for (const guide of catalog.guides) {
    await page.goto(`/help?guide=${guide.id}#guides`);
    const video = page.locator('video');
    const result = await video.evaluate(async (element: HTMLVideoElement) => {
      element.muted = true;
      element.load();
      await element.play();
      await new Promise<void>((resolve, reject) => {
        const timeout = setTimeout(() => reject(new Error('Movie did not advance')), 10000);
        const update = () => { if (element.currentTime > 0.15) { clearTimeout(timeout); element.removeEventListener('timeupdate', update); resolve(); } };
        element.addEventListener('timeupdate', update); update();
      });
      element.pause();
      return { duration: element.duration, width: element.videoWidth, height: element.videoHeight, tracks: element.textTracks.length };
    });
    expect(result.width).toBe(1440); expect(result.height).toBe(900);
    expect(Math.abs(result.duration - guide.seconds)).toBeLessThan(1);
    expect(result.tracks).toBe(1);
    await expect.poll(() => video.evaluate((element: HTMLVideoElement) => element.textTracks[0]?.cues?.length || 0)).toBeGreaterThan(0);
    const captions = await page.request.get(guide.captions);
    expect(captions.ok()).toBe(true);
    expect(await captions.text()).toMatch(/^WEBVTT\n/);
    await expect(page.getByRole('alert')).toHaveCount(0);
  }
});

test('chapter buttons seek, playback speed changes, and selecting a new guide pauses it', async ({ page }) => {
  const guide = catalog.guides[0];
  await page.goto('/help');
  const video = page.locator('video');
  await video.evaluate(async (element: HTMLVideoElement) => { element.muted = true; await element.play(); element.pause(); });
  const chapter = guide.steps[3];
  await page.getByRole('button', { name: new RegExp(chapter.title) }).click();
  await expect.poll(() => video.evaluate((element: HTMLVideoElement) => element.currentTime)).toBeGreaterThanOrEqual(chapter.start - 0.2);
  await page.getByLabel('Playback speed').selectOption('1.5');
  expect(await video.evaluate((element: HTMLVideoElement) => element.playbackRate)).toBe(1.5);
  await page.getByRole('group', { name: 'Video guide results' }).getByRole('button', { name: /Publish a website chat assistant/ }).click();
  await expect(page).toHaveURL(/guide=website-assistant/);
  expect(await video.evaluate((element: HTMLVideoElement) => element.paused)).toBe(true);
});

test('video errors preserve the written fallback and offer retry', async ({ page }) => {
  await page.route('**/guides/*.mp4', route => route.fulfill({ status: 404, body: '' }));
  await page.goto('/help');
  await page.locator('video').evaluate((element: HTMLVideoElement) => element.load());
  await expect(page.getByRole('alert')).toContainText('The video could not load.');
  await page.getByText('Read the full walkthrough', { exact: true }).click();
  await expect(page.getByRole('heading', { name: '1. Choose your assistant', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Try video again', exact: true })).toBeVisible();
});

test('mobile layout and CV/knowledge quick answers remain usable', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/help#knowledge');
  await page.getByText('Where is the CV upload?', { exact: true }).click();
  await expect(page.getByText(/Select a PDF or DOCX up to 5 MB/)).toBeVisible();
  await page.getByText('How do I add lots of project or workflow files?', { exact: true }).click();
  await expect(page.getByText(/Each batch can contain 100 files and 20 MB total/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByRole('link', { name: 'Watch CV upload →', exact: true }).click();
  await expect(page).toHaveURL(/guide=cv-projects#guides$/);
  await expect(page.getByRole('heading', { name: 'Upload your CV and add projects', exact: true }).first()).toBeVisible();
});
