-- =============================================================================
-- ⚠️  DO NOT RUN THIS FILE  ⚠️
-- -----------------------------------------------------------------------------
-- This is a STALE pg_dump snapshot kept for historical reference only.
-- It is OUT OF DATE and DANGEROUS to apply:
--   * It still contains the OLD `profiles UPDATE` RLS policy that lets users
--     self-edit credits — running it would UNDO the security hardening in
--     db/migrations/14_rls_hardening.sql.
--   * It references the DEAD `folders` table (no folders feature exists).
-- Authoritative schema = the ordered files in db/migrations/ (see db/README.md),
-- with 14_rls_hardening.sql as the current RLS truth.
-- For a fresh database, follow db/README.md — do NOT execute this snapshot.
-- =============================================================================

--
-- PostgreSQL database dump
--

\restrict j1jBu9krn4i6zgAuqrMCvHj5Iy44QnU1ODhvCYCjzG7PJipedpnEW45RYh56xHr

-- Dumped from database version 17.6
-- Dumped by pg_dump version 18.3

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: public; Type: SCHEMA; Schema: -; Owner: pg_database_owner
--

CREATE SCHEMA public;


ALTER SCHEMA public OWNER TO pg_database_owner;

--
-- Name: SCHEMA public; Type: COMMENT; Schema: -; Owner: pg_database_owner
--

COMMENT ON SCHEMA public IS 'standard public schema';


--
-- Name: handle_new_user(); Type: FUNCTION; Schema: public; Owner: postgres
--

CREATE FUNCTION public.handle_new_user() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    AS $$
BEGIN
    INSERT INTO public.profiles (id, email)
    VALUES (NEW.id, NEW.email);
    RETURN NEW;
END;
$$;


ALTER FUNCTION public.handle_new_user() OWNER TO postgres;

--
-- Name: rls_auto_enable(); Type: FUNCTION; Schema: public; Owner: postgres
--

CREATE FUNCTION public.rls_auto_enable() RETURNS event_trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE
  cmd record;
BEGIN
  FOR cmd IN
    SELECT *
    FROM pg_event_trigger_ddl_commands()
    WHERE command_tag IN ('CREATE TABLE', 'CREATE TABLE AS', 'SELECT INTO')
      AND object_type IN ('table','partitioned table')
  LOOP
     IF cmd.schema_name IS NOT NULL AND cmd.schema_name IN ('public') AND cmd.schema_name NOT IN ('pg_catalog','information_schema') AND cmd.schema_name NOT LIKE 'pg_toast%' AND cmd.schema_name NOT LIKE 'pg_temp%' THEN
      BEGIN
        EXECUTE format('alter table if exists %s enable row level security', cmd.object_identity);
        RAISE LOG 'rls_auto_enable: enabled RLS on %', cmd.object_identity;
      EXCEPTION
        WHEN OTHERS THEN
          RAISE LOG 'rls_auto_enable: failed to enable RLS on %', cmd.object_identity;
      END;
     ELSE
        RAISE LOG 'rls_auto_enable: skip % (either system schema or not in enforced list: %.)', cmd.object_identity, cmd.schema_name;
     END IF;
  END LOOP;
END;
$$;


ALTER FUNCTION public.rls_auto_enable() OWNER TO postgres;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: folders; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.folders (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    name text NOT NULL,
    created_at timestamp with time zone DEFAULT now()
);


ALTER TABLE public.folders OWNER TO postgres;

--
-- Name: generated_outputs; Type: TABLE; Schema: public; Owner: postgres
--

--

--
-- Name: profiles; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.profiles (
    id uuid NOT NULL,
    email text,
    full_name text,
    avatar_url text,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    birthdate date,
    gender text,
    free_credits FLOAT DEFAULT 5.0,
    basic_credits FLOAT DEFAULT 0.0,
    pro_credits FLOAT DEFAULT 0.0,
    terms_accepted_at TIMESTAMPTZ,
    webhook_url text,
    webhook_transcript_enabled boolean DEFAULT false,
    webhook_live_enabled boolean DEFAULT false
);


