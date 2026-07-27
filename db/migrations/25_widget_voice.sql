-- Migration 25: widget voice caps.
--
-- voice_enabled already exists (added in 22, unused until now). This adds the
-- separate daily ceiling voice needs.
--
-- Voice gets its OWN cap rather than sharing daily_conversation_cap because the
-- two cost wildly different amounts. A text chat is one Ollama call — effectively
-- free. A spoken one holds an AssemblyAI streaming session AND pays Orpheus per
-- character, and bills at 2 credits per 5-minute block instead of 1 flat. Sharing
-- one cap would let a handful of voice conversations silently consume a budget
-- the owner set for hundreds of text ones, and take text chat down with it.
--
-- Default 20/day is deliberately conservative: on AssemblyAI's free tier the
-- binding limit is 5 NEW SESSIONS PER MINUTE per key, and widget voice is short,
-- high-churn conversations — precisely the shape that exhausts a start-rate
-- limit. Owners can raise it; the number is meant to make them think first.
--
-- Idempotent: safe to re-run.

ALTER TABLE public.widget_configs
    ADD COLUMN IF NOT EXISTS voice_daily_cap integer NOT NULL DEFAULT 20;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.widget_configs'::regclass
          AND conname = 'widget_configs_voice_cap_positive'
    ) THEN
        ALTER TABLE public.widget_configs
            ADD CONSTRAINT widget_configs_voice_cap_positive CHECK (voice_daily_cap >= 0);
    END IF;
END $$;

-- Voice minutes per day, so an owner can see what it is costing them without
-- us storing any conversation content.
ALTER TABLE public.widget_daily_stats
    ADD COLUMN IF NOT EXISTS voice_conversations integer NOT NULL DEFAULT 0;
