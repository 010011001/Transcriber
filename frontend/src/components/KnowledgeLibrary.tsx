import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';

type Document = { id:string; title:string; filename:string; tags?:string[]; enabled:boolean; status:string; revision:number; error_code?:string };
export default function KnowledgeLibrary({ profileId }: {profileId:string}) {
  const [documents,setDocuments]=useState<Document[]>([]);
  const [available,setAvailable]=useState<Document[]>([]);
  const [loading,setLoading]=useState(true);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [results,setResults]=useState<{filename:string;error?:string;status?:string;duplicate?:boolean}[]>([]);
  const [preview,setPreview]=useState<{title:string;content:string}|null>(null);
  const [filter,setFilter]=useState('');
  const current=useRef(profileId);current.current=profileId;
  const base=`/api/assistant/profiles/${profileId}/documents`;
  const load=useCallback(async()=>{
    const target=profileId;
    try {
      const [attached,all]=await Promise.all([api.get(base),api.get('/api/assistant/documents')]);
      if(current.current!==target)return;
      setDocuments(attached.data.documents);setAvailable(all.data.documents);setError('');
    } catch { if(current.current===target)setError('Could not load the library. Please retry.'); }
    finally { if(current.current===target)setLoading(false); }
  },[base,profileId]);
  useEffect(()=>{setLoading(true);setDocuments([]);setResults([]);setPreview(null);void load();},[load]);
  useEffect(()=>{
    if(!documents.some(d=>d.status==='queued'))return;
    const id=window.setInterval(()=>void load(),2000);return()=>window.clearInterval(id);
  },[documents,load]);
  async function change(id:string,body:object){
    setBusy(true);
    try {await api.patch(`${base}/${id}`,body);await load();}
    catch {setError('Could not update the document. Please retry.');}
    finally{setBusy(false);}
  }
  async function upload(files:FileList|null,replacing?:string){
    if(!files?.length)return;
    const selected=Array.from(files);
    const target=profileId;
    if(selected.length>100){setError('Select at most 100 files per batch.');return;}
    if(selected.reduce((n,f)=>n+f.size,0)>20*1024*1024){setError('A batch must be at most 20 MB.');return;}
    setBusy(true);setError('');setResults(selected.map(f=>({filename:f.name,status:'uploading'})));
    const form=new FormData();selected.forEach(f=>form.append(replacing?'file':'files',f));
    try{
      const {data}=replacing?await api.put(`${base}/${replacing}`,form):await api.post(base,form);
      if(current.current!==target)return;
      setResults(data.results||[{filename:selected[0].name,status:'queued'}]);await load();
    }catch(e:any){if(current.current===target)setError(e?.response?.data?.detail||'Upload failed. Please retry.');}
    finally{setBusy(false);}
  }
  async function remove(d:Document){
    if(!window.confirm(`Delete "${d.title}" from your library and every assistant using it?`))return;
    setBusy(true);
    try{await api.delete(`/api/assistant/documents/${d.id}`);setPreview(null);await load();}
    catch{setError('Could not delete the document.');}finally{setBusy(false);}
  }
  const button='px-3 py-2 text-sm rounded-lg border border-outline/20 hover:bg-primary/10 disabled:opacity-50';
  return <section className="space-y-4" aria-label="Knowledge Library">
    <div><h2 className="text-lg font-bold">Knowledge Library</h2>
      <p className="text-sm text-on-surface-variant">Upload project and workflow files. Complete documents are saved and relevant passages are searched for each question.</p>
      <p className="text-xs text-on-surface-variant mt-2">TXT, Markdown, text-based PDF or DOCX · 5 MB/file · 100 files and 20 MB/batch · 1,000 documents and 50 MB/account. New documents stay disabled until you enable them for this assistant and its visitors.</p></div>
    <div className="flex flex-wrap gap-2">
      <label className={button}>Upload files<input aria-label="Upload knowledge files" type="file" multiple accept=".txt,.md,.pdf,.docx" disabled={busy} className="sr-only" onChange={e=>{void upload(e.target.files);e.target.value='';}} /></label>
      <label className={button}>Upload folder<input aria-label="Upload knowledge folder" type="file" multiple {...{webkitdirectory:'',directory:''}} disabled={busy} className="sr-only" onChange={e=>{void upload(e.target.files);e.target.value='';}} /></label>
      <button className={button} disabled={busy} onClick={()=>void load()}>Refresh</button>
      <button className={button} disabled={busy||!documents.some(d=>d.revision>0&&!d.enabled)} onClick={async()=>{
        setBusy(true);try{await api.post(`${base}/enable`,{document_ids:documents.filter(d=>d.revision>0&&!d.enabled).map(d=>d.id),enabled:true});await load();}
        catch{setError('Some documents could not be enabled. Refresh and retry.');}finally{setBusy(false);}
      }}>Enable all ready documents</button>
    </div>
    {error&&<p role="alert" className="text-sm text-red-500">{error}</p>}
    {results.length>0&&<ul className="text-xs space-y-1" aria-label="Import results">{results.map((r,i)=><li key={i}>{r.filename}: {r.error|| (r.duplicate?'Already in library':r.status||'queued')}</li>)}</ul>}
    <label className="block text-sm">Search documents<input className="block w-full mt-1 p-2 rounded border border-outline/20 bg-surface" value={filter} onChange={e=>setFilter(e.target.value)} /></label>
    {available.some(d=>!documents.some(a=>a.id===d.id))&&<label className="block text-sm">Attach an existing document<select aria-label="Attach existing document" value="" className="block p-2 bg-surface border rounded" disabled={busy} onChange={e=>void change(e.target.value,{enabled:false})}>
      <option value="">Choose from your library</option>{available.filter(d=>!documents.some(a=>a.id===d.id)).map(d=><option key={d.id} value={d.id}>{d.title}</option>)}</select></label>}
    <p className="text-xs text-on-surface-variant">{documents.length} documents attached · {documents.filter(d=>d.enabled&&d.revision>0).length} searchable</p>
    {loading?<p>Loading library…</p>:documents.length===0?<p className="text-sm">Upload your first files to give this assistant reference knowledge.</p>:
      <div className="space-y-3">{documents.filter(d=>(d.title+' '+d.filename).toLowerCase().includes(filter.toLowerCase())).map(d=><article key={d.id} className="border border-outline/20 rounded-xl p-3 space-y-2">
        <label className="block text-xs">Document title<input aria-label={`Title for ${d.filename}`} key={d.title} defaultValue={d.title} maxLength={200} onBlur={e=>{if(e.target.value.trim()&&e.target.value!==d.title)void change(d.id,{title:e.target.value});}} className="block w-full bg-surface p-2 border rounded" /></label>
        <label className="block text-xs">Search tags (comma-separated)<input aria-label={`Tags for ${d.filename}`} key={(d.tags||[]).join(',')} defaultValue={(d.tags||[]).join(', ')} placeholder="React, automation, onboarding" onBlur={e=>{const tags=e.target.value.split(',').map(t=>t.trim()).filter(Boolean).slice(0,20);if(tags.join(',')!==(d.tags||[]).join(','))void change(d.id,{tags});}} className="block w-full bg-surface p-2 border rounded" /></label>
        <p className="text-xs">{d.filename} · {d.status} · revision {d.revision}{d.error_code?' · Indexing failed; retry or replace the file.':''}</p>
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-sm flex gap-2"><input type="checkbox" aria-label={`Enable ${d.title}`} checked={d.enabled} disabled={busy||d.revision===0} onChange={e=>void change(d.id,{enabled:e.target.checked})} />Use for this assistant</label>
          <button className={button} disabled={d.revision===0} onClick={async()=>{try{const {data}=await api.get(`/api/assistant/documents/${d.id}`);setPreview(data);}catch{setError('Could not load preview.');}}}>Preview</button>
          <label className={button}>Replace<input aria-label={`Replace ${d.title}`} type="file" accept=".txt,.md,.pdf,.docx" className="sr-only" disabled={busy} onChange={e=>{void upload(e.target.files,d.id);e.target.value='';}} /></label>
          {d.status==='failed'&&<button className={button} disabled={busy} onClick={async()=>{try{await api.post(`/api/assistant/documents/${d.id}/retry`);await load();}catch{setError('Could not retry import.');}}}>Retry</button>}
          <button className={button} disabled={busy} onClick={()=>void remove(d)}>Delete</button>
        </div></article>)}</div>}
    {preview&&<div role="dialog" aria-label="Document preview" className="border border-primary/40 rounded-xl p-4"><div className="flex justify-between"><h3 className="font-bold">{preview.title}</h3><button className={button} onClick={()=>setPreview(null)}>Close preview</button></div><pre className="whitespace-pre-wrap break-words max-h-96 overflow-auto text-sm mt-3">{preview.content}</pre></div>}
  </section>;
}
