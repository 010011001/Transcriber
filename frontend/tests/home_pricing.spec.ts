import { test, expect } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.route('**/auth/me', route => route.fulfill({status:401,json:{detail:'Not authenticated'}}));
  await page.route('**/auth/refresh', route => route.fulfill({status:401,json:{detail:'Not authenticated'}}));
});

for (const width of [1440,390]) {
  test(`home package promises match pricing at ${width}px`,async({page})=>{
    await page.setViewportSize({width,height:900});await page.goto('/',{waitUntil:'domcontentloaded'});
    const section=page.getByRole('region',{name:'Choose the plan for the work you do',exact:true});
    await expect(section).toBeVisible();
    const starter=section.getByRole('group',{name:'Starter plan',exact:true});
    const creator=section.getByRole('group',{name:'Creator plan',exact:true});
    const pro=section.getByRole('group',{name:'Pro plan',exact:true});
    await expect(starter).toContainText('$10/mo');await expect(starter).toContainText('50 private chat conversations/month');
    await expect(creator).toContainText('$20/mo');await expect(creator).toContainText('200 private chat conversations/month');
    await expect(creator).toContainText('TTS Translator');await expect(creator).toContainText('Public API + webhooks');
    await expect(pro).toContainText('$30/mo');await expect(pro).toContainText('no extra monthly conversation cap');
    await expect(pro).toContainText('Website publishing, Messenger, bookings and business actions');
    await expect(pro).toContainText('Chat Assistant API');
    await expect(section).toContainText('Each successful new conversation uses 1 shared credit');
    await expect(section).toContainText('00:00 UTC');
    const summaries=await section.locator('p').filter({hasText:/shared credits\/month:/}).allTextContents();
    expect(summaries).toHaveLength(3);
    for(const summary of summaries)expect(summary).toMatch(/file hours OR .* live hours/);
    expect(await section.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    const link=section.getByRole('link',{name:'Compare all features and limits →'});
    await expect(link).toHaveAttribute('href','/pricing');await link.click();
    await expect(page).toHaveURL(/\/pricing$/);
    for(const summary of summaries)await expect(page.getByText(summary,{exact:true})).toBeVisible();
    await expect(page.getByText('50 private chat conversations/month using your CV and project knowledge; 1 credit each',{exact:false})).toBeVisible();
    await expect(page.getByText('200 private chat conversations/month using your CV and project knowledge; 1 credit each',{exact:false})).toBeVisible();
  });
}

test('home describes private text chat and current data controls',async({page})=>{
  await page.goto('/',{waitUntil:'domcontentloaded'});
  await expect(page.getByText('Private chat: Starter+ · Publishing: Pro',{exact:true})).toBeVisible();
  await expect(page.getByText('Starter: 5 previews/week · Creator & Pro',{exact:true})).toBeVisible();
  await expect(page.getByText(/talking AI agent|purged after export|listens, thinks & speaks back/)).toHaveCount(0);
  await page.getByRole('button',{name:'Chat Assistant',exact:true}).click();
  await expect(page.getByText('Your messages',{exact:true})).toBeVisible();
  await expect(page.getByText('Ask questions using your CV, projects and workflows',{exact:true})).toBeVisible();
});
