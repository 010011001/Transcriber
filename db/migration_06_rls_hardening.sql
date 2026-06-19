-- Migration 06: defensive RLS hardening + re-assertion of the live security posture.
--
-- WHY THIS EXISTS
-- ---------------
-- SoundInk's backend talks to Postgres with the Supabase SERVICE_ROLE key, which
-- bypasses Row Level Security and filters by user_id in Python. But Supabase also
-- exposes a PUBLIC REST Data API (PostgREST) reachable from the internet with the
-- anon key. For that path, RLS policies are the ONLY thing protecting user data.
--
-- An audit on 2026-06-19 confirmed the LIVE database already blocks the three
-- attacks we care about (a user reading another account, self-granting credits,
-- or reading other users' transcripts). HOWEVER, the checked-in db/supabase_schema.sql
-- was STALE — it still showed `profiles_update_own ... USING (auth.uid() = id)`,
-- which WOULD let any logged-in user UPDATE their own credit columns if re-applied.
--
-- This migration re-asserts the correct, hardened policies idempotently so that
-- re-running setup from the (now-corrected) schema file can NEVER silently reopen
-- the credit-self-edit hole. It is DB-only and changes no application behavior:
-- the service-role backend bypasses all of these policies.
--
-- Safe to run multiple times (every policy is DROP IF EXISTS then CREATE; every
-- ENABLE ROW LEVEL SECURITY is a no-op when already on).
--
-- Apply with the project's standard pattern (no psql/pg_dump in this env):
--   ./venv/bin/python  +  psycopg2.connect(SUPABASE_DB_URL)  (autocommit), then verify.

-- ============================================================================
-- profiles — holds credits (free/basic/pro), subscription_tier, email.
--   SELECT: own row only.  UPDATE: BLOCKED for everyone via the Data API
--   (USING false / WITH CHECK false) so credits cannot be self-edited.
--   INSERT/credit changes happen only via the handle_new_user() trigger
--   (SECURITY DEFINER) and the service-role backend.
-- ============================================================================
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS profiles_select_own ON public.profiles;
CREATE POLICY profiles_select_own ON public.profiles
    FOR SELECT USING (auth.uid() = id);

DROP POLICY IF EXISTS profiles_update_own ON public.profiles;
CREATE POLICY profiles_update_own ON public.profiles
    FOR UPDATE TO authenticated USING (false) WITH CHECK (false);

-- ============================================================================
-- transcriptions — user transcript records.
--   ALL ops scoped to the owner. Adds WITH CHECK (closing the prior gap where a
--   direct Data-API INSERT could be stamped with another user's user_id).
-- ============================================================================
ALTER TABLE public.transcriptions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS transcriptions_all_own ON public.transcriptions;
CREATE POLICY transcriptions_all_own ON public.transcriptions
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

-- ============================================================================
-- generated_outputs — AI summaries/cards per transcript. Owner-scoped.
--   Adds WITH CHECK for the same INSERT-spoofing reason as transcriptions.
-- ============================================================================
ALTER TABLE public.generated_outputs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS generated_outputs_all_own ON public.generated_outputs;
CREATE POLICY generated_outputs_all_own ON public.generated_outputs
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

-- ============================================================================
-- folders — user-owned grouping for transcripts. Owner-scoped (ALL).
--   Guarded: the live DB may not have this table (it was absent as of the
--   2026-06-19 audit). Only hardens it if/when it exists, so this migration
--   stays correct whether or not folders is (re)introduced.
-- ============================================================================
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE n.nspname = 'public' AND c.relname = 'folders' AND c.relkind = 'r') THEN
        EXECUTE 'ALTER TABLE public.folders ENABLE ROW LEVEL SECURITY';
        EXECUTE 'DROP POLICY IF EXISTS folders_all_own ON public.folders';
        EXECUTE 'CREATE POLICY folders_all_own ON public.folders
                     USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id)';
    END IF;
END $$;

-- ============================================================================
-- payments — Stripe payment history. Read own only; service-role does writes.
-- ============================================================================
ALTER TABLE public.payments ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can read own payments" ON public.payments;
CREATE POLICY "Users can read own payments" ON public.payments
    FOR SELECT TO authenticated USING (user_id = auth.uid());

DROP POLICY IF EXISTS "Service role full access" ON public.payments;
CREATE POLICY "Service role full access" ON public.payments
    FOR ALL TO service_role USING (true) WITH CHECK (true);

-- ============================================================================
-- url_cache — GLOBAL shared transcript cache (no user_id; intentionally
--   world-readable). Writes are service-role only (USING/CHECK false for others).
-- ============================================================================
ALTER TABLE public.url_cache ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS url_cache_select_all ON public.url_cache;
CREATE POLICY url_cache_select_all ON public.url_cache
    FOR SELECT USING (true);

DROP POLICY IF EXISTS url_cache_service_write ON public.url_cache;
CREATE POLICY url_cache_service_write ON public.url_cache
    FOR INSERT WITH CHECK (false);

DROP POLICY IF EXISTS url_cache_service_update ON public.url_cache;
CREATE POLICY url_cache_service_update ON public.url_cache
    FOR UPDATE USING (false);

DROP POLICY IF EXISTS url_cache_service_delete ON public.url_cache;
CREATE POLICY url_cache_service_delete ON public.url_cache
    FOR DELETE USING (false);

-- ============================================================================
-- Owner-scoped feature tables (read/manage own rows only).
-- ============================================================================
ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_paid_translations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.session_consent_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.bug_reports ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.api_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.failed_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.assistant_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.assistant_knowledge ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_webhooks ENABLE ROW LEVEL SECURITY;

-- ============================================================================
-- Service-role / admin / internal tables.
--   RLS ENABLED with NO policies = DENY ALL to anon + authenticated.
--   Only the service-role backend (which bypasses RLS) reads/writes these.
--   Re-asserted here so a rebuild from the schema file can't leave RLS off.
-- ============================================================================
ALTER TABLE public.credit_transactions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.global_translation_cache ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_card_preferences ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_card_seen_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.hermes_episodes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.hermes_incidents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.admin_audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.admin_cost_config ENABLE ROW LEVEL SECURITY;
