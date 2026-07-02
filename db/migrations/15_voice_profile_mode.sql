-- Migration 15: allow the 'voice' profile mode (Feature 3 — Voice Agent).
--
-- assistant_profiles.mode originally allowed ('interview','sales') in
-- migration 07; 'discovery' was added later (out-of-band DDL). This migration
-- makes the CHECK authoritative for ALL supported modes including 'voice'.
--
-- Idempotent + defensive: Postgres auto-names a table-level CHECK
-- 'assistant_profiles_mode_check'. We drop whatever mode CHECK exists and
-- recreate it with the full set, so this is safe regardless of the DB's
-- current constraint state.

DO $$
DECLARE
    con record;
BEGIN
    -- Drop any existing CHECK constraint on assistant_profiles that references
    -- the `mode` column (covers the auto-named *_mode_check and any manual one).
    FOR con IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'public.assistant_profiles'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) ILIKE '%mode%'
    LOOP
        EXECUTE format('ALTER TABLE public.assistant_profiles DROP CONSTRAINT %I', con.conname);
    END LOOP;

    -- Recreate the authoritative mode CHECK including 'voice'.
    ALTER TABLE public.assistant_profiles
        ADD CONSTRAINT assistant_profiles_mode_check
        CHECK (mode IN ('interview', 'sales', 'discovery', 'voice'));
END $$;
