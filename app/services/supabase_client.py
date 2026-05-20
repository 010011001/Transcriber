"""Supabase client factory initialized with service role key."""
import threading
from supabase import create_client
from app.config import settings

_local = threading.local()

def get_supabase_client():
    """Return a thread-local Supabase client instance."""
    if not hasattr(_local, 'client'):
        _local.client = create_client(
            settings.SUPABASE_URL,
            settings.SUPABASE_SERVICE_ROLE_KEY,
        )
    return _local.client

def get_supabase():
    """Return a clean Supabase client instance."""
    return get_supabase_client()

supabase = None
