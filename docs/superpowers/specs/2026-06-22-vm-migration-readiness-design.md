# SoundInk — VM Migration-Readiness + Safe Cleanup (Design)

**Date:** 2026-06-22
**Goal:** Make SoundInk safe to lift-and-shift onto a single AWS EC2 VM running the
existing Docker Compose stack, plus surgical, provably-safe code/DB cleanup.
**Hard constraint:** Zero behavior change to the current production server.

---

## Background

SoundInk is a live, revenue-generating transcription platform (FastAPI + Celery +
Redis + nginx, React frontend, Supabase as external managed DB, Groq/AssemblyAI/Ollama
cloud APIs, Dodo Payments). It currently runs on a home server ("PlayGrounds") where all
Docker apps live under `/mnt/external`. The codebase is already well-organized; the
project's own engineering rules (`Soundinkedcore.md`) mandate surgical changes and forbid
broad refactors. This work therefore optimizes for **migration-readiness**, not a rewrite.

Target: a single Ubuntu EC2 instance running `docker compose up -d` (lift-and-shift).
Supabase stays external (no DB server migration). TLS terminates at Cloudflare; origin
nginx serves `:80` only.

---

## Findings (from the actual codebase, not docs)

1. **Host-specific absolute paths in `docker-compose.yml`** — the only thing that hard-breaks
   a lift-and-shift:
   - line 24, 67: `/mnt/external/Projects/Transcriber/uploads:/app/uploads`
   - line 119: `/mnt/external/docker-data/redis:/data`
   These paths do not exist on a fresh EC2 VM → bind mounts fail.

2. **`.env.example` is ~40 keys out of sync with `.env`.** Missing every pool key
   (`OLLAMA_KEY_*`, `ASSEMBLYAI_*`, `HERMES_OLLAMA_KEY_*`), all `DODO_*`, `SUPABASE_*`,
   `R2_*`, `RESEND_*`, `WEBHOOK_SIGNING_SECRET`, `UPLOAD_DIR`/`OUTPUT_DIR`, `FRONTEND_URL`,
   `MAX_LIVE_SESSIONS`, `ADMIN_PASSWORD_HASH`. A new VM provisioned from `.env.example`
   would come up half-configured and fail subtly.

3. **Dual, tracked migration directories** with no single ordered source of truth:
   `db/` (`migration_01…06` + `supabase_schema.sql`) and `app/migrations/` (8 `add_*.sql`).
   Confusing for a fresh-DB setup.

4. **`db/supabase_schema.sql` is a stale pg_dump** — still contains the dangerous old
   `profiles UPDATE` policy and the dead `folders` table. Running it during setup would
   undo the RLS hardening. (Already flagged in `Soundinkedcore.md`.)

5. **Dead `folders` table** — `folders`/`folder_id` referenced nowhere in `app/` or
   `frontend/src/`. Confirmed dead.

6. **Memory ceiling ~8.4 GB** (sum of compose `mem_limit`s: 8 workers × 768MB +
   hermes-worker 768MB + api 1GB + redis 512MB + nginx 128MB). Transcription is cloud
   (Groq), so no local model RAM; real usage is lower, but size for the ceiling + headroom.

7. **Clean already:** no tracked `.pyc`/`__pycache__`/junk; `nginx.conf` is portable
   (Docker DNS resolver, service names, no host paths); `Dockerfile` is clean (non-root
   user, pinned yt-dlp, EXPOSE 8002).

---

## Approach

Three workstreams, all on a feature branch, each verified before commit. Nothing runs
against production; nothing changes current-server behavior.

### 1. Portability — make host paths env-driven (defaults = current paths)

`docker-compose.yml`:
```yaml
# uploads (api + worker-base)
- ${UPLOADS_HOST_DIR:-/mnt/external/Projects/Transcriber/uploads}:/app/uploads
# redis — switch to a named volume (portable, no host path dependency)
volumes:
  - redis-data:/data
# (named volume declared under top-level `volumes:`)
```
On the current server (env vars unset) the uploads path resolves to the **exact current
path** → no change. Redis moves to a named Docker volume; on the existing box this is a
one-time data copy during a maintenance window, OR keep the bind mount via
`${REDIS_DATA_DIR:-/mnt/external/docker-data/redis}` if the user prefers zero data move
now. **Decision: named volume for the new VM; document both.** `docker compose config`
must show identical resolved paths for the uploads mount before applying.

