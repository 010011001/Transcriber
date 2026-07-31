-- ─────────────────────────────────────────────────────────────────────────────
-- 27. Annual billing (2026-07-31)  — PHASE 1 of the pricing rework
--
-- Adds yearly subscriptions alongside monthly. Competitors advertise their
-- ANNUAL rate (Otter $8.33, Fireflies $10) while SoundInked only showed a
-- monthly price, so a buyer comparing $29.99 to $8.33 saw a 3.6x gap that was
-- entirely billing cadence rather than value.
--
-- ⚠️ THE CREDIT POOL STAYS MONTHLY. Paying yearly buys 12 monthly pools, not
-- one 12x pool — otherwise a subscriber could burn a whole year's allowance in
-- week one and still hold the plan for 11 more months. Dodo fires
-- subscription.renewed once a YEAR for these, so the monthly top-up cannot be
-- driven by the webhook. It is done lazily in
-- user_service.normalize_profile_row (the same read-time path that already
-- handles lazy tier expiry and trial expiry) using the two columns below.
--
--   sub_period               'monthly' | 'annual' — which cadence they bought
--   sub_credits_refreshed_at when the MONTHLY pool was last topped up
--
-- Refresh rule is a CALENDAR-MONTH change, not a 30-day window: exactly 12
-- top-ups per year, and no drift.
--
-- Existing rows are all monthly by definition (annual did not exist), so the
-- default backfills correctly and no data migration is needed.
--
-- Idempotent. Safe to re-run.
-- ─────────────────────────────────────────────────────────────────────────────

ALTER TABLE public.profiles
    ADD COLUMN IF NOT EXISTS sub_period text NOT NULL DEFAULT 'monthly';

ALTER TABLE public.profiles
    ADD COLUMN IF NOT EXISTS sub_credits_refreshed_at timestamp with time zone;

-- Only the two cadences exist; anything else is a bug, not a new feature.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'profiles_sub_period_check'
    ) THEN
        ALTER TABLE public.profiles
            ADD CONSTRAINT profiles_sub_period_check
            CHECK (sub_period IN ('monthly', 'annual'));
    END IF;
END $$;

-- Seed the refresh clock for anyone already on a paid plan so their first
-- lazy check does not immediately re-grant a pool they already hold.
UPDATE public.profiles
   SET sub_credits_refreshed_at = COALESCE(sub_credits_refreshed_at, now())
 WHERE subscription_tier IN ('starter', 'creator', 'pro');
