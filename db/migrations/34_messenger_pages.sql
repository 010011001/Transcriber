-- Migration 34: Facebook Pages connected to an assistant.
--
-- WHY A TABLE AND NOT user_connections.config. Every other provider is looked
-- up BY USER — "does Reymark have Cal.com connected?" — and user_connections
-- is indexed for exactly that. Messenger inverts it: a webhook arrives from
-- Meta carrying only a Page id, and we have to find the owner from it, on
-- every single inbound message. That lookup has to be indexed and unique, and
-- a JSON blob on another table can be neither.
--
-- The uniqueness matters beyond speed. One Page must map to exactly one
-- account, or two customers could both claim the same Page and a stranger's
-- message would be answered by whichever row happened to come back first.
-- The constraint makes that impossible rather than unlikely.
--
-- The page access token lives in user_connections.secret_ciphertext with the
-- rest of the encrypted credentials, NOT here. This table holds only what the
-- webhook needs to route: which Page, whose account, still active?

CREATE TABLE IF NOT EXISTS public.messenger_pages (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    -- Meta's Page id. Text, not bigint: they are opaque identifiers that
    -- happen to look numeric today, and arrive as strings in the webhook.
    page_id         text NOT NULL,
    page_name       text,
    -- Which assistant answers. Null falls back to the account's active voice
    -- profile, so connecting a Page works before anyone picks a persona.
    profile_id      uuid REFERENCES public.assistant_profiles(id) ON DELETE SET NULL,
    -- The owner's off switch, independent of deleting the connection.
    enabled         boolean NOT NULL DEFAULT true,
    connected_at    timestamptz NOT NULL DEFAULT now(),
    last_message_at timestamptz,
    last_error      text,
    CONSTRAINT messenger_pages_page_id_key UNIQUE (page_id)
);

-- The hot path: one lookup per inbound message.
CREATE INDEX IF NOT EXISTS messenger_pages_page_id_idx
    ON public.messenger_pages (page_id) WHERE enabled;

-- The owner's settings screen.
CREATE INDEX IF NOT EXISTS messenger_pages_user_id_idx
    ON public.messenger_pages (user_id);

ALTER TABLE public.messenger_pages ENABLE ROW LEVEL SECURITY;

-- Same posture as the rest of the schema: the API reaches Postgres with the
-- service role and filters by user_id in Python; RLS is the backstop for the
-- public Data API, where a user may only ever see their own row.
DROP POLICY IF EXISTS messenger_pages_owner ON public.messenger_pages;
CREATE POLICY messenger_pages_owner ON public.messenger_pages
    FOR ALL USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

COMMENT ON TABLE public.messenger_pages IS
    'Facebook Pages wired to an assistant. Page id -> owner, resolved on every '
    'inbound webhook. Access tokens live encrypted in user_connections.';
