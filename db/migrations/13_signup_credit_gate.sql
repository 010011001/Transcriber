-- Migration 05: gate the signup free-credit trial behind email confirmation.
--
-- Previously /auth/register granted 5 free credits unconditionally, even when
-- Supabase requires email confirmation before login. That let disposable
-- emails farm free credits without ever confirming. Now /auth/register sets
-- free_credits=0 + signup_credits_granted=false when confirmation is pending,
-- and /auth/me grants the 5 credits once on the first call after confirmation.

ALTER TABLE public.profiles
    ADD COLUMN IF NOT EXISTS signup_credits_granted boolean DEFAULT true;

-- Existing users already received their credits historically; backfill true
-- so this migration doesn't retroactively withhold credits from anyone.
UPDATE public.profiles SET signup_credits_granted = true WHERE signup_credits_granted IS NULL;
