"""Quota outages and business-tool restrictions must fail closed."""
from unittest.mock import Mock
import pytest
from app.services import private_chat_usage as usage
from app.services.voice_tools import registry,ToolContext,ToolSpec

@pytest.mark.parametrize('code,status',[('monthly_chat_limit',403),('no_credits',402),('not_entitled',403),('session_not_found',404)])
def test_rpc_errors_are_safe(monkeypatch,code,status):
    rpc=Mock();rpc.rpc.return_value.execute.return_value.data={'error':code}
    monkeypatch.setattr(usage,'get_supabase_client',lambda:rpc)
    with pytest.raises(usage.ChatUsageError) as error:usage.usage('owner')
    assert error.value.status_code==status
    assert error.value.code==code
    rpc.rpc.assert_called_once_with('private_chat_usage',{'p_owner':'owner','p_session':None})

@pytest.mark.parametrize('bad',[None,[], 'unexpected'])
def test_malformed_usage_fails_closed(monkeypatch,bad):
    rpc=Mock();rpc.rpc.return_value.execute.return_value.data=bad
    monkeypatch.setattr(usage,'get_supabase_client',lambda:rpc)
    with pytest.raises(usage.ChatUsageError,match='temporarily unavailable'):usage.require_available('owner')

def test_billed_conversation_continues_at_cap(monkeypatch):
    monkeypatch.setattr(usage,'usage',lambda *a:{'billed':True,'remaining':0})
    assert usage.require_available('owner','session')['billed']

def test_new_conversation_is_denied_at_cap(monkeypatch):
    monkeypatch.setattr(usage,'usage',lambda *a:{'billed':False,'remaining':0})
    with pytest.raises(usage.ChatUsageError) as error:usage.require_available('owner')
    assert error.value.code=='monthly_chat_limit'

@pytest.mark.parametrize('attribute,value',[('_requires_booking',True),('_requires_connection','webhook')])
def test_private_tools_are_hidden_and_forged_invocation_is_denied(monkeypatch,attribute,value):
    handler=Mock(return_value='BOOKED')
    spec=ToolSpec('book','Book',{'type':'object'},handler)
    setattr(spec,attribute,value)
    utility=ToolSpec('clock','Time',{'type':'object'},lambda a,c:'12:00')
    monkeypatch.setattr(registry,'_REGISTRY',{'book':spec,'clock':utility})
    context=ToolContext(user_id='starter',channel='chat',extra={'personal_chat':True})
    assert [s.name for s in registry.get_tool_specs(context)]==['clock']
    assert 'require Pro' in registry.run_tool('book',{'personal_chat':False,'subscription_tier':'pro'},context)
    handler.assert_not_called()
    assert registry.run_tool('clock',{},context)=='12:00'
