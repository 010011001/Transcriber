-- Migration 23: separate widget-chat transcripts, and a dedicated
-- Voice/Chat AI webhook.
--
-- 1. source_type 'widget_chat'
--    Widget conversations were being stored as 'voice_ai', which made them
--    indistinguishable in Transcripts from the owner's own spoken sessions.
--    They are genuinely different things — one is the owner talking to their
--    assistant, the other is a STRANGER on the owner's website — and an owner
--    reviewing what their customers asked should not have to guess which is
--    which.
--
--    Existing rows are left as 'voice_ai'. They were created before the widget
--    existed or under the old behaviour, and rewriting history would relabel
--    genuine spoken sessions.
--
-- 2. user_webhooks.webhook_voice_chat_enabled
--    Conversations previously fired no webhook at all. This gives them their
--    own toggle rather than riding on webhook_transcript_enabled, so someone
--    piping file transcriptions into n8n does not suddenly start receiving
--    every website chat as well.
--
-- Idempotent: safe to re-run.

-- ── 1. Allow the new source type ────────────────────────────────────────────
DO $$
DECLARE
    con record;
BEGIN
    FOR con IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'public.transcriptions'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) ILIKE '%source_type%'
    LOOP
        EXECUTE format('ALTER TABLE public.transcriptions DROP CONSTRAINT %I', con.conname);
    END LOOP;

    ALTER TABLE public.transcriptions
        ADD CONSTRAINT transcriptions_source_type_check
        CHECK (source_type IN ('file', 'url', 'live', 'voice_ai', 'widget_chat'));
END $$;

-- ── 2. Dedicated Voice/Chat AI webhook toggle ───────────────────────────────
ALTER TABLE public.user_webhooks
    ADD COLUMN IF NOT EXISTS webhook_voice_chat_enabled boolean DEFAULT false NOT NULL;
