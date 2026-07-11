"""Supabase client factory.

Two clients with distinct responsibilities:

get_supabase_client()
    SERVICE_ROLE key. Thread-local cached. Use for all database
    operations (SELECT, INSERT, UPDATE, DELETE). Bypasses RLS by design.
    NEVER call .auth.sign_in / .auth.sign_up / .auth.sign_out on this
    client — those mutate in-memory JWT state shared across all requests
    on the same thread, causing RLS to reject other users' queries.

get_auth_client()
    ANON key. Fresh instance on every call. Use ONLY for auth operations:
    sign_in_with_password, sign_up, sign_out.
    Fresh per call = no shared JWT state between concurrent users.
"""
import threading
from supabase import create_client
from supabase.lib.client_options import SyncClientOptions
from app.config import settings

_local = threading.local()


def get_supabase_client():
    """Thread-local SERVICE_ROLE client for database operations only."""
    if not hasattr(_local, "client"):
        _local.client = create_client(
            settings.SUPABASE_URL,
            settings.SUPABASE_SERVICE_ROLE_KEY,
        )
    return _local.client


def get_auth_client():
    """Fresh ANON key client for auth operations only.

    Intentionally not cached. supabase-py stores session JWT in instance
    memory — a cached instance mutated by sign_in_with_password() leaks
    one user's JWT to all subsequent requests on the same thread.

    flow_type="implicit" (supabase-py defaults to "pkce"): PKCE keeps the
    code_verifier inside the client instance that built the authorize URL,
    which a fresh-per-call client throws away — the OAuth code exchange at
    /auth/callback could then never succeed. Implicit returns tokens in the
    redirect hash, which the SPA exchanges for httpOnly cookies server-side.
    """
    return create_client(
        settings.SUPABASE_URL,
        settings.SUPABASE_ANON_KEY,
        options=SyncClientOptions(flow_type="implicit"),
    )


def get_supabase():
    """Legacy alias. Use get_supabase_client() for new code."""
    return get_supabase_client()


supabase = None
