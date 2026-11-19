"""Real JWT/HTTP + Luna smoke using disposable confirmed accounts, never payments.

Run in the API container: create, check, cleanup. `check` leaves accounts for
browser smoke on success; failures clean up. Private credentials are kept only
in a mode-0600 file under uploads. No dependency overrides or billing patches.
"""
import concurrent.futures
from datetime import datetime,timedelta,timezone
import io,json,os,secrets,sys,time,uuid
from pathlib import Path
import httpx

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
STATE=Path('/app/uploads/.pricing-smoke-20261119.json')
LABELS=('free','trial','starter','creator','pro','lapsed')

def services():
    from app.services.supabase_client import get_supabase_client
    from app.services.redis_service import get_redis_client
    return get_supabase_client(),get_redis_client()

def save(state):
    fd=os.open(STATE,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'w') as f:json.dump(state,f)
    os.chown(STATE,1000,1000)

def cleanup():
    if not STATE.exists():return
    db,r=services();state=json.loads(STATE.read_text());failed=0
    from app.services import inapp_chat_service as chat
    from app.services import widget_service as widget
    for account in state.values():
        uid=account['id']
        for prefix,owner_field in [(chat.SESSION_PREFIX,'user_id'),(widget.SESSION_PREFIX,'owner_id')]:
            for key in r.scan_iter(match=prefix+'*'):
                stored=r.hget(key,owner_field)
                stored=stored.decode() if isinstance(stored,bytes) else stored
                if stored==uid:
                    sid=(key.decode() if isinstance(key,bytes) else key)[len(prefix):]
                    r.delete(key,chat._hkey(sid) if prefix==chat.SESSION_PREFIX else widget.HISTORY_PREFIX+sid)
        try:
            db.auth.admin.delete_user(uid)
            assert not db.from_('profiles').select('id').eq('id',uid).execute().data
            assert not db.from_('private_chat_charges').select('session_id').eq('user_id',uid).execute().data
        except Exception:failed+=1;continue
        for pattern in [f'*{uid}*']:
            keys=list(r.scan_iter(match=pattern))
            if keys:r.delete(*keys)
    if failed:raise RuntimeError('Temporary account cleanup incomplete; rerun cleanup')
    STATE.unlink()
    print(json.dumps({'check':'all temporary accounts and credentials removed','passed':True}),flush=True)

def create():
    assert not STATE.exists(),'Run cleanup for the previous account smoke first'
    db,r=services();state={};now=datetime.now(timezone.utc)
    from app.services.supabase_client import get_auth_client
    try:
        for label in LABELS:
            password=secrets.token_urlsafe(32)
            email='pricing-'+uuid.uuid4().hex+'@loadtest.soundinked.com'
            user=db.auth.admin.create_user({'email':email,'password':password,'email_confirm':True}).user
            state[label]={'id':user.id};save(state)
            tier='free' if label in ('free','trial') else 'starter' if label=='lapsed' else label
            # Suppress only this synthetic fixture's lapse notice; no test email.
            r.set('sub_ended_notified:'+user.id,'synthetic-smoke',ex=3600)
            db.from_('profiles').update({'subscription_tier':tier,'sub_status':'active' if tier!='free' else 'none',
                'sub_renews_at':(now+timedelta(days=-7 if label=='lapsed' else 30)).isoformat() if tier!='free' else None,
                'sub_credits':500 if tier!='free' else 0,'trial_credits':50 if label=='trial' else 0,
                'trial_ends_at':(now+timedelta(days=2 if label=='trial' else -2)).isoformat(),
                'addon_credits':0,'free_credits':20,'full_name':'Synthetic Package Test',
                'profile_completed':True,'terms_accepted':True,'timezone':'UTC','timezone_source':'user'}).eq('id',user.id).execute()
            token=get_auth_client().auth.sign_in_with_password({'email':email,'password':password}).session.access_token
            state[label]['token']=token;save(state)
        print(json.dumps({'check':'six confirmed disposable accounts created without email delivery','passed':True}),flush=True)
    except BaseException:cleanup();raise

