"""Creator API access must not unlock Pro Chat API via the private-chat gate."""
import asyncio
import pytest
from fastapi import HTTPException
from app.routes import api_v1

@pytest.mark.parametrize('tier',['free','starter','creator'])
def test_api_chat_stays_pro_for_both_lifecycle_actions(monkeypatch,tier):
    monkeypatch.setattr('app.services.user_service.get_user_profile',lambda uid:{'subscription_tier':tier})
    user={'sub':'synthetic'}
    for coro in [api_v1.api_chat_start(api_v1.ChatStartRequest(),user),api_v1.api_chat_turn('fake',api_v1.ChatTurnRequest(message='Hello'),user)]:
        with pytest.raises(HTTPException) as error:asyncio.run(coro)
        assert error.value.status_code==403
