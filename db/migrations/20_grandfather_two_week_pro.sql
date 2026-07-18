-- 20_grandfather_two_week_pro.sql  (2026-07-18)
--
-- Operator decision (supersedes migration 18's grandfathering economics):
-- instead of "converted ×6 balances as never-expiring add-on credits + 30-day
-- window", every legacy paying customer gets a clean **2-week full Pro pass**:
--   - tier → pro (includes the one old-Basic→Starter user)
--   - sub_credits → 2000 (the full Pro monthly pool)
--   - addon_credits → 0 (converted balances removed; also wipes the operator's
--     own 150-credit test-mode purchase — accepted)
--   - sub_renews_at → now() + 14 days (lazy expiry in get_user_profile then
--     downgrades to free at +14d + SUB_EXPIRY_GRACE_DAYS(3) unless they
--     subscribe via Dodo before then; no Dodo subscription exists for these
--     users, so no webhook will ever renew them)
--   - sub_status stays 'grandfathered' (distinguishes them from real subs)
--
-- Reversible: prior balances snapshotted to _backup_grandfather_20260718
-- (RLS auto-enabled by the rls_auto_enable event trigger → deny-all, service
-- role only). Drop the backup table once the window has passed uneventfully.

CREATE TABLE IF NOT EXISTS public._backup_grandfather_20260718 AS
SELECT id, subscription_tier, sub_status, sub_credits, addon_credits,
       trial_credits, sub_renews_at, now() AS backed_up_at
FROM public.profiles
WHERE sub_status = 'grandfathered';

UPDATE public.profiles
SET subscription_tier = 'pro',
    sub_credits       = 2000,
    addon_credits     = 0,
    sub_renews_at     = now() + interval '14 days'
WHERE sub_status = 'grandfathered';
