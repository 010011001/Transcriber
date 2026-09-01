# EC2 → PlayGrounds Cutover Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Serve soundinked.com from the PlayGrounds home server and terminate the EC2 instance, with no loss of secrets, data, or functionality.

**Architecture:** Traffic moves from `Cloudflare → public IP → EC2` to `Cloudflare → cloudflared tunnel → localhost:80`. The tunnel already exists and already routes all three hostnames, so the switch is a DNS change. The application code, the R2 upload path, and the R2 backup push are unchanged. Workers drop 8 → 4.

**Tech Stack:** Docker Compose, nginx, uvicorn/FastAPI, Celery, Redis, cloudflared, Cloudflare DNS, AWS EC2/EBS.

**Spec:** `docs/superpowers/specs/2026-08-31-ec2-to-home-server-migration-design.md`

## Global Constraints

- **`requirements.txt` stays `==` pinned.** Never widen to `>=`. No dependency changes in this migration.
- **Prod `.env` values win** over local ones for every shared key, except the three host-path/environment keys named in Task 2.
- **`pytest tests/unit` is the only automated gate.** CI has been dead since 2026-08-06. Baseline: 1722 passing.
- **Never change prod directly.** Read-only diagnosis on EC2 only, until Task 9 stops it.
- **The R2 upload path is out of scope.** Do not touch `r2_service.py`, `r2Upload.ts`, or `R2_MAX_UPLOAD_MB` semantics.
- **Nothing is irreversible until Task 12.** Do not terminate before the snapshot completes.

## Task order is not negotiable

Task 1 protects a secret that cannot be regenerated. Tasks 2–3 capture things that
exist only on a machine about to be destroyed. Do not reorder.

---

### Task 1: Get the irreplaceable secrets off EC2 — DO THIS FIRST

`BACKUP_PASSPHRASE` exists in exactly two places: prod `.env`, and nowhere else.
Every nightly backup in R2 is AES-256 encrypted with it. Terminate the box without
copying it and **every backup you own becomes permanently unreadable** — including
the ones that survive the migration.

**Files:**
- Create: `~/soundinked-secrets/prod.env.<date>` (outside the repo, never committed)
- Read: `ubuntu@15.134.108.140:/opt/soundinked/app/.env`

- [ ] **Step 1: Pull the entire prod .env to a directory outside the repo**

```bash
mkdir -p ~/soundinked-secrets && chmod 700 ~/soundinked-secrets
scp -i ~/Downloads/EC2/Soundink.pem \
    ubuntu@15.134.108.140:/opt/soundinked/app/.env \
    ~/soundinked-secrets/prod.env.20260831
chmod 600 ~/soundinked-secrets/prod.env.20260831
```

- [ ] **Step 2: Verify it arrived complete**

```bash
grep -cE '^[A-Z0-9_]+=' ~/soundinked-secrets/prod.env.20260831
```

Expected: `108`. Any other number means a truncated copy — re-run Step 1.

- [ ] **Step 3: Confirm the passphrase specifically is present and non-empty**

```bash
grep -q '^BACKUP_PASSPHRASE=.\+' ~/soundinked-secrets/prod.env.20260831 \
  && echo "PASSPHRASE CAPTURED" || echo "MISSING — STOP"
```

Expected: `PASSPHRASE CAPTURED`. If it prints `MISSING — STOP`, do not continue.

- [ ] **Step 4: Put a second copy somewhere that is not this machine**

Password manager, encrypted USB, or your own cloud. **This machine is now the
single point of failure for the entire product** — if its disk dies after EC2 is
gone, an off-box copy of this file is the only thing that saves you. This step is
manual and has no command. Do not skip it because it is inconvenient.

- [ ] **Step 5: Confirm the secrets dir is not inside the repo**

```bash
git status --porcelain
```

Expected: empty. `~/soundinked-secrets` is outside the repo by design.

---

### Task 2: Reconcile `.env` for this box

Prod has 108 keys, local has 104. Prod is the production truth, so prod's file
becomes the base — then exactly three keys are repointed for this machine.

**Files:**
- Modify: `/mnt/external/Projects/Transcriber/.env`
- Read: `~/soundinked-secrets/prod.env.20260831`

- [ ] **Step 1: Back up the current local .env**

