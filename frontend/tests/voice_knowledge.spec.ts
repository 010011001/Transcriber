/** Offline browser regression: no customer records, credentials or paid calls.
 * BASE_URL=http://127.0.0.1:5179 npx playwright test tests/voice_knowledge.spec.ts
 */
import { test, expect, type Page, type Route } from '@playwright/test';

const voiceId = '00000000-0000-4000-8000-000000000001';
const interviewId = '00000000-0000-4000-8000-000000000002';
const profiles = [
  { id: interviewId, name: 'Interview profile', mode: 'interview', is_active: true },
  { id: voiceId, name: 'Portfolio assistant', mode: 'voice', is_active: true },
];
const extracted = {
  about_me: 'I am a frontend developer.', experience: 'Built web apps at Sample Co.',
  skills: 'React, Python', achievements: 'Reduced load time by 30%.', free_text: 'BSc Computing',
};
type Row = { id: string; profile_id: string; section: string; content: string; sort_order: number };

async function stubApp(page: Page, parse?: (route: Route) => Promise<void>, noVoice = false) {
  const rows: Row[] = [];
  const writes: Row[] = [];
  await page.route('**/*', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === '/auth/me') return route.fulfill({ json: {
      id: 'offline-test-user', email: 'synthetic@example.com', full_name: 'Sample Developer',
      subscription_tier: 'pro', sub_status: 'active', profile_completed: true, terms_accepted: true,
      access_summary: { live_coach: true, voice_agent: true },
    } });
    if (path === '/api/assistant/profiles') {
      return route.fulfill({ json: { profiles: noVoice ? profiles.slice(0, 1) : profiles } });
    }
    if (path.endsWith('/parse-cv')) {
      expect(path).toBe(`/api/assistant/profiles/${voiceId}/parse-cv`);
      expect(request.headers()['content-type']).toContain('multipart/form-data');
      if (parse) return parse(route);
      return route.fulfill({ json: { sections: extracted } });
    }
    const knowledge = path.match(/^\/api\/assistant\/profiles\/([^/]+)\/knowledge$/);
    if (knowledge) {
      if (request.method() === 'POST') {
        const row = { ...request.postDataJSON(), id: `section-${rows.length}`, profile_id: knowledge[1] };
        rows.push(row); writes.push(row);
        return route.fulfill({ json: row });
      }
      return route.fulfill({ json: { knowledge: rows.filter((r) => r.profile_id === knowledge[1]) } });
    }
    if (path.startsWith('/api/assistant/knowledge/') && request.method() === 'PUT') {
      const row = rows.find((r) => r.id === path.split('/').pop())!;
      Object.assign(row, request.postDataJSON());
      return route.fulfill({ json: row });
    }
    // Never let incidental authenticated API requests reach a live backend.
    if (/^\/(api|auth|profile|dashboard-stats|usage-stats|notifications)(\/|$)/.test(path)) {
      return route.fulfill({ json: {} });
    }
    return route.continue();
  });
  return { rows, writes };
}

const upload = (page: Page) => page.locator('input[type=file]').setInputFiles({
  name: 'sample-cv.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-synthetic-fixture'),
});

test('Voice/Chat link opens the right profile; CV and Projects save and reload', async ({ page }) => {
  const { rows, writes } = await stubApp(page);
  await page.goto('/voice-agent');
  await expect(page.getByRole('combobox')).toHaveValue(voiceId);
  // The knowledge editor is discoverable from the Chat tab too.
  await expect(page.getByRole('heading', { name: 'Chat Assistant', exact: true })).toBeVisible();
  await page.getByRole('button', { name: /Upload CV & add projects/ }).click();
  await expect(page.locator('input[value="Portfolio assistant"]')).toBeVisible();
  await upload(page);
  await expect(page.getByText('CV Preview — Choose what to apply')).toBeVisible();
  expect(writes).toHaveLength(0); // Preview alone must not change saved knowledge.
  await page.getByRole('button', { name: 'Apply Selected' }).click();
  await expect(page.getByText('CV Preview — Choose what to apply')).toHaveCount(0);
  expect(writes).toHaveLength(5);
  expect(writes.every((r) => r.profile_id === voiceId)).toBe(true);
  await page.getByRole('button', { name: 'Add projects for reference' }).click();
  await page.getByPlaceholder('Add projects…').fill('Atlas: built an inventory dashboard with React.');
  await page.getByRole('button', { name: 'Save', exact: true }).last().click();
  expect(rows.find((r) => r.section === 'projects')?.content).toContain('Atlas');
  await page.reload();
  await expect(page.getByText('Atlas: built an inventory dashboard with React.', { exact: true })).toBeVisible();
  await expect(page.getByText(extracted.experience, { exact: true })).toBeVisible();
});

test('a late CV response cannot be applied to a different profile', async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>((resolve) => { release = resolve; });
  let started!: () => void;
  const parsing = new Promise<void>((resolve) => { started = resolve; });
  const { writes } = await stubApp(page, async (route) => {
    started(); await pending; await route.fulfill({ json: { sections: extracted } });
  });
  await page.goto(`/assistant?mode=voice&profile=${voiceId}`);
  await expect(page.getByRole('button', { name: /Drop CV here/ })).toBeEnabled();
  await upload(page);
  await parsing;
  await page.getByRole('button', { name: 'Interview profile', exact: true }).click();
  const response = page.waitForResponse((r) => r.url().endsWith('/parse-cv'));
  release(); await response;
  await expect(page.getByRole('button', { name: /Drop CV here/ })).toBeEnabled();
  await expect(page.getByText('CV Preview — Choose what to apply')).toHaveCount(0);
  expect(writes).toHaveLength(0);
});

test('a first Voice/Chat profile can be created without falling into Interview', async ({ page }) => {
  await stubApp(page, undefined, true);
  await page.goto('/assistant?mode=voice');
  await expect(page.getByRole('button', { name: 'Create Chat Assistant Profile', exact: true })).toBeVisible();
  await expect(page.locator('input[value="Interview profile"]')).toHaveCount(0);
});
