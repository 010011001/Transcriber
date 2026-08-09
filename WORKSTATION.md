# Moving to another machine

Written 2026-08-09, when the Windows laptop this was developed on went back and
work resumed on the Ubuntu desktop.

Two things here are not "setup". They are **the only copies of things that
cannot be regenerated**, and they live on the machine you are handing back. Do
those first, from the old machine, while you still have it.

---

## 0. Before the old machine leaves your hands

### The EC2 private key

```
C:/Users/user1/Downloads/EC2/Soundink.pem
```

Two keys can reach production, and this is one of them:

```
2048 SHA256:prrEHV+kmrUJK6t7zxYHWkd3YuxH+PN0EyS+5SUVDO0 Soundinked (RSA)
 256 SHA256:womS52BkvYtLFoDle6bq9LmgfV9cOLIItxPQNqugvdc ubuntu@ip-172-31-1-115 (ED25519)
```

The second was generated **on the box**, so its private half is on the box —
useless for getting in if you cannot already get in. That leaves `Soundink.pem`
as your way to production, and **AWS cannot re-issue the private half of a
keypair.** Lose it with the laptop and you are recovering access through the AWS
console (EC2 Instance Connect, SSM, or detaching the volume) rather than SSH.

Copy it somewhere durable — password manager, encrypted USB, your own storage —
then prove the copy works before the laptop goes:

```bash
ssh -i /path/to/your/copy/Soundink.pem ubuntu@15.134.108.140 'echo reachable'
```

Once you are on Ubuntu, do the permanent fix — a key whose private half has
never been on a borrowed machine:

```bash
ssh-keygen -t ed25519 -C "reymark@ubuntu-desktop" -f ~/.ssh/soundinked
ssh-copy-id -i ~/.ssh/soundinked.pub -o IdentityFile=/path/to/Soundink.pem \
    ubuntu@15.134.108.140
ssh -i ~/.ssh/soundinked ubuntu@15.134.108.140 'echo new key works'
```

Then remove the old RSA line from `~/.ssh/authorized_keys` on the box and delete
the keypair in the AWS console. **Only after the new key is proven.**

### The `.env`

```
c:/Users/user1/Downloads/Transcriber/.env      105 keys, live secrets
```

It is gitignored, so it is not in the repo and `git pull` will not bring it to
Ubuntu. It is also **not** something to leave on a returned laptop: it holds live
Supabase service-role, Groq, Ollama, Dodo, AssemblyAI, Telegram and Cal.com
credentials.

Copy it off, then delete it from the laptop. On Windows, emptying the recycle
bin is not deletion — overwrite it, or accept that you are now on a clock to
rotate every key in it.

There is a second copy on the box at `/opt/soundinked/app/.env`, which is what
production actually runs on, so you are not locked out either way. But the two
have **drifted** — see §3.

---

## 1. Get the code

Your Ubuntu clone is behind. Everything is pushed to `main`; nothing is
uncommitted anywhere.

```bash
cd ~/path/to/Transcriber
git fetch origin
git status                     # expect: clean. If not, deal with that FIRST
git pull --ff-only origin main
git log --oneline -8
```

You should land on `a10742d fix(ci): the watchdog was switched off by a billing
page` or later.

If the pull is not a fast-forward, your Ubuntu machine has commits that never
reached GitHub. Do not merge blind — look at what they are.

---

## 2. Toolchain

Pin to what CI and the production image use, not to whatever Ubuntu ships:

| | version | where it is pinned |
|---|---|---|
| Python | **3.11** | `Dockerfile:5`, `ci.yml:33` |
| Node | **20** | `ci.yml:55` |
| Docker + compose plugin | any current | `docker-compose.yml` |

The laptop ran Python 3.12 and Node 24 and the suite passed, so a newer runtime
is not fatal — but a failure you cannot reproduce in CI is worth more of your
day than installing the right version once.

```bash
sudo apt update
sudo apt install -y python3.11 python3.11-venv python3.11-dev build-essential

python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements-dev.txt      # pulls in requirements.txt too
```

> `LOCAL.md` says `./venv/bin/python`. The directory is actually **`.venv`**
> (leading dot). Same for the test command in "Before you push".

Frontend and the browser the end-to-end tests drive:

```bash
cd frontend
npm ci
npx playwright install chromium          # NOT installed by npm ci
```

**`PyYAML` was undeclared until 2026-08-09.** `hermes/config.py` imports it at
module level and neither requirements file listed it — it was present on every
existing machine only as a leftover transitive dependency. A clean Ubuntu install
would have failed at import. It is declared now, which is exactly why a fresh
machine is worth having: it is the only thing that tells you what you actually
depend on.

---

## 3. The `.env`, and the drift you should not paper over

`.env` is gitignored. Copy yours across, or rebuild it from `.env.example`
(99 documented keys).

Your laptop `.env` and production's have **diverged**, and neither is a superset:

```
in PRODUCTION but not on the laptop
  CONNECTION_SECRET_KEY  WIDGET_TOKEN_SECRET  AI_CARD_OVERFLOW_COST
  DODO_PRODUCT_SUB_{STARTER,PRO,CREATOR}_ANNUAL

in the LAPTOP copy but not production
  DODO_PRODUCT_{STARTER,CREATOR,PRO}_PLAN
  DODO_PRODUCT_{BOOST,STANDARD,PLUS,MEGA}_PACK
```

