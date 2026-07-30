-- ─────────────────────────────────────────────────────────────────────────────
-- 26. Daily free pool 6 -> 12 credits/day (2026-07-30)
--
-- Paired with FILE_CREDIT_UNIT_MINUTES 10 -> 5 in app/config. The free
-- allowance in MINUTES is deliberately UNCHANGED:
--     before: 6 credits x 10 min = 60 min/day
--     after : 12 credits x  5 min = 60 min/day
-- so this costs nothing extra (~$0.04/day per fully-active free user at the
-- measured Groq Whisper v3 Turbo rate of $0.04/hr). It exists so the free tier
-- keeps reading as "1 hour/day" now that a credit buys 5 minutes, not 10.
--
-- WHY A MIGRATION IS REQUIRED, not just the config default:
--   consume_credits() does a LAZY per-user reset that reads
--     profiles.max_free_credits  ->  falling back to settings.DAILY_FREE_CREDITS
--   while reset_all_free_credits() (the noon-UTC bulk job) writes the flat
--   settings value. Migration 18 wrote max_free_credits = 6 onto every row, so
--   shipping the config change alone would split the two paths: users would get
--   6 from the lazy reset and 12 from the nightly job, depending purely on
--   whether they transcribed before or after noon UTC.
--
-- Idempotent. Safe to re-run.
-- ─────────────────────────────────────────────────────────────────────────────

ALTER TABLE public.profiles ALTER COLUMN max_free_credits SET DEFAULT 12;

-- Only move rows still sitting on the OLD default. If a custom per-user
-- allowance is ever set by an admin, this leaves it alone (migration 18's
-- blanket `<> 6` rewrite is exactly what we do NOT want to repeat).
UPDATE public.profiles
   SET max_free_credits = 12
 WHERE max_free_credits = 6;

-- Top the live balance up once so today's users see the new pool immediately
-- rather than waiting for the next noon-UTC reset. Never REDUCES a balance.
UPDATE public.profiles
   SET free_credits = 12
 WHERE COALESCE(free_credits, 0) < 12
   AND max_free_credits = 12;
