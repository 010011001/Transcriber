-- Migration 33: where a business's timezone came from.
--
-- profiles.timezone already exists and already defaults to 'UTC'. What it has
-- never had is a way to be anything else: handle_new_user() hardcodes 'UTC' at
-- signup, and ProfileUpdateRequest carries no timezone field, so no request
-- could ever change it. Meanwhile the widget read its own copy from the theme
-- blob and Cal.com's schedule — the value that actually decides when a booking
-- lands — was never read at all.
--
-- The result was silent and total: every account resolved "tomorrow at 2pm" in
-- UTC. A Dubai clinic four hours out, a US customer's 2pm landing at 6am, and
-- no error anywhere because the booking itself succeeds.
--
-- WHY A SOURCE COLUMN AND NOT JUST THE VALUE. Once Cal.com can write this
-- field on every connect, a plain value cannot express "the owner told us
-- otherwise". Someone who deliberately sets Asia/Dubai would have it silently
-- reverted the next time they reconnected their calendar, which is a worse
-- failure than the one being fixed here — it punishes the person who noticed.
-- Precedence is user > calcom > browser > default, enforced in
-- timezone_service.record_timezone().
--
-- 'default' rather than NULL: the column is NOT NULL like timezone itself, so
-- every row states its provenance and no read has to treat absence as a case.

ALTER TABLE public.profiles
    ADD COLUMN IF NOT EXISTS timezone_source text NOT NULL DEFAULT 'default';

-- Constrain to the four known sources. A typo'd source would otherwise sort
-- as unknown precedence and silently lose to everything.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'profiles_timezone_source_check'
    ) THEN
        ALTER TABLE public.profiles
            ADD CONSTRAINT profiles_timezone_source_check
            CHECK (timezone_source IN ('user', 'calcom', 'browser', 'default'));
    END IF;
END $$;

COMMENT ON COLUMN public.profiles.timezone_source IS
    'Provenance of profiles.timezone: user > calcom > browser > default. '
    'A lower-precedence source never overwrites a higher one.';
