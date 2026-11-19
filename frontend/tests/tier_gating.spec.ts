/** Real page gates with stubbed account data; production-account smoke is separate. */
import { test, expect, type Page } from '@playwright/test';
type Tier = 'free' | 'starter' | 'creator' | 'pro' | 'trial';
function profileFor(tier: Tier) {
  const paid=tier!=='free', business=tier==='pro'||tier==='trial', creator=business||tier==='creator';
  return {id:`test-${tier}`,email:`${tier}@example.invalid`,full_name:'Test User',subscription_tier:tier==='trial'?'free':tier,
    sub_status:'active',free_credits:20,sub_credits:500,addon_credits:0,trial_credits:tier==='trial'?50:0,
    trial_ends_at:tier==='trial'?'2099-01-01T00:00:00Z':null,coach_previews_used:0,ai_cards_used_today:0,
    profile_completed:true,terms_accepted:true,provider:'email',access_summary:{
      studio_ai_cards:paid,live_transcription:paid,live_coach:paid,credit_bundles:tier!=='free'&&tier!=='trial',
      api_access:creator,tts_translator:creator,chat_assistant:paid,voice_agent:business,
      website_assistant:business,business_actions:business,messenger:business}};
}
async function stubTier(page:Page,tier:Tier,remaining?:number){
  const limit=tier==='starter'?50:tier==='creator'?200:null;
  await page.route('**/*',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/auth/me')return route.fulfill({json:profileFor(tier)});
    if(path==='/api/chat/usage')return route.fulfill({json:{limit,used:remaining===0?limit:0,remaining:remaining??limit,resets_at:'2026-12-01T00:00:00Z'}});
    if(path==='/api/assistant/profiles')return route.fulfill({json:{profiles:[{id:'00000000-0000-4000-8000-000000000001',name:'Test assistant',mode:'voice',is_active:true}]}});
    if(/^\/(api|auth|profile|usage-stats|dashboard-stats)(\/|$)/.test(path))return route.fulfill({json:{connections:[],pages:[],widgets:[],encryption_ready:true}});
    return route.continue();
  });
}
for(const tier of ['free','starter','creator','pro','trial'] as Tier[]){
  test(`${tier}: private chat matches allowance and publishing access`,async({page})=>{
    await stubTier(page,tier);await page.goto('/chat-assistant');
    if(tier==='free'){
      await expect(page.getByRole('heading',{name:'Private Chat Assistant is available on Starter and above.'})).toBeVisible();
      await expect(page.getByRole('button',{name:'Start chat',exact:true})).toHaveCount(0);return;
    }
    await expect(page.getByRole('button',{name:'Start chat',exact:true})).toBeVisible();
    if(tier==='starter'||tier==='creator')await expect(page.getByRole('status')).toContainText(`0 of ${tier==='starter'?50:200}`);
    await page.getByRole('button',{name:'Settings',exact:true}).click();
    await expect(page.getByRole('button',{name:tier==='starter'||tier==='creator'?'Upgrade to Pro to publish website chat':'Publish on your website / manage integrations',exact:true})).toBeVisible();
  });
  test(`${tier}: TTS and business connectors have their own gates`,async({page})=>{
    await stubTier(page,tier);await page.goto('/tts-translator');
    if(tier==='free'||tier==='starter')await expect(page.getByText(/TTS Translator is available on the Creator plan and Pro/i)).toBeVisible();
    else await expect(page.getByRole('button',{name:/^Record$/})).toBeVisible();
    await page.goto('/connectors');
    if(['free','starter','creator'].includes(tier)){
      await expect(page.getByText('Messenger is available on Pro or during your free trial.')).toBeVisible();
      await expect(page.getByText('Business actions and bookings require Pro or an active free trial.')).toBeVisible();
    }else await expect(page.getByRole('link',{name:'Upgrade to Pro',exact:true})).toHaveCount(0);
    await page.goto('/developer');
    if(['free','starter','creator'].includes(tier))await expect(page.getByText('Publish website chat with your business knowledge on Pro or during an active trial. Private CV and project chat is included on Starter and above.')).toBeVisible();
  });
}
test('Starter cannot start a new private chat at the monthly cap',async({page})=>{
  await stubTier(page,'starter',0);await page.goto('/chat-assistant');
  await expect(page.getByRole('status')).toContainText('50 of 50');
  await expect(page.getByRole('button',{name:'Start chat',exact:true})).toBeDisabled();
});
test('pricing explains separate caps and shared credits on mobile',async({page})=>{
  await stubTier(page,'free');await page.setViewportSize({width:390,height:844});await page.goto('/pricing');
  await expect(page.getByRole('link',{name:/Personal.*10.*Starter/})).toBeVisible();
  await expect(page.getByText(/50 private chat conversations/)).toBeVisible();
  await expect(page.getByText(/200 private chat conversations/)).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});