ALTER TABLE public.profiles OWNER TO postgres;

--
-- Name: transcriptions; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.transcriptions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    folder_id uuid,
    task_id text,
    title text,
    source_type text NOT NULL,
    source_url text,
    transcript text NOT NULL,
    content_type text,
    status text DEFAULT 'completed'::text,
    from_cache boolean DEFAULT false,
    created_at timestamp with time zone DEFAULT now(),
    summary text,
    duration_seconds integer,
    groq_tokens integer,
    source_name text,
    completed_at timestamp with time zone
);


ALTER TABLE public.transcriptions OWNER TO postgres;

--
-- Name: url_cache; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.url_cache (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_url text NOT NULL,
    transcript text NOT NULL,
    content_type text,
    hit_count integer DEFAULT 1,
    created_at timestamp with time zone DEFAULT now(),
    last_used_at timestamp with time zone DEFAULT now(),
    summary text,
    duration_seconds integer,
    groq_tokens integer,
    source_name text,
    CONSTRAINT chk_url_cache_video_id_only CHECK (
        length(source_url) <= 100
        AND source_url NOT LIKE '%http%'
        AND source_url NOT LIKE '%/%'
    )
);


ALTER TABLE public.url_cache OWNER TO postgres;

--
-- Name: transcript_translations; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.transcript_translations (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    transcription_id uuid,
    source_language text,
    source_language_code text,
    translated_text text,
    created_at timestamp with time zone DEFAULT now(),
    canonical_video_id text
);

ALTER TABLE public.transcript_translations OWNER TO postgres;

CREATE UNIQUE INDEX transcript_translations_canonical_video_id_key
    ON public.transcript_translations (canonical_video_id)
    WHERE canonical_video_id IS NOT NULL;

--
-- Name: global_translation_cache; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.global_translation_cache (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    canonical_video_id text NOT NULL,
    source_language text,
    source_language_code text,
    translated_text text NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    CONSTRAINT global_translation_cache_pkey PRIMARY KEY (id),
    CONSTRAINT global_translation_cache_canonical_video_id_key UNIQUE (canonical_video_id)
);

ALTER TABLE public.global_translation_cache OWNER TO postgres;

--

CREATE TABLE public.generated_outputs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    transcription_id uuid,
    user_id uuid NOT NULL,
    content text,
    created_at timestamp with time zone DEFAULT now(),
    content_type text,
    user_prompt text NOT NULL,
    tokens_used integer DEFAULT 0 NOT NULL,
    card_id text,
    version integer DEFAULT 1,
    cache_key character varying
);

ALTER TABLE public.generated_outputs OWNER TO postgres;

--
-- Name: user_card_preferences; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.user_card_preferences (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    transcription_id uuid,
    user_id uuid NOT NULL,
    card_id text NOT NULL,
    last_version integer,
    updated_at timestamp with time zone DEFAULT now(),
    cache_key text
);

ALTER TABLE public.user_card_preferences OWNER TO postgres;

--
-- Name: user_card_seen_versions; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE IF NOT EXISTS public.user_card_seen_versions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    cache_key text,
    transcription_id uuid,
    card_id text NOT NULL,
    version integer NOT NULL,
    seen_at timestamp with time zone DEFAULT now(),
    CONSTRAINT user_card_seen_versions_pkey PRIMARY KEY (id),
    CONSTRAINT user_card_seen_versions_unique UNIQUE (user_id, card_id, version, cache_key)
);

ALTER TABLE public.user_card_seen_versions OWNER TO postgres;

CREATE INDEX IF NOT EXISTS user_card_seen_versions_lookup_idx
    ON public.user_card_seen_versions (user_id, card_id, cache_key);

--
-- Name: folders folders_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.folders
    ADD CONSTRAINT folders_pkey PRIMARY KEY (id);


--
-- Name: generated_outputs generated_outputs_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.generated_outputs
    ADD CONSTRAINT generated_outputs_pkey PRIMARY KEY (id);