The first list is the one that bites. Without `CONNECTION_SECRET_KEY` you cannot
decrypt stored integration credentials, and the failure is quiet in a specific
way: `get_connection()` returns a connection with an **empty** API key, the
Cal.com call goes out unauthenticated, and Cal.com answers `200` with an empty
list. That reads as *"you have no bookings"*, not as *"you are not logged in"*.
It cost real time on 2026-08-08 — a cancellation script reported `upcoming: 0`
locally and found a live booking the moment it ran on the box.

**So: anything that touches Cal.com, widget tokens or stored credentials must be
run on the box, not locally**, unless you deliberately copy those keys down.

```bash
scp -i ~/.ssh/soundinked ubuntu@15.134.108.140:/opt/soundinked/app/.env .env.prod
# then diff key NAMES, never values:
grep -oE '^[A-Z_0-9]+=' .env.prod | sort > /tmp/a
grep -oE '^[A-Z_0-9]+=' .env      | sort > /tmp/b
diff /tmp/a /tmp/b
```

Also undocumented in `.env.example` and worth adding when you next touch it:
`OLLAMA_KEY_11`, `HERMES_OLLAMA_KEY_3..19`, the seven `DODO_PRODUCT_*` plan and
pack ids, `UPLOADS_HOST_DIR`, `REDIS_DATA_DIR`.

---

## 4. Prove the machine works

```bash
source .venv/bin/activate

# 1. imports resolve — this is the PyYAML check
python -c "import hermes.config, app.config; print('imports OK')"

# 2. the suite CI runs
python -m pytest tests/unit -q

# 3. frontend, the same two things CI does
cd frontend && npm run lint && npm run build && cd ..

# 4. reach production
ssh -i ~/.ssh/soundinked ubuntu@15.134.108.140 \
  'docker exec transcriber_api curl -sS -o /dev/null -w "api /health: %{http_code}\n" \
   http://localhost:8002/health'
```

Health is on **:8002**, not :8000, and only from inside the container —
`https://soundinked.com/health` answers `403` to curl because Cloudflare
challenges non-browser user agents.

The full local stack (`docker compose up -d`, Vite on :5173) is in `LOCAL.md`
and has not changed.

---

## 5. Deploying, until GitHub Actions is paid

`DEPLOY.md` says merges to `main` auto-deploy. **That has not been true since
2026-08-06** — the repo's Actions minutes ran out and every workflow now fails
two seconds in, before running a step. Until the billing is fixed, deploy by
hand:

```bash
git push origin main
ssh -i ~/.ssh/soundinked ubuntu@15.134.108.140 \
  'cd /opt/soundinked/app && ./scripts/deploy.sh 2>&1 | tail -5'
# expect: ==> Deploy OK: <old sha> -> <new sha>
```

Because CI is not running, **your local `pytest tests/unit` is the only gate**.
Run it before every push, not after.

> ⚠️ **Your first deploy from Ubuntu will rebuild the Docker image.**
> `scripts/deploy.sh:49` rebuilds whenever `Dockerfile` or `requirements*.txt`
> changed, and the PyYAML declaration (2026-08-09) touched `requirements.txt`.
> Several pins are loose (`assemblyai`, `pypdf>=4.0.0`, `python-docx>=1.1.0`),
> so a rebuild can pull newer versions than production is running today. It was
> deliberately **not** deployed from the laptop for that reason — a rebuild is
> something to watch, not to fire on the way out of the door.
>
> Do it when you can see the output, and check `docker compose ps` shows
> everything healthy afterwards. Production is already correct in the meantime:
> the running image has PyYAML 6.0.3; only the declaration was missing.

---

## 6. Carried-over work

Owner actions, none of which are code:

- **GitHub Actions billing** — failed payment or a spending limit at $0; the
  Billing & plans page distinguishes them. Nothing else restarts the runners.
- **`HERMES_HEARTBEAT_URL`** — create a free healthchecks.io check, put the ping
  URL in `.env`, restart. Hermes will then ping outward every sweep. Until then
  the `external_heartbeat` incident nags, correctly. Afterwards, **delete**
  `.github/workflows/hermes-heartbeat.yml` rather than reducing it.
- **The widget timezone** — decide the clinic's real one. See
  `Soundinkedcore.md`, "Three timezones, none of them chosen". Seed from the
  Cal.com **schedule**, never `/v2/me`.
- **The host watchdog has alerted zero times in 380 runs.** Its Telegram path
  has never been exercised in production. Fire one test alert.
- **Database backups**, and an encrypted off-box copy of `.env`. Still open.

---

## 7. Things that will waste your afternoon

Collected from doing exactly these.

- `.env` differences fail **quietly**. An unauthenticated Cal.com read returns
  `200` and an empty list — an authoritative-looking "nothing here".
- `widget.js` is served with `max-age=14400`. A browser that loaded your site in
  the last four hours will not see a widget change. Cache-bust in tests; the
  scripts in `tests/e2e/` already do.
- Local Playwright must be run from `frontend/` — that is where
  `@playwright/test` is installed.
- `scripts/deploy.sh` resets file modes. It has silently un-executabled a cron
  script before. After a deploy that touches `scripts/`, check
  `ls -l scripts/hermes_watchdog.sh` still shows `x`.
- Smoke tests use Redis **DB 15**. Never DB 0 — that is production's.
- Line endings: the repo is LF, Windows checkouts were CRLF. On Ubuntu this
  stops being a problem; do not "fix" the warnings you no longer see.
