// Local-only demonstration workspace. Every service call is intercepted.
// No account login, customer data, billing, bookings or real transcription.
export const PROFILE='00000000-0000-4000-8000-000000000001';
export const TASK='guide-meeting';
export const SOURCE='Maya will finish the launch checklist by Friday. Leo will review the mobile layout. The team agreed to test the booking workflow before launch.';
const profiles=[
 {id:PROFILE,name:'Portfolio assistant',mode:'voice',is_active:true},
 {id:'00000000-0000-4000-8000-000000000002',name:'Interview preparation',mode:'interview',is_active:true},
];
const docText='Atlas dashboard: A React and Python project for tracking inventory.\nWorkflow: collect requirements, validate inputs, build the dashboard, test, then deploy.\nResult: faster stock checks and clearer reporting.';
export async function installFixture(context,guide,origin,server){
 const state={docs:[],rows:[],widget:null,processingUntil:0};
 const user={id:'example-guide-user',email:'alex@example.invalid',full_name:'Alex Morgan',subscription_tier:'pro',sub_status:'active',profile_completed:true,terms_accepted:true,sub_credits:3000,addon_credits:0,free_credits:20,trial_credits:0,credits:3020,access_summary:{chat_assistant:true,voice_agent:true,live_coach:true,live_transcription:true,tts_translator:true,api_access:true}};
 const task={task_id:TASK,id:TASK,status:'completed',source_name:'Launch planning.wav',title:'Launch planning',source_type:'file',transcript:SOURCE,duration:128,duration_seconds:128,created_at:Date.parse('2026-11-16T08:00:00Z')/1000,completed_at:Date.parse('2026-11-16T08:02:00Z')/1000,credits_cost:1};
 if(guide.id==='live-assistant')Object.assign(task,{source_name:'Interview practice',title:'Interview practice',source_type:'live',transcript:'[00:00] Tell me about a project where you improved a workflow.\n[00:08] I built Atlas, a dashboard that made inventory checks easier.',duration:15,duration_seconds:15});
 const cards={summary:'## Launch planning\nThe team agreed to complete the launch checklist, review mobile layouts, and test the booking workflow before launch.',action_items:'- **Maya:** finish the launch checklist by Friday.\n- **Leo:** review the mobile layout.\n- **Team:** test the booking workflow before launch.'};
 await context.addInitScript(()=>{
  // Use synthetic browser microphone input; never request a real screen/audio.
  Object.defineProperty(navigator.mediaDevices,'getDisplayMedia',{value:undefined,configurable:true});
  localStorage.setItem('soundink_hints_seen',JSON.stringify(['url_upload','processing','ai_cards','voice_ai']));
 });
 await context.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url()),p=url.pathname;
  // A reserved local example site exercises the actual shipped widget script.
  if(p==='/guide-example-site')return route.fulfill({contentType:'text/html',body:`<!doctype html><html><head><meta charset="utf-8"><title>Example portfolio</title><style>body{margin:0;background:#f7f8fc;font-family:system-ui;color:#17203b}main{padding:100px;max-width:800px}small{color:#6058df;font-weight:700;letter-spacing:.15em}h1{font-size:64px;line-height:1.1}p{font-size:22px;line-height:1.6}a{display:inline-block;background:#5144ec;color:white;padding:14px 24px;border-radius:12px}</style></head><body><main><small>EXAMPLE PORTFOLIO</small><h1>Useful software.<br>Thoughtful workflows.</h1><p>Explore Atlas, a dashboard built with React and Python. Ask the assistant about project tools and workflows.</p><a>Explore projects</a></main><script src="${origin}/widget.js" data-key="wgt_demo_tutorial_only" data-open="true"></script></body></html>`});
  if(url.origin!==origin)return route.abort('blockedbyclient');
  const json=data=>route.fulfill({json:data});
  if(p==='/auth/me')return json(user);
  if(p==='/auth/ws-ticket')return json({ticket:'example-ticket'});
  if(p==='/api/assistant/profiles')return json({profiles});
  if(p.endsWith('/parse-cv'))return json({sections:{about_me:'Frontend developer building helpful software.',experience:'Built dashboards and workflow tools with small product teams.',skills:'React, TypeScript, Python and SQL.',achievements:'Shipped an inventory dashboard used for daily stock checks.',free_text:'Available for web application projects.'}});
  if(p.endsWith('/knowledge')&&p.startsWith('/api/assistant/profiles/')){
   if(request.method()==='POST'){const row={...request.postDataJSON(),id:`section-${state.rows.length}`,profile_id:p.split('/')[4]};state.rows.push(row);return json(row);}
   return json({knowledge:state.rows});
  }
  if(p.startsWith('/api/assistant/knowledge/')){const row=state.rows.find(r=>r.id===p.split('/').pop());Object.assign(row||{},request.postDataJSON()||{});return json(row||{});}
  if(p===`/api/assistant/profiles/${PROFILE}/documents`){
   if(request.method()==='POST'){
    const names=[...request.postDataBuffer().toString().matchAll(/filename="([^"]+)"/g)].map(m=>m[1]);
    state.docs=names.map((filename,i)=>({id:`guide-doc-${i}`,title:filename.replace(/\.[^.]+$/,''),filename,tags:['portfolio','workflow'],content:docText,status:'ready',revision:1,enabled:false}));
    return json({results:state.docs});
   }
   return json({documents:state.docs});
  }
  if(p==='/api/assistant/documents')return json({documents:state.docs});
  if(p.endsWith('/enable')&&p.includes('/documents/')){const body=request.postDataJSON();state.docs.forEach(d=>{if(body.document_ids.includes(d.id))d.enabled=body.enabled;});return json({updated:state.docs.length});}
  if(p.startsWith('/api/assistant/documents/'))return json(state.docs.find(d=>d.id===p.split('/').pop())||{});
  if(p==='/api/chat/sessions')return json({session_id:'guide-chat',greeting:'Hello! Ask me about my projects and experience.',credits_per_conversation:1});
  if(p.endsWith('/guide-chat/turn'))return json({reply:'Atlas is an inventory dashboard built with React and Python. Its workflow covers requirements, input validation, testing and deployment.',sources:state.docs.filter(d=>d.enabled).map(d=>({id:d.id,title:d.title})),credits_charged:1});
  if(p.endsWith('/guide-chat/end'))return json({ended:true,saved:true});
  if(p==='/api/widgets'){
   if(request.method()==='POST')state.widget={id:'guide-widget',profile_id:PROFILE,public_key:'wgt_demo_tutorial_only',allowed_origins:[],enabled:true,mode:'chat',store_conversations:false,daily_conversation_cap:100,theme:{}};
   return json(request.method()==='POST'?state.widget:{widgets:state.widget?[state.widget]:[]});
  }
  if(p==='/api/widgets/guide-widget'){Object.assign(state.widget,request.postDataJSON());return json(state.widget);}
  if(p.endsWith('/stats')&&p.startsWith('/api/widgets/'))return json({stats:[]});
  if(p==='/api/widget/session')return json({token:'example-visitor-session',greeting:'Hi! I’m an AI assistant. Ask me about Atlas.',mode:'chat',voice_available:false,stores_conversations:false,theme:{title:'Portfolio assistant'}});
  if(p==='/api/widget/chat')return json({reply:'Atlas uses React for its dashboard and Python for its backend workflow.',sources:[{id:'example-doc',title:'Atlas project'}]});
  if(p==='/api/recent')return json({tasks:[task]});
  if(p==='/dashboard-stats')return json({active_tasks:[],total_transcripts:1,total_minutes_transcribed:2});
  if(p==='/transcribe/file/r2/init')return json({task_id:TASK,presigned_url:`${origin}/guide-upload`,object_key:'example-recording'});
  if(p==='/guide-upload')return route.fulfill({status:200,body:''});
  if(p==='/transcribe/file/r2/finalize'||p==='/transcribe/url'){state.processingUntil=Date.now()+2000;if(p==='/transcribe/url')Object.assign(task,{source_name:'Public video example',source_type:'url'});return json({task_id:TASK,status:'pending'});}
  if(p===`/status/${TASK}`)return json(Date.now()<state.processingUntil?{...task,status:'processing',step:'Transcribing example recording'}:task);
  if(p===`/generate/detect-type/${TASK}`)return json({content_type:'meeting',confidence:.95,cards:[{id:'summary',label:'Summary'},{id:'action_items',label:'Action Items'}]});
  if(p.includes('/generate/restore-state/'))return json({});
  if(p.includes('/generate/detect-language/'))return json({language:'English',code:'en',is_english:true});
  if(p.startsWith(`/generate/card/${TASK}/`)){const id=p.split('/').pop();return json({versions:[{version:1,content:cards[id]||cards.summary,created_at:'2026-11-16T08:02:00Z'}],user_last_version:1,new_version_generated:true});}
  if(p===`/generate/custom/${TASK}`)return json({content:'Maya owns the launch checklist and will finish it by Friday.',response:'Maya owns the launch checklist and will finish it by Friday.'});
  if(p==='/api/live/preflight')return json({can_start:true,reason:null,credits_available:3000,credit_type:'sub',minutes_available:6000,minutes_per_credit:2,active_sessions:0,max_sessions:10,tier:'pro'});
  if(p==='/api/tts-translator/translate-text')return json({translated_text:'Could we meet tomorrow morning?'});
  if(p==='/api/tts-translator/speak'){
   // Deterministic local sample tone, not a provider request or fake narration.
   const wav=Buffer.alloc(44+16000);wav.write('RIFF');wav.writeUInt32LE(wav.length-8,4);wav.write('WAVEfmt ',8);wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(16000,24);wav.writeUInt32LE(32000,28);wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write('data',36);wav.writeUInt32LE(16000,40);
   return route.fulfill({contentType:'audio/wav',body:wav});
  }
  if(/^\/(api|auth|profile|dashboard-stats|usage-stats|status|generate|transcribe)(\/|$)/.test(p))return json({});
  // Never allow a real production request, even for assets.
  try {
   const response=await route.fetch({url:server+p+url.search,maxRetries:2});
   return await route.fulfill({response});
  } catch {
   // Closing a chapter/page can cancel an in-flight dev asset request.
   await route.abort().catch(()=>{});
  }
 });
 await context.routeWebSocket('**/*',ws=>{
  if(!new URL(ws.url()).pathname.startsWith('/ws/')){ws.close();return;}
  const isTts=ws.url().includes('tts-translator');
  ws.onMessage(message=>{
   if(typeof message!=='string')return;
   let body;try{body=JSON.parse(message);}catch{return;}
   const send=value=>{try{ws.send(JSON.stringify(value));}catch{}};
   if(body.type==='start'){
    send({type:'ready',session_id:'guide-live-session',credits_remaining:2999,credits_consumed:1,minutes_per_credit:2,credit_type:'sub'});
    setTimeout(()=>{
     if(isTts)send({type:'transcript',text:'¿Podríamos reunirnos mañana por la mañana?'});
     else {
      send({type:'transcript',segments:[{start:0,end:8,text:'Tell me about a project where you improved a workflow.'},{start:8,end:15,text:'I built Atlas, a dashboard that made inventory checks easier.'}],elapsed_seconds:15});
      send({type:'suggestion',category:'suggested_answer',text:'Explain the problem, your React and Python approach, and the result. Use a concrete example from Atlas.'});
     }
    },900);
   }
   if(body.type==='stop'){
    send(isTts?{type:'done'}:{type:'saving'});
    if(!isTts)setTimeout(()=>send({type:'complete',task_id:TASK,segment_count:2,credits_used:1}),400);
   }
  });
 });
 return state;
}