--
-- Name: profiles profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.profiles
    ADD CONSTRAINT profiles_pkey PRIMARY KEY (id);


--
-- Name: transcriptions transcriptions_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.transcriptions
    ADD CONSTRAINT transcriptions_pkey PRIMARY KEY (id);


--
-- Name: url_cache url_cache_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.url_cache
    ADD CONSTRAINT url_cache_pkey PRIMARY KEY (id);


--
-- Name: url_cache url_cache_source_url_key; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.url_cache
    ADD CONSTRAINT url_cache_source_url_key UNIQUE (source_url);


--
-- Name: idx_transcriptions_user_created; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX idx_transcriptions_user_created ON public.transcriptions USING btree (user_id, created_at DESC);


--
-- Name: idx_url_cache_source_url; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX idx_url_cache_source_url ON public.url_cache USING btree (source_url);


--
-- Name: folders folders_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.folders
    ADD CONSTRAINT folders_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: generated_outputs generated_outputs_transcription_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.generated_outputs
    ADD CONSTRAINT generated_outputs_transcription_id_fkey FOREIGN KEY (transcription_id) REFERENCES public.transcriptions(id) ON DELETE CASCADE;


--
-- Name: generated_outputs generated_outputs_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.generated_outputs
    ADD CONSTRAINT generated_outputs_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: profiles profiles_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.profiles
    ADD CONSTRAINT profiles_id_fkey FOREIGN KEY (id) REFERENCES auth.users(id) ON DELETE CASCADE;


--
-- Name: transcriptions transcriptions_folder_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.transcriptions
    ADD CONSTRAINT transcriptions_folder_id_fkey FOREIGN KEY (folder_id) REFERENCES public.folders(id) ON DELETE SET NULL;


--
-- Name: transcriptions transcriptions_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.transcriptions
    ADD CONSTRAINT transcriptions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


-- ============================================================================
-- ROW LEVEL SECURITY
--
-- ⚠️ NOT THE AUTHORITY FOR RLS. This file is a historical pg_dump snapshot and
-- has drifted from the live database. The authoritative, current RLS posture is
-- re-asserted idempotently in db/migration_06_rls_hardening.sql (2026-06-19) —
-- run that, not this section, to (re)establish policies. The live DB also has
-- tables not represented here (e.g. payments, credit_transactions, notifications,
-- api_keys, hermes_*, admin_*) and may LACK ones listed here (e.g. folders).
-- Verify against the live DB before trusting any policy below.
-- ============================================================================

--
-- Name: folders; Type: ROW SECURITY; Schema: public; Owner: postgres
--

ALTER TABLE public.folders ENABLE ROW LEVEL SECURITY;

--
-- Name: folders folders_all_own; Type: POLICY; Schema: public; Owner: postgres
--

CREATE POLICY folders_all_own ON public.folders USING ((auth.uid() = user_id));


--
-- Name: generated_outputs; Type: ROW SECURITY; Schema: public; Owner: postgres
--

ALTER TABLE public.generated_outputs ENABLE ROW LEVEL SECURITY;

--
-- Name: generated_outputs generated_outputs_all_own; Type: POLICY; Schema: public; Owner: postgres
--

-- HARDENED 2026-06-19 (migration_06): added WITH CHECK (INSERT-spoofing guard).
CREATE POLICY generated_outputs_all_own ON public.generated_outputs USING ((auth.uid() = user_id)) WITH CHECK ((auth.uid() = user_id));


--
-- Name: profiles; Type: ROW SECURITY; Schema: public; Owner: postgres
--

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;

--
-- Name: profiles profiles_select_own; Type: POLICY; Schema: public; Owner: postgres
--

CREATE POLICY profiles_select_own ON public.profiles FOR SELECT USING ((auth.uid() = id));


