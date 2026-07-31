--
-- PostgreSQL database dump
--

\restrict kj6SdnOnsBvwsNL7TbFvTcK1BL5ZdG67yrcBNv1aHrRwuuXh7O7Fde4JQUWm66s

-- Dumped from database version 17.6
-- Dumped by pg_dump version 17.10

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
-- Name: public; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA public;


--
-- Name: SCHEMA public; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON SCHEMA public IS 'standard public schema';


--
-- Name: transcription_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.transcription_status AS ENUM (
    'pending',
    'processing',
    'completed',
    'failed'
);


--
-- Name: delete_old_notifications(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.delete_old_notifications() RETURNS void
    LANGUAGE plpgsql
    AS $$
BEGIN
  DELETE FROM notifications
  WHERE created_at < NOW() - INTERVAL '30 days';
END;
$$;


--
-- Name: delete_orphan_auth_users(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.delete_orphan_auth_users() RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    AS $$
declare
  u record;
begin
  for u in
    select au.id
    from auth.users au
    left join public.profiles p on p.id = au.id
    where p.id is null
  loop
    perform auth.admin_delete_user(u.id);
  end loop;
end;
$$;


--
-- Name: handle_new_user(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.handle_new_user() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    AS $$
            BEGIN
                INSERT INTO public.profiles (id, email, last_login_at, timezone)
                VALUES (NEW.id, NEW.email, NULL, 'UTC');
                RETURN NEW;
            END;
            $$;


--
-- Name: increment_cache_hit(text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.increment_cache_hit(cache_url text) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    AS $$
            BEGIN
              UPDATE public.url_cache
              SET 
                hit_count = hit_count + 1,
                last_used_at = now()
              WHERE source_url = cache_url;
            END;
            $$;


--
-- Name: is_safe_profile_update(uuid); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.is_safe_profile_update(user_id uuid) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER
    AS $$
  SELECT NOT EXISTS (
    SELECT 1 FROM profiles
    WHERE id = user_id
  )
$$;


--
-- Name: protect_sensitive_profile_columns(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.protect_sensitive_profile_columns() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    AS $$
DECLARE
    jwt_role text;
BEGIN
    -- Read the role from the JWT claims set by Supabase
    -- Returns null if called from SQL editor, psql, or service role
    BEGIN
        jwt_role := current_setting('request.jwt.claim.role', true);
    EXCEPTION WHEN OTHERS THEN
        jwt_role := null;
    END;

    -- Only block anon and authenticated roles (direct client API calls)
    IF jwt_role IN ('anon', 'authenticated') THEN

        IF NEW.subscription_tier IS DISTINCT FROM OLD.subscription_tier THEN
            RAISE EXCEPTION 'Unauthorized: cannot modify subscription_tier directly';
        END IF;

        IF NEW.free_credits IS DISTINCT FROM OLD.free_credits THEN
            RAISE EXCEPTION 'Unauthorized: cannot modify free_credits directly';
        END IF;

        IF NEW.basic_credits IS DISTINCT FROM OLD.basic_credits THEN
            RAISE EXCEPTION 'Unauthorized: cannot modify basic_credits directly';
        END IF;

        IF NEW.pro_credits IS DISTINCT FROM OLD.pro_credits THEN
            RAISE EXCEPTION 'Unauthorized: cannot modify pro_credits directly';
        END IF;

        IF NEW.trial_ends_at IS DISTINCT FROM OLD.trial_ends_at THEN
            RAISE EXCEPTION 'Unauthorized: cannot modify trial_ends_at directly';
        END IF;

        IF NEW.subscription_ends_at IS DISTINCT FROM OLD.subscription_ends_at THEN
            RAISE EXCEPTION 'Unauthorized: cannot modify subscription_ends_at directly';
        END IF;

    END IF;

    RETURN NEW;
END;
$$;


--
-- Name: rls_auto_enable(); Type: FUNCTION; Schema: public; Owner: -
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


--
-- Name: touch_last_login(uuid); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.touch_last_login(uid uuid) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    AS $$
            BEGIN
              UPDATE public.profiles SET last_login_at = now() WHERE id = uid;
            END;
            $$;


--
-- Name: transcriptions_search_vector_update(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.transcriptions_search_vector_update() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
  NEW.search_vector := to_tsvector('english', coalesce(NEW.title, '') || ' ' || coalesce(NEW.transcript, ''));
  RETURN NEW;
END
$$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: _backup_grandfather_20260718; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public._backup_grandfather_20260718 (
    id uuid,
    subscription_tier character varying(50),
    sub_status text,
    sub_credits double precision,
    addon_credits double precision,
    trial_credits double precision,
    sub_renews_at timestamp with time zone,
    backed_up_at timestamp with time zone
);


--
-- Name: admin_audit_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.admin_audit_log (
    id bigint NOT NULL,
    admin_email text NOT NULL,
    action text NOT NULL,
    target_user_id uuid,
    before jsonb,
    after jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: admin_audit_log_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.admin_audit_log_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: admin_audit_log_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.admin_audit_log_id_seq OWNED BY public.admin_audit_log.id;


--
-- Name: admin_cost_config; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.admin_cost_config (
    id integer DEFAULT 1 NOT NULL,
    stripe_pct numeric DEFAULT 0.029 NOT NULL,
    stripe_flat numeric DEFAULT 0.30 NOT NULL,
    groq_usd_per_1k_tokens numeric DEFAULT 0.0 NOT NULL,
    ollama_usd_per_1k_tokens numeric DEFAULT 0.0 NOT NULL,
    monthly_infra_usd numeric DEFAULT 0.0 NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT single_row CHECK ((id = 1))
);


--
-- Name: api_keys; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.api_keys (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    key_hash text NOT NULL,
    key_prefix text NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    last_used_at timestamp with time zone,
    is_active boolean DEFAULT true
);


--
-- Name: assistant_knowledge; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.assistant_knowledge (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    profile_id uuid NOT NULL,
    section text NOT NULL,
    content text NOT NULL,
    sort_order integer DEFAULT 0,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT assistant_knowledge_section_check CHECK ((section = ANY (ARRAY['experience'::text, 'skills'::text, 'about_me'::text, 'achievements'::text, 'product'::text, 'pricing'::text, 'objections'::text, 'case_studies'::text, 'projects'::text, 'free_text'::text, 'voice_role'::text, 'voice_instructions'::text, 'voice_knowledge'::text, 'voice_greeting'::text, 'voice_guardrails'::text])))
);


--
-- Name: assistant_profiles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.assistant_profiles (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    mode text NOT NULL,
    name text NOT NULL,
    is_active boolean DEFAULT false,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT assistant_profiles_mode_check CHECK ((mode = ANY (ARRAY['interview'::text, 'sales'::text, 'discovery'::text, 'voice'::text])))
);


--
-- Name: bug_reports; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.bug_reports (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    user_email text,
    category text NOT NULL,
    what_doing text NOT NULL,
    what_wrong text NOT NULL,
    what_expected text,
    page_url text,
    user_agent text,
    client_errors jsonb DEFAULT '[]'::jsonb,
    screenshot_path text,
    status text DEFAULT 'queued'::text NOT NULL,
    severity text,
    hermes jsonb,
    hermes_episode_id uuid,
    telegram_message_id bigint,
    resolved_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT bug_reports_category_check CHECK ((category = ANY (ARRAY['transcription'::text, 'billing'::text, 'live'::text, 'ui'::text, 'other'::text]))),
    CONSTRAINT bug_reports_severity_check CHECK ((severity = ANY (ARRAY['low'::text, 'medium'::text, 'high'::text, 'critical'::text]))),
    CONSTRAINT bug_reports_status_check CHECK ((status = ANY (ARRAY['queued'::text, 'analyzing'::text, 'analyzed'::text, 'resolved'::text, 'failed'::text])))
);


--
-- Name: credit_transactions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.credit_transactions (
    id bigint NOT NULL,
    user_id uuid NOT NULL,
    delta numeric NOT NULL,
    reason text NOT NULL,
    balance_after numeric,
    metadata jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: credit_transactions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.credit_transactions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: credit_transactions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.credit_transactions_id_seq OWNED BY public.credit_transactions.id;


--
-- Name: failed_attempts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.failed_attempts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    video_id text NOT NULL,
    attempt_count integer DEFAULT 1 NOT NULL,
    penalty_level text DEFAULT 'none'::text NOT NULL,
    last_attempted_at timestamp with time zone DEFAULT now() NOT NULL,
    last_succeeded_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT failed_attempts_penalty_level_check CHECK ((penalty_level = ANY (ARRAY['none'::text, 'warning'::text, 'partial'::text, 'full'::text])))
);


--
-- Name: generated_outputs; Type: TABLE; Schema: public; Owner: -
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
    cache_key character varying(100)
);


--
-- Name: global_translation_cache; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.global_translation_cache (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    canonical_video_id text NOT NULL,
    source_language text,
    source_language_code text,
    translated_text text NOT NULL,
    created_at timestamp with time zone DEFAULT now()
);


--
-- Name: hermes_episodes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.hermes_episodes (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    report_id uuid,
    user_id uuid,
    input jsonb NOT NULL,
    steps jsonb DEFAULT '[]'::jsonb,
    findings jsonb,
    outcome jsonb,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: hermes_incidents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.hermes_incidents (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    check_key text NOT NULL,
    category text NOT NULL,
    severity text NOT NULL,
    title text NOT NULL,
    detail text,
    metric jsonb DEFAULT '{}'::jsonb,
    status text DEFAULT 'open'::text NOT NULL,
    llm_explanation text,
    recall jsonb DEFAULT '[]'::jsonb,
    digested boolean DEFAULT false,
    fired_at timestamp with time zone DEFAULT now(),
    resolved_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now(),
    CONSTRAINT hermes_incidents_severity_check CHECK ((severity = ANY (ARRAY['low'::text, 'medium'::text, 'high'::text, 'critical'::text]))),
    CONSTRAINT hermes_incidents_status_check CHECK ((status = ANY (ARRAY['open'::text, 'resolved'::text])))
);


--
-- Name: notifications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.notifications (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    type text NOT NULL,
    title text NOT NULL,
    message text NOT NULL,
    is_read boolean DEFAULT false,
    link text,
    created_at timestamp with time zone DEFAULT now(),
    CONSTRAINT notifications_type_check CHECK ((type = ANY (ARRAY['transcription'::text, 'translation'::text, 'ai_card'::text, 'credits'::text, 'subscription'::text])))
);


--
-- Name: payments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payments (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    provider_session_id text NOT NULL,
    provider_event_id text,
    type text NOT NULL,
    pack text NOT NULL,
    label text NOT NULL,
    amount_usd numeric(10,2),
    credits_added numeric(10,2),
    credit_column text,
    status text DEFAULT 'succeeded'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    payment_provider text DEFAULT 'dodo'::text
);


--
-- Name: profiles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.profiles (
    id uuid NOT NULL,
    email text,
    full_name text,
    avatar_url text,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    birthdate date,
    phone character varying(20),
    subscription_tier character varying(50) DEFAULT 'free'::character varying,
    last_reset_date timestamp with time zone DEFAULT now(),
    free_credits double precision DEFAULT 5.0,
    basic_credits double precision DEFAULT 0.0,
    pro_credits double precision DEFAULT 0.0,
    last_login_at timestamp with time zone,
    timezone text DEFAULT 'UTC'::text NOT NULL,
    trial_ends_at timestamp with time zone,
    ai_cards_used_today integer DEFAULT 0,
    ai_cards_reset_date timestamp with time zone,
    terms_accepted_at timestamp with time zone,
    welcome_email_sent boolean DEFAULT false,
    signup_credits_granted boolean DEFAULT true,
    terms_accepted boolean DEFAULT false,
    profile_completed boolean DEFAULT false,
    sub_credits double precision DEFAULT 0 NOT NULL,
    addon_credits double precision DEFAULT 0 NOT NULL,
    trial_credits double precision DEFAULT 0 NOT NULL,
    sub_status text DEFAULT 'none'::text NOT NULL,
    sub_renews_at timestamp with time zone,
    dodo_subscription_id text,
    coach_previews_used integer DEFAULT 0 NOT NULL,
    coach_previews_week text,
    max_free_credits double precision DEFAULT 20 NOT NULL,
    sub_period text DEFAULT 'monthly'::text NOT NULL,
    sub_credits_refreshed_at timestamp with time zone,
    CONSTRAINT profiles_sub_period_check CHECK ((sub_period = ANY (ARRAY['monthly'::text, 'annual'::text]))),
    CONSTRAINT profiles_sub_status_check CHECK ((sub_status = ANY (ARRAY['none'::text, 'active'::text, 'cancelled'::text, 'past_due'::text, 'grandfathered'::text, 'expired'::text]))),
    CONSTRAINT profiles_subscription_tier_check CHECK (((subscription_tier)::text = ANY ((ARRAY['free'::character varying, 'starter'::character varying, 'creator'::character varying, 'pro'::character varying])::text[])))
);


--
-- Name: session_consent_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.session_consent_logs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    acknowledged_at timestamp with time zone NOT NULL,
    mode text,
    created_at timestamp with time zone DEFAULT now(),
    CONSTRAINT session_consent_logs_mode_check CHECK ((mode = ANY (ARRAY['interview'::text, 'sales'::text, 'discovery'::text, 'translator'::text, 'off'::text])))
);


--
-- Name: transcriptions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.transcriptions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    task_id text,
    title text,
    source_type text NOT NULL,
    source_url text,
    transcript text NOT NULL,
    content_type text,
    status public.transcription_status DEFAULT 'completed'::public.transcription_status,
    from_cache boolean DEFAULT false,
    created_at timestamp with time zone DEFAULT now(),
    duration_seconds integer,
    groq_tokens integer,
    source_name text,
    completed_at timestamp with time zone,
    search_vector tsvector,
    content_type_confidence double precision DEFAULT 0.0,
    created_via text DEFAULT 'webapp'::text,
    credits_cost double precision DEFAULT 1.0,
    source_language text,
    source_language_code text,
    coach_mode text DEFAULT 'off'::text,
    coach_qa jsonb DEFAULT '[]'::jsonb,
    CONSTRAINT transcriptions_source_type_check CHECK ((source_type = ANY (ARRAY['file'::text, 'url'::text, 'live'::text, 'voice_ai'::text])))
);


--
-- Name: url_cache; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.url_cache (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_url text NOT NULL,
    transcript text NOT NULL,
    content_type text,
    hit_count integer DEFAULT 1,
    created_at timestamp with time zone DEFAULT now(),
    last_used_at timestamp with time zone DEFAULT now(),
    groq_tokens integer,
    source_name text,
    duration_seconds integer DEFAULT 0,
    CONSTRAINT chk_url_cache_video_id_only CHECK (((length(source_url) <= 100) AND (source_url !~~ '%http%'::text) AND (source_url !~~ '%/%'::text)))
);


--
-- Name: user_card_preferences; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_card_preferences (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    transcription_id uuid,
    user_id uuid NOT NULL,
    card_id text NOT NULL,
    last_version integer DEFAULT 1,
    updated_at timestamp with time zone DEFAULT now(),
    cache_key character varying(100)
);


--
-- Name: user_card_seen_versions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_card_seen_versions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    cache_key text,
    transcription_id uuid,
    card_id text NOT NULL,
    version integer NOT NULL,
    seen_at timestamp with time zone DEFAULT now()
);


--
-- Name: user_paid_translations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_paid_translations (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    transcription_id uuid NOT NULL,
    credits_charged numeric(4,2) DEFAULT 0.5 NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    translated_text text,
    source_language character varying,
    source_language_code character varying
);


--
-- Name: user_webhooks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_webhooks (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    webhook_url text,
    webhook_transcript_enabled boolean DEFAULT false NOT NULL,
    webhook_live_enabled boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: admin_audit_log id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admin_audit_log ALTER COLUMN id SET DEFAULT nextval('public.admin_audit_log_id_seq'::regclass);


--
-- Name: credit_transactions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.credit_transactions ALTER COLUMN id SET DEFAULT nextval('public.credit_transactions_id_seq'::regclass);


--
-- Name: admin_audit_log admin_audit_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admin_audit_log
    ADD CONSTRAINT admin_audit_log_pkey PRIMARY KEY (id);


--
-- Name: admin_cost_config admin_cost_config_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admin_cost_config
    ADD CONSTRAINT admin_cost_config_pkey PRIMARY KEY (id);


--
-- Name: api_keys api_keys_key_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_keys
    ADD CONSTRAINT api_keys_key_hash_key UNIQUE (key_hash);


--
-- Name: api_keys api_keys_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_keys
    ADD CONSTRAINT api_keys_pkey PRIMARY KEY (id);


--
-- Name: assistant_knowledge assistant_knowledge_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.assistant_knowledge
    ADD CONSTRAINT assistant_knowledge_pkey PRIMARY KEY (id);


--
-- Name: assistant_profiles assistant_profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.assistant_profiles
    ADD CONSTRAINT assistant_profiles_pkey PRIMARY KEY (id);


--
-- Name: assistant_profiles assistant_profiles_user_mode_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.assistant_profiles
    ADD CONSTRAINT assistant_profiles_user_mode_key UNIQUE (user_id, mode);


--
-- Name: bug_reports bug_reports_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bug_reports
    ADD CONSTRAINT bug_reports_pkey PRIMARY KEY (id);


--
-- Name: credit_transactions credit_transactions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.credit_transactions
    ADD CONSTRAINT credit_transactions_pkey PRIMARY KEY (id);


--
-- Name: failed_attempts failed_attempts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.failed_attempts
    ADD CONSTRAINT failed_attempts_pkey PRIMARY KEY (id);


--
-- Name: failed_attempts failed_attempts_user_id_video_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.failed_attempts
    ADD CONSTRAINT failed_attempts_user_id_video_id_key UNIQUE (user_id, video_id);


--
-- Name: generated_outputs generated_outputs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.generated_outputs
    ADD CONSTRAINT generated_outputs_pkey PRIMARY KEY (id);


--
-- Name: global_translation_cache global_translation_cache_canonical_video_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.global_translation_cache
    ADD CONSTRAINT global_translation_cache_canonical_video_id_key UNIQUE (canonical_video_id);


--
-- Name: global_translation_cache global_translation_cache_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.global_translation_cache
    ADD CONSTRAINT global_translation_cache_pkey PRIMARY KEY (id);


--
-- Name: hermes_episodes hermes_episodes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.hermes_episodes
    ADD CONSTRAINT hermes_episodes_pkey PRIMARY KEY (id);


--
-- Name: hermes_incidents hermes_incidents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.hermes_incidents
    ADD CONSTRAINT hermes_incidents_pkey PRIMARY KEY (id);


--
-- Name: notifications notifications_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_pkey PRIMARY KEY (id);


--
-- Name: payments payments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_pkey PRIMARY KEY (id);


--
-- Name: payments payments_stripe_session_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_stripe_session_id_key UNIQUE (provider_session_id);


--
-- Name: profiles profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.profiles
    ADD CONSTRAINT profiles_pkey PRIMARY KEY (id);


--
-- Name: session_consent_logs session_consent_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.session_consent_logs
    ADD CONSTRAINT session_consent_logs_pkey PRIMARY KEY (id);


--
-- Name: transcriptions transcriptions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.transcriptions
    ADD CONSTRAINT transcriptions_pkey PRIMARY KEY (id);


--
-- Name: url_cache url_cache_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.url_cache
    ADD CONSTRAINT url_cache_pkey PRIMARY KEY (id);


--
-- Name: url_cache url_cache_source_url_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.url_cache
    ADD CONSTRAINT url_cache_source_url_key UNIQUE (source_url);


--
-- Name: user_card_preferences user_card_preferences_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_card_preferences
    ADD CONSTRAINT user_card_preferences_pkey PRIMARY KEY (id);


--
-- Name: user_card_preferences user_card_preferences_transcription_id_user_id_card_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_card_preferences
    ADD CONSTRAINT user_card_preferences_transcription_id_user_id_card_id_key UNIQUE (transcription_id, user_id, card_id);


--
-- Name: user_card_seen_versions user_card_seen_versions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_card_seen_versions
    ADD CONSTRAINT user_card_seen_versions_pkey PRIMARY KEY (id);


--
-- Name: user_card_seen_versions user_card_seen_versions_unique; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_card_seen_versions
    ADD CONSTRAINT user_card_seen_versions_unique UNIQUE (user_id, card_id, version, cache_key);


--
-- Name: user_paid_translations user_paid_translations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_paid_translations
    ADD CONSTRAINT user_paid_translations_pkey PRIMARY KEY (id);


--
-- Name: user_paid_translations user_paid_translations_user_id_transcription_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_paid_translations
    ADD CONSTRAINT user_paid_translations_user_id_transcription_id_key UNIQUE (user_id, transcription_id);


--
-- Name: user_webhooks user_webhooks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_webhooks
    ADD CONSTRAINT user_webhooks_pkey PRIMARY KEY (id);


--
-- Name: user_webhooks user_webhooks_user_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_webhooks
    ADD CONSTRAINT user_webhooks_user_id_key UNIQUE (user_id);


--
-- Name: admin_audit_created_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX admin_audit_created_idx ON public.admin_audit_log USING btree (created_at DESC);


--
-- Name: credit_tx_user_created_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX credit_tx_user_created_idx ON public.credit_transactions USING btree (user_id, created_at DESC);


--
-- Name: idx_api_keys_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_api_keys_user_id ON public.api_keys USING btree (user_id);


--
-- Name: idx_assistant_knowledge_profile_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_assistant_knowledge_profile_id ON public.assistant_knowledge USING btree (profile_id);


--
-- Name: idx_assistant_profiles_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_assistant_profiles_user_id ON public.assistant_profiles USING btree (user_id);


--
-- Name: idx_bug_reports_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_bug_reports_status ON public.bug_reports USING btree (status);


--
-- Name: idx_bug_reports_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_bug_reports_user_id ON public.bug_reports USING btree (user_id);


--
-- Name: idx_consent_logs_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_consent_logs_user_id ON public.session_consent_logs USING btree (user_id);


--
-- Name: idx_generated_outputs_cache_key; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_generated_outputs_cache_key ON public.generated_outputs USING btree (cache_key, card_id) WHERE (cache_key IS NOT NULL);


--
-- Name: idx_generated_outputs_card_version; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX idx_generated_outputs_card_version ON public.generated_outputs USING btree (transcription_id, card_id, version);


--
-- Name: idx_generated_outputs_transcription_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_generated_outputs_transcription_id ON public.generated_outputs USING btree (transcription_id, card_id) WHERE (transcription_id IS NOT NULL);


--
-- Name: idx_hermes_episodes_report_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_hermes_episodes_report_id ON public.hermes_episodes USING btree (report_id);


--
-- Name: idx_hermes_incidents_check_key; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_hermes_incidents_check_key ON public.hermes_incidents USING btree (check_key, created_at DESC);


--
-- Name: idx_hermes_incidents_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_hermes_incidents_status ON public.hermes_incidents USING btree (status);


--
-- Name: idx_notifications_is_read; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_notifications_is_read ON public.notifications USING btree (user_id, is_read);


--
-- Name: idx_notifications_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_notifications_user_id ON public.notifications USING btree (user_id);


--
-- Name: idx_transcriptions_content_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_transcriptions_content_type ON public.transcriptions USING btree (content_type);


--
-- Name: idx_transcriptions_source_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_transcriptions_source_type ON public.transcriptions USING btree (source_type);


--
-- Name: idx_transcriptions_user_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_transcriptions_user_created ON public.transcriptions USING btree (user_id, created_at DESC);


--
-- Name: idx_upt_user_transcription; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_upt_user_transcription ON public.user_paid_translations USING btree (user_id, transcription_id);


--
-- Name: idx_url_cache_source_url; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_url_cache_source_url ON public.url_cache USING btree (source_url);


--
-- Name: idx_user_card_preferences_cache_key; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_card_preferences_cache_key ON public.user_card_preferences USING btree (cache_key, user_id, card_id) WHERE (cache_key IS NOT NULL);


--
-- Name: idx_user_card_prefs_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_card_prefs_lookup ON public.user_card_preferences USING btree (transcription_id, user_id, card_id);


--
-- Name: payments_created_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX payments_created_at_idx ON public.payments USING btree (created_at DESC);


--
-- Name: payments_provider_event_id_uniq; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX payments_provider_event_id_uniq ON public.payments USING btree (provider_event_id) WHERE (provider_event_id IS NOT NULL);


--
-- Name: payments_user_id_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX payments_user_id_idx ON public.payments USING btree (user_id);


--
-- Name: profiles_dodo_subscription_id_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX profiles_dodo_subscription_id_idx ON public.profiles USING btree (dodo_subscription_id) WHERE (dodo_subscription_id IS NOT NULL);


--
-- Name: transcriptions_search_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX transcriptions_search_idx ON public.transcriptions USING gin (search_vector);


--
-- Name: user_card_seen_versions_lookup_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX user_card_seen_versions_lookup_idx ON public.user_card_seen_versions USING btree (user_id, card_id, cache_key);


--
-- Name: profiles enforce_profile_column_protection; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER enforce_profile_column_protection BEFORE UPDATE ON public.profiles FOR EACH ROW EXECUTE FUNCTION public.protect_sensitive_profile_columns();


--
-- Name: transcriptions tsvector_update_trigger; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER tsvector_update_trigger BEFORE INSERT OR UPDATE ON public.transcriptions FOR EACH ROW EXECUTE FUNCTION public.transcriptions_search_vector_update();


--
-- Name: api_keys api_keys_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_keys
    ADD CONSTRAINT api_keys_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: assistant_knowledge assistant_knowledge_profile_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.assistant_knowledge
    ADD CONSTRAINT assistant_knowledge_profile_id_fkey FOREIGN KEY (profile_id) REFERENCES public.assistant_profiles(id) ON DELETE CASCADE;


--
-- Name: assistant_profiles assistant_profiles_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.assistant_profiles
    ADD CONSTRAINT assistant_profiles_user_id_fkey FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE;


--
-- Name: bug_reports bug_reports_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bug_reports
    ADD CONSTRAINT bug_reports_user_id_fkey FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE;


--
-- Name: failed_attempts failed_attempts_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.failed_attempts
    ADD CONSTRAINT failed_attempts_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: generated_outputs generated_outputs_transcription_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.generated_outputs
    ADD CONSTRAINT generated_outputs_transcription_id_fkey FOREIGN KEY (transcription_id) REFERENCES public.transcriptions(id) ON DELETE CASCADE;


--
-- Name: generated_outputs generated_outputs_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.generated_outputs
    ADD CONSTRAINT generated_outputs_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: hermes_episodes hermes_episodes_report_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.hermes_episodes
    ADD CONSTRAINT hermes_episodes_report_id_fkey FOREIGN KEY (report_id) REFERENCES public.bug_reports(id) ON DELETE CASCADE;


--
-- Name: notifications notifications_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_user_id_fkey FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE;


--
-- Name: payments payments_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: profiles profiles_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.profiles
    ADD CONSTRAINT profiles_id_fkey FOREIGN KEY (id) REFERENCES auth.users(id) ON DELETE CASCADE;


--
-- Name: session_consent_logs session_consent_logs_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.session_consent_logs
    ADD CONSTRAINT session_consent_logs_user_id_fkey FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE;


--
-- Name: transcriptions transcriptions_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.transcriptions
    ADD CONSTRAINT transcriptions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: user_paid_translations user_paid_translations_transcription_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_paid_translations
    ADD CONSTRAINT user_paid_translations_transcription_id_fkey FOREIGN KEY (transcription_id) REFERENCES public.transcriptions(id) ON DELETE CASCADE;


--
-- Name: user_paid_translations user_paid_translations_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_paid_translations
    ADD CONSTRAINT user_paid_translations_user_id_fkey FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE;


--
-- Name: user_webhooks user_webhooks_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_webhooks
    ADD CONSTRAINT user_webhooks_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: payments Service role full access; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Service role full access" ON public.payments TO service_role USING (true) WITH CHECK (true);


--
-- Name: notifications Users can delete own notifications; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can delete own notifications" ON public.notifications FOR DELETE TO authenticated USING ((auth.uid() = user_id));


--
-- Name: session_consent_logs Users can insert own consent logs; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can insert own consent logs" ON public.session_consent_logs FOR INSERT WITH CHECK ((auth.uid() = user_id));


--
-- Name: assistant_knowledge Users can manage own knowledge; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can manage own knowledge" ON public.assistant_knowledge USING ((profile_id IN ( SELECT assistant_profiles.id
   FROM public.assistant_profiles
  WHERE (assistant_profiles.user_id = auth.uid())))) WITH CHECK ((profile_id IN ( SELECT assistant_profiles.id
   FROM public.assistant_profiles
  WHERE (assistant_profiles.user_id = auth.uid()))));


--
-- Name: assistant_profiles Users can manage own profiles; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can manage own profiles" ON public.assistant_profiles USING ((auth.uid() = user_id)) WITH CHECK ((auth.uid() = user_id));


--
-- Name: payments Users can read own payments; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can read own payments" ON public.payments FOR SELECT TO authenticated USING ((user_id = auth.uid()));


--
-- Name: notifications Users can update own notifications; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can update own notifications" ON public.notifications FOR UPDATE TO authenticated USING ((auth.uid() = user_id)) WITH CHECK ((auth.uid() = user_id));


--
-- Name: bug_reports Users can view own bug reports; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can view own bug reports" ON public.bug_reports FOR SELECT TO authenticated USING ((auth.uid() = user_id));


--
-- Name: session_consent_logs Users can view own consent logs; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can view own consent logs" ON public.session_consent_logs FOR SELECT USING ((auth.uid() = user_id));


--
-- Name: notifications Users can view own notifications; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can view own notifications" ON public.notifications FOR SELECT TO authenticated USING ((auth.uid() = user_id));


--
-- Name: user_paid_translations Users can view own paid translations; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can view own paid translations" ON public.user_paid_translations FOR SELECT TO authenticated USING ((auth.uid() = user_id));


--
-- Name: _backup_grandfather_20260718; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public._backup_grandfather_20260718 ENABLE ROW LEVEL SECURITY;

--
-- Name: admin_audit_log; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.admin_audit_log ENABLE ROW LEVEL SECURITY;

--
-- Name: admin_cost_config; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.admin_cost_config ENABLE ROW LEVEL SECURITY;

--
-- Name: api_keys; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.api_keys ENABLE ROW LEVEL SECURITY;

--
-- Name: api_keys api_keys_select_own; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY api_keys_select_own ON public.api_keys FOR SELECT TO authenticated USING ((auth.uid() = user_id));


--
-- Name: api_keys api_keys_service_role; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY api_keys_service_role ON public.api_keys TO service_role USING (true) WITH CHECK (true);


--
-- Name: assistant_knowledge; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.assistant_knowledge ENABLE ROW LEVEL SECURITY;

--
-- Name: assistant_profiles; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.assistant_profiles ENABLE ROW LEVEL SECURITY;

--
-- Name: bug_reports; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.bug_reports ENABLE ROW LEVEL SECURITY;

--
-- Name: credit_transactions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.credit_transactions ENABLE ROW LEVEL SECURITY;

--
-- Name: failed_attempts; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.failed_attempts ENABLE ROW LEVEL SECURITY;

--
-- Name: failed_attempts failed_attempts_select_own; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY failed_attempts_select_own ON public.failed_attempts FOR SELECT USING ((auth.uid() = user_id));


--
-- Name: generated_outputs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.generated_outputs ENABLE ROW LEVEL SECURITY;

--
-- Name: generated_outputs generated_outputs_all_own; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY generated_outputs_all_own ON public.generated_outputs USING ((auth.uid() = user_id)) WITH CHECK ((auth.uid() = user_id));


--
-- Name: global_translation_cache; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.global_translation_cache ENABLE ROW LEVEL SECURITY;

--
-- Name: hermes_episodes; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.hermes_episodes ENABLE ROW LEVEL SECURITY;

--
-- Name: hermes_incidents; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.hermes_incidents ENABLE ROW LEVEL SECURITY;

--
-- Name: notifications; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;

--
-- Name: payments; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.payments ENABLE ROW LEVEL SECURITY;

--
-- Name: profiles; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;

--
-- Name: profiles profiles_select_own; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY profiles_select_own ON public.profiles FOR SELECT USING ((auth.uid() = id));


--
-- Name: profiles profiles_update_own; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY profiles_update_own ON public.profiles FOR UPDATE TO authenticated USING (false) WITH CHECK (false);


--
-- Name: session_consent_logs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.session_consent_logs ENABLE ROW LEVEL SECURITY;

--
-- Name: transcriptions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.transcriptions ENABLE ROW LEVEL SECURITY;

--
-- Name: transcriptions transcriptions_all_own; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY transcriptions_all_own ON public.transcriptions USING ((auth.uid() = user_id)) WITH CHECK ((auth.uid() = user_id));


--
-- Name: url_cache; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.url_cache ENABLE ROW LEVEL SECURITY;

--
-- Name: url_cache url_cache_select_all; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY url_cache_select_all ON public.url_cache FOR SELECT USING (true);


--
-- Name: url_cache url_cache_service_delete; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY url_cache_service_delete ON public.url_cache FOR DELETE USING (false);


--
-- Name: url_cache url_cache_service_update; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY url_cache_service_update ON public.url_cache FOR UPDATE USING (false);


--
-- Name: url_cache url_cache_service_write; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY url_cache_service_write ON public.url_cache FOR INSERT WITH CHECK (false);


--
-- Name: user_card_preferences; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.user_card_preferences ENABLE ROW LEVEL SECURITY;

--
-- Name: user_card_seen_versions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.user_card_seen_versions ENABLE ROW LEVEL SECURITY;

--
-- Name: user_paid_translations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.user_paid_translations ENABLE ROW LEVEL SECURITY;

--
-- Name: user_webhooks; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.user_webhooks ENABLE ROW LEVEL SECURITY;

--
-- Name: user_webhooks user_webhooks_service_only; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY user_webhooks_service_only ON public.user_webhooks TO service_role USING (true) WITH CHECK (true);


--
-- PostgreSQL database dump complete
--

\unrestrict kj6SdnOnsBvwsNL7TbFvTcK1BL5ZdG67yrcBNv1aHrRwuuXh7O7Fde4JQUWm66s



--
-- Name: schema_migrations; Type: TABLE; Schema: public
-- Guard table for migrations that are CATASTROPHIC to re-run (e.g. 28, which
-- multiplies every credit balance by 1.67).
--
CREATE TABLE IF NOT EXISTS public.schema_migrations (
    name text PRIMARY KEY,
    applied_at timestamp with time zone DEFAULT now() NOT NULL
);
