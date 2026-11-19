/** Explicit opt-in: real confirmed disposable accounts created by the API smoke. */
import {test,expect} from '@playwright/test';
import {readFileSync} from 'node:fs';

test.skip(!process.env.PLAN_SMOKE_STATE,'Requires disposable accounts; never use customer sessions.');
for(const label of ['free','trial','starter','creator','pro','lapsed']){
  test(`${label}: real account UI matches server permissions`,async({page,context})=>{
    const accounts=JSON.parse(readFileSync(process.env.PLAN_SMOKE_STATE!,'utf8'));
    const paid=!['free','lapsed'].includes(label),business=['trial','pro'].includes(label),creator=business||label==='creator';
    await context.addCookies([{name:'si_access',value:accounts[label].token,domain:'api.soundinked.com',path:'/',httpOnly:true,secure:true,sameSite:'Lax'}]);
    await page.goto('/chat-assistant');
    if(!paid)await expect(page.getByRole('heading',{name:'Private Chat Assistant is available on Starter and above.'})).toBeVisible();
    else{
      await expect(page.getByRole('heading',{name:'Chat Assistant',exact:true})).toBeVisible();
      await expect(page.getByRole('status')).toContainText(label==='starter'?'50 of 50':label==='creator'?'200 of 200':'no extra monthly conversation cap');
      if(['starter','creator'].includes(label))await expect(page.getByRole('button',{name:'Start chat',exact:true})).toBeDisabled();
      else await expect(page.getByRole('button',{name:'Start chat',exact:true})).toBeEnabled();
      await page.getByRole('button',{name:'Settings',exact:true}).click();
      await expect(page.getByRole('button',{name:'Upload CV & add projects / edit instructions'})).toBeVisible();
      await expect(page.getByRole('button',{name:business?'Publish on your website / manage integrations':'Upgrade to Pro to publish website chat',exact:true})).toBeVisible();
    }
    await page.goto('/tts-translator');
    if(creator)await expect(page.getByRole('button',{name:/^Record$/})).toBeVisible();
    else await expect(page.getByText(/TTS Translator is available on the Creator plan and Pro/i)).toBeVisible();
    await page.goto('/connectors');
    if(!business){
      await expect(page.getByText('Messenger is available on Pro or during your free trial.')).toBeVisible();
      await expect(page.getByText('Business actions and bookings require Pro or an active free trial.')).toBeVisible();
    }else await expect(page.getByRole('link',{name:'Upgrade to Pro',exact:true})).toHaveCount(0);
    await page.goto('/developer');
    if(!business)await expect(page.getByRole('button',{name:'Upgrade to Pro',exact:true})).toBeVisible();
    else await expect(page.getByText('Websites allowed to use it',{exact:true})).toBeVisible();
  });
}
