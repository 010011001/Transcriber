# EC2 → PlayGrounds home-server migration

**Date:** 2026-08-31
**Status:** design approved, not yet executed
**Owner action required:** Cloudflare DNS change, AWS snapshot + terminate

---

## Goal

Retire the EC2 instance (`15.134.108.140`, `t3.large`) and serve
soundinked.com from the home server **PlayGrounds**, with no change in
functionality and no window where the site is broken.

## Non-goals

Explicitly out of scope, and each for a reason:

- **Removing R2 from the upload path.** Deferred to its own project. See
  *The upload constraint* below — this is not a tidy-up, it is a feature build.
- **Upgrading dependencies.** `requirements.txt` is `==`-pinned from a `pip freeze`
  in the healthy prod container. Changing versions in the same session as changing
  hosting means any breakage has two candidate causes. `fastapi==0.109.2`,
  `boto3==1.34.13` and the Python 3.11-vs-3.12 Dockerfile/venv gap are real debt,
  tracked, not touched here.
- **Moving Ollama's cloud models local.** Unrelated to hosting.
- **Rebuilding backups.** They keep pushing to R2, unchanged.

## Decisions

| Decision | Chosen | Why |
|---|---|---|
| Upload path | **Phase it — R2 untouched** | Cutting R2 out requires chunked upload; not during a migration |
| DB backups | **Keep pushing to R2** | Only off-site copy; matters *more* on a home box |
| Workers | **4** (was 8) | 2 active users in 7 days; frees 3 GB. Trivially reversible |
| Cutover | **Hard, this session** | Owner's call, stated twice |
| Snapshot before terminate | **Yes** | Costs cents; makes the one irreversible step recoverable |

## The upload constraint (why R2 stays)

Cloudflare's free plan caps request bodies at **100 MB**. Today's 1.5 GB uploads
work only because the browser `PUT`s straight to `*.r2.cloudflarestorage.com`,
which is not a proxied zone. Route uploads through the tunnel instead and the cap
collapses to 100 MB.

There is no chunked upload to fall back on — `frontend/src/lib/r2Upload.ts` is a
single `XMLHttpRequest.PUT`. Removing R2 therefore means building chunking,
reassembly, resume, orphan cleanup and integrity checks on the most load-bearing
path in the product. That is a project, not a migration step.

**Note the request this satisfies anyway:** the file already lands on local disk
and is already deleted from R2 — `DownloadAndProcessR2FileTask` in
`app/worker/tasks.py` calls `download_from_r2` then `delete_from_r2`. After the
move that local disk is `/mnt/external` on this box. R2 is a transit hop, not a
store.

## Architecture

**Before**

```
visitor → Cloudflare → (public internet) → EC2 15.134.108.140
                                             nginx:80 → api:8002 → 8 workers
browser → R2 (direct PUT, 1.5 GB) → worker downloads → EC2 disk → deletes from R2
EC2 → reverse SSH tunnel → PlayGrounds tinyproxy  (residential IP for yt-dlp)
EC2 → R2 (nightly encrypted DB backup)
```

**After**

```
visitor → Cloudflare → (cloudflared tunnel) → PlayGrounds
                                                nginx:80 → api:8002 → 4 workers
browser → R2 (direct PUT, unchanged) → worker downloads → /mnt/external → deletes
PlayGrounds egresses via its own residential IP (no proxy hop needed)
PlayGrounds → R2 (nightly encrypted DB backup, unchanged)
```

The tunnel removes the open origin documented in the security notes: there is no
public IP left to reach past Cloudflare.

## Changes

### 1. `.env`

Pull from prod (108 keys) into local (104):

- `BACKUP_PASSPHRASE` — **lose this and every backup is unreadable**
- `FACEBOOK_APP_ID`, `FACEBOOK_APP_SECRET`, `FACEBOOK_VERIFY_TOKEN`

Reconcile two drifted values — **prod wins**:

- `R2_MAX_UPLOAD_MB`: local `1500` → `1024`
- `UPLOADS_HOST_DIR`: `/opt/soundinked/uploads` → `/mnt/external/Projects/Transcriber/uploads`

Keep local's `REDIS_DATA_DIR=/mnt/external/Projects/Transcriber/redis-data`.

### 2. Delete `docker-compose.override.yml`

It sets `ENVIRONMENT: development` (auto-allows localhost origins, weakening the
origin guard) and hides nginx behind a `prod-like` profile, so nothing serves on
:80. Left in place, the cutover fails silently in the worst way — the site is
down *and* origin enforcement is off.

