"""Supabase client singleton initialized with service role key."""
import httpx
from supabase import ClientOptions, create_client

from app.config import settings

_client = None


def get_supabase_client():
    """Return the reusable Supabase client instance."""
    global _client
    if _client is None:
        _client = create_client(
            settings.SUPABASE_URL,
            settings.SUPABASE_SERVICE_ROLE_KEY,
            options=ClientOptions(
                httpx_client=httpx.Client(timeout=30),
                postgrest_client_timeout=30,
                storage_client_timeout=30,
            ),
        )
    return _client


def get_supabase():
    """Return the lazily-initialized Supabase client (for auth routes)."""
    return get_supabase_client()


# Singleton instance — lazily initialized on first use
supabase = None
