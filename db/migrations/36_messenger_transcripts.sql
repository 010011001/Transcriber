-- Migration 36: keep Messenger conversations, when the owner asks for them.
--
-- Messenger conversations lived only in Redis under a 24h TTL and then went.
-- The owner could see that someone had messaged, and never what was said —
-- which is the single most useful thing a Page bot produces. "What do people
-- actually ask us?" is how an owner learns what to put in their knowledge base.
--
-- OFF BY DEFAULT, exactly like the widget. These are third parties' messages
-- and the Page owner is their data controller, so the decision to retain them
-- — and the duty to disclose it — is theirs to make, not ours to assume.
--
-- source_type gains 'messenger' rather than reusing 'widget_chat'. They are
-- different audiences reaching the same assistant, and merging them makes
-- "how is my Facebook Page doing?" unanswerable at a glance — the same reason
-- widget_chat was kept separate from voice_ai when the widget shipped.

ALTER TABLE public.messenger_pages
    ADD COLUMN IF NOT EXISTS store_conversations boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN public.messenger_pages.store_conversations IS
    'Owner opted in to keeping Messenger transcripts. Off by default: these are '
    'their visitorsّ messages and the disclosure duty is theirs.';

ALTER TABLE public.transcriptions
    DROP CONSTRAINT IF EXISTS transcriptions_source_type_check;

ALTER TABLE public.transcriptions
    ADD CONSTRAINT transcriptions_source_type_check
    CHECK (source_type = ANY (ARRAY[
        'file'::text,
        'url'::text,
        'live'::text,
        'voice_ai'::text,
        'widget_chat'::text,
        'messenger'::text
    ]));

COMMENT ON CONSTRAINT transcriptions_source_type_check ON public.transcriptions IS
    'Keep in step with the source_type values services actually write. This list '
    'and the application are separate and drift silently — migration 35 was '
    'needed for exactly that reason on user_connections.provider.';
