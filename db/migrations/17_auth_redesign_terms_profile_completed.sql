-- Migration 17: auth redesign — terms acceptance + onboarding
-- completion flag; drop gender (removed from the app).

-- 1. Drop gender (29 rows had values, all non-PII demographic data)
ALTER TABLE public.profiles DROP COLUMN IF EXISTS gender;

-- 2. Add terms_accepted boolean (separate from the existing
--    terms_accepted_at timestamp — explicit acceptance flag)
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                 WHERE table_name='profiles'
                 AND column_name='terms_accepted') THEN
    ALTER TABLE public.profiles
      ADD COLUMN terms_accepted boolean DEFAULT false;
  END IF;
END $$;

-- 3. profile_completed boolean (true after /auth/signup/onboarding)
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                 WHERE table_name='profiles'
                 AND column_name='profile_completed') THEN
    ALTER TABLE public.profiles
      ADD COLUMN profile_completed boolean DEFAULT false;
  END IF;
END $$;

-- 4. Backfill: users who already have full_name + birthdate
--    are treated as "completed" (they finished the old flow)
UPDATE public.profiles
   SET profile_completed = true
 WHERE full_name IS NOT NULL
   AND birthdate IS NOT NULL;
