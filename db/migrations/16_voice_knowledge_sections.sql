-- Migration 16: add Voice AI persona knowledge sections.
--
-- A 'voice' profile (Feature 3 — Voice Agent) is a configurable agent persona
-- (appointment assistant, customer service, etc.), NOT a "me/CV" persona, so it
-- needs its own knowledge sections rather than the interview coach's. This
-- migration widens the assistant_knowledge.section CHECK to allow the five
-- voice_* sections in addition to all existing coaching sections.
--
-- Idempotent + defensive: the live DB's section CHECK was widened out-of-band
-- (migration 07 didn't even include 'projects'), so we drop ANY existing
-- section CHECK and recreate it with the full authoritative set — safe
-- regardless of the DB's current constraint state.

DO $$
DECLARE
    con record;
BEGIN
    FOR con IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'public.assistant_knowledge'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) ILIKE '%section%'
    LOOP
        EXECUTE format('ALTER TABLE public.assistant_knowledge DROP CONSTRAINT %I', con.conname);
    END LOOP;

    ALTER TABLE public.assistant_knowledge
        ADD CONSTRAINT assistant_knowledge_section_check
        CHECK (section IN (
            -- coaching sections (interview / sales / discovery)
            'experience', 'skills', 'about_me', 'achievements',
            'product', 'pricing', 'objections', 'case_studies', 'projects', 'free_text',
            -- Voice AI persona sections
            'voice_role', 'voice_instructions', 'voice_knowledge',
            'voice_greeting', 'voice_guardrails'
        ));
END $$;
