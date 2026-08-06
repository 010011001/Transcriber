-- Migration 30: how a visitor is allowed to talk to the widget.
--
-- Until now this was one boolean, voice_enabled, which could express "text
-- only" and "text plus voice" but not "voice only". Owners running a phone-line
-- replacement want the third one.
--
--   chat   text only, no microphone offered
--   voice  microphone only; the text box appears ONLY as a fallback when the
--          visitor's mic is blocked or missing, because otherwise a denied
--          permission leaves them with no way to reach the business at all
--   both   the visitor picks once, at the start, and the session keeps that
--          choice
--
-- MODE IS AUTHORITATIVE. voice_enabled is kept in step by the update path
-- purely so anything still reading it stays correct; nothing should read it in
-- new code. It is not dropped here because dropping a live column is the one
-- migration you cannot walk back.
--
-- Backfill preserves what each owner already chose: voice on became "both",
-- voice off became "chat". Nobody's widget changes behaviour on deploy.
--
-- Idempotent: safe to re-run.

ALTER TABLE public.widget_configs
    ADD COLUMN IF NOT EXISTS mode text NOT NULL DEFAULT 'both';

UPDATE public.widget_configs
   SET mode = CASE WHEN voice_enabled THEN 'both' ELSE 'chat' END
 WHERE mode IS NULL OR mode NOT IN ('chat', 'voice', 'both');

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.widget_configs'::regclass
          AND conname = 'widget_configs_mode_valid'
    ) THEN
        ALTER TABLE public.widget_configs
            ADD CONSTRAINT widget_configs_mode_valid
            CHECK (mode IN ('chat', 'voice', 'both'));
    END IF;
END $$;