```bash
cd /mnt/external/Projects/Transcriber
cp .env ~/soundinked-secrets/local.env.before-cutover.20260831
```

- [ ] **Step 2: See every value that differs, before overwriting anything**

```bash
cd /mnt/external/Projects/Transcriber
diff <(sort .env | grep -E '^[A-Z0-9_]+=') \
     <(sort ~/soundinked-secrets/prod.env.20260831 | grep -E '^[A-Z0-9_]+=') \
  | head -40
```

Read this output before continuing. Lines starting `<` are local-only values,
`>` are prod's. You are about to take prod's side on all of them except the three
in Step 3.

- [ ] **Step 3: Adopt prod's .env, then repoint the three host-specific keys**

```bash
cd /mnt/external/Projects/Transcriber
cp ~/soundinked-secrets/prod.env.20260831 .env
sed -i 's#^UPLOADS_HOST_DIR=.*#UPLOADS_HOST_DIR=/mnt/external/Projects/Transcriber/uploads#' .env
sed -i 's#^REDIS_DATA_DIR=.*#REDIS_DATA_DIR=/mnt/external/Projects/Transcriber/redis-data#' .env
grep -q '^REDIS_DATA_DIR=' .env || echo 'REDIS_DATA_DIR=/mnt/external/Projects/Transcriber/redis-data' >> .env
```

`R2_MAX_UPLOAD_MB` needs no edit — prod's `1024` is now in place, replacing the
local file's drifted `1500`.

- [ ] **Step 4: Verify the result**

```bash
cd /mnt/external/Projects/Transcriber
grep -cE '^[A-Z0-9_]+=' .env
grep -E '^(UPLOADS_HOST_DIR|REDIS_DATA_DIR|R2_MAX_UPLOAD_MB|ENVIRONMENT)=' .env
grep -q '^BACKUP_PASSPHRASE=.\+' .env && echo "passphrase present" || echo "MISSING"
```

Expected: `108` (or `109` if `REDIS_DATA_DIR` was appended); `UPLOADS_HOST_DIR`
and `REDIS_DATA_DIR` both under `/mnt/external/Projects/Transcriber`;
`R2_MAX_UPLOAD_MB=1024`; `passphrase present`.

- [ ] **Step 5: Confirm .env is still ignored by git**

```bash
cd /mnt/external/Projects/Transcriber && git check-ignore -q .env && echo "ignored — good"
```

Expected: `ignored — good`. If this fails, **stop** — you are one `git add` away
from committing 108 live secrets.

---

### Task 3: Capture everything else that exists only on EC2

**Files:**
- Create: `~/soundinked-secrets/ec2-snapshot-20260831/`

- [ ] **Step 1: Save the crontab, disk layout, and container inventory**

```bash
mkdir -p ~/soundinked-secrets/ec2-snapshot-20260831
cd ~/soundinked-secrets/ec2-snapshot-20260831
SSH="ssh -i $HOME/Downloads/EC2/Soundink.pem ubuntu@15.134.108.140"
$SSH 'crontab -l'                                    > crontab.txt 2>&1
$SSH 'sudo crontab -l'                               > crontab-root.txt 2>&1
$SSH 'cd /opt/soundinked/app && docker compose ps'   > containers.txt 2>&1
$SSH 'ls -la /opt/soundinked/ /opt/soundinked/app'   > layout.txt 2>&1
$SSH 'cd /opt/soundinked/app && git log --oneline -5' > head.txt 2>&1
$SSH 'du -sh /opt/soundinked/uploads /opt/soundinked/redis 2>/dev/null' > data-sizes.txt 2>&1
ls -la
```

- [ ] **Step 2: Check for unprocessed user data still sitting on the box**

```bash
cat ~/soundinked-secrets/ec2-snapshot-20260831/data-sizes.txt
```

Uploads should be near-empty — the worker deletes each file after transcription.
If it is large, transcripts are already in Supabase, but **inspect before
terminating** rather than assuming.

- [ ] **Step 3: Confirm no uncommitted code on the box**

```bash
ssh -i ~/Downloads/EC2/Soundink.pem ubuntu@15.134.108.140 \
  'cd /opt/soundinked/app && git status --porcelain'
```

Expected: empty. Anything listed is a direct prod edit that exists nowhere else —
read it and decide before it is destroyed.

---

### Task 4: Prepare compose for the home box