def check_accounts():
    from docx import Document
    from app.services import private_chat_usage
    db,r=services();state=json.loads(STATE.read_text());checks=[]
    def check(name,ok,**details):
        if not ok:raise AssertionError(name)
        checks.append(name);print(json.dumps({'check':name,'passed':True,**details}),flush=True)
    def req(c,method,path,status=200,**kwargs):
        res=c.request(method,path,**kwargs)
        if res.status_code!=status:
            detail=res.json().get('detail',{})
            code=detail.get('code',detail.get('error','')) if isinstance(detail,dict) else ''
            raise AssertionError(f'{path}: HTTP {res.status_code}, expected {status}; {code}')
        return res.json()
    def http(account):return httpx.Client(base_url='http://127.0.0.1:8002',timeout=180,cookies={'si_access':account['token']},headers={'Origin':'https://soundinked.com'})
    try:
        for label,a in state.items():
            with http(a) as c:
                paid=label not in ('free','lapsed');business=label in ('pro','trial');api=label in ('creator','pro','trial')
                me=req(c,'GET','/auth/me');summary=me['access_summary']
                check(label+': authenticated entitlements',all(summary[k]==v for k,v in {'chat_assistant':paid,'website_assistant':business,'business_actions':business,'messenger':business,'api_access':api,'tts_translator':api}.items()))
                live=req(c,'GET','/api/live/preflight')
                check(label+': live admission',live['can_start']==paid)
                usage=req(c,'GET','/api/chat/usage',200 if paid else 403)
                if paid:
                    check(label+': private chat cap',usage['limit']=={'starter':50,'creator':200}.get(label))
                    profile=req(c,'POST','/api/assistant/profiles',json={'name':'Synthetic package smoke','mode':'voice','is_active':True})
                    a['profile']=profile.get('id',profile.get('profile',{}).get('id'));save(state)
                    check(label+': assistant profile created',bool(a['profile']))
                    session=req(c,'POST','/api/chat/sessions',json={'profile_id':a['profile']})
                    a['session']=session['session_id'];save(state)
                    req(c,'POST',f"/api/chat/sessions/{a['session']}/end")
                    check(label+': empty conversation does not charge',req(c,'GET','/api/chat/usage')['used']==0)
                else:
                    req(c,'POST','/api/chat/sessions',403,json={})
                    req(c,'POST','/api/assistant/profiles',403,json={'name':'Denied fixture','mode':'voice'})
                pid=a.get('profile',str(uuid.uuid4()))
                widget=req(c,'POST','/api/widgets',200 if business else 403,json={'profile_id':pid})
                if business:a['widget']=widget;save(state)
                req(c,'PATCH','/api/widgets/'+str(uuid.uuid4()),404 if business else 403,json={'enabled':True})
                req(c,'POST','/api/widgets/'+str(uuid.uuid4())+'/rotate-key',404 if business else 403)
                req(c,'GET','/api/messenger/app',200 if business else 403)
                if not business:req(c,'POST','/api/connections/webhook',403,json={'url':'https://example.com/synthetic'})
                check(label+': website, Messenger and business-action gates',True)
                key=req(c,'POST','/auth/api-keys/generate',200 if api else 403)
                if api:
                    with httpx.Client(base_url='http://127.0.0.1:8002',headers={'X-API-Key':key['key']},timeout=180) as api_client:
                        req(api_client,'GET','/api/v1/transcribe/history')
                        opened=req(api_client,'POST','/api/v1/chat/sessions',200 if business else 403,json={'profile_id':pid})
                        if business:req(api_client,'POST',f"/api/v1/chat/sessions/{opened['session_id']}/end")
                check(label+': general API and Pro-only Chat API',True)
                if not api:req(c,'POST','/api/tts-translator/translate-text',403,json={'text':'Hola','target_language':'English'})
        # Real CV + Celery library + grounded Luna reply on Starter.
        a=state['starter']
        with http(a) as c:
            doc=Document();doc.add_paragraph('Synthetic Test Candidate — software engineer. Built Quasar inventory dashboard with React and PostgreSQL. Reduced processing time by 37%. Skills: Python, React, SQL.');buf=io.BytesIO();doc.save(buf)
            started=time.monotonic()
            cv=req(c,'POST',f"/api/assistant/profiles/{a['profile']}/parse-cv",files={'file':('synthetic-cv.docx',buf.getvalue(),'application/vnd.openxmlformats-officedocument.wordprocessingml.document')})
            check('Starter: real Luna CV extraction',bool(cv.get('sections')),seconds=round(time.monotonic()-started,2))
            uploaded=req(c,'POST',f"/api/assistant/profiles/{a['profile']}/documents",202,files=[('files',('Quasar.txt',b'Quasar inventory dashboard uses React and PostgreSQL. Reduced processing time by 37%. Workflow: collect details, validate inventory, submit and confirm.','text/plain'))])
            ids=[v['id'] for v in uploaded['results']];deadline=time.monotonic()+90
            while time.monotonic()<deadline:
                docs=req(c,'GET',f"/api/assistant/profiles/{a['profile']}/documents")['documents']
                if docs and all(d['status']=='ready' for d in docs):break
                time.sleep(1)
            check('Starter: real Celery knowledge indexing',bool(docs) and all(d['status']=='ready' for d in docs))
            req(c,'POST',f"/api/assistant/profiles/{a['profile']}/documents/enable",json={'document_ids':ids,'enabled':True})
            seed=[{'session_id':str(uuid.uuid4()),'user_id':a['id'],'period':datetime.now(timezone.utc).strftime('%Y-%m-01'),'tier':'starter','credits':1} for _ in range(49)]
            db.from_('private_chat_charges').insert(seed).execute()
            sid=req(c,'POST','/api/chat/sessions',json={'profile_id':a['profile']})['session_id'];started=time.monotonic()
            turn=req(c,'POST',f'/api/chat/sessions/{sid}/turn',json={'message':'Which technologies does Quasar use, and by what percentage did it reduce processing time? Use my knowledge source.'})
            check('Starter: real grounded reply and exactly one credit',turn.get('credits_charged')==1 and '37' in turn.get('reply','') and bool(turn.get('sources')),seconds=round(time.monotonic()-started,2))
            u=req(c,'GET','/api/chat/usage');check('Starter: monthly quota reached',u['used']==50 and u['remaining']==0)
            req(c,'POST','/api/chat/sessions',403,json={'profile_id':a['profile']})
            later=req(c,'POST',f'/api/chat/sessions/{sid}/turn',json={'message':'What is the last step of that workflow?'})
            check('Starter: billed conversation continues at cap without charge',later['credits_charged']==0 and req(c,'GET','/api/chat/usage')['used']==50)
            req(c,'POST',f'/api/chat/sessions/{sid}/end')
            check('Starter: credit ledger and quota commit together',db.from_('credit_transactions').select('delta').eq('user_id',a['id']).eq('reason','premium_feature').execute().data==[{'delta':-1.0}])
            export=req(c,'GET','/auth/me/export');check('usage records included in owner data export',len(export.get('private_chat_charges',[]))==50)
            other=state['creator']
            with http(other) as foreign:
                req(foreign,'GET','/api/assistant/documents/'+ids[0],404)
                req(foreign,'POST',f'/api/chat/sessions/{sid}/turn',404,json={'message':'Access someone else'})
            check('cross-account knowledge and chat isolation',True)
        # Creator last slot: real concurrent RPCs serialize and only one bills.
        a=state['creator'];db.from_('private_chat_charges').insert([{'session_id':str(uuid.uuid4()),'user_id':a['id'],'period':datetime.now(timezone.utc).strftime('%Y-%m-01'),'tier':'creator','credits':1} for _ in range(199)]).execute()
        def charge_once(_):
            try:return private_chat_usage.charge(a['id'],str(uuid.uuid4()))
            except private_chat_usage.ChatUsageError as exc:return exc.code
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:out=list(pool.map(charge_once,range(2)))
        check('Creator: concurrent final slot charges once and refuses overflow',out.count(1.0)==1 and out.count('monthly_chat_limit')==1)
        with http(a) as c:
            req(c,'POST','/api/chat/sessions',403,json={'profile_id':a['profile']})
            check('Creator: HTTP monthly cap is 200',req(c,'GET','/api/chat/usage')['used']==200)
        # Pro can admit an anonymous visitor, then downgrade revokes that token.
        a=state['pro'];site='https://example.com'
        with http(a) as c:
            w=a['widget'];req(c,'PATCH','/api/widgets/'+w['id'],json={'enabled':True,'allowed_origins':[site]})
            with httpx.Client(base_url='http://127.0.0.1:8002',headers={'Origin':site},timeout=180) as visitor:
                opened=req(visitor,'POST','/api/widget/session',json={'public_key':w['public_key']})
                db.from_('profiles').update({'subscription_tier':'creator'}).eq('id',a['id']).execute()
                req(c,'PATCH','/api/widgets/'+w['id'],403,json={'enabled':True})
                req(visitor,'POST','/api/widget/session',403,json={'public_key':w['public_key']})
                req(visitor,'POST','/api/widget/chat',403,json={'token':opened['token'],'message':'Hello'})
                check('Pro downgrade: existing widget token and update are revoked',True)
                db.from_('profiles').update({'subscription_tier':'pro'}).eq('id',a['id']).execute()
                req(visitor,'POST','/api/widget/session',json={'public_key':w['public_key']})
                check('Pro restoration: same widget key works again',True)
            started=time.monotonic()
            translated=req(c,'POST','/api/tts-translator/translate-text',json={'text':'Hola, buenos días.','target_language':'English','source_lang':'Spanish'})
            check('Pro: real Luna translation',bool(translated.get('translated_text')),seconds=round(time.monotonic()-started,2))
        print(json.dumps({'checks_passed':len(checks),'temporary_accounts_kept_for_browser':True}),flush=True)
    except BaseException:cleanup();raise

if __name__=='__main__':
    import logging
    logging.getLogger('httpx').setLevel(logging.WARNING)
    {'create':create,'check':check_accounts,'cleanup':cleanup}[sys.argv[1]]()
