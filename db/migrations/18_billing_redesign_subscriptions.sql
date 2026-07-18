-- 18_billing_redesign_subscriptions.sql
-- 2026-07-16 billing redesign: auto-renewing subscriptions, 5-minute credit
-- unit, 4-tier model (free/starter/creator/pro), pool split
-- (daily free / monthly sub / never-expiring add-on / 7-day trial).
-- See docs/superpowers/specs/2026-07-16-billing-redesign-subscriptions-design.md

-- ── 1. New profile columns ────────────────────────────────────────────
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS sub_credits            double precision NOT NULL DEFAULT 0;
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS addon_credits          double precision NOT NULL DEFAULT 0;
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS trial_credits          double precision NOT NULL DEFAULT 0;
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS sub_status             text             NOT NULL DEFAULT 'none';
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS sub_renews_at          timestamptz;
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS dodo_subscription_id   text;
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS coach_previews_used    integer          NOT NULL DEFAULT 0;
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS coach_previews_week    text;

-- ── 2. Convert existing paid balances ────────────────────────────────
-- Old paid credit = 30 min; new credit = 5 min → ×6. Balances become
-- never-expiring add-on credits so nobody loses value.
UPDATE public.profiles
SET addon_credits = addon_credits
                    + (COALESCE(basic_credits, 0) + COALESCE(pro_credits, 0)) * 6,
    basic_credits = 0,
    pro_credits   = 0
WHERE COALESCE(basic_credits, 0) + COALESCE(pro_credits, 0) > 0;

-- ── 3. Grandfather existing paid users ───────────────────────────────
-- basic → starter, pro stays pro; 30-day grace window as 'grandfathered'
-- subscribers (no auto-renew — the lazy expiry downgrades them to free at
-- sub_renews_at + grace unless they subscribe via Dodo before then).
UPDATE public.profiles
SET subscription_tier = CASE subscription_tier WHEN 'basic' THEN 'starter' ELSE subscription_tier END,
    sub_status        = 'grandfathered',
    sub_renews_at     = now() + interval '30 days'
WHERE subscription_tier IN ('basic', 'pro');

-- ── 4. Trial welcome pass for accounts still inside their 7-day trial ─
UPDATE public.profiles
SET trial_credits = 30
WHERE subscription_tier = 'free'
  AND trial_ends_at IS NOT NULL
  AND trial_ends_at > now()
  AND trial_credits = 0;

-- ── 5. Daily free pool: 6/day for ALL tiers (was 5, free tier only) ──
-- max_free_credits did NOT exist in the live schema (2026-07-17 introspection:
-- the code always read it defensively with a default) — create it here.
ALTER TABLE public.profiles ADD COLUMN IF NOT EXISTS max_free_credits double precision NOT NULL DEFAULT 6;
UPDATE public.profiles SET max_free_credits = 6 WHERE max_free_credits <> 6;
-- Top everyone up once at migration time; the daily noon-UTC reset owns it after.
UPDATE public.profiles SET free_credits = 6 WHERE COALESCE(free_credits, 0) < 6;

-- ── 6. Constraints / hygiene ──────────────────────────────────────────
-- Allowed tier values (free + the 3 subscription tiers). Drop first in case
-- an older check exists under the same name.
ALTER TABLE public.profiles DROP CONSTRAINT IF EXISTS profiles_subscription_tier_check;
ALTER TABLE public.profiles
  ADD CONSTRAINT profiles_subscription_tier_check
  CHECK (subscription_tier IN ('free', 'starter', 'creator', 'pro'));

ALTER TABLE public.profiles DROP CONSTRAINT IF EXISTS profiles_sub_status_check;
ALTER TABLE public.profiles
  ADD CONSTRAINT profiles_sub_status_check
  CHECK (sub_status IN ('none', 'active', 'cancelled', 'past_due', 'grandfathered', 'expired'));

-- Webhook lookups by Dodo subscription id.
CREATE INDEX IF NOT EXISTS profiles_dodo_subscription_id_idx
  ON public.profiles (dodo_subscription_id)
  WHERE dodo_subscription_id IS NOT NULL;

-- NOTE: basic_credits / pro_credits columns are intentionally KEPT (zeroed)
-- for one release so a rollback stays possible; drop them in a follow-up
-- migration once the redesign has soaked in prod.