**Files:**
- Delete: `docker-compose.override.yml`
- Modify: `docker-compose.yml` (remove `worker-5` … `worker-8`)

- [ ] **Step 1: Remove the dev override**

It sets `ENVIRONMENT: development` (which auto-allows localhost origins and
weakens the origin guard) and hides nginx behind a `prod-like` profile, so
nothing would serve on :80.

```bash
cd /mnt/external/Projects/Transcriber
mv docker-compose.override.yml ~/soundinked-secrets/docker-compose.override.yml.retired
ls docker-compose.override.yml 2>/dev/null || echo "override removed"
```

Expected: `override removed`.

- [ ] **Step 2: Cut workers 8 → 4**

```bash
cd /mnt/external/Projects/Transcriber
python3 - <<'PYFIX'
import re
from pathlib import Path
p = Path("docker-compose.yml")
lines = p.read_text().split("\n")

# A top-level service block ends at the next line that is either a 2-space
# comment or a 2-space "name:". Matching on the next *service* alone is not
# enough: worker-8 is followed by hermes-worker's comment banner, which a
# naive pattern either fails on or silently eats.
boundary = re.compile(r"^  (#|[a-z0-9_-]+:)")

for n in (5, 6, 7, 8):
    start = next(i for i, l in enumerate(lines) if l == f"  worker-{n}:")
    j = start + 1
    while j < len(lines) and not boundary.match(lines[j]):
        j += 1
    while j - 1 > start and lines[j - 1].strip() == "":
        j -= 1
    while j < len(lines) and lines[j].strip() == "":
        j += 1
    print(f"worker-{n}: removed {j - start} lines")
    del lines[start:j]

p.write_text("\n".join(lines))
PYFIX
```

Expected: four lines reading `worker-N: removed 14 lines`. This script was tested
against a copy of the real file — it preserves the `hermes-worker` comment banner
sitting between `worker-8` and `hermes-worker`, which a next-service-only pattern
deletes or chokes on.

- [ ] **Step 3: Verify the compose file still parses and has exactly 4 workers**

```bash
cd /mnt/external/Projects/Transcriber
docker compose config --services | sort
docker compose config --services | grep -c '^worker-'
```

Expected services: `api, celery-beat, hermes-worker, nginx, redis, worker-1,
worker-2, worker-3, worker-4` — and the count prints `4`.

- [ ] **Step 4: Confirm the memory budget**

```bash
cd /mnt/external/Projects/Transcriber
docker compose config 2>/dev/null \
  | grep -oE 'mem_limit: "[0-9]+"' | grep -oE '[0-9]+' \
  | awk '{s+=$1} END {printf "%d MB total\n", s/1048576}'
```

Expected: `6272 MB total` (was 9344). Note the quotes inside the grep — the
resolved config renders `768m` as `mem_limit: "805306368"`, so an unquoted pattern
matches nothing and silently prints `0`.

Run this **after** Step 1, not before. While `docker-compose.override.yml` still
exists, nginx is hidden behind its `prod-like` profile and is missing from the
resolved config entirely — the total comes out 128 MB light and the service list
is wrong.

- [ ] **Step 4b: Confirm nothing publishes Redis to the LAN**

```bash
cd /mnt/external/Projects/Transcriber
docker compose config 2>/dev/null | ./venv/bin/python -c "
import sys, yaml
d = yaml.safe_load(sys.stdin)
pub = [s for s, v in d['services'].items() if any('6379' in str(x) for x in v.get('ports') or [])]
print('services publishing 6379:', pub or 'none - correct')
"
```

Expected: `none - correct`.

- [ ] **Step 5: Run the test suite**

```bash
cd /mnt/external/Projects/Transcriber && ./venv/bin/python -m pytest tests/unit -q 2>&1 | tail -3
```

Expected: `1722 passed`.

- [ ] **Step 6: Commit**