### 2. Environment hygiene + EC2 deploy runbook

- **Rebuild `.env.example`** to mirror every key the app reads (`app/config/__init__.py`
  + pools), grouped and commented, **placeholder values only** (no secrets). `.env` itself
  is never read/edited/printed.
- **Add `DEPLOY.md`** (root) — beginner-friendly, AWS-EC2-specific:
  - EC2 instance recommendation + sizing rationale (see below)
  - Security group: inbound 22 (SSH, your IP) + 80 (Cloudflare) only
  - Install Docker + Compose plugin
  - Clone → set `UPLOADS_HOST_DIR` (or accept default) → fill `.env` → `docker compose build`
    → `docker compose up -d`
  - Data move: copy `uploads/` + `outputs/`; Redis = **clean cutover** (drain queue, no
    copy needed) as default, hot-copy AOF documented as the alternative
  - Cloudflare DNS repoint to new EC2 IP; confirm SSL mode Full
  - Supabase: external, no migration; confirm new IP not blocked
  - Post-cutover smoke checks (curl set from `Soundinkedcore.md`)

### 3. Safe code/DB cleanup

- **Consolidate migrations** into `db/migrations/` via `git mv` (history preserved); add
  `db/README.md` listing apply order + "already applied to prod" notes. Reference files
  only — not executed by the app, zero runtime impact.
- **Quarantine** `db/supabase_schema.sql` → `db/supabase_schema.STALE.sql` with a
  DO-NOT-RUN header. Not deleted, not run.
- **Document** the dead `folders` table in `db/README.md` as confirmed-dead. **No DDL,
  no drop** (per Forbidden Operations).
- `.gitignore`/`.dockerignore`: already correct, leave alone.

### Explicitly NOT doing (out of scope, risk before migration)

Splitting large service files, reworking service boundaries, broad import changes, adding
auth to legacy routes, any DDL against prod, editing `nginx.conf`/`Dockerfile`/`.env`.

---

## EC2 Sizing Recommendation

| Item | Recommendation | Why |
|---|---|---|
| Instance (smooth) | **t3.xlarge** (4 vCPU, 16 GB) | Comfortably above the 8.4 GB ceiling + OS + headroom; bursty CPU fits cloud-API-bound workload |
| Instance (minimum) | **t3.large** (2 vCPU, 8 GB) + **4 GB swap** | Meets the ceiling tightly; swap covers spikes; acceptable for low concurrency |
| Disk | **30–40 GB gp3 EBS** | OS + Docker images + uploads/outputs working files (media is transient; transcripts small) |
| Region | Closest to users / Supabase (`ap-southeast-2`) | Lower DB + API latency |
| Network | Security group 22 (your IP) + 80 (Cloudflare ranges) | Matches Cloudflare-terminated TLS, origin :80 |

t3.large is the floor; t3.xlarge is the "runs smoothly" pick. Both are burstable;
if CPU credits run low under sustained load, move to **m7i.large/xlarge** (non-burstable).

---

## Testing / Verification

- `docker compose config` → uploads mount resolves to current path (proves no prod change).
- `./venv/bin/python -m pytest tests/unit` → stays green after every change.
- Commits are small and reversible on a feature branch; nothing pushed to `main` without
  the user's go-ahead.

## Risks / Edge Cases

- **Redis named-volume switch** changes where Redis data lives. Mitigation: default to
  clean cutover on the new VM (no copy); on the *current* box, keep bind mount unless the
  user opts into the one-time copy. Current prod behavior unchanged either way.
- **`.env.example` drift** could recur as new env vars are added. Mitigation: DEPLOY.md
  notes to keep it in sync with `app/config/__init__.py`.
- **Domain hardcodes** (`soundinked.com` in CORS + Hermes checks) are fine while the domain
  is unchanged; DEPLOY.md flags them for any future rename. Not refactored now.
