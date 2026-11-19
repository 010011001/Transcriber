import { test,expect,type Page } from '@playwright/test';
import { mkdtempSync,writeFileSync,rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
const profile='00000000-0000-4000-8000-000000000001';

async function app(page:Page,initialDocuments:any[]=[]){
  let docs:any[]=initialDocuments;let uploaded=0;
  await page.route('**/*',async route=>{
    const req=route.request(),path=new URL(req.url()).pathname;
    if(path==='/auth/me')return route.fulfill({json:{id:'synthetic',email:'synthetic@example.invalid',full_name:'Test Owner',subscription_tier:'pro',profile_completed:true,terms_accepted:true,access_summary:{chat_assistant:true,voice_agent:true,live_coach:true}}});
    if(path==='/api/assistant/profiles')return route.fulfill({json:{profiles:[{id:profile,name:'Portfolio',mode:'voice',is_active:true}]}});
    if(path===`/api/assistant/profiles/${profile}/documents`){
      if(req.method()==='POST'){
        const body=req.postDataBuffer()!.toString();uploaded=(body.match(/filename="/g)||[]).length;
        docs=Array.from({length:uploaded},(_,i)=>({id:`doc-${i}`,title:`Project ${i}`,filename:`project-${i}.txt`,status:'ready',revision:1,enabled:false}));
        return route.fulfill({status:202,json:{results:docs.map(d=>({...d,status:'queued'}))}});
      }
      return route.fulfill({json:{documents:docs}});
    }
    if(path==='/api/assistant/documents')return route.fulfill({json:{documents:docs}});
    if(path.startsWith(`/api/assistant/profiles/${profile}/documents/`)){
      if(path.endsWith('/enable')){
        const body=req.postDataJSON();for(const doc of docs)if(body.document_ids.includes(doc.id))doc.enabled=body.enabled;
        return route.fulfill({json:{updated:body.document_ids.length}});
      }
      const d=docs.find(d=>d.id===path.split('/').pop());
      if(req.method()==='PATCH')Object.assign(d,req.postDataJSON());
      if(req.method()==='PUT'){d.revision++;d.content='Replacement workflow: validate then confirm.';}
      return route.fulfill({json:{updated:true,status:'queued'}});
    }
    if(path.startsWith('/api/assistant/documents/')){
      const id=path.split('/').pop();const d=docs.find(d=>d.id===id);
      if(req.method()==='DELETE'){docs=docs.filter(d=>d.id!==id);return route.fulfill({json:{deleted:true}});}
      return route.fulfill({json:{...d,content:d.content||'Workflow: collect details, validate, submit and confirm.'}});
    }
    if(path==='/api/chat/usage')return route.fulfill({json:{limit:null,used:0,remaining:null,resets_at:'2026-12-01T00:00:00Z'}});
    if(path==='/api/chat/sessions')return route.fulfill({json:{session_id:'synthetic-session',greeting:'Hello from Portfolio',credits_per_conversation:1}});
    if(path.endsWith('/synthetic-session/turn'))return route.fulfill({json:{reply:'Project 0 uses React.',sources:[{id:'doc-0',title:'Project 0'}],credits_charged:1}});
    if(/^\/(api|auth|profile|dashboard-stats|usage-stats)(\/|$)/.test(path))return route.fulfill({json:{}});
    return route.continue();
  });
  return ()=>uploaded;
}

test('bulk TXT upload, explicit enabling, preview, replace and delete',async({page})=>{
  const count=await app(page);
  await page.goto('/chat-assistant?tab=knowledge');
  await page.getByLabel('Upload knowledge files',{exact:true}).setInputFiles(Array.from({length:17},(_,i)=>({name:`project-${i}.txt`,mimeType:'text/plain',buffer:Buffer.from(`Project ${i}: React workflow`)})));
  await expect(page.getByText('17 documents attached · 0 searchable')).toBeVisible();expect(count()).toBe(17);
  await page.getByRole('button',{name:'Enable all ready documents'}).click();
  await expect(page.getByText('17 documents attached · 17 searchable')).toBeVisible();
  await page.getByRole('button',{name:'Preview',exact:true}).first().click();
  await expect(page.getByRole('dialog')).toContainText('collect details');
  await page.getByRole('button',{name:'Close preview'}).click();
  await page.getByLabel('Replace Project 0',{exact:true}).setInputFiles({name:'replacement.txt',mimeType:'text/plain',buffer:Buffer.from('Replacement workflow')});
  await expect(page.getByText('project-0.txt · ready · revision 2')).toBeVisible();
  await page.getByRole('button',{name:'Preview',exact:true}).first().click();
  await expect(page.getByRole('dialog')).toContainText('Replacement workflow');
  await page.getByRole('button',{name:'Close preview'}).click();
  page.once('dialog',dialog=>dialog.accept());await page.getByRole('button',{name:'Delete',exact:true}).first().click();
  await expect(page.getByText('16 documents attached · 16 searchable')).toBeVisible();
});

test('folder selection and chat source references work on mobile',async({page})=>{
  await page.setViewportSize({width:390,height:844});await app(page);
  const folder=mkdtempSync(join(tmpdir(),'soundinked-library-'));
  writeFileSync(join(folder,'workflow.txt'),'Workflow: validate, submit, confirm.');
  try{
    await page.goto('/chat-assistant?tab=knowledge');
    await page.getByLabel('Upload knowledge folder',{exact:true}).setInputFiles(folder);
    await expect(page.getByText('1 documents attached · 0 searchable')).toBeVisible();
    await page.getByRole('button',{name:'Playground',exact:true}).click();
    await page.getByRole('button',{name:'Start chat',exact:true}).click();
    await page.getByPlaceholder('Type your message…').fill('Tell me about Project 0');
    await page.getByRole('button',{name:'Send',exact:true}).click();
    await expect(page.getByText('Reference sources: Project 0')).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  }finally{rmSync(folder,{recursive:true,force:true});}
});

test('old voice URL redirects to chat with no microphone controls',async({page})=>{
  await app(page);await page.goto('/voice-agent');
  await expect(page).toHaveURL(/\/chat-assistant$/);
  await expect(page.getByRole('heading',{name:'Chat Assistant',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:/start voice|talk|microphone/i})).toHaveCount(0);
});

test('website widget opens text chat even with a legacy both-mode response',async({page})=>{
  await page.route('**/widget-fixture',route=>route.fulfill({contentType:'text/html',body:'<html><body><script src="/widget.js" data-key="synthetic-widget" data-open="true"></script></body></html>'}));
  await page.route('**/api/widget/session',route=>route.fulfill({json:{token:'synthetic-signed-token',greeting:'Hello from widget',mode:'both',voice_available:true,theme:{}}}));
  await page.route('**/api/widget/chat',route=>route.fulfill({json:{reply:'Atlas uses React.',sources:[{id:'d1',title:'Atlas project'}]}}));
  await page.goto('/widget-fixture');
  await expect(page.getByText('Hello from widget')).toBeVisible();
  await expect(page.getByRole('button',{name:/speak|talk|microphone/i})).not.toBeVisible();
  await page.locator('.row textarea').fill('Tell me about Atlas');
  await page.locator('.send').click();
  await expect(page.getByText('Reference sources: Atlas project')).toBeVisible();
});

const libraryDocuments=()=>Array.from({length:17},(_,i)=>({
  id:`doc-${i}`,title:i===0?'A very long project title with a workflow and inventory dashboard for a growing business':`Project ${i}`,
  filename:`project-${i}.txt`,status:'ready',revision:1,enabled:true,tags:[],
}));

for(const viewport of [{width:1440,height:900},{width:390,height:844}]){
  test(`17 documents stay inside the app scroller at ${viewport.width}px`,async({page})=>{
    await page.setViewportSize(viewport);await app(page,libraryDocuments());
    await page.goto('/chat-assistant?tab=knowledge');
    await expect(page.getByText('17 documents attached · 17 searchable')).toBeVisible();
    const main=page.locator('main');
    const root=await page.evaluate(()=>({height:document.documentElement.scrollHeight,width:document.documentElement.scrollWidth,viewportHeight:innerHeight,viewportWidth:innerWidth}));
    // A hidden upload input used to escape the scroller and make a 4,000px
    // root document, despite only one viewport of visible app content.
    expect(root.height).toBeLessThanOrEqual(root.viewportHeight+1);
    expect(root.width).toBeLessThanOrEqual(root.viewportWidth+1);
    expect(await main.evaluate(e=>e.scrollHeight>e.clientHeight)).toBe(true);
    await main.evaluate(e=>{e.scrollTop=e.scrollHeight;});
    const gap=await page.locator('article').last().evaluate(e=>e.closest('main')!.getBoundingClientRect().bottom-e.getBoundingClientRect().bottom);
    expect(gap).toBeGreaterThanOrEqual(0);expect(gap).toBeLessThanOrEqual(48);
    expect(await page.evaluate(()=>document.documentElement.scrollTop)).toBe(0);
  });
}

test('document details remain editable and searchable by tag',async({page})=>{
  await app(page,libraryDocuments());await page.goto('/chat-assistant?tab=knowledge');
  const first=page.locator('article').first();
  await expect(first.getByLabel('Title for project-0.txt')).not.toBeVisible();
  await first.getByText('Edit document details',{exact:true}).click();
  await first.getByLabel('Title for project-0.txt').fill('Atlas inventory');
  await first.getByLabel('Tags for project-0.txt').focus();
  await expect(first.getByRole('heading',{name:'Atlas inventory'})).toBeVisible();
  await first.getByLabel('Tags for project-0.txt').fill('logistics, warehouse');
  await page.getByLabel('Search documents',{exact:true}).focus();
  await page.getByLabel('Search documents',{exact:true}).fill('warehouse');
  await expect(page.locator('article')).toHaveCount(1);
  await expect(page.getByRole('heading',{name:'Atlas inventory'})).toBeVisible();
  await page.getByLabel('Search documents',{exact:true}).fill('no-such-document');
  await expect(page.getByText('No documents match your search.')).toBeVisible();
  await page.getByRole('button',{name:'Clear search'}).click();
  await expect(page.locator('article')).toHaveCount(17);
  await page.reload();
  await expect(page.getByRole('heading',{name:'Atlas inventory'})).toBeVisible();
});

test('preview opens in the viewport with trapped focus and restores its trigger',async({page})=>{
  await app(page,libraryDocuments());
  await page.route('**/api/assistant/documents/doc-16',route=>route.fulfill({json:{title:'Project 16',content:'Workflow: collect, validate, submit, confirm.\n'.repeat(200)}}));
  await page.goto('/chat-assistant?tab=knowledge');
  const trigger=page.locator('article').last().getByRole('button',{name:'Preview',exact:true});
  await trigger.click();
  const preview=page.getByRole('dialog',{name:'Document preview'});
  await expect(preview).toBeInViewport();
  await expect(preview.getByRole('button',{name:'Close preview'})).toBeFocused();
  expect(await preview.locator('pre').evaluate(e=>e.scrollHeight>e.clientHeight)).toBe(true);
  await page.keyboard.press('Tab');
  expect(await page.evaluate(()=>!!document.activeElement?.closest('dialog'))).toBe(true);
  await page.keyboard.press('Escape');
  await expect(preview).toHaveCount(0);await expect(trigger).toBeFocused();
});
