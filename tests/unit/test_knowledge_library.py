import asyncio
import io
from unittest.mock import MagicMock
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.services import knowledge_library as kb
from app.services import assistant_ownership as ownership
from app.services import inapp_chat_service as chat

OWNER='11111111-1111-4111-8111-111111111111'
PROFILE='22222222-2222-4222-8222-222222222222'


def client_with(rows):
    client=MagicMock();client.from_.return_value=client
    for name in ('select','eq','limit','order','update','delete','upsert'):
        getattr(client,name).return_value=client
    client.execute.return_value=MagicMock(data=rows)
    return client


def test_foreign_profile_rejected_before_greeting_or_session(monkeypatch,fake_redis):
    client=client_with([]);monkeypatch.setattr(ownership,'get_supabase_client',lambda:client)
    greeting=MagicMock();monkeypatch.setattr(chat,'_greeting_for',greeting)
    with pytest.raises(chat.ChatError) as error:
        asyncio.run(chat.start_session(OWNER,PROFILE))
    assert error.value.status_code==404
    greeting.assert_not_called();assert fake_redis.dbsize()==0
    assert ('user_id',OWNER) in [c.args for c in client.eq.call_args_list]


def test_unknown_profile_is_indistinguishable(monkeypatch):
    client=client_with([]);monkeypatch.setattr(ownership,'get_supabase_client',lambda:client)
    for pid in (PROFILE,'not-a-uuid'):
        with pytest.raises(ValueError,match='Assistant not found'):
            ownership.require_owned_assistant(OWNER,pid)


def test_owned_coach_profile_is_not_a_published_assistant(monkeypatch):
    monkeypatch.setattr(ownership,'get_supabase_client',lambda:client_with([{'id':PROFILE,'mode':'interview'}]))
    with pytest.raises(ValueError):ownership.require_owned_assistant(OWNER,PROFILE)


@pytest.mark.parametrize('filename,raw',[('a.exe',b'text'),('a.txt',b''),('a.txt',b'\xff\xfe'),('a.txt',b'x'*(kb.MAX_FILE_BYTES+1))])
def test_invalid_documents_are_rejected(filename,raw):
    with pytest.raises(ValueError):kb.extract_text(filename,raw)


def test_utf8_markdown_and_docx_extract_without_model():
    assert kb.extract_text('a.txt',b'\xef\xbb\xbfHello\r\nworld\x00')=='Hello\nworld'
    assert kb.extract_text('a.md',b'# Workflow\n1. Collect details')=='# Workflow\n1. Collect details'
    from docx import Document
    doc=Document();doc.add_paragraph('Atlas is an inventory project built with React.')
    data=io.BytesIO();doc.save(data)
    assert 'Atlas' in kb.extract_text('cv.docx',data.getvalue())


def test_chunks_preserve_every_character_and_step_order():
    text='\n'.join(f'Step {i}: '+('workflow detail '*120) for i in range(12))
    chunks=kb.chunks_for(text)
    assert len(chunks)>4 and all(len(c['content'])<=2000 for c in chunks)
    rebuilt=chunks[0]['content']
    for chunk in chunks[1:]:rebuilt+=chunk['content'][250:]
    assert rebuilt==text
    assert [c['ordinal'] for c in chunks]==list(range(len(chunks)))


def test_search_uses_owner_and_selected_profile(monkeypatch):
    monkeypatch.setattr(kb,'require_owned_assistant',lambda *a:None)
    monkeypatch.setattr(kb,'list_documents',lambda *a:[{'id':'d1','enabled':True,'revision':1}])
    client=client_with([]);client.rpc.return_value=client
    client.execute.return_value=MagicMock(data={'total':1,'hits':[{'document_id':'d1','title':'Atlas','ordinal':0,'passage':'React inventory','whole_document':'Atlas is a React inventory project.'}]})
    monkeypatch.setattr(kb,'get_supabase_client',lambda:client)
    result=kb.prepare_context(OWNER,PROFILE,'Tell me about Atlas',[])
    assert 'React inventory' in result['text']
    params=client.rpc.call_args.args[1]
    assert params['p_owner']==OWNER and params['p_profile']==PROFILE
    assert result['sources']==[{'id':'d1','title':'Atlas'}]


def test_catalogue_lists_all_17_sources_and_excludes_disabled(monkeypatch):
    monkeypatch.setattr(kb,'require_owned_assistant',lambda *a:None)
    docs=[{'id':str(i),'title':f'Project {i}','enabled':True,'revision':1} for i in range(17)]
    docs.append({'id':'private','title':'Disabled project','enabled':False,'revision':1})
    client=client_with([]);client.rpc.return_value=client
    client.execute.return_value=MagicMock(data={'total':17,'hits':[{'document_id':d['id'],'title':d['title']} for d in docs if d['enabled']]})
    monkeypatch.setattr(kb,'get_supabase_client',lambda:client)
    result=kb.prepare_context(OWNER,PROFILE,'List all my projects',[])
    assert 'showing 17 of 17' in result['text']
    assert len(result['sources'])==17 and 'Disabled project' not in result['text']


