"""Authenticated document management; raw source previews are owner-only."""
import uuid
from typing import Optional
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from app.services.access_control import require_service, Service
from app.services import knowledge_library as library
from app.services.supabase_client import get_supabase_client
from app.services.assistant_ownership import require_owned_assistant

router=APIRouter(prefix='/api/assistant',tags=['knowledge-library'])
gate=require_service(Service.LIVE_COACH)


def enqueue(document):
    if document.get('job_token'):
        from app.worker.tasks import index_knowledge_document
        try:
            index_knowledge_document.apply_async(args=[document['id'],document['job_token']],retry=False)
        except Exception:
            # Durable queued row is picked up by the periodic recovery task.
            pass


@router.get('/profiles/{profile_id}/documents')
def documents(profile_id:uuid.UUID,user=Depends(gate)):
    try:
        return {'documents':library.list_documents(user['sub'],str(profile_id)),
                'limits':{'files_per_batch':100,'file_bytes':library.MAX_FILE_BYTES,
                          'batch_bytes':library.MAX_BATCH_BYTES,'account_bytes':52428800,'account_documents':1000}}
    except ValueError as exc: raise HTTPException(404,str(exc)) from None


@router.post('/profiles/{profile_id}/documents',status_code=202)
async def upload_documents(profile_id:uuid.UUID,files:list[UploadFile]=File(...),user=Depends(gate)):
    try:
        await run_in_threadpool(require_owned_assistant,user['sub'],str(profile_id))
    except ValueError as exc: raise HTTPException(404,str(exc)) from None
    if len(files)>100: raise HTTPException(413,'Select at most 100 files per batch.')
    payload=[]; total=0
    for file in files:
        raw=await file.read(library.MAX_FILE_BYTES+1);total+=len(raw)
        if total>library.MAX_BATCH_BYTES: raise HTTPException(413,'A batch must be at most 20 MB.')
        payload.append((file.filename or 'document',raw))
    results=[]
    for name,raw in payload:
        try:
            text=await run_in_threadpool(library.extract_text,name,raw)
            doc=await run_in_threadpool(library.stage,user['sub'],str(profile_id),name,text)
            await run_in_threadpool(enqueue,doc)
            results.append({'filename':name,**doc})
        except ValueError as exc: results.append({'filename':name,'error':str(exc)})
        except Exception:
            results.append({'filename':name,'error':'Import could not be queued. Check storage limits or retry after pending imports finish.'})
    return {'results':results}


@router.get('/documents')
def all_documents(user=Depends(gate)):
    rows=get_supabase_client().from_('knowledge_documents').select('id,title,filename,status,revision').eq('user_id',user['sub']).order('created_at',desc=True).execute().data or []
    return {'documents':rows}


@router.get('/documents/{document_id}')
def preview(document_id:uuid.UUID,user=Depends(gate)):
    try:
        doc=library.owned_document(user['sub'],str(document_id))
        return {k:doc[k] for k in ('id','title','filename','content','status','revision','error_code')}
    except ValueError as exc: raise HTTPException(404,str(exc)) from None


class DocumentPatch(BaseModel):
    enabled:Optional[bool]=None
    title:Optional[str]=Field(None,min_length=1,max_length=200)
    tags:Optional[list[str]]=Field(None,max_length=20)


class BulkDocumentPatch(BaseModel):
    document_ids:list[uuid.UUID]=Field(...,min_length=1,max_length=1000)
    enabled:bool


@router.post('/profiles/{profile_id}/documents/enable')
def enable_documents(profile_id:uuid.UUID,body:BulkDocumentPatch,user=Depends(gate)):
    owner=user['sub'];pid=str(profile_id)
    try: require_owned_assistant(owner,pid)
    except ValueError as exc: raise HTTPException(404,str(exc)) from None
    ids=[str(value) for value in body.document_ids];count=0
    for offset in range(0,len(ids),100):
        rows=get_supabase_client().from_('assistant_document_links').update({'enabled':body.enabled}).eq('user_id',owner).eq('profile_id',pid).in_('document_id',ids[offset:offset+100]).execute().data or []
        count+=len(rows)
    return {'updated':count}


@router.patch('/profiles/{profile_id}/documents/{document_id}')
def update_document(profile_id:uuid.UUID,document_id:uuid.UUID,body:DocumentPatch,user=Depends(gate)):
    owner=user['sub'];pid=str(profile_id);did=str(document_id)
    try:
        require_owned_assistant(owner,pid);library.owned_document(owner,did,'id')
    except ValueError as exc: raise HTTPException(404,str(exc)) from None
    client=get_supabase_client()
    if body.title is not None:
        client.from_('knowledge_documents').update({'title':body.title.strip() or 'Untitled'}).eq('id',did).eq('user_id',owner).execute()
    if body.tags is not None:
        client.from_('knowledge_documents').update({'tags':list(dict.fromkeys(t.strip()[:50] for t in body.tags if t.strip()))}).eq('id',did).eq('user_id',owner).execute()
    if body.enabled is not None:
        client.from_('assistant_document_links').upsert({'document_id':did,'profile_id':pid,'user_id':owner,'enabled':body.enabled},on_conflict='document_id,profile_id').execute()
    return {'updated':True}


@router.put('/profiles/{profile_id}/documents/{document_id}',status_code=202)
async def replace_document(profile_id:uuid.UUID,document_id:uuid.UUID,file:UploadFile=File(...),user=Depends(gate)):
    try:
        await run_in_threadpool(require_owned_assistant,user['sub'],str(profile_id))
        await run_in_threadpool(library.owned_document,user['sub'],str(document_id),'id')
        raw=await file.read(library.MAX_FILE_BYTES+1)
        text=await run_in_threadpool(library.extract_text,file.filename or 'document.txt',raw)
        doc=await run_in_threadpool(library.stage,user['sub'],str(profile_id),file.filename or 'document.txt',text,str(document_id))
        await run_in_threadpool(enqueue,doc)
        return doc
    except ValueError as exc: raise HTTPException(400,str(exc)) from None


@router.post('/documents/{document_id}/retry',status_code=202)
def retry_document(document_id:uuid.UUID,user=Depends(gate)):
    try: doc=library.owned_document(user['sub'],str(document_id),'id,job_token')
    except ValueError as exc: raise HTTPException(404,str(exc)) from None
    if doc.get('job_token'):
        get_supabase_client().from_('knowledge_documents').update({'status':'queued','error_code':None}).eq('id',str(document_id)).eq('user_id',user['sub']).execute()
        enqueue(doc)
    return {'queued':bool(doc.get('job_token'))}


@router.delete('/documents/{document_id}')
def delete_document(document_id:uuid.UUID,user=Depends(gate)):
    try: library.owned_document(user['sub'],str(document_id),'id')
    except ValueError as exc: raise HTTPException(404,str(exc)) from None
    get_supabase_client().from_('knowledge_documents').delete().eq('id',str(document_id)).eq('user_id',user['sub']).execute()
    return {'deleted':True}
