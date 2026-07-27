-- Migration 24: per-user connections to outside systems.
--
-- Lets a customer's assistant reach something only they can authorise — an n8n
-- or Make workflow today, Cal.com and Google Calendar next. One row per
-- (user, provider).
--
-- secret_ciphertext holds a Fernet-encrypted JSON blob (a webhook URL and its
-- signing secret; later an API key or an OAuth refresh token). Encrypted rather
-- than plain because these are credentials that trigger real actions, and a
-- Postgres backup or a stray SELECT should not hand them over.
--
-- RLS is deny-all. The service-role backend bypasses it; the point is the
-- PUBLIC PostgREST Data API, which is internet-reachable with the anon key.
-- Reading this table there would enumerate every customer's integration
-- endpoints, and writing it would let anyone point another account's assistant
-- at a server they control.
--
-- Idempotent: safe to re-run.

CREATE TABLE IF NOT EXISTS public.user_connections (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id           uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    provider          text NOT NULL CHECK (provider IN ('webhook', 'calcom', 'google_calendar')),
    status            text NOT NULL DEFAULT 'active'
                      CHECK (status IN ('active', 'needs_reauth', 'revoked')),
    -- Shown in the dashboard so the owner can tell which endpoint this is
    -- without us decrypting anything: the URL's host, an account email, etc.
    account_label     text,
    secret_ciphertext text NOT NULL,
    -- Non-secret settings: which tools this connection answers, timeouts,
    -- Cal.com event type ids. Safe to read for display.
    config            jsonb NOT NULL DEFAULT '{}'::jsonb,
    last_used_at      timestamptz,
    last_error        text,
    created_at        timestamptz DEFAULT now(),
    updated_at        timestamptz DEFAULT now(),
    CONSTRAINT user_connections_user_provider_key UNIQUE (user_id, provider)
);

CREATE INDEX IF NOT EXISTS idx_user_connections_user_id
    ON public.user_connections (user_id);

ALTER TABLE public.user_connections ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS user_connections_no_public ON public.user_connections;
CREATE POLICY user_connections_no_public ON public.user_connections
    USING (false) WITH CHECK (false);
