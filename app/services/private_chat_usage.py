"""Durable private-chat allowance and atomic first-reply billing."""
import logging

from app.services.supabase_client import get_supabase_client

logger=logging.getLogger(__name__)


class ChatUsageError(Exception):
    def __init__(self,code,message,status=503):
        self.code,self.status_code=code,status
        super().__init__(message)


def _result(function,owner,session=None):
    args={'p_owner':owner,'p_session':session}
    try:
        data=get_supabase_client().rpc(function,args).execute().data
        if not isinstance(data,dict): raise ValueError('Invalid usage response')
    except Exception:
        logger.warning('Private chat usage unavailable')
        raise ChatUsageError('usage_unavailable','Chat billing is temporarily unavailable. Please retry.') from None
    error=data.get('error')
    if error:
        messages={
            'not_entitled':('Private Chat Assistant requires Starter, Creator, Pro or an active trial.',403),
            'monthly_chat_limit':('Your monthly private chat allowance is used up. Continue an existing chat, wait for the next UTC calendar month, or upgrade.',403),
            'no_credits':('You need a trial, subscription or add-on credit to start a conversation.',402),
            'session_not_found':('That conversation could not be found.',404),
        }
        message,status=messages.get(error,('Chat billing is temporarily unavailable. Please retry.',503))
        raise ChatUsageError(error,message,status)
    return data


def usage(owner,session=None):
    return _result('private_chat_usage',owner,session)


def require_available(owner,session=None):
    current=usage(owner,session)
    if not current.get('billed') and current.get('remaining')==0:
        raise ChatUsageError('monthly_chat_limit','Your monthly private chat allowance is used up. Continue an existing chat, wait for the next UTC calendar month, or upgrade.',403)
    return current


def charge(owner,session):
    from app.services.redis_service import redis_lock
    # Match the existing credit writer lock, fail closed on contention/outage.
    try:
        with redis_lock(f'lock:user_credits:{owner}',ttl=30,retries=250,interval=.1,
                        busy_message='Credit system busy. Please retry.'):
            return float(_result('charge_private_chat',owner,session)['charged'])
    except ChatUsageError:
        raise
    except Exception:
        raise ChatUsageError('usage_unavailable','Chat billing is temporarily unavailable. Please retry.') from None
