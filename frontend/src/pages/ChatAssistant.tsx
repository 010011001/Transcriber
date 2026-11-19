import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { assistantApi } from '../lib/assistant';
import type { Profile } from '../types/assistant';
import ChatLane from '../components/ChatLane';
import KnowledgeLibrary from '../components/KnowledgeLibrary';
import { api } from '../lib/api';

export default function ChatAssistant(){
  const {user}=useAuth();const navigate=useNavigate();const [params,setParams]=useSearchParams();
  const [profiles,setProfiles]=useState<Profile[]>([]);const [profile,setProfile]=useState('');
  const [loading,setLoading]=useState(true);const [error,setError]=useState('');
  const [usage,setUsage]=useState<{limit:number|null;used:number;remaining:number|null;resets_at:string}|null>(null);
  const [usageError,setUsageError]=useState('');
  async function refreshUsage(){try{const {data}=await api.get('/api/chat/usage');if(typeof data.used!=='number'||!(data.limit===null||typeof data.limit==='number'))throw new Error('Invalid allowance');setUsage(data);setUsageError('');}catch{setUsageError('Could not load the chat allowance. Please refresh before starting a new conversation.');}}
  const tab=params.get('tab')||'playground';
  useEffect(()=>{let cancelled=false;assistantApi.listProfiles().then(all=>{
    if(cancelled)return;const list=all.filter(p=>p.mode==='voice');setProfiles(list);
    setProfile(list.find(p=>p.id===params.get('profile'))?.id||list.find(p=>p.is_active)?.id||list[0]?.id||'');
  }).catch(()=>{if(!cancelled)setError('Could not load your assistants. Please refresh.');}).finally(()=>{if(!cancelled)setLoading(false);});return()=>{cancelled=true;};},[]);
  const allowed=user?.access_summary?.chat_assistant??user?.access_summary?.voice_agent??false;
  const business=user?.access_summary?.website_assistant??user?.access_summary?.voice_agent??false;
  useEffect(()=>{if(allowed)void refreshUsage();},[allowed]);
  if(!allowed)return <div className="max-w-xl mx-auto p-8 text-center"><h1 className="text-xl font-bold">Private Chat Assistant is available on Starter and above.</h1><p className="my-4">Ask questions using your CV and project documents, or try it during your free trial.</p><button onClick={()=>navigate('/pricing')} className="px-4 py-2 bg-primary text-on-primary rounded-lg">View plans</button></div>;
  return <div className="max-w-5xl w-full mx-auto px-4 py-6 md:px-8 md:py-8 space-y-5 text-on-surface">
    <header><h1 className="text-[22px] font-bold">Chat Assistant</h1><p className="mt-1 text-[13px] leading-relaxed text-on-surface-variant">Ask private questions using your CV, project files and workflows.{business?' Publish website chat and use your connected business actions.':' Website publishing and business actions require Pro.'}</p></header>
    {usage&&<div className="rounded-xl border border-outline bg-surface p-4 text-sm" role="status">{usage.limit===null?'Private conversations use your shared credits; there is no extra monthly conversation cap.':`${usage.used} of ${usage.limit} private conversations used this month · ${usage.remaining} remaining. Resets on the first of each month at 00:00 UTC.`}<p className="mt-1 text-xs text-on-surface-variant">Each new successful conversation uses 1 credit from your trial, subscription or add-on balance. Empty and failed chats are free.</p></div>}
    {usageError&&<p role="alert" className="text-sm text-error">{usageError}</p>}
    {error&&<p role="alert">{error}</p>}
    {loading?<p>Loading assistants…</p>:profiles.length===0?<div className="p-5 border rounded-xl"><p>Create your chat assistant, then add its documents and instructions.</p><button className="mt-3 text-primary" onClick={()=>navigate('/assistant?mode=voice')}>Create Chat Assistant</button></div>:<>
      <label className="block text-[12px] font-semibold text-on-surface-variant">Assistant<select aria-label="Chat assistant profile" className="block w-full px-3 py-2.5 mt-1.5 text-[13px] font-medium text-on-surface rounded-lg bg-surface border border-outline focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/10" value={profile} onChange={e=>{setProfile(e.target.value);setParams({tab,profile:e.target.value});}}>{profiles.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
      <nav className="flex w-fit max-w-full gap-1 rounded-xl bg-surface-container p-1" aria-label="Assistant tabs">{['playground','knowledge','settings'].map(t=><button key={t} className={`px-4 py-2 text-[13px] font-semibold rounded-lg transition-colors ${tab===t?'bg-surface text-primary shadow-sm':'text-on-surface-variant hover:text-on-surface'}`} onClick={()=>setParams({tab:t,profile})}>{t.charAt(0).toUpperCase()+t.slice(1)}</button>)}</nav>
      {tab==='knowledge'?<KnowledgeLibrary key={profile} profileId={profile}/>:tab==='settings'?<div className="space-y-3"><p>Configure the assistant's personality, CV, projects, and conversation rules.</p><button className="block text-primary" onClick={()=>navigate(`/assistant?mode=voice&profile=${profile}`)}>Upload CV &amp; add projects / edit instructions</button><button className="block text-primary" onClick={()=>navigate(business?'/developer':'/pricing')}>{business?'Publish on your website / manage integrations':'Upgrade to Pro to publish website chat'}</button></div>:<div className="min-h-96 flex flex-col"><ChatLane key={profile} profileId={profile} onUsageChange={refreshUsage} newChatBlocked={usage?.remaining===0}/><button className="text-primary text-sm mt-3" onClick={()=>setParams({tab:'knowledge',profile})}>Add project and workflow files</button><button className="text-primary text-sm mt-2" onClick={()=>navigate(`/assistant?mode=voice&profile=${profile}`)}>Upload CV &amp; add projects</button></div>}
    </>}
  </div>;
}
