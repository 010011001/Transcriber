# Database — SoundInk (Supabase Postgres)

The database is **Supabase** (external managed Postgres). The app reaches it with the
**service-role key** and filters by `user_id` in Python; **Row Level Security (RLS)** is
the backstop for the public Supabase Data API. Nothing in the app executes these `.sql`
files — they are applied **by hand in the Supabase SQL editor**.

## Files

| File | Purpose |
|------|---------|
| `migrations/` | Ordered, incremental migrations. Apply in numeric order. |
| `supabase_schema.STALE.sql` | ⚠️ **DO NOT RUN.** Historical pg_dump snapshot, out of date and dangerous (old self-edit `profiles` policy + dead `folders` table). Reference only. |

## Migration order

Apply these in order in the Supabase SQL editor. The numbering reflects the order they were
introduced over the project's history (consolidated from the old `db/` and `app/migrations/`
folders on 2026-06-22 — files were `git mv`'d, history preserved).

| # | File | What it does | Applied to prod |
|---|------|--------------|-----------------|
| 01 | `01_add_content_type_detection.sql` | content-type confidence column + index | ✅ |
| 02 | `02_add_notifications_table.sql` | in-app notifications table | ✅ |
| 03 | `03_add_user_paid_translations.sql` | per-user paid-translation dedup | ✅ |
| 04 | `04_transcriptions_fts_and_profile_columns.sql` | transcriptions full-text search + profile tier/metadata columns | ✅ |
| 05 | `05_merge_translation_cache.sql` | merge legacy `transcript_translations` into `user_paid_translations` | ✅ |
| 06 | `06_add_session_consent_logs.sql` | live-session consent logging | ✅ |
| 07 | `07_add_assistant_profiles.sql` | live-coach `assistant_profiles` + `assistant_knowledge` | ✅ |
| 08 | `08_coach_mode.sql` | coach `mode` column | ✅ |
| 09 | `09_one_profile_per_mode.sql` | UNIQUE(user_id, mode) on assistant_profiles | ✅ |
| 10 | `10_coach_qa.sql` | coach Q&A storage | ✅ |
| 11 | `11_add_bug_reports.sql` | Hermes `bug_reports` table | ✅ |
| 12 | `12_add_hermes_incidents.sql` | Hermes sentry `hermes_incidents` table | ✅ |
| 13 | `13_signup_credit_gate.sql` | `profiles.signup_credits_granted` (email-gated free credits) | ✅ |
| 14 | `14_rls_hardening.sql` | **authoritative RLS** — all tables RLS-on, `profiles UPDATE` denied | ✅ |

> ⚠️ The migrations `ALTER` tables that were originally created in the Supabase dashboard
> (not in a tracked file). For a brand-new database, recreate the base tables first
> (`profiles`, `transcriptions`, `generated_outputs`, `url_cache`, `payments`, `api_keys`,
> etc. — see the table list in `Soundinkedcore.md`), then apply 01→14. **14_rls_hardening.sql
> is idempotent and is the single source of truth for RLS** — re-run it any time to reassert
> the security posture. Never run `supabase_schema.STALE.sql`.

## Known dead schema

- **`folders` / `folder_id`** — present in the old snapshot and as an FK, but **not referenced
  anywhere in `app/` or `frontend/src/`**. No folders feature exists. Confirmed dead 2026-06-19;
  left in place (not dropped) per the project's Forbidden Operations rule.

## Migrating to a new host

The database does **not** move during the VM migration — Supabase is managed and external.
A new app VM just needs the same `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` / `SUPABASE_DB_URL`
in its `.env`. See `../DEPLOY.md`.
