"""Supabase client singleton initialized with service role key."""
import httpx
from supabase import ClientOptions, create_client

from app.config import settings

import threading
_local = threading.local()

def get_supabase_client():
    """Return a thread-local Supabase client instance to avoid thread contention across concurrent requests."""
    if not hasattr(_local, "client"):
        _local.client = create_client(
            settings.SUPABASE_URL,
            settings.SUPABASE_SERVICE_ROLE_KEY,
            options=ClientOptions(
                httpx_client=httpx.Client(timeout=30),
                postgrest_client_timeout=30,
                storage_client_timeout=30,
            ),
        )
    return _local.client

def get_supabase():
    """Return the thread-local lazily-initialized Supabase client (for auth routes)."""
    return get_supabase_client()


# Singleton instance — lazily initialized on first use
supabase = None
