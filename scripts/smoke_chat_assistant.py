"""Live Luna + HTTP route + real Celery/database smoke in a temporary account.

Creates one synthetic confirmed account, uploads synthetic files, then deletes
that account and its records in finally. No emails, bookings or webhooks are
sent. Billing is captured in-process, not deducted from real balances. Run in
the API container after workers are restarted with the document task.
"""
import io
import json
from pathlib import Path
import secrets
import sys
import time
import uuid
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    from docx import Document
    from fastapi.testclient import TestClient
    from app.main import app
    import logging
    logging.getLogger('httpx').setLevel(logging.WARNING)
    from app.middleware.auth import require_auth,require_api_key
    from app.config import settings
    from app.services import assistant_service as engine
    from app.services import user_service
    from app.services.supabase_client import get_supabase_client
    from app.services.redis_service import get_redis_client
    from app.services import inapp_chat_service as chat
    client=get_supabase_client();owner=None;sessions=[];documents=[];charges=[];checks=[]
    def check(name,passed,**details):
        assert passed,name
        checks.append(name);print(json.dumps({'check':name,'passed':True,**details}),flush=True)
    def request(method,path,**kwargs):
        response=getattr(http,method)(path,**kwargs)
        assert response.status_code<300,(path,response.status_code,response.text[:150])
        return response.json()
    try:
        account=client.auth.admin.create_user({'email':'kb-smoke-'+uuid.uuid4().hex+'@loadtest.soundinked.com',
            'password':secrets.token_urlsafe(32),'email_confirm':True})
        owner=account.user.id
        client.from_('profiles').update({'subscription_tier':'pro','sub_status':'active','sub_credits':100,
            'profile_completed':True,'terms_accepted':True,'timezone':'UTC','timezone_source':'user'}).eq('id',owner).execute()
        profile=client.from_('assistant_profiles').insert({'user_id':owner,'name':'Synthetic library smoke','mode':'voice','is_active':True}).execute().data[0]['id']
        app.dependency_overrides[require_auth]=lambda:{'sub':owner}
        app.dependency_overrides[require_api_key]=lambda:{'sub':owner}
        http=TestClient(app,headers={'origin':'https://soundinked.com'})
        files=[('files',(f'Quasar{i}.txt',f'Quasar{i}: workflow dashboard using React and PostgreSQL. Reduced processing time by 37%. Steps: collect details, validate, submit, confirm.'.encode(),'text/plain')) for i in range(17)]
        started=time.monotonic()
        uploaded=request('post',f'/api/assistant/profiles/{profile}/documents',files=files)
        check('17 files accepted through upload route',len(uploaded['results'])==17 and all('error' not in d for d in uploaded['results']))
        documents=[d['id'] for d in uploaded['results']]
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            listed=request('get',f'/api/assistant/profiles/{profile}/documents')['documents']
            if len(listed)==17 and all(d['status']=='ready' for d in listed):break
            time.sleep(1)
        else:raise AssertionError('Celery import did not finish within 60 seconds')
        check('real Celery indexing finished; documents remain disabled',all(not d['enabled'] for d in listed),seconds=round(time.monotonic()-started,2))
        enabled=request('post',f'/api/assistant/profiles/{profile}/documents/enable',json={'document_ids':documents,'enabled':True})
        check('batch enable updates only selected profile links',enabled['updated']==17)
        duplicate=request('post',f'/api/assistant/profiles/{profile}/documents',files=files[:1])
        check('HTTP duplicate import keeps original ID',duplicate['results'][0]['id']==documents[0] and duplicate['results'][0]['duplicate'])
        preview=request('get',f'/api/assistant/documents/{documents[0]}')
        check('owner preview returns full text','Steps: collect details, validate, submit, confirm.' in preview['content'])
        with patch.object(settings,'VOICE_TOOLS_ENABLED',False),patch.object(user_service,'consume_transcription_credit',side_effect=lambda uid,amount:charges.append((uid,amount))),patch.object(engine,'save_voice_ai_transcript',return_value='synthetic-saved'):
            opened=request('post','/api/chat/sessions',json={'profile_id':profile});sessions.append(opened['session_id'])
            check('opening session costs nothing',not charges)
            started=time.monotonic()
            answer=request('post',f"/api/chat/sessions/{sessions[0]}/turn",json={'message':'What technologies does Quasar0 use, and what improvement did it achieve?'})
            check('Luna answers from indexed documents with sources','react' in answer['reply'].lower() and '37' in answer['reply'] and bool(answer['sources']),seconds=round(time.monotonic()-started,2))
            catalogue=request('post',f"/api/chat/sessions/{sessions[0]}/turn",json={'message':'List all projects'})
            check('complete 17-document catalogue and charge-once',len(catalogue['sources'])==17 and len(charges)==1)
            request('post',f"/api/chat/sessions/{sessions[0]}/end")
            api_session=request('post','/api/v1/chat/sessions',json={'profile_id':profile});sessions.append(api_session['session_id'])
            reply=request('post',f"/api/v1/chat/sessions/{sessions[1]}/turn",json={'message':'Explain the Quasar1 workflow steps.'})
            check('public JSON text API returns grounded reply and flat charge',bool(reply['sources']) and reply['credits_charged']==1 and len(charges)==2)
            request('post',f"/api/v1/chat/sessions/{sessions[1]}/end")
        check('retired voice API has replacement link',http.post('/api/v1/voice-ai/sessions').status_code==410)
        doc=Document();doc.add_paragraph('Alex Example worked at Sample Co from 2021 to 2024. Skills Python and React. Reduced processing time by 30%. BSc Computing in 2020. Builds accessible applications.')
        data=io.BytesIO();doc.save(data);started=time.monotonic()
        cv=request('post',f'/api/assistant/profiles/{profile}/parse-cv',files={'file':('synthetic-cv.docx',data.getvalue(),'application/vnd.openxmlformats-officedocument.wordprocessingml.document')})
        check('CV upload still parses through Luna','Python' in cv['sections']['skills'],seconds=round(time.monotonic()-started,2))
        print(json.dumps({'checks_passed':len(checks),'billing':'captured only','external_actions':0}),flush=True)
    finally:
        app.dependency_overrides.pop(require_auth,None);app.dependency_overrides.pop(require_api_key,None)
        for sid in sessions:get_redis_client().delete(chat._skey(sid),chat._hkey(sid))
        if owner:
            client.auth.admin.delete_user(owner)
            print(json.dumps({'temporary_account_and_documents':'deleted'}),flush=True)


if __name__=='__main__':main()
