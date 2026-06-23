# Deploying SoundInk to a fresh AWS EC2 VM

This guide moves the whole app from the home server to one EC2 instance running the
same Docker Compose stack. It assumes almost no AWS/Linux experience — every command
is spelled out. Your app is the running example throughout.

> **What is NOT moving:** the database. SoundInk uses **Supabase** (a managed cloud
> database). It stays exactly where it is. You only move the *app* (the part that runs
> in Docker). The new VM just points at the same Supabase with the same keys.

---

## 0. What you're standing up

The stack is one `docker compose up` that starts these containers:

| Container | What it does |
|-----------|--------------|
| `api` | the FastAPI backend (the brain) |
| `nginx` | the front door / reverse proxy (serves the website + routes `/api`) |
| `redis` | the in-memory queue + job state |
| `worker-1` … `worker-8` | 8 transcription workers (do the actual Groq Whisper jobs) |
| `hermes-worker` | background monitoring + bug-report worker |
| `celery-beat` | the scheduler (daily jobs, cleanup) |

Transcription itself runs on **cloud APIs** (Groq, AssemblyAI, Ollama), so the VM does
**not** need a GPU. It just needs enough RAM/CPU to run the containers.

---

## 1. Pick the EC2 instance (sizing)

Your stack's memory **ceiling** (sum of all container limits) is **~8.4 GB**
(8 workers × 768 MB + hermes-worker + api 1 GB + redis 512 MB + nginx 128 MB). Real
usage is lower because transcription is cloud-based, but you size for the ceiling + headroom.

| Tier | Instance | vCPU / RAM | Notes |
|------|----------|-----------|-------|
| **Recommended (smooth)** | **t3.xlarge** | 4 / 16 GB | comfortable headroom; best "just works" choice |
| **Minimum (works)** | **t3.large** | 2 / 8 GB | tight; **add 4 GB swap** (step 4) to be safe |
| Heavy/sustained load | m7i.large or m7i.xlarge | 2–4 / 8–16 GB | non-burstable; use if CPU credits run low |

- **Disk:** 30–40 GB **gp3** EBS. (OS + Docker images + transient media files. Transcripts
  are small text and live in Supabase, not on disk.)
- **Region:** pick the one closest to your users and to your Supabase project
  (`ap-southeast-2` / Sydney for this project) — lower latency.
- **OS image (AMI):** **Ubuntu Server 22.04 LTS** (or 24.04 LTS).

> Burstable `t3` instances earn "CPU credits" when idle and spend them under load. For a
> low-traffic app this is cheapest. If you ever see CPU throttling, switch to `m7i`.

---

## 2. Create the instance + firewall (Security Group)

In the EC2 console → **Launch instance**:

