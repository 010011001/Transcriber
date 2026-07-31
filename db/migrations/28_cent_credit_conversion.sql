-- ─────────────────────────────────────────────────────────────────────────────
-- 28. Cent-credit conversion (2026-07-31) — PHASE 2 of the pricing rework
--
-- 1 credit now equals $0.01 EXACTLY, on every tier.
--
-- WHY. A credit used to be worth a DIFFERENT amount depending on which plan
-- bought it — $0.016650 on Starter, $0.015377 on Creator, $0.014995 on Pro.
-- That made a fixed per-minute price impossible to express: "GBP 0.03/min for
-- Voice AI" would have been three different prices. Tiers are now priced at
-- round dollars ($10/$20/$30 for 1000/2000/3000 credits) so credits are simply
-- cents with a friendlier name — which is what makes Phase 3 possible at all.
--
-- ⚠️ EXISTING BALANCES MUST BE CONVERTED OR EVERY USER IS ROBBED.
-- A user holding 500 credits held $7.50 of value at the old Pro rate. Left
-- alone, those same 500 credits would be worth $5.00 after this deploy.
--
-- CONVERSION FACTOR = 1.67, chosen so NOBODY loses:
--     Starter credit $0.016650 / $0.01 = 1.665   <- the most generous case
--     Creator credit $0.015377 / $0.01 = 1.538
--     Pro     credit $0.014995 / $0.01 = 1.499
-- Applying the Starter factor to everyone slightly OVER-credits Creator and
-- Pro holders. That is deliberate: the alternative is per-tier factors, and a
-- balance is a single pooled number that may have been accumulated across
-- several plans and add-on packs, so there is no honest way to attribute it.
-- Over-granting a few dollars once is far cheaper than a support queue of
-- people correctly pointing out their credits shrank.
--
-- Applies to the pools that represent PURCHASED or GRANTED value:
--     sub_credits, addon_credits, trial_credits
-- free_credits is NOT scaled — it is a daily allowance that resets anyway, so
-- it is simply set to the new daily maximum.
--
-- Idempotent guard: a marker row in schema_migrations stops a re-run from
-- multiplying balances a second time. Re-running this file is otherwise
-- CATASTROPHIC (1.67x compounding), so the guard is not optional.
-- ─────────────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.schema_migrations (
    name text PRIMARY KEY,
    applied_at timestamp with time zone NOT NULL DEFAULT now()
);

DO $$
DECLARE
    factor numeric := 1.67;
    new_daily numeric := 20;
BEGIN
    IF EXISTS (SELECT 1 FROM public.schema_migrations
                WHERE name = '28_cent_credit_conversion') THEN
        RAISE NOTICE 'migration 28 already applied — balances NOT touched again';
        RETURN;
    END IF;

    -- Purchased / granted pools scale with the credit re-denomination.
    UPDATE public.profiles
       SET sub_credits   = ROUND(COALESCE(sub_credits, 0)   * factor),
           addon_credits = ROUND(COALESCE(addon_credits, 0) * factor),
           trial_credits = ROUND(COALESCE(trial_credits, 0) * factor);

    -- Daily allowance: re-denominated, not scaled. 12 x 5min and 20 x 3min are
    -- both 60 free minutes/day. max_free_credits is read FIRST by the lazy
    -- reset in consume_credits, so it must move in lockstep with the config
    -- default or the two reset paths disagree (see migration 26).
    ALTER TABLE public.profiles ALTER COLUMN max_free_credits SET DEFAULT 20;
    UPDATE public.profiles SET max_free_credits = new_daily WHERE max_free_credits = 12;
    UPDATE public.profiles
       SET free_credits = new_daily
     WHERE COALESCE(free_credits, 0) < new_daily AND max_free_credits = new_daily;

    INSERT INTO public.schema_migrations (name) VALUES ('28_cent_credit_conversion');
    RAISE NOTICE 'migration 28 applied: balances x% , daily free -> %', factor, new_daily;
END $$;
