import { useCallback, useEffect, useRef, useState } from 'react';
import { FileText, FolderOpen, Search, Upload, X } from 'lucide-react';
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
  const matchingDocuments=documents.filter(d=>[d.title,d.filename,...(d.tags||[])].join(' ').toLowerCase().includes(filter.toLowerCase()));
  const buttonBase='relative inline-flex items-center justify-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg border transition-colors focus-within:ring-2 focus-within:ring-primary/20 disabled:cursor-not-allowed disabled:opacity-40';
  const button=`${buttonBase} border-outline bg-surface text-on-surface hover:border-primary/30 hover:bg-primary/5`;
  const primaryButton=`${buttonBase} border-primary bg-primary text-on-primary hover:bg-primary/90`;
  const deleteButton=`${buttonBase} border-outline bg-surface text-error hover:border-error/30 hover:bg-error/5`;
  const field='block w-full px-3 py-2.5 text-[13px] font-normal rounded-lg border border-outline bg-surface text-on-surface placeholder:text-on-surface-variant/60 focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/10';
  // Contain absolute sr-only inputs inside the main scroller. Without this
  // containing block, their static positions extend the root document height.
  return <section className="relative space-y-5" aria-label="Knowledge Library">
    <div className="rounded-2xl border border-outline bg-surface p-5">
      <div className="flex items-center gap-3"><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary"><FolderOpen size={20} /></span><div><h2 className="text-[16px] font-bold">Knowledge Library</h2><p className="mt-1 text-[13px] text-on-surface-variant">Project files, workflows, and reference documents for your assistant.</p></div></div>
      <p className="text-[12px] leading-relaxed text-on-surface-variant mt-4">Upload TXT, Markdown, PDF or DOCX files, up to 5 MB each. New documents stay disabled until you enable them for this assistant and its visitors.</p>
      <details className="mt-2 text-[12px] text-on-surface-variant"><summary className="w-fit cursor-pointer font-medium hover:text-primary">Upload limits</summary><p className="mt-2">100 files and 20 MB per batch · 1,000 documents and 50 MB per account. PDFs must contain selectable text.</p></details>
    </div>
    <div className="flex flex-wrap gap-2">
      <label className={`${primaryButton} cursor-pointer ${busy?'pointer-events-none opacity-50':''}`}><Upload size={15} /> Upload files<input aria-label="Upload knowledge files" type="file" multiple accept=".txt,.md,.pdf,.docx" disabled={busy} className="sr-only" onChange={e=>{void upload(e.target.files);e.target.value='';}} /></label>
      <label className={`${button} cursor-pointer ${busy?'pointer-events-none opacity-50':''}`}><FolderOpen size={15} /> Upload folder<input aria-label="Upload knowledge folder" type="file" multiple {...{webkitdirectory:'',directory:''}} disabled={busy} className="sr-only" onChange={e=>{void upload(e.target.files);e.target.value='';}} /></label>
      <button className={button} disabled={busy} onClick={()=>void load()}>Refresh</button>
      <button className={button} disabled={busy||!documents.some(d=>d.revision>0&&!d.enabled)} onClick={async()=>{
        setBusy(true);try{await api.post(`${base}/enable`,{document_ids:documents.filter(d=>d.revision>0&&!d.enabled).map(d=>d.id),enabled:true});await load();}
        catch{setError('Some documents could not be enabled. Refresh and retry.');}finally{setBusy(false);}
      }}>Enable all ready documents</button>
    </div>
    {error&&<p role="alert" className="text-sm text-red-500">{error}</p>}
    {results.length>0&&<ul className="text-xs space-y-1" aria-label="Import results">{results.map((r,i)=><li key={i}>{r.filename}: {r.error|| (r.duplicate?'Already in library':r.status||'queued')}</li>)}</ul>}
    <label className="relative block"><span className="sr-only">Search documents</span><Search size={15} className="pointer-events-none absolute top-3.5 left-3 text-on-surface-variant" /><input className={`${field} mt-0 pl-9`} placeholder="Search by title, filename, or tag…" value={filter} onChange={e=>setFilter(e.target.value)} /></label>
    {available.some(d=>!documents.some(a=>a.id===d.id))&&<label className="block text-sm">Attach an existing document<select aria-label="Attach existing document" value="" className="block p-2 bg-surface border rounded" disabled={busy} onChange={e=>void change(e.target.value,{enabled:false})}>
      <option value="">Choose from your library</option>{available.filter(d=>!documents.some(a=>a.id===d.id)).map(d=><option key={d.id} value={d.id}>{d.title}</option>)}</select></label>}
    <p className="text-[12px] font-medium text-on-surface-variant">{documents.length} documents attached · {documents.filter(d=>d.enabled&&d.revision>0).length} searchable</p>
    {loading?<p>Loading library…</p>:documents.length===0?<p className="rounded-2xl border border-dashed border-outline bg-surface px-5 py-10 text-center text-[13px] text-on-surface-variant">Upload your first files to give this assistant reference knowledge.</p>:matchingDocuments.length===0?<div className="rounded-2xl border border-dashed border-outline bg-surface px-5 py-10 text-center"><p className="text-[13px] text-on-surface-variant">No documents match your search.</p><button className="mt-3 text-[13px] font-semibold text-primary" onClick={()=>setFilter('')}>Clear search</button></div>:
      <div className="grid min-w-0 items-start gap-3 lg:grid-cols-2">{matchingDocuments.map(d=><article key={d.id} className="min-w-0 rounded-2xl border border-outline bg-surface p-4">
        <div className="flex items-start gap-3"><span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary/5 text-primary"><FileText size={18} /></span><h3 className="min-w-0 flex-1 truncate pt-1.5 text-[14px] font-semibold" title={d.title}>{d.title}</h3><span className={`shrink-0 rounded-full px-2 py-1 text-[10px] font-semibold ${d.status==='ready'?'bg-green-bg text-green-700':d.status==='queued'?'bg-primary/10 text-primary':'bg-error/10 text-error'}`}>{d.status==='ready'?'Ready':d.status==='queued'?'Indexing':'Needs attention'}</span></div>
        <p className="mt-3 truncate text-[11px] text-on-surface-variant" title={d.filename}>{d.filename} · {d.status} · revision {d.revision}{d.error_code?' · Indexing failed; retry or replace the file.':''}</p>
        <details className="mt-3 rounded-lg border border-outline/70 bg-surface-container-low px-3 py-2 text-[12px]"><summary className="cursor-pointer font-medium text-on-surface-variant hover:text-primary">Edit document details</summary><div className="mt-3 space-y-3 pb-1">
          <label className="block text-[12px] font-medium text-on-surface-variant">Document title<input aria-label={`Title for ${d.filename}`} key={d.title} defaultValue={d.title} maxLength={200} onBlur={e=>{if(e.target.value.trim()&&e.target.value!==d.title)void change(d.id,{title:e.target.value});}} className={field} /></label>
          <label className="block text-[12px] font-medium text-on-surface-variant">Search tags (comma-separated)<input aria-label={`Tags for ${d.filename}`} key={(d.tags||[]).join(',')} defaultValue={(d.tags||[]).join(', ')} placeholder="e.g. React, automation, onboarding" onBlur={e=>{const tags=e.target.value.split(',').map(t=>t.trim()).filter(Boolean).slice(0,20);if(tags.join(',')!==(d.tags||[]).join(','))void change(d.id,{tags});}} className={field} /></label>
          <p className="text-[11px] text-on-surface-variant">Changes save when you leave a field.</p>
        </div></details>
        <div className="mt-3 border-t border-outline/60 pt-3">
          <label className="inline-flex items-center gap-2 text-[12px] font-medium"><input type="checkbox" className="h-3.5 w-3.5 accent-primary" aria-label={`Enable ${d.title}`} checked={d.enabled} disabled={busy||d.revision===0} onChange={e=>void change(d.id,{enabled:e.target.checked})} />Use for this assistant</label>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button className={button} disabled={d.revision===0} onClick={async()=>{try{const {data}=await api.get(`/api/assistant/documents/${d.id}`);setPreview(data);}catch{setError('Could not load preview.');}}}>Preview</button>
          <label className={`${button} cursor-pointer`}>Replace<input aria-label={`Replace ${d.title}`} type="file" accept=".txt,.md,.pdf,.docx" className="sr-only" disabled={busy} onChange={e=>{void upload(e.target.files,d.id);e.target.value='';}} /></label>
          {d.status==='failed'&&<button className={button} disabled={busy} onClick={async()=>{try{await api.post(`/api/assistant/documents/${d.id}/retry`);await load();}catch{setError('Could not retry import.');}}}>Retry</button>}
          <button className={deleteButton} disabled={busy} onClick={()=>void remove(d)}>Delete</button>
        </div></div></article>)}</div>}
    {preview&&<DocumentPreview document={preview} onClose={()=>setPreview(null)} />}
  </section>;
}

function DocumentPreview({document:preview,onClose}:{document:{title:string;content:string};onClose:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  useEffect(()=>{
    const opener=document.activeElement as HTMLElement|null;
    const element=dialog.current;element?.showModal();
    return()=>{element?.close();if(opener?.isConnected)opener.focus();};
  },[]);
  return <dialog ref={dialog} aria-label="Document preview" onCancel={onClose} className="m-auto max-h-[85dvh] w-[92vw] max-w-3xl overflow-hidden rounded-2xl border border-outline bg-surface p-0 text-on-surface shadow-xl backdrop:bg-black/40">
    <div className="flex items-center justify-between gap-4 border-b border-outline px-5 py-4"><div className="min-w-0"><p className="text-[11px] font-semibold uppercase tracking-wide text-on-surface-variant">Document preview</p><h3 className="mt-1 truncate text-[16px] font-bold">{preview.title}</h3></div><button autoFocus className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-outline px-3 py-2 text-[12px] font-semibold hover:bg-surface-container" onClick={onClose}><X size={14} /> Close preview</button></div>
    <pre className="max-h-[65dvh] overflow-auto whitespace-pre-wrap break-words px-5 py-5 font-sans text-[13px] leading-relaxed">{preview.content}</pre>
  </dialog>;
}
