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
-- ORDER MATTERS, and the first version of this migration got it wrong. It
-- added the column WITH DEFAULT 'both' and then backfilled only rows whose
-- mode was null or invalid — but the default had already made every existing
-- row 'both', so the backfill matched nothing (UPDATE 0) and any widget with
-- voice switched OFF would have silently had it switched on. Caught on the
-- live database, where the single widget had voice_enabled = true so 'both'
-- was right anyway and nothing changed. Add nullable, backfill, THEN default.
--
-- Idempotent: safe to re-run. The backfill only ever touches NULL rows, so a
-- second run cannot overwrite a choice an owner has since made.

ALTER TABLE public.widget_configs
    ADD COLUMN IF NOT EXISTS mode text;

UPDATE public.widget_configs
   SET mode = CASE WHEN voice_enabled THEN 'both' ELSE 'chat' END
 WHERE mode IS NULL;

ALTER TABLE public.widget_configs
    ALTER COLUMN mode SET DEFAULT 'both';

ALTER TABLE public.widget_configs
    ALTER COLUMN mode SET NOT NULL;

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