--
-- Name: profiles profiles_update_own; Type: POLICY; Schema: public; Owner: postgres
-- HARDENED 2026-06-19 (migration_06): UPDATE is BLOCKED via the Data API
-- (USING false / WITH CHECK false) so users cannot self-edit credits. Profile
-- writes happen only through the service-role backend + handle_new_user() trigger.
-- Do NOT revert this to `USING (auth.uid() = id)` — that reopens credit farming.
--

CREATE POLICY profiles_update_own ON public.profiles FOR UPDATE TO authenticated USING (false) WITH CHECK (false);


--
-- Name: transcriptions; Type: ROW SECURITY; Schema: public; Owner: postgres
--

ALTER TABLE public.transcriptions ENABLE ROW LEVEL SECURITY;

--
-- Name: transcriptions transcriptions_all_own; Type: POLICY; Schema: public; Owner: postgres
--

-- HARDENED 2026-06-19 (migration_06): added WITH CHECK so a direct Data-API
-- INSERT cannot be stamped with another user's user_id.
CREATE POLICY transcriptions_all_own ON public.transcriptions USING ((auth.uid() = user_id)) WITH CHECK ((auth.uid() = user_id));


--
-- Name: url_cache; Type: ROW SECURITY; Schema: public; Owner: postgres
--

ALTER TABLE public.url_cache ENABLE ROW LEVEL SECURITY;

--
-- Name: url_cache url_cache_select_all; Type: POLICY; Schema: public; Owner: postgres
--

CREATE POLICY url_cache_select_all ON public.url_cache FOR SELECT USING (true);


--
-- Name: url_cache url_cache_service_delete; Type: POLICY; Schema: public; Owner: postgres
--

CREATE POLICY url_cache_service_delete ON public.url_cache FOR DELETE USING (false);


--
-- Name: url_cache url_cache_service_update; Type: POLICY; Schema: public; Owner: postgres
--

CREATE POLICY url_cache_service_update ON public.url_cache FOR UPDATE USING (false);


--
-- Name: url_cache url_cache_service_write; Type: POLICY; Schema: public; Owner: postgres
--

CREATE POLICY url_cache_service_write ON public.url_cache FOR INSERT WITH CHECK (false);


--
-- Name: SCHEMA public; Type: ACL; Schema: -; Owner: pg_database_owner
--

GRANT USAGE ON SCHEMA public TO postgres;
GRANT USAGE ON SCHEMA public TO anon;
GRANT USAGE ON SCHEMA public TO authenticated;
GRANT USAGE ON SCHEMA public TO service_role;


--
-- Name: FUNCTION handle_new_user(); Type: ACL; Schema: public; Owner: postgres
--

GRANT ALL ON FUNCTION public.handle_new_user() TO anon;
GRANT ALL ON FUNCTION public.handle_new_user() TO authenticated;
GRANT ALL ON FUNCTION public.handle_new_user() TO service_role;


--
-- Name: FUNCTION rls_auto_enable(); Type: ACL; Schema: public; Owner: postgres
--

GRANT ALL ON FUNCTION public.rls_auto_enable() TO anon;
GRANT ALL ON FUNCTION public.rls_auto_enable() TO authenticated;
GRANT ALL ON FUNCTION public.rls_auto_enable() TO service_role;


--
-- Name: TABLE folders; Type: ACL; Schema: public; Owner: postgres
--

GRANT ALL ON TABLE public.folders TO anon;
GRANT ALL ON TABLE public.folders TO authenticated;
GRANT ALL ON TABLE public.folders TO service_role;


--
-- Name: TABLE generated_outputs; Type: ACL; Schema: public; Owner: postgres
--

GRANT ALL ON TABLE public.generated_outputs TO anon;
GRANT ALL ON TABLE public.generated_outputs TO authenticated;
GRANT ALL ON TABLE public.generated_outputs TO service_role;


--
-- Name: TABLE profiles; Type: ACL; Schema: public; Owner: postgres
--

GRANT ALL ON TABLE public.profiles TO anon;
GRANT ALL ON TABLE public.profiles TO authenticated;
GRANT ALL ON TABLE public.profiles TO service_role;


