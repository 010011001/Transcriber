-- 19_rls_update_check_and_hygiene.sql  (2026-07-17)
--
-- Live-DB audit fixes (introspected 2026-07-17, db/schema_introspection.txt).
-- Independent of migration 18 (billing redesign) — safe to apply BEFORE it,
-- with the old app code still running: every change here either tightens the
-- public Data-API surface (the service-role backend bypasses RLS entirely)
-- or is an instant DDL on small tables.
--
-- Idempotent: DROP IF EXISTS + guarded ADDs. Safe to re-run.

-- ============================================================================
-- 1. SECURITY — close the UPDATE-without-WITH-CHECK holes (cross-user writes).
--    In Postgres, FOR UPDATE with USING but no WITH CHECK never re-validates
--    the NEW row: a user could UPDATE their own row and re-stamp user_id to a
--    victim (plant notifications in another inbox / transfer penalty rows),
--    or clear their own failed_attempts penalty. Same bug class migration 14
--    fixed for INSERT on transcriptions.
-- ============================================================================

DROP POLICY IF EXISTS "Users can update own notifications" ON public.notifications;
CREATE POLICY "Users can update own notifications" ON public.notifications
    FOR UPDATE TO authenticated
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

-- ============================================================================
-- 2. SECURITY — failed_attempts is the URL-abuse penalty ledger, written ONLY
--    by the service-role backend. The Data-API write policies let any user
--    reset their own penalty (or, via the WITH CHECK hole, plant one on a
--    victim). The frontend never uses the Data API → drop all write policies;
--    keep read-own for transparency.
-- ============================================================================

DROP POLICY IF EXISTS failed_attempts_insert_own ON public.failed_attempts;
DROP POLICY IF EXISTS failed_attempts_update_own ON public.failed_attempts;
DROP POLICY IF EXISTS failed_attempts_delete_own ON public.failed_attempts;
-- (failed_attempts_select_own stays.)

-- ============================================================================
-- 3. SECURITY — api_keys lifecycle belongs to the backend (generation gating,
--    one-key-per-user, prefix format). Data-API writes let users self-mint /
--    mutate key rows outside that lifecycle. Tier is still enforced per
--    request by the middleware, so impact was contained — but the policies
--    serve no product purpose (frontend never touches the Data API).
--    Keep select-own (a user seeing their own hash+prefix is harmless).
-- ============================================================================

DROP POLICY IF EXISTS api_keys_insert_own ON public.api_keys;
DROP POLICY IF EXISTS api_keys_update_own ON public.api_keys;
DROP POLICY IF EXISTS api_keys_delete_own ON public.api_keys;
-- (api_keys_select_own and api_keys_service_role stay.)

-- ============================================================================
-- 4. DATA INTEGRITY — session_consent_logs.mode CHECK predates the discovery/
--    translator modes; consent.py nulled unknown modes, silently losing which
--    mode was consented to (35 NULL rows as of this audit). Widen the CHECK;
--    the paired consent.py change starts recording the real values.
-- ============================================================================

ALTER TABLE public.session_consent_logs
    DROP CONSTRAINT IF EXISTS session_consent_logs_mode_check;
ALTER TABLE public.session_consent_logs
    ADD CONSTRAINT session_consent_logs_mode_check
    CHECK (mode = ANY (ARRAY['interview'::text, 'sales'::text, 'discovery'::text,
                             'translator'::text, 'off'::text]));

-- ============================================================================
-- 5. DATA INTEGRITY — transcriptions.source_type was free-form TEXT with four
--    implicit values (verified live: file/url/live/voice_ai only). Enforce.
-- ============================================================================

ALTER TABLE public.transcriptions
    DROP CONSTRAINT IF EXISTS transcriptions_source_type_check;
ALTER TABLE public.transcriptions
    ADD CONSTRAINT transcriptions_source_type_check
    CHECK (source_type = ANY (ARRAY['file'::text, 'url'::text,
                                    'live'::text, 'voice_ai'::text]));

-- ============================================================================
-- 6. HYGIENE — four exact-duplicate indexes (double write cost, no benefit).
--    Keepers: idx_transcriptions_user_created, payments_created_at_idx, the
--    UNIQUE constraint indexes on api_keys.key_hash and
--    failed_attempts(user_id, video_id).
-- ============================================================================

DROP INDEX IF EXISTS public.transcriptions_user_created_idx;  -- dup of idx_transcriptions_user_created
DROP INDEX IF EXISTS public.payments_created_idx;             -- dup of payments_created_at_idx
DROP INDEX IF EXISTS public.idx_api_keys_hash;                -- dup of api_keys_key_hash_key (UNIQUE)
DROP INDEX IF EXISTS public.idx_failed_attempts_user_video;   -- dup of failed_attempts_user_id_video_id_key (UNIQUE)
