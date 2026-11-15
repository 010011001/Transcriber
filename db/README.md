# Database — SoundInk (Supabase Postgres)

**2026-11-15:** migrations **38** (private assistant document library, chunks,
owner-scoped staging/retrieval, tags, quotas and RLS) and **39** (chat-only widget
transition and `assistant_chat` transcript type) are applied. See
[Chat Assistant operations](../docs/CHAT_ASSISTANT.md). The existing schema dump
was not regenerated on this host because `pg_dump` is unavailable; apply these
versioned migrations after restoring the older snapshot. Migration smoke tests
run with synthetic rows inside a transaction that always rolls back.

The database is **Supabase** (external managed Postgres). The app reaches it with the
**service-role key** and filters by `user_id` in Python; **Row Level Security (RLS)** is
the backstop for the public Supabase Data API. Nothing in the app executes these `.sql`
files — they are applied **by hand in the Supabase SQL editor**.

## Files

| File | Purpose |
|------|---------|
| `schema.sql` | **Authoritative schema snapshot** — real `pg_dump --schema-only` of the live DB (2026-07-17). Regenerate after every applied migration (command below). Contains no data/secrets — safe to commit. |
| `schema_introspection.txt` | Human-readable audit report (tables, RLS policies, indexes, constraints) from the same date. |
| `migrations/` | Ordered, incremental migrations. Apply in numeric order. |

> The old `supabase_schema.STALE.sql` was DELETED 2026-07-17 — it still contained the
> dangerous pre-hardening `profiles` UPDATE policy and had drifted badly (8 live tables
> missing, dead `folders` table present). `schema.sql` replaces it.

Regenerating the snapshot:

```
pg_dump --schema-only --schema=public --no-owner --no-privileges \
    --file=db/schema.sql "$SUPABASE_DB_URL"
```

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
| 14 | `14_rls_hardening.sql` | RLS hardening — all tables RLS-on, `profiles UPDATE` denied | ✅ |
| 15 | `15_voice_profile_mode.sql` | `voice` mode on assistant_profiles | ✅ |
| 16 | `16_voice_knowledge_sections.sql` | voice_* knowledge sections | ✅ |
| 17 | `17_auth_redesign_terms_profile_completed.sql` | terms/profile_completed columns (auth redesign) | ✅ |
| 18 | `18_billing_redesign_subscriptions.sql` | **billing redesign**: sub/addon/trial pools, tier CHECK, grandfathering | ❌ **apply together with deploying the 2026-07-16 billing code** |
| 19 | `19_rls_update_check_and_hygiene.sql` | UPDATE `WITH CHECK` fixes (notifications/failed_attempts), api_keys + failed_attempts Data-API writes dropped, consent-mode + source_type CHECKs, 4 duplicate indexes dropped | ✅ 2026-07-17 (applied before 18 — independent) |

> ⚠️ Migrations 01–17 `ALTER` tables that were originally created in the Supabase dashboard
> (not in a tracked file). For a brand-new database, apply **`schema.sql`** (the full
> authoritative snapshot — includes every table AND the current RLS posture), then only
> migrations newer than the snapshot date. **14 + 19 are idempotent** — re-run them any
> time to reassert the RLS security posture.

## Known dead schema

- **`folders` / `folder_id`** — present in the old snapshot and as an FK, but **not referenced
  anywhere in `app/` or `frontend/src/`**. No folders feature exists. Confirmed dead 2026-06-19;
  left in place (not dropped) per the project's Forbidden Operations rule.

## Migrating to a new host

The database does **not** move during the VM migration — Supabase is managed and external.
A new app VM just needs the same `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` / `SUPABASE_DB_URL`
in its `.env`. See `../DEPLOY.md`.