--
-- Name: TABLE transcriptions; Type: ACL; Schema: public; Owner: postgres
--

GRANT ALL ON TABLE public.transcriptions TO anon;
GRANT ALL ON TABLE public.transcriptions TO authenticated;
GRANT ALL ON TABLE public.transcriptions TO service_role;


--
-- Name: TABLE url_cache; Type: ACL; Schema: public; Owner: postgres
--

GRANT ALL ON TABLE public.url_cache TO anon;
GRANT ALL ON TABLE public.url_cache TO authenticated;
GRANT ALL ON TABLE public.url_cache TO service_role;


--
-- Name: DEFAULT PRIVILEGES FOR SEQUENCES; Type: DEFAULT ACL; Schema: public; Owner: postgres
--

ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT ALL ON SEQUENCES TO postgres;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT ALL ON SEQUENCES TO anon;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT ALL ON SEQUENCES TO authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT ALL ON SEQUENCES TO service_role;


--
-- Name: DEFAULT PRIVILEGES FOR SEQUENCES; Type: DEFAULT ACL; Schema: public; Owner: supabase_admin
--

ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON SEQUENCES TO postgres;
ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON SEQUENCES TO anon;
ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON SEQUENCES TO authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON SEQUENCES TO service_role;


--
-- Name: DEFAULT PRIVILEGES FOR FUNCTIONS; Type: DEFAULT ACL; Schema: public; Owner: postgres
--

ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT ALL ON FUNCTIONS TO postgres;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT ALL ON FUNCTIONS TO anon;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT ALL ON FUNCTIONS TO authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT ALL ON FUNCTIONS TO service_role;


--
-- Name: DEFAULT PRIVILEGES FOR FUNCTIONS; Type: DEFAULT ACL; Schema: public; Owner: supabase_admin
--

ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON FUNCTIONS TO postgres;
ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON FUNCTIONS TO anon;
ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON FUNCTIONS TO authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON FUNCTIONS TO service_role;


--
-- Name: DEFAULT PRIVILEGES FOR TABLES; Type: DEFAULT ACL; Schema: public; Owner: postgres
--

ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT ALL ON TABLES TO postgres;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT ALL ON TABLES TO anon;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT ALL ON TABLES TO authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT ALL ON TABLES TO service_role;


--
-- Name: DEFAULT PRIVILEGES FOR TABLES; Type: DEFAULT ACL; Schema: public; Owner: supabase_admin
--

ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON TABLES TO postgres;
ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON TABLES TO anon;
ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON TABLES TO authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON TABLES TO service_role;


--
-- PostgreSQL database dump complete
--

\unrestrict j1jBu9krn4i6zgAuqrMCvHj5Iy44QnU1ODhvCYCjzG7PJipedpnEW45RYh56xHr


-- Payments history table
CREATE TABLE IF NOT EXISTS public.payments (
    id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    payment_provider text DEFAULT 'dodo',     -- 'dodo' (current) | 'stripe' (legacy)
    provider_session_id text UNIQUE NOT NULL,  -- Dodo payment_id (was stripe_session_id)
    provider_event_id text,                    -- Dodo webhook-id (was stripe_event_id)
    type text NOT NULL,
    pack text NOT NULL,
    label text NOT NULL,
    amount_usd numeric(10,2),
    credits_added numeric(10,2),
    credit_column text,
    status text NOT NULL DEFAULT 'succeeded',
    created_at timestamptz DEFAULT now()
);
CREATE INDEX IF NOT EXISTS payments_user_id_idx ON public.payments(user_id);
CREATE INDEX IF NOT EXISTS payments_created_at_idx ON public.payments(created_at DESC);
-- HARD idempotency backstop on the webhook-id (behind the Redis guard in payments.py)
CREATE UNIQUE INDEX IF NOT EXISTS payments_provider_event_id_uniq
    ON public.payments (provider_event_id) WHERE provider_event_id IS NOT NULL;

