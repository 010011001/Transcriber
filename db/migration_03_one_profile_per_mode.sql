-- Migration 03: enforce one assistant profile per (user, mode).
--
-- A user gets exactly one interview profile and one sales/discovery
-- profile. This prevents the multi-profile confusion where several
-- profiles of the same mode compete to be the "active" one.
--
-- Prerequisite: any pre-existing duplicates must be removed first
-- (the API now blocks new duplicates; existing test data was cleaned
-- up manually before this ran).

ALTER TABLE public.assistant_profiles
    ADD CONSTRAINT assistant_profiles_user_mode_key UNIQUE (user_id, mode);
