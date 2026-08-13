-- Migration 35: let user_connections hold a Facebook connection.
--
-- Migration 34 created messenger_pages and the Python PROVIDERS tuple gained
-- 'facebook', but the database keeps its OWN allowlist on user_connections.
-- The two disagreed, so connecting a Page failed at the very last write with
-- a constraint violation — after Facebook had already been called and the Page
-- subscribed to our webhook.
--
-- Caught by an end-to-end test rather than by the unit suite, which stubs
-- Supabase and therefore cannot see a check constraint. Worth remembering: a
-- provider list that lives in two places will drift, and only a real insert
-- proves they agree.

ALTER TABLE public.user_connections
    DROP CONSTRAINT IF EXISTS user_connections_provider_check;

ALTER TABLE public.user_connections
    ADD CONSTRAINT user_connections_provider_check
    CHECK (provider = ANY (ARRAY[
        'webhook'::text,
        'calcom'::text,
        'google_calendar'::text,
        'facebook'::text
    ]));

COMMENT ON CONSTRAINT user_connections_provider_check ON public.user_connections IS
    'Keep in step with connection_service.PROVIDERS — the app list and this one '
    'are separate and will drift silently otherwise.';