```bash
cd /mnt/external/Projects/Transcriber
git add docker-compose.yml
git commit -m "chore(compose): 4 workers for the home box, and drop the dev override

8 workers x 768m was sized for traffic that does not exist yet (2 active
users in 7 days). 4 brings declared limits from 9,344 MB to 6,272 MB on a
box that also runs a desktop. Reversible in one edit when users arrive.

Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 5: Make room on the system disk

`/` has ~33 GB free and Docker's root is `/var/lib/docker` on `/`, not on the
695 GB `/mnt/external`. The image build plus 9 containers land there.

- [ ] **Step 1: Measure current headroom and Docker's footprint**

```bash
df -h / | tail -1
docker system df
```

- [ ] **Step 2: Reclaim anything stale**

```bash
docker system prune -f
df -h / | tail -1
```

- [ ] **Step 3: Decide**

If `/` still has **under 15 GB** free, stop and move Docker's data root to
`/mnt/external` before continuing (edit `/etc/docker/daemon.json` to set
`"data-root": "/mnt/external/docker-data/docker"`, then
`sudo systemctl restart docker`). If it has 15 GB or more, continue — the image
is ~2 GB and the build needs headroom, not the whole disk.

---

### Task 6: Cold-start the stack locally

EC2 is still live and serving users throughout this task. Nothing here is
user-visible.

- [ ] **Step 1: Confirm the data directories exist**

```bash
cd /mnt/external/Projects/Transcriber
mkdir -p uploads outputs redis-data
ls -ld uploads outputs redis-data
```

- [ ] **Step 2: Run the deploy script**

It detects the cold start itself: no image → builds one; no `static/index.html` →
runs `npm ci && npm run build`. Expect several minutes.

```bash
cd /mnt/external/Projects/Transcriber && ./scripts/deploy.sh 2>&1 | tail -30
```

- [ ] **Step 3: Verify 9/9 healthy**

```bash
cd /mnt/external/Projects/Transcriber
docker compose ps --format '{{.Name}}\t{{.Status}}'
docker compose ps -q | wc -l
```

Expected: `9` containers, every one `(healthy)`. If any is unhealthy, read its
logs (`docker compose logs --tail=50 <service>`) and fix before continuing —
**do not proceed to the DNS flip with a degraded stack.**

- [ ] **Step 4: Confirm the frontend actually built**

```bash
cd /mnt/external/Projects/Transcriber && ls -la static/index.html static/assets/ | head -5
```

Expected: `index.html` plus hashed assets, timestamped today.

---

### Task 7: Verify everything BEFORE any user is pointed at it

This is the gate. After Task 9 a failure is user-visible; here it is not. Use the
`Host:` header to reach the right nginx server block over localhost.

- [ ] **Step 1: API health**

```bash
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: api.soundinked.com' http://localhost/health
```

Expected: `200`.

- [ ] **Step 2: The SPA is served**

```bash
curl -s -H 'Host: soundinked.com' http://localhost/ | grep -o '<title>[^<]*</title>'
```

Expected: the SoundInked title tag.

- [ ] **Step 3: Assets resolve**

```bash
ASSET=$(curl -s -H 'Host: soundinked.com' http://localhost/ | grep -oE '/assets/[^"]+\.js' | head -1)
curl -s -o /dev/null -w "$ASSET -> %{http_code}\n" -H 'Host: soundinked.com' "http://localhost$ASSET"
```

Expected: `200`.

- [ ] **Step 4: A real file transcription, end to end**

Open `http://localhost` in a browser with a `Host` override, or simply wait and
do this through the real domain after Task 9 — but **preferably now**. Upload a
short audio file through the UI and confirm it completes. This exercises the
whole chain that matters: presign → browser PUT to R2 → confirm → worker
downloads to `/mnt/external/Projects/Transcriber/uploads` → transcribes →
deletes from R2.

```bash
watch -n2 'ls -la /mnt/external/Projects/Transcriber/uploads/'
```

Expected: the file appears during processing and is gone afterwards.

- [ ] **Step 5: A real URL transcription** — this is the `YTDLP_PROXY` test

Submit a YouTube URL through the UI. If it succeeds, the proxy is unnecessary
here (this box *is* the residential IP). If it fails with a bot/403 error, leave
`YTDLP_PROXY` in place and investigate separately — do not delete the key on a
guess.

- [ ] **Step 6: A live transcription session**

Open `/live` and record for ~30 seconds. Confirm text appears. This is the path
that the CSP has broken before — `blob:` and `https://*.r2.cloudflarestorage.com`
in the nginx CSP are load-bearing.

- [ ] **Step 7: Record the results**

Write down which of Steps 1–6 passed. **Every one must pass before Task 9.**

---

### Task 8: Stop EC2 from serving and from firing cron

Two Redises now exist. EC2's queue must be drained and its beat stopped, or its
cron will keep running backups and its workers will keep consuming jobs.

- [ ] **Step 1: Check the queue is empty**

```bash
ssh -i ~/Downloads/EC2/Soundink.pem ubuntu@15.134.108.140 \
  'cd /opt/soundinked/app && docker compose exec -T redis redis-cli LLEN celery'
```

Expected: `0`. If not, wait for it to drain before continuing.

- [ ] **Step 2: Remove the cron entries so nothing fires mid-cutover**

```bash
ssh -i ~/Downloads/EC2/Soundink.pem ubuntu@15.134.108.140 'crontab -r'
```

- [ ] **Step 3: Stop the stack**

```bash
ssh -i ~/Downloads/EC2/Soundink.pem ubuntu@15.134.108.140 \
  'cd /opt/soundinked/app && docker compose down'
```

The site is now down until Task 9 completes. Keep that window short.

---

### Task 9: Flip DNS — **OWNER ACTION, browser required**

No tunnel change is needed. `/etc/cloudflared/config.yml` already routes all
three hostnames to `http://localhost:80`.

- [ ] **Step 1: Read your tunnel ID**

```bash
sudo grep '^tunnel:' /etc/cloudflared/config.yml
```

Copy the UUID it prints.

- [ ] **Step 2: In the Cloudflare dashboard, edit DNS for `soundinked.com`**

For each of these three records:

| Name | Change to |
|---|---|
| `soundinked.com` (or `@`) | Type **CNAME**, Target **`<TUNNEL-ID>.cfargotunnel.com`**, Proxy **ON** (orange cloud) |
| `www` | Type **CNAME**, Target **`<TUNNEL-ID>.cfargotunnel.com`**, Proxy **ON** |
| `api` | Type **CNAME**, Target **`<TUNNEL-ID>.cfargotunnel.com`**, Proxy **ON** |

Each currently points at `15.134.108.140`. The proxy (orange cloud) **must stay
on** — a grey cloud would expose your home IP publicly and the tunnel target
would not resolve for visitors.

- [ ] **Step 3: Confirm the tunnel is receiving traffic**

```bash
sudo journalctl -u cloudflared -f
```

Watch for requests naming `soundinked.com`. Ctrl-C when satisfied.

---

### Task 10: Verify from the outside

- [ ] **Step 1: All three hostnames respond**

```bash
for h in soundinked.com www.soundinked.com api.soundinked.com; do
  printf '%-24s %s\n' "$h" "$(curl -s -o /dev/null -w '%{http_code}' https://$h/)"
done
```

Expected: `200` (or `301` for `www`). Note that `api.soundinked.com/health`
returns `403` to curl because Cloudflare challenges non-browsers — that is not an
outage, per the known-behaviour notes.

- [ ] **Step 2: Sign in and use the app in a real browser**

Load `https://soundinked.com`, sign in, and run one file transcription and one
live session. This is the only test that proves the whole path including
Cloudflare, cookies, and WebSockets.

- [ ] **Step 3: Confirm the origin is no longer publicly reachable**

```bash
curl -s -o /dev/null -w '%{http_code}\n' --max-time 10 \
  -H 'Host: api.soundinked.com' http://15.134.108.140/ || echo "no route — correct"
```

Expected: a timeout or connection failure. The open-origin hole is now closed
because there is no public origin.

---

### Task 11: Restore the scheduled jobs on this box

- [ ] **Step 1: Make the scripts executable** — `deploy.sh` resets file modes and has silently un-executabled a cron script before

```bash
cd /mnt/external/Projects/Transcriber
chmod +x scripts/hermes_watchdog.sh scripts/backup_db.sh
ls -l scripts/hermes_watchdog.sh scripts/backup_db.sh
```

Expected: both show `x` bits.

- [ ] **Step 2: Install the crontab**

```bash
( crontab -l 2>/dev/null | grep -v soundinked | grep -v hermes_watchdog
  echo '*/15 * * * * /mnt/external/Projects/Transcriber/scripts/hermes_watchdog.sh >> /var/log/hermes_watchdog.log 2>&1'
  echo '15 3 * * * /mnt/external/Projects/Transcriber/scripts/backup_db.sh >> /var/log/soundinked_backup.log 2>&1'
) | crontab -
crontab -l
```

- [ ] **Step 3: Create the log files with the right ownership**

```bash
sudo touch /var/log/hermes_watchdog.log /var/log/soundinked_backup.log
sudo chown $USER:$USER /var/log/hermes_watchdog.log /var/log/soundinked_backup.log
```

- [ ] **Step 4: Prove the backup actually works from this box — do NOT skip**

This is the last moment you can discover a broken backup while an EC2 snapshot
still exists as a fallback.

```bash
cd /mnt/external/Projects/Transcriber && ./scripts/backup_db.sh; echo "exit=$?"
tail -20 /var/log/soundinked_backup.log
```

Expected: `exit=0` and a log line reporting `R2 upload OK`. If the R2 upload
fails, fix it before Task 12.

- [ ] **Step 5: Run the backup verification skill**

```
/soundinked-backup-check
```

A backup nobody has restored is not yet a backup.

---

### Task 12: Snapshot, then terminate — **OWNER ACTION, AWS console**

Only reach this task when Tasks 7, 10, and 11 all passed. **After Step 3 there
is no rollback.**

- [ ] **Step 1: Take an EBS snapshot**

AWS Console → EC2 → Instances → select the instance → Storage tab → click the
volume ID → Actions → **Create snapshot**. Describe it
`soundinked-final-pre-terminate-20260831`. Wait for status `completed`.

This costs a few cents a month and is the only thing standing between you and a
missed configuration file.

- [ ] **Step 2: Confirm the snapshot is complete**

EC2 → Snapshots. Status must read `Completed`, not `Pending`. **Do not proceed
while it says Pending.**

- [ ] **Step 3: Terminate the instance**

EC2 → Instances → select → Instance state → **Terminate instance**.

- [ ] **Step 4: Release the Elastic IP**

EC2 → Elastic IPs → select `15.134.108.140` → Actions → **Release**. An unattached
Elastic IP is billed hourly, so leaving it costs money for nothing.

- [ ] **Step 5: Check for other billable leftovers**

EC2 → Volumes (any `available` volume is unattached and still billing) and
Snapshots (keep the one from Step 1). Also confirm no load balancer or NAT
gateway remains.

---

### Task 13: Update the documentation that is now wrong

Four repo docs describe EC2 as production. Leaving them is how a future session
follows a runbook to a machine that no longer exists.

**Files:**
- Modify: `Soundinkedcore.md` (the `AWS EC2 Deployment` section, the Docker Services table)
- Modify: `DEPLOY.md`, `START-HERE.md`, `WORKSTATION.md`, `LOCAL.md`

- [ ] **Step 1: Find every EC2 reference**

```bash
cd /mnt/external/Projects/Transcriber
grep -rln '15.134.108.140\|/opt/soundinked\|EC2' --include=*.md . | grep -v node_modules
```

- [ ] **Step 2: Rewrite the deployment sections** to describe: app at
`/mnt/external/Projects/Transcriber`, ingress via cloudflared tunnel, deploy via
local `./scripts/deploy.sh` with no SSH hop, 4 workers, and data at
`/mnt/external/Projects/Transcriber/{uploads,redis-data}`.

- [ ] **Step 3: Mark the historical sections rather than deleting them.** The EC2
sections explain *why* things are shaped as they are. Head them
`— RETIRED 2026-08-31` instead of removing the history.

- [ ] **Step 4: Commit**

```bash
cd /mnt/external/Projects/Transcriber
git add -A '*.md'
git commit -m "docs: production is the home server, not EC2

Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

## Rollback

| Point reached | How to get back |
|---|---|
| Through Task 8 | Start EC2's stack (`docker compose up -d`), restore its crontab. DNS never moved. |
| After Task 9, before Task 12 | Repoint the three DNS records to `15.134.108.140`, start EC2's stack, reinstall its crontab. |
| After Task 12 Step 3 | **None.** Restore the snapshot to a new volume and a new instance — hours, not minutes. This is why Task 12 Step 1 is not optional. |

## Verification summary

- `pytest tests/unit` → 1722 passed (Task 4)
- 9/9 containers healthy (Task 6)
- Health, SPA, assets, file transcription, URL transcription, live session (Task 7)
- Three hostnames externally, real browser session, origin unreachable (Task 10)
- Backup runs and uploads to R2, restore verified (Task 11)
