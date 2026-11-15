"""Owner checks before assistant greetings, reference material or tools are read."""
import uuid
from app.services.supabase_client import get_supabase_client


def require_owned_assistant(user_id: str, profile_id: str | None):
    if not profile_id:
        return None
    try:
        profile_id = str(uuid.UUID(str(profile_id)))
    except ValueError:
        raise ValueError('Assistant not found') from None
    rows = (get_supabase_client().from_('assistant_profiles').select('id,mode')
            .eq('id', profile_id).eq('user_id', user_id).limit(1).execute().data or [])
    if not rows or rows[0]['mode'] != 'voice':
        raise ValueError('Assistant not found')
    return rows[0]
