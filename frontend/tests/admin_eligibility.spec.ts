/** Offline checks: admin UI eligibility comes from the server, not an identity in JS. */
import { test, expect, Page } from '@playwright/test';

async function stubAccount(page: Page, eligible: boolean) {
  await page.route('**/*', route => {
    if (['fetch', 'xhr'].includes(route.request().resourceType())) {
      return route.fulfill({ status: 404, json: { detail: 'Offline test fixture' } });
    }
    return route.continue();
  });
  await page.route('**/auth/me', route => route.fulfill({ json: {
    id: 'synthetic-member', email: 'member@example.com', full_name: 'Test Member',
    profile_completed: true, terms_accepted: true, provider: 'email',
    subscription_tier: 'free', free_credits: 0, access_summary: {},
  } }));
  await page.route('**/admin/auth/eligibility', route => route.fulfill({ json: { allowed: eligible } }));
  await page.route('**/admin/auth/verify', route => route.fulfill({ status: 401, json: { detail: 'No session' } }));
  await page.route('**/api/notifications**', route => route.fulfill({ json: { notifications: [], unread_count: 0 } }));
}

test('ineligible account cannot reach the admin sign-in form', async ({ page }) => {
  await stubAccount(page, false);
  await page.goto('/admin/login');
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByLabel('Username')).toHaveCount(0);
});

test('eligible account reaches the form without an embedded operator email', async ({ page }) => {
  await stubAccount(page, true);
  await page.goto('/admin/login');
  await expect(page.getByLabel('Username')).toBeVisible();
  await expect(page.getByLabel('Password', { exact: true })).toBeVisible();
  await expect(page).toHaveURL(/\/admin\/login$/);
});
