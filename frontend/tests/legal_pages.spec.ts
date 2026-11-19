import { test, expect } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  // Public policies must work without an account or live customer API access.
  await page.route('**/auth/me', route => route.fulfill({ status: 401, json: { detail: 'Not authenticated' } }));
  await page.route('**/auth/refresh', route => route.fulfill({ status: 401, json: { detail: 'Not authenticated' } }));
});

test('legal routes and legacy aliases remain public and link to current policies', async ({ page }) => {
  for (const [path, title] of [
    ['/terms', 'Terms of Service'], ['/legal/terms', 'Terms of Service'],
    ['/privacy', 'Privacy Policy'], ['/legal/privacy', 'Privacy Policy'],
    ['/cookies', 'Cookie Policy'], ['/legal/recording-consent', 'Recording Consent Guide'],
  ]) {
    await page.goto(path);
    await expect(page.getByRole('heading', { level: 1, name: title, exact: true })).toBeVisible();
    await expect(page.getByText(`Last updated: November ${/terms|privacy/.test(path) ? '19' : '15'}, 2026`, { exact: true })).toBeVisible();
    await expect(page.getByRole('link', { name: 'Read the privacy update' })).toHaveAttribute('href', '/privacy');
  }
  await page.getByRole('link', { name: 'Privacy Policy', exact: true }).first().click();
  await expect(page).toHaveURL(/\/(legal\/)?privacy$/);
});

test('privacy explains knowledge disclosure, deletion and actual provider processing', async ({ page }) => {
  await page.goto('/privacy');
  await expect(page.getByText(/New library imports are disabled by default/)).toBeVisible();
  await expect(page.getByText(/deleting an assistant removes its links, not/)).toBeVisible();
  await expect(page.getByText(/operator currently uses a personal ChatGPT subscription/)).toBeVisible();
  await expect(page.getByText(/original file binaries are not retained as library files/)).toBeVisible();
  await expect(page.getByText(/immediately after results are saved|Your data is not stored on the operator/)).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'OpenAI data controls', exact: true })).toHaveAttribute('href', 'https://help.openai.com/en/articles/7730893');
});

test('recording guide distinguishes text chat and does not promise that a notice establishes consent', async ({ page }) => {
  await page.goto('/legal/recording-consent');
  await expect(page.getByRole('heading', { name: 'Text chat and uploaded knowledge' })).toBeVisible();
  await expect(page.getByText(/checkbox records your acknowledgement, not each participant/)).toBeVisible();
  await expect(page.getByText(/eliminates legal risk|does not have a specific wiretapping statute|most require one-party/)).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Republic Act No. 4200, Supreme Court E-Library' })).toBeVisible();
});

test('policies remain readable without horizontal scrolling on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const path of ['/terms', '/privacy', '/cookies', '/legal/recording-consent']) {
    await page.goto(path);
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await expect(page.getByRole('link', { name: 'Read the privacy update' })).toHaveAttribute('href', '/privacy');
  }
});
