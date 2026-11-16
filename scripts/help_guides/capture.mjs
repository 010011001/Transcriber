// Record the real frontend against an isolated, synthetic workspace.
// Use --quick to check every interaction without the narration-length holds.
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
import path from 'node:path';
import {installFixture,PROFILE,TASK} from './fixture.mjs';
const ROOT=path.resolve(import.meta.dirname,'../..');
const playwright=await import(pathToFileURL(path.join(ROOT,'frontend/node_modules/playwright/index.js')));
const chromium=playwright.chromium||playwright.default.chromium;
const WORK=process.env.HELP_GUIDES_WORK||'/mnt/external/transcriber-help-guides-20261116';
const SERVER=process.env.HELP_GUIDES_ORIGIN||'http://127.0.0.1:5179';
// The browser address/snippet look like the shipped app, while fixture.mjs
// rewrites every static request to SERVER and intercepts every service call.
const ORIGIN='https://soundinked.com';
const quick=process.argv.includes('--quick');
const realtime=process.argv.includes('--realtime');
const only=process.argv.find(x=>x.startsWith('--only='))?.slice(7);
const guides=JSON.parse(await readFile(path.join(WORK,'narrated.json'),'utf8'));
await mkdir(WORK,{recursive:true});
const browser=await chromium.launch({args:['--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--autoplay-policy=no-user-gesture-required']});
const finished=[];
try{
for(const guide of guides.filter(g=>!only||g.id===only)){
 const context=await browser.newContext({viewport:{width:1440,height:900},permissions:['microphone','camera','clipboard-write'],...(quick?{}:{recordVideo:{dir:path.join(WORK,'recordings'),size:{width:1440,height:900}}})});
 await installFixture(context,guide,ORIGIN,SERVER);
 const page=await context.newPage();page.setDefaultTimeout(12000);
 let video;
 const go=async route=>{await page.goto(ORIGIN+route);await page.getByText('Alex Morgan',{exact:true}).first().waitFor();};
 const move=async locator=>{
  await locator.scrollIntoViewIfNeeded();const box=await locator.boundingBox();
  if(box)await page.evaluate(({x,y})=>{let cursor=document.querySelector('#guide-cursor');if(!cursor){cursor=document.createElement('div');cursor.id='guide-cursor';cursor.style.cssText='position:fixed;width:30px;height:30px;border:3px solid #6355f5;border-radius:50%;background:#7462ff22;box-shadow:0 0 0 7px #7462ff15;pointer-events:none;z-index:2147483646;transition:left .25s,top .25s';document.body.append(cursor);}cursor.style.left=x+'px';cursor.style.top=y+'px';},{x:box.x+box.width/2-15,y:box.y+box.height/2-15});
  await page.waitForTimeout(quick?40:350);
 };
 const click=async locator=>{await move(locator);await locator.click();};
 const fill=async(locator,value)=>{await move(locator);await locator.fill(value);};
 const ask=async question=>{
  await click(page.getByRole('button',{name:'Start chat',exact:true}));
  await fill(page.getByPlaceholder('Type your message…'),question);
  await click(page.getByRole('button',{name:'Send',exact:true}));
  await page.getByText(/Atlas is an inventory dashboard/).waitFor();
 };
 const scenes={
  'knowledge-library':[
   ()=>go('/chat-assistant?tab=knowledge'),
   async()=>{await move(page.getByLabel('Upload knowledge files',{exact:true}));await page.getByLabel('Upload knowledge files',{exact:true}).setInputFiles([{name:'Atlas project.txt',mimeType:'text/plain',buffer:Buffer.from('Atlas project: React and Python inventory dashboard.')},{name:'Launch workflow.md',mimeType:'text/markdown',buffer:Buffer.from('Workflow: validate inputs, test, deploy, confirm.')}]);await page.getByText('2 documents attached · 0 searchable').waitFor();},
   ()=>click(page.getByRole('button',{name:'Preview',exact:true}).first()),
   async()=>{await click(page.getByRole('button',{name:'Close preview'}));await click(page.getByRole('button',{name:'Enable all ready documents'}));await page.getByText('2 documents attached · 2 searchable').waitFor();},
   async()=>{await click(page.getByRole('button',{name:'Playground',exact:true}));await ask('What tools did I use for Atlas?');await page.getByText('Reference sources: Atlas project, Launch workflow').waitFor();},
  ],
  'cv-projects':[
   async()=>{await go('/chat-assistant?tab=settings');await click(page.getByRole('button',{name:'Upload CV & add projects / edit instructions'}));await page.getByRole('button',{name:/Drop CV here/}).waitFor();},
   async()=>{await move(page.getByRole('button',{name:/Drop CV here/}));await page.locator('input[type=file]').setInputFiles({name:'Alex Morgan CV.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF-example-upload')});await page.getByText('CV Preview — Choose what to apply').waitFor();},
   async()=>{await click(page.getByRole('button',{name:'Apply Selected'}));await page.getByText('Frontend developer building helpful software.',{exact:true}).first().waitFor();},
   async()=>{await click(page.getByRole('button',{name:'Add projects for reference'}));await fill(page.getByPlaceholder('Add projects…'),'Atlas: an inventory dashboard built with React and Python. Validates stock inputs and helps the team review daily inventory.');await click(page.getByRole('button',{name:'Save',exact:true}).last());},
   async()=>{await go('/chat-assistant');await ask('Tell me about my project experience.');},
  ],
  'website-assistant':[
   async()=>{await go('/developer');await click(page.getByRole('button',{name:'Create website assistant'}));},
   async()=>{await fill(page.getByPlaceholder('yourbusiness.com'),'https://portfolio.example');await click(page.getByRole('button',{name:'Add',exact:true}));await page.getByText('https://portfolio.example',{exact:true}).waitFor();},
   async()=>{await move(page.getByText('Save conversations',{exact:true}));await page.getByText('Save conversations',{exact:true}).scrollIntoViewIfNeeded();},
   async()=>{await click(page.getByRole('button',{name:'Copy snippet'}));await page.getByText('Paste this into your website',{exact:true}).scrollIntoViewIfNeeded();},
   async()=>{await page.goto(ORIGIN+'/guide-example-site');await page.getByText('Hi! I’m an AI assistant. Ask me about Atlas.').waitFor();await fill(page.locator('.row textarea'),'What tools does Atlas use?');await click(page.locator('.send'));await page.getByText('Atlas uses React for its dashboard and Python for its backend workflow.').waitFor();},
  ],
  'file-url':[
   ()=>go('/transcripts'),
   async()=>{await page.locator('input[type=file]').setInputFiles({name:'Launch planning.wav',mimeType:'audio/wav',buffer:Buffer.alloc(128)});await page.waitForURL('**/transcript/'+TASK);},
   async()=>{await move(page.getByRole('button',{name:'Copy',exact:true}).first());},
   async()=>{await go('/transcripts');await fill(page.getByPlaceholder('Paste YouTube or drive link...'),'https://www.youtube.com/watch?v=YOUR_VIDEO_ID');},
   async()=>{await click(page.locator('form button[type=submit]'));await page.waitForURL('**/transcript/'+TASK);await move(page.getByRole('button',{name:'Export',exact:true}));},
  ],
  'studio-ai':[
   ()=>go('/transcript/'+TASK),
   async()=>{await click(page.getByRole('button',{name:/^Summary/}).first());await click(page.getByRole('button',{name:'Generate',exact:true}));await page.getByText('The team agreed to complete the launch checklist, review mobile layouts, and test the booking workflow before launch.',{exact:true}).waitFor();},
   async()=>{await click(page.getByRole('button',{name:/^Action Items/}).first());await click(page.getByRole('button',{name:'Generate',exact:true}));await page.getByText('Maya:',{exact:true}).waitFor();},
   async()=>{await fill(page.getByPlaceholder('Ask anything about this transcript...'),'Who owns the launch checklist?');await click(page.getByRole('button',{name:'Ask',exact:true}));await page.getByText('Maya owns the launch checklist and will finish it by Friday.',{exact:true}).waitFor();},
   async()=>{await move(page.getByRole('button',{name:'Copy',exact:true}).last());},
  ],
  'live-assistant':[
   async()=>{await go('/live');await click(page.getByRole('button',{name:'Interview',exact:true}));await page.locator('select').first().selectOption(profilesInterview());},
   async()=>{await click(page.getByRole('checkbox',{name:/I have informed participants/}));},
   async()=>{await click(page.getByRole('button',{name:/Start/}).last());await page.getByRole('button',{name:/Stop & Save/}).waitFor();},
   async()=>{await page.getByText('Tell me about a project where you improved a workflow.',{exact:true}).waitFor();await move(page.getByText(/Explain the problem, your React and Python approach/));},
   async()=>{await click(page.getByRole('button',{name:/Stop & Save/}));await page.waitForURL('**/transcript/'+TASK);},
  ],
  'tts-translator':[
   ()=>go('/tts-translator'),
   async()=>{await click(page.getByRole('button',{name:'Record',exact:true}));await page.getByText('¿Podríamos reunirnos mañana por la mañana?',{exact:true}).waitFor();},
   async()=>{await click(page.getByRole('button',{name:'Stop',exact:true}));await page.getByText('Could we meet tomorrow morning?',{exact:true}).waitFor();},
   async()=>{await move(page.getByText('Could we meet tomorrow morning?',{exact:true}));},
   async()=>{await click(page.getByRole('button',{name:'Speak',exact:true}));},
  ],
 };
 function profilesInterview(){return '00000000-0000-4000-8000-000000000002';}
 try{
  await go(guide.route);
  const started=Date.now();let stepStart=0;let recordingStart=0;
  for(let i=0;i<guide.steps.length;i++){
   const step=guide.steps[i],start=Date.now();step.start=stepStart;
   await scenes[guide.id][i]();
   await page.evaluate(({title,index,total})=>{
    let tag=document.querySelector('#guide-label');if(!tag){tag=document.createElement('div');tag.id='guide-label';tag.style.cssText='position:fixed;top:10px;left:280px;z-index:2147483647;max-width:850px;background:#f1efff;border:1px solid #d9d3ff;border-radius:10px;padding:7px 12px;color:#4e41bb;font:600 14px system-ui;box-shadow:0 2px 8px #312b6610;pointer-events:none';document.body.append(tag);}
    tag.textContent=`${index+1}/${total}  ·  ${title}   |   Example workspace · simulated responses`;
   },{title:step.title,index:i,total:guide.steps.length});
   await page.screenshot({path:path.join(WORK,guide.id+'-'+i+'.png')});
   // Capture the actual interaction, then hold its final frame in render.py.
   // This keeps narration pacing without minutes of redundant browser frames.
   const target=quick?300:realtime?(step.speechSeconds+1.2)*1000:1600;
   await page.waitForTimeout(Math.max(quick?100:500,target-(Date.now()-start)));
   step.clipSeconds=(Date.now()-start)/1000;step.recordingStart=recordingStart;
   step.seconds=Math.max(step.clipSeconds,step.speechSeconds+1.2);
   stepStart+=step.seconds;recordingStart+=step.clipSeconds;
  }
  guide.recordedSeconds=(Date.now()-started)/1000;
  video=page.video();await context.close();
  if(video)guide.recording=await video.path();
  finished.push(guide);
  await writeFile(path.join(WORK,quick?'checked.json':'captured.json'),JSON.stringify(finished,null,2));
  console.log(`${quick?'Checked':'Recorded'} ${guide.id}`,{seconds:Math.round(guide.recordedSeconds)});
 }catch(error){await page.screenshot({path:path.join(WORK,guide.id+'-error.png')}).catch(()=>{});console.error(guide.id,error.message);await context.close();throw error;}
}
}finally{await browser.close();}