def test_no_enabled_docs_produce_no_evidence(monkeypatch):
    monkeypatch.setattr(kb,'require_owned_assistant',lambda *a:None)
    monkeypatch.setattr(kb,'list_documents',lambda *a:[{'enabled':False,'revision':1},{'enabled':True,'revision':0}])
    client=client_with([]);client.rpc.return_value=client
    client.execute.return_value=MagicMock(data={'total':0,'hits':[]})
    monkeypatch.setattr(kb,'get_supabase_client',lambda:client)
    assert kb.prepare_context(OWNER,PROFILE,'Atlas',[])=={'text':'','sources':[]}
    assert client.rpc.call_args.args[1]['p_owner']==OWNER


def test_bulk_enable_never_updates_foreign_or_other_profile_links(monkeypatch):
    from app.routes import knowledge_library as routes
    app=FastAPI();app.include_router(routes.router)
    app.dependency_overrides[routes.gate]=lambda:{'sub':OWNER}
    monkeypatch.setattr(routes,'require_owned_assistant',lambda *args:None)
    client=client_with([{'document_id':PROFILE}]);client.in_.return_value=client
    monkeypatch.setattr(routes,'get_supabase_client',lambda:client)
    response=TestClient(app).post(f'/api/assistant/profiles/{PROFILE}/documents/enable',json={'document_ids':[PROFILE],'enabled':True})
    assert response.status_code==200 and response.json()['updated']==1
    assert ('user_id',OWNER) in [call.args for call in client.eq.call_args_list]
    assert ('profile_id',PROFILE) in [call.args for call in client.eq.call_args_list]


def test_retrieval_is_in_grounded_reply_and_sources(monkeypatch):
    from app.services import assistant_service as engine
    from app.services.voice_tools import ToolContext
    monkeypatch.setattr(engine.settings,'KNOWLEDGE_LIBRARY_ENABLED',True)
    monkeypatch.setattr(engine.settings,'VOICE_TOOLS_ENABLED',False)
    monkeypatch.setattr(kb,'prepare_context',lambda *a:{'text':'Atlas reduced latency by 30%.','sources':[{'id':'d1','title':'Atlas'}]})
    captured=[]
    def reply(text,history,persona,*args):captured.append(persona);return 'Atlas reduced latency by 30%.'
    monkeypatch.setattr(engine,'_generate_reply_sync',reply)
    context=ToolContext(user_id=OWNER,profile_id=PROFILE,channel='chat')
    result=asyncio.run(engine.generate_reply('What did Atlas improve?',[],'Portfolio assistant.',channel='chat',tool_context=context))
    assert '30%' in result and 'Atlas reduced latency by 30%' in captured[0]
    assert context.extra['knowledge_sources'][0]['title']=='Atlas'


def test_catalogue_uses_complete_database_list_without_model_omissions(monkeypatch):
    from app.services import assistant_service as engine
    from app.services.voice_tools import ToolContext
    monkeypatch.setattr(engine.settings,'KNOWLEDGE_LIBRARY_ENABLED',True)
    monkeypatch.setattr(kb,'prepare_context',lambda *a:{'text':'Complete catalogue: Atlas, Quasar.','catalogue':True,'sources':[{'id':'a','title':'Atlas'},{'id':'q','title':'Quasar'}]})
    generate=MagicMock(side_effect=AssertionError('Catalogue must not be summarized by a model'))
    monkeypatch.setattr(engine,'_generate_reply_sync',generate)
    context=ToolContext(user_id=OWNER,profile_id=PROFILE,channel='chat')
    result=asyncio.run(engine.generate_reply('List all projects',[],'',channel='chat',tool_context=context))
    assert result=='Complete catalogue: Atlas, Quasar.' and len(context.extra['knowledge_sources'])==2
    generate.assert_not_called()


def test_import_error_is_visible_per_file_and_never_enqueued(monkeypatch):
    from app.routes import knowledge_library as routes
    app=FastAPI();app.include_router(routes.router)
    app.dependency_overrides[routes.gate]=lambda:{'sub':OWNER}
    monkeypatch.setattr(routes,'require_owned_assistant',lambda *a:None)
    queue=MagicMock();monkeypatch.setattr(routes,'enqueue',queue)
    response=TestClient(app).post(f'/api/assistant/profiles/{PROFILE}/documents',files=[('files',('bad.exe',b'executable','application/octet-stream'))])
    assert response.status_code==202 and 'error' in response.json()['results'][0]
    queue.assert_not_called()


def test_retired_voice_websocket_never_acquires_speech(monkeypatch):
    from app.config import settings
    from app.routes import voice_agent,widget_voice
    monkeypatch.setattr(settings,'ASSISTANT_VOICE_ENABLED',False)
    app=FastAPI();app.include_router(voice_agent.router);app.include_router(widget_voice.router)
    for path in ('/ws/voice-agent','/ws/widget-voice'):
        with TestClient(app).websocket_connect(path) as socket:
            assert 'retired' in socket.receive_json()['message'].lower()


def test_widget_mode_is_chat_when_voice_retired(monkeypatch):
    from app.services import widget_service
    monkeypatch.setattr(widget_service.settings,'ASSISTANT_VOICE_ENABLED',False)
    assert widget_service.widget_mode({'mode':'voice','voice_enabled':True})=='chat'