1. Name it (e.g. `soundink-prod`), choose **Ubuntu 22.04 LTS**, choose the instance type from step 1.
2. **Key pair:** create/download one (`soundink.pem`) — this is your SSH login.
3. **Network / Security Group — inbound rules (this is your firewall):**
   - **SSH (22)** — source **My IP** only (so only you can log in).
   - **HTTP (80)** — source **Anywhere** (or, tighter, Cloudflare's IP ranges).
   - **Do NOT open 8002 or 6379.** Those are internal-only. nginx (port 80) is the only
     public door; TLS is handled by Cloudflare in front.
4. **Storage:** set the gp3 volume to 30–40 GB.
5. Launch, then note the instance's **public IP**.

---

## 3. Connect and install Docker

From your laptop:

```bash
chmod 400 soundink.pem
ssh -i soundink.pem ubuntu@YOUR_EC2_PUBLIC_IP
```

On the VM, install Docker + the Compose plugin + git:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# run docker without sudo (log out/in after this)
sudo usermod -aG docker ubuntu
newgrp docker

docker --version && docker compose version   # confirm both work
```

---

## 4. (Minimum tier only) Add swap

Skip if you chose t3.xlarge (16 GB). On a t3.large (8 GB), add 4 GB swap so memory
spikes don't kill containers:

```bash
sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
free -h   # confirm swap shows 4 GB
```

---

## 5. Create the data folders on the VM

The stack stores uploads and Redis data on the host. On the home server these lived
under `/mnt/external`. On EC2 we'll use `/opt/soundink`:

```bash
sudo mkdir -p /opt/soundink/uploads /opt/soundink/redis
sudo chown -R ubuntu:ubuntu /opt/soundink
```

---

## 6. Get the code

```bash
cd /opt/soundink
git clone YOUR_REPO_URL app    # or scp the project folder up
cd app
```

(If you don't use a git remote, copy the project up with `scp -i soundink.pem -r ...`
from your laptop instead.)

---

## 7. Configure `.env`

The app reads all its secrets/config from a file called `.env` (never committed). Copy
the template and fill it in:

```bash
cp .env.example .env
nano .env
```

Fill in **every** value you use today. The important ones to get right:

- `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_ANON_KEY`, `SUPABASE_DB_URL`
  → **same values as the old server** (the DB didn't move).
- `GROQ_API_KEY_1..10`, `OLLAMA_KEY_1..n`, `ASSEMBLYAI_KEY_1..n`, `HERMES_OLLAMA_KEY_*`
- `DODO_*` (payments), `RESEND_API_KEY`, `TELEGRAM_*`, `ADMIN_*`, `WEBHOOK_SIGNING_SECRET`
- **Point the host paths at the VM folders from step 5:**
  ```
  UPLOADS_HOST_DIR=/opt/soundink/uploads
  REDIS_DATA_DIR=/opt/soundink/redis
  ```
- `FRONTEND_URL=https://soundinked.com`

> ⚠️ **bcrypt gotcha:** if you set `ADMIN_PASSWORD_HASH`, every `$` must be doubled to
> `$$` in `.env` (Docker Compose interpolates `$`). A hash `$2b$12$...` becomes `$$2b$$12$$...`.

> 💡 The fastest, safest way: copy the **old server's `.env` verbatim**, then only change
> `UPLOADS_HOST_DIR` and `REDIS_DATA_DIR` to the `/opt/soundink/...` paths.

---

## 8. (If the domain or API URL changed) rebuild the frontend

The website is pre-built into `static/` and ships with the repo, so you can usually skip
this. **But** the frontend bakes the API URL in at build time
(`frontend/.env.production` → `VITE_API_URL=https://api.soundinked.com`). If you keep the
same domain, do nothing. If the domain/API URL changes, rebuild:

```bash
# only needed if VITE_API_URL changes
sudo apt-get install -y nodejs npm
cd frontend && npm install && npm run build && cd ..   # outputs to ../static
```

---

## 9. Build and start

```bash
cd /opt/soundink/app
docker compose build          # builds the api/worker image (first time ~3-5 min)
docker compose up -d          # starts everything in the background
docker compose ps             # all containers should show "healthy"/"running"
```

Watch logs if anything is unhealthy:

```bash
docker compose logs api --tail=50
docker compose logs worker-1 --tail=30
```

---

## 10. Move the data (cutover)

**Default approach — clean cutover (simplest, tiny downtime):**

1. On the **old** server, stop accepting new work and let the queue drain (wait until no
   transcriptions are running). Redis only holds *in-flight* job state — once drained,
   there's nothing to copy. Finished transcripts already live in Supabase.
2. Copy any leftover working files:
   ```bash
   # from your laptop, or via scp/rsync between servers
   rsync -avz -e "ssh -i soundink.pem" \
     /mnt/external/Projects/Transcriber/uploads/  ubuntu@EC2_IP:/opt/soundink/uploads/
   # outputs/ too if you keep generated files there
   ```
3. Repoint DNS (step 11). Done.

**Alternative — preserve in-flight jobs (only if you can't drain):** stop Redis on both
ends and copy the Redis AOF folder:
```bash
# old server: docker compose stop redis
rsync -avz -e "ssh -i soundink.pem" \
  /mnt/external/docker-data/redis/  ubuntu@EC2_IP:/opt/soundink/redis/
# new VM: docker compose up -d redis
```
Most migrations don't need this — drain instead.

---

## 11. Point the domain at the new VM (Cloudflare)

TLS is terminated at Cloudflare, and the origin serves plain `:80` — so the only change
is the IP behind the DNS records.

1. In Cloudflare DNS, edit the **A records** for `soundinked.com`, `www.soundinked.com`,
   and `api.soundinked.com` → set them to the **new EC2 public IP**. Keep them **proxied**
   (orange cloud).
2. Confirm **SSL/TLS mode = Full** (Cloudflare ↔ origin stays as configured).
3. DNS propagates in seconds-to-minutes (Cloudflare proxied records are fast).

> Tip: test the new VM *before* repointing by adding a line to your laptop's
> `/etc/hosts`: `EC2_IP soundinked.com api.soundinked.com` — then browse normally.

---

## 12. Smoke test (confirm it works)

From your laptop after DNS points to the new VM:

```bash
curl -s https://api.soundinked.com/health                      # expect ok/200
curl -sI https://api.soundinked.com/health | grep -i x-frame   # security headers present
curl -s https://soundinked.com/api/queue/status                # queue responds
```

Then in a browser: log in, upload a short file, confirm it transcribes, open a transcript,
generate a card, and do a test payment in Dodo test mode. Watch `docker compose logs -f api`.

---

## 13. Keep it running

- Containers `restart: always` / `unless-stopped`, so they survive reboots once Docker is enabled:
  ```bash
  sudo systemctl enable docker
  ```
- Update later with: `git pull && docker compose build && docker compose up -d` — or use the automated CI/CD below.
- Logs: `docker compose logs -f <service>`.

---

## 14. CI/CD — automated deploy on merge to `main`

Once set up, every merge to `main` runs the tests and (if green) auto-deploys to this
EC2 box over SSH. Files: `.github/workflows/ci.yml`, `.github/workflows/deploy.yml`,
`scripts/deploy.sh`.

### One-time setup (do this once, in order)

**A. Give EC2 read-only access to GitHub** (so `git pull` works in the deploy script):
```bash
# On EC2, as the ubuntu user:
ssh-keygen -t ed25519 -f ~/.ssh/github_deploy -N ""
cat ~/.ssh/github_deploy.pub          # copy this
```
- In GitHub: repo → **Settings → Deploy keys → Add deploy key** → paste the `.pub`,
  leave **"Allow write access" UNCHECKED** (read-only).
- Tell SSH to use it for GitHub and switch the repo to SSH:
  ```bash
  printf 'Host github.com\n  IdentityFile ~/.ssh/github_deploy\n  IdentitiesOnly yes\n' >> ~/.ssh/config
  cd /opt/soundinked/app
  git remote set-url origin git@github.com:010011001/Transcriber.git
  git fetch origin            # confirm it works without a password
  ```

**B. Let GitHub Actions SSH into EC2.** Create (or reuse) a key whose **public** half is
in EC2's `~/.ssh/authorized_keys`, then add these **GitHub Actions secrets**
(repo → Settings → Secrets and variables → Actions → New repository secret):

| Secret | Value |
|--------|-------|
| `EC2_HOST` | `15.134.108.140` (the Elastic IP) |
| `EC2_USER` | `ubuntu` |
| `EC2_SSH_KEY` | the **private** key (full PEM contents) for that EC2 login |

**C. Hand-test the deploy script first** (most important — never let the first run be
automated). On EC2:
```bash
cd /opt/soundinked/app
./scripts/deploy.sh
```
Confirm it pulls, (re)builds only if needed, brings the stack up, the `/health` check
passes, and `git status` shows `.env` untouched.

### How it runs after setup
- **Any PR / push** → `ci.yml` runs backend pytest + frontend lint/build.
- **Push to `main`** → `deploy.yml` re-runs the tests, then SSHes in and runs
  `scripts/deploy.sh`. The script rebuilds the frontend only if `frontend/` changed and
  rebuilds the image only if `Dockerfile`/`requirements*` changed; otherwise it just
  `docker compose up -d` (live bind mounts).

### Rollback
If a deploy misbehaves, on EC2:
```bash
cd /opt/soundinked/app
git reset --hard <previous-good-sha>
docker compose up -d
```
`.env`, `uploads/`, and `static/` are gitignored, so a reset never touches your data.

> ⚠️ **Order matters:** prod currently runs branch `chore/vm-migration-readiness`. CI/CD
> keys off `main`, so that branch must be **merged to `main`** (after step C) before
> `deploy.yml` will deploy the right code. Until the merge, leave deploy disabled.

---

## Running locally (before you push)

See **[LOCAL.md](LOCAL.md)** — copy `docker-compose.override.yml.example` →
`docker-compose.override.yml`, `docker compose up -d`, then `cd frontend && npm run dev`,
and open http://localhost:5173.

---

## Notes / things that are still hardcoded to `soundinked.com`

These are fine while the domain is unchanged. **If you ever rename the domain**, update:

- `app/main.py` — CORS allowed origins (`https://soundinked.com`, `www.…`)
- `nginx.conf` — `server_name` lines + the redirect
- `hermes/sentry/checks.py` — the health-check target URLs
- `frontend/.env.production` — `VITE_API_URL` (then rebuild the frontend, step 8)
- `RESEND_FROM_EMAIL` / `R2_BUCKET_NAME` defaults in `.env`

## Reference

- Database setup / migrations: `db/README.md`
- Env var meanings: `.env.example`
- Architecture + verification commands: `Soundinkedcore.md`