### 3. Workers 8 → 4

Delete `worker-5` … `worker-8`. Declared limits fall 9,344 MB → 6,272 MB.

### 4. Cloudflare DNS — **owner action**

No tunnel edit needed: `/etc/cloudflared/config.yml` already routes
`soundinked.com`, `www.soundinked.com` and `api.soundinked.com` to
`http://localhost:80`, alongside `singerist.com` on `:4000`.

Replace each hostname's A record with a CNAME to `<TUNNEL-ID>.cfargotunnel.com`,
proxied (orange cloud). Read the real tunnel ID from the first line of
`/etc/cloudflared/config.yml` (`sudo grep '^tunnel:' /etc/cloudflared/config.yml`)
— it is deliberately not written down here. There is no Cloudflare API token in
`.env`, so this is dashboard work.

### 5. Cron

```
*/15 * * * * /mnt/external/Projects/Transcriber/scripts/hermes_watchdog.sh >> /var/log/hermes_watchdog.log 2>&1
15 3 * * *   /mnt/external/Projects/Transcriber/scripts/backup_db.sh      >> /var/log/soundinked_backup.log 2>&1
```

`deploy.sh` resets file modes and has un-executabled a cron script before —
`chmod +x` both and verify after every deploy.

### 6. `YTDLP_PROXY`

The proxy existed to borrow this box's residential IP. Containers here already
egress that way, so it should be removable — **verify with a real YouTube
transcription before deleting the key**, do not assume.

## Risks

| Risk | Mitigation |
|---|---|
| Missed `.env` key discovered after terminate | EBS snapshot before terminate; diff key lists both ways first |
| `/` has 31 GB free, Docker root is `/var/lib/docker` on `/` | Check headroom before build; move data-root to `/mnt/external` if tight |
| In-flight tasks lost at flip | Drain queue before cutover; local Redis is a different Redis |
| Home uptime/power/ISP is now the SLA | Accepted. `cloudflared` self-heals in ~3 min after a reboot |
| Frontend build OOMs | 15 GB here vs 7.6 GB on EC2 — strictly better |
| 4 workers too few | One-line revert; watch queue depth |

**Already fixed (committed separately):** Redis was published as
`ports: "6379:6379"`, reachable from every device on the LAN because Docker's
iptables rules sit ahead of UFW's. Now `expose`.

## Runbook

**Phase A — evacuate (EC2 still live, nothing user-visible)**
1. Diff prod vs local `.env` both directions; copy the 4 prod-only keys; fix the 2 drifted values.
2. Copy `BACKUP_PASSPHRASE` somewhere off-box. It is the single point of failure.
3. Snapshot prod crontab and any runtime config not in git.
4. Confirm no *unexpected* code drift. Prod sits at `22673ba`; local is ahead only
   by the Redis `expose` fix and this spec, both made after the decision to move.
   Anything else ahead on prod means someone edited the box directly — read it
   before proceeding.

**Phase B — build locally (EC2 still live)**
5. Delete `docker-compose.override.yml`; apply the 4-worker change.
6. `./scripts/deploy.sh` — cold start forces frontend build (`static/index.html` absent) and image build.
7. Wait for 9/9 healthy.

**Phase C — verify before any user sees it**
8. `curl -H 'Host: api.soundinked.com' http://localhost/health` → 200.
9. `curl -H 'Host: soundinked.com' http://localhost/` → the SPA.
10. Real file transcription end-to-end (exercises R2 → local disk → delete).
11. Real YouTube URL transcription (proves the proxy question).
12. `/live` WebSocket session.

**Phase D — flip**
13. Drain the queue on EC2; stop its stack so it cannot process or double-fire cron.
14. **Owner:** repoint the 3 DNS records to the tunnel.
15. Verify each hostname externally; watch `cloudflared` logs.

**Phase E — retire**
16. Install cron; `chmod +x` both scripts; force one backup run and verify the R2 object.
17. **Owner:** EBS snapshot, then terminate the instance and delete the volume.

## Verification

`pytest tests/unit` is the only automated gate (CI has been dead since
2026-08-06). Everything else in Phase C is manual and must pass **before** step
14, because after step 14 a failure is user-visible.

## Rollback

Before step 17, rollback is: repoint DNS to EC2, start its stack. After step 17
there is no rollback — only the snapshot. That is why the snapshot is not
optional.

## Open items

- No off-box copy of `.env` / `BACKUP_PASSPHRASE` yet. Phase A step 2 closes this.
- Home uptime is now the availability story. No UPS, no failover, by choice.
