-- Migration 22: embeddable support widget (Web Assistant) configuration.
--
-- A widget lets a Pro customer put their 'voice' assistant on their OWN website
-- so that ANONYMOUS visitors can use it — no SoundInked account, no login. With
-- the login gone, `public_key` is how a request says which assistant it wants
-- and whose credits it spends.
--
-- public_key is deliberately NOT a secret: it ships in the HTML source of the
-- customer's site. It IDENTIFIES, it does not AUTHORIZE. Every real protection
-- lives in the application layer (origin allowlist, signed short-lived visitor
-- tokens, per-visitor rate limits, per-widget daily cap, owner credit floor).
--
-- store_conversations defaults FALSE. The owner is the data controller for
-- their visitors' messages, so the decision to retain them — and the duty to
-- disclose it — is theirs to make explicitly, not ours to make by default.
--
-- Idempotent: safe to re-run.

CREATE TABLE IF NOT EXISTS public.widget_configs (
    id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id                uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    profile_id             uuid NOT NULL REFERENCES public.assistant_profiles(id) ON DELETE CASCADE,
    public_key             text NOT NULL UNIQUE,
    enabled                boolean NOT NULL DEFAULT true,
    -- Empty array = no site may embed it yet. Deliberately NOT "allow all":
    -- a widget that works everywhere the moment it is created is a widget
    -- someone else can put on their own site and bill to this owner.
    allowed_origins        text[] NOT NULL DEFAULT '{}',
    voice_enabled          boolean NOT NULL DEFAULT false,
    store_conversations    boolean NOT NULL DEFAULT false,
    daily_conversation_cap integer NOT NULL DEFAULT 200,
    theme                  jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at             timestamptz DEFAULT now(),
    updated_at             timestamptz DEFAULT now(),
    CONSTRAINT widget_configs_daily_cap_positive CHECK (daily_conversation_cap > 0)
);

-- One widget per assistant profile. (Migration 24 will allow several voice
-- profiles per user; until then this is effectively one widget per account.)
CREATE UNIQUE INDEX IF NOT EXISTS widget_configs_user_profile_key
    ON public.widget_configs (user_id, profile_id);

-- Hot path: every widget request resolves public_key -> config.
CREATE INDEX IF NOT EXISTS idx_widget_configs_public_key
    ON public.widget_configs (public_key);
CREATE INDEX IF NOT EXISTS idx_widget_configs_user_id
    ON public.widget_configs (user_id);

-- ============================================================================
-- RLS. The backend talks to Postgres with the SERVICE_ROLE key and bypasses
-- these entirely; they exist solely to protect the PUBLIC PostgREST Data API,
-- which is internet-reachable with the anon key.
--
-- Deny-all, matching the `profiles` posture in 14_rls_hardening.sql. Reading
-- this table with the anon key would enumerate every customer's widget keys,
-- allowed domains and spend caps, and writing it would let anyone raise their
-- own daily cap or point a widget at another account's profile. There is no
-- legitimate direct-from-browser access path — the SPA reads widget config
-- through the authenticated backend like every other settings surface.
-- ============================================================================
ALTER TABLE public.widget_configs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS widget_configs_no_public ON public.widget_configs;
CREATE POLICY widget_configs_no_public ON public.widget_configs
    USING (false) WITH CHECK (false);

-- ============================================================================
-- Per-day aggregate counters. NOT conversation content — no messages, no
-- visitor identity, nothing that survives as personal data. This is what makes
-- "we never store conversations" compatible with the owner still being able to
-- tell whether the thing is working, and specifically to notice that N people
-- asked something the assistant could not answer.
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.widget_daily_stats (
    widget_id      uuid NOT NULL REFERENCES public.widget_configs(id) ON DELETE CASCADE,
    day            date NOT NULL,
    conversations  integer NOT NULL DEFAULT 0,
    messages       integer NOT NULL DEFAULT 0,
    voice_seconds  integer NOT NULL DEFAULT 0,
    unanswered     integer NOT NULL DEFAULT 0,
    credits_used   numeric NOT NULL DEFAULT 0,
    PRIMARY KEY (widget_id, day)
);

ALTER TABLE public.widget_daily_stats ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS widget_daily_stats_no_public ON public.widget_daily_stats;
CREATE POLICY widget_daily_stats_no_public ON public.widget_daily_stats
    USING (false) WITH CHECK (false);
