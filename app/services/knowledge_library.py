"""Private document ingestion and bounded evidence for the Chat Assistant."""
import hashlib
import io
import re
from pathlib import PurePosixPath
from app.services.supabase_client import get_supabase_client
from app.services.assistant_ownership import require_owned_assistant

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_BATCH_BYTES = 20 * 1024 * 1024
MAX_TEXT_CHARS = 1_000_000


def extract_text(filename, raw):
    if not raw or len(raw)>MAX_FILE_BYTES:
        raise ValueError('Each file must contain text and be at most 5 MB.')
    suffix = PurePosixPath(filename).suffix.lower()
    if suffix in ('.txt','.md'):
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeError:
            raise ValueError('Save text files as UTF-8 before uploading.') from None
    elif suffix == '.pdf':
        from app.routes.assistant import _extract_pdf_text
        text = _extract_pdf_text(raw)
    elif suffix == '.docx':
        from app.routes.assistant import _extract_docx_text
        text = _extract_docx_text(raw)
    else:
        raise ValueError('Use TXT, Markdown, PDF or DOCX files.')
    text = text.replace('\x00','').replace('\r\n','\n').strip()
    if not text or len(text)>MAX_TEXT_CHARS:
        raise ValueError('Use a text-based document with at most 1 million characters.')
    return text


def chunks_for(text):
    # Paragraph/line boundaries retain step ordering; overlap carries context.
    chunks=[]; start=0
    while start<len(text):
        end=min(start+2000,len(text))
        if end<len(text):
            boundary=text.rfind('\n',start+1000,end)
            if boundary>start: end=boundary
        chunks.append({'ordinal':len(chunks),'content':text[start:end]})
        if end>=len(text): break
        start=max(start+1,end-250)
    return chunks


def stage(user_id,profile_id,filename,text,existing=None):
    # The atomic staging RPC checks ownership itself. Upload routes also check
    # before extraction; avoid one extra remote owner lookup per file.
    name=PurePosixPath(filename.replace('\\','/')).name[:240]
    return get_supabase_client().rpc('stage_knowledge_document',{
        'p_owner':user_id,'p_profile':profile_id,'p_title':PurePosixPath(name).stem,
        'p_filename':name,'p_content':text,'p_checksum':hashlib.sha256(text.encode()).hexdigest(),
        'p_existing':existing,
    }).execute().data


def index_document(document_id,token):
    client=get_supabase_client()
    rows=client.from_('knowledge_documents').select('pending_content,job_token').eq('id',document_id).execute().data or []
    if not rows or rows[0]['job_token']!=token: return False
    try:
        return client.rpc('finish_knowledge_document',{'p_id':document_id,'p_token':token,
            'p_chunks':chunks_for(rows[0]['pending_content'])}).execute().data
    except Exception:
        client.from_('knowledge_documents').update({'status':'failed','error_code':'index_failed'}).eq('id',document_id).eq('job_token',token).execute()
        raise


def list_documents(user_id,profile_id):
    require_owned_assistant(user_id,profile_id)
    rows=get_supabase_client().from_('assistant_document_links').select(
        'enabled,knowledge_documents(id,title,tags,filename,status,revision,error_code,created_at,updated_at)'
    ).eq('profile_id',profile_id).eq('user_id',user_id).order('document_id').execute().data or []
    return [{**row['knowledge_documents'],'enabled':row['enabled']} for row in rows if row.get('knowledge_documents')]


def owned_document(user_id,document_id,columns='*'):
    rows=get_supabase_client().from_('knowledge_documents').select(columns).eq('id',document_id).eq('user_id',user_id).execute().data or []
    if not rows: raise ValueError('Document not found.')
    return rows[0]


def prepare_context(user_id,profile_id,question,history):
    catalogue=bool(re.search(r'\b(list\b.*\bprojects|all (?:my |your |the )?projects|what projects|which projects|list\b.*\b(?:documents|sources))\b',question,re.I))
    recent=' '.join(t.get('text','') for t in history[-2:]) if len(question.split())<10 else ''
    result=get_supabase_client().rpc('retrieve_assistant_knowledge',{
        'p_owner':user_id,'p_profile':profile_id,'p_query':question+' '+recent[-500:],'p_catalog':catalogue,
    }).execute().data
    hits=result['hits']
    if not result['total']: return {'text':'','sources':[]}
    if catalogue:
        match=re.search(r'\bpage\s+(\d{1,3})\b',question,re.I)
        page=max(1,int(match[1])) if match else 1
        pages=(result['total']+59)//60
        text=f"Your enabled knowledge sources: showing {len(hits)} of {result['total']} documents (page {page} of {pages}).\n"
        text+='\n'.join('- '+d['title'] for d in hits)
        if page<pages:text+=f'\nTo continue, ask: list projects page {page+1}.'
        return {'text':text,'catalogue':True,
                'sources':[{'id':d['document_id'],'title':d['title']} for d in hits]}
    evidence=[]; sources=[]; seen=set(); budget=9000
    for hit in hits:
        key=hit['document_id']
        if key in seen: continue
        seen.add(key)
        content=hit.get('whole_document') or '\n'.join(h['passage'] for h in hits if h['document_id']==key)
        block=f"Reference document — {hit['title']}:\n{content}"
        if len(block)>budget:
            block=block[:max(0,budget-1)]+'…'
        if budget<200: break
        evidence.append(block);budget-=len(block)
        sources.append({'id':key,'title':hit['title']})
    return {'text':'\n\n'.join(evidence),'sources':sources}
