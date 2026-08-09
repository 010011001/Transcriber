# START HERE — moving SoundInked to the Ubuntu PC

Written 2026-08-09, the day the Windows laptop went back.

Read this cold, assuming you remember nothing. Tick the boxes in order.

```
repo      https://github.com/010011001/Transcriber   (private)
server    ssh ubuntu@15.134.108.140                  app at /opt/soundinked/app
site      https://soundinked.com
```

> **Copy this file onto the USB** next to the two secret files below. Steps 1–3
> happen before you have the repo on Ubuntu, so you cannot read it from the repo
> when you need it most.

---

## PART 1 — On the Windows laptop, before you hand it back

Nothing else on that machine matters. These two files cannot be regenerated.

- [ ] **1. Copy these two onto a USB / password manager / your own cloud:**

      C:/Users/user1/Downloads/EC2/Soundink.pem                  <- SSH key for the server
      C:/Users/user1/Downloads/Transcriber/.env                  <- 105 live secrets

- [ ] **2. Copy this file (`START-HERE.md`) alongside them.**

- [ ] **3. Prove the key copy works, from the laptop, before wiping anything:**

      ssh -i /path/to/usb/Soundink.pem ubuntu@15.134.108.140 'echo reachable'

      If that does not print `reachable`, STOP and fix it while you still have
      the original.

- [ ] **4. Overwrite both files on the laptop.** Deleting and emptying the
      recycle bin is not enough — `.env` holds live Supabase service-role, Groq,
      Ollama, Dodo, AssemblyAI, Telegram and Cal.com credentials.

**Why this is the urgent part:** only two SSH keys can reach the server, and the
other one was generated *on the server*, so its private half is already there —
no use for getting in if you cannot already get in. **AWS cannot re-issue the
private half of a keypair.** Lose `Soundink.pem` and you are recovering access
through the AWS console (EC2 Instance Connect / SSM / detaching the volume).

---

## PART 2 — On the Ubuntu PC (~20 minutes)

- [ ] **5. Update the code.** Your clone is behind by about a week.

      cd ~/wherever/Transcriber
      git fetch origin
      git status                       # must be clean; if not, look at what's there first
      git pull --ff-only origin main
      git log --oneline -1             # expect 7c2946e or later

      If the pull is not a fast-forward, your PC has commits that never reached
      GitHub. Do not merge blind — read them first.

- [ ] **6. Python.**

      sudo apt update
      sudo apt install -y python3-venv python3-dev build-essential
      python3 -m venv .venv
      source .venv/bin/activate
      pip install --upgrade pip
      pip install -r requirements-dev.txt

      Use whatever `python3` Ubuntu gives you. CI pins 3.11, but the laptop ran
      3.12 and the whole suite passed — do not burn an hour on a PPA.

- [ ] **7. Frontend.**

      cd frontend
      npm ci
      npx playwright install chromium        # npm ci does NOT install the browser
      cd ..

- [ ] **8. Put the secrets back.**

      cp /path/to/usb/.env .env
      mkdir -p ~/.ssh
      cp /path/to/usb/Soundink.pem ~/.ssh/
      chmod 600 ~/.ssh/Soundink.pem

---

## PART 3 — Prove it works

- [ ] **9. Four commands. All four must pass.**

      source .venv/bin/activate

      python -c "import hermes.config, app.config; print('imports OK')"

      python -m pytest tests/unit -q                 # ~1,200 passing

      cd frontend && npm run lint && npm run build && cd ..

      ssh -i ~/.ssh/Soundink.pem ubuntu@15.134.108.140 \
        'docker exec transcriber_api curl -sS -o /dev/null -w "health: %{http_code}\n" \
         http://localhost:8002/health'                # expect 200

Health is on **:8002**, only from inside the container. `soundinked.com/health`
answers **403** to `curl` — Cloudflare challenges non-browser user agents. That
is not an outage.

---

## PART 4 — First real task on the new machine

- [ ] **10. Make an SSH key that has never been on a borrowed laptop.**

      ssh-keygen -t ed25519 -C "reymark@ubuntu-desktop" -f ~/.ssh/soundinked
      ssh-copy-id -i ~/.ssh/soundinked.pub -o IdentityFile=~/.ssh/Soundink.pem \
          ubuntu@15.134.108.140
      ssh -i ~/.ssh/soundinked ubuntu@15.134.108.140 'echo new key works'

- [ ] **11. Only after that prints:** remove the old RSA line from
      `~/.ssh/authorized_keys` on the server, and delete the keypair in the AWS
      console. Then it no longer matters who else has touched that laptop.

---

## PART 5 — Two habits that changed

**CI is not running.** The repo's GitHub Actions minutes ran out on 2026-08-06;
every workflow now fails two seconds in, before executing a step. So:

- **Run `python -m pytest tests/unit` BEFORE every push**, not after. It is
  currently the only gate.
- **Deploys are by hand** — merges to `main` no longer auto-deploy, whatever
  `DEPLOY.md` says:

      git push origin main
      ssh -i ~/.ssh/soundinked ubuntu@15.134.108.140 \
        'cd /opt/soundinked/app && ./scripts/deploy.sh 2>&1 | tail -5'
      # expect:  ==> Deploy OK: <old sha> -> <new sha>

  ⚠️ **Your first deploy will rebuild the Docker image** (the `requirements.txt`
  change on 2026-08-09) instead of just restarting. Some pins are loose, so a
  rebuild can pull newer package versions than production runs today. Run it
  when you can watch the output, then check `docker compose ps` is all healthy.

---

## PART 6 — Outstanding, whenever you get to it

None of these are code. They are all yours.

- [ ] **GitHub Actions billing.** Settings → Billing & plans. GitHub's message
      covers two different problems: a *failed payment* (update the card) or a
      *spending limit at $0* (raise it). Nothing else restarts the runners.

- [ ] **`HERMES_HEARTBEAT_URL`.** Create a free check at healthchecks.io, put the
      ping URL in `.env` on the server, restart. Hermes then pings outward every
      sweep — a watchdog no billing page can switch off. Until then the
      `external_heartbeat` incident nags, correctly. Afterwards, **delete**
      `.github/workflows/hermes-heartbeat.yml` rather than reducing it.

- [ ] **Decide the clinic's real timezone.** Three different values are live and
      not one was chosen deliberately (widget=UTC, Cal.com account=Europe/London,
      Cal.com schedule=Africa/Lome). See `Soundinkedcore.md` → *"Three timezones,
      none of them chosen"*. **Seed from the Cal.com schedule, never `/v2/me`.**

- [ ] **Test the host watchdog's alert path.** `scripts/hermes_watchdog.sh` has
      run 380 times and alerted zero times, so its Telegram delivery has never
      been exercised in production. An alarm that has never rung is trusted on
      faith.

- [ ] **Database backups**, and an encrypted off-box copy of `.env`.

- [ ] **Cloudflare Browser Cache TTL → "Respect Existing Headers"**, so widget
      changes are not stuck behind a 4-hour cache for returning visitors.

---

## The one trap that will cost you an afternoon

Your laptop `.env` and the server's have **drifted in both directions**. The
direction that bites:

```
on the SERVER but not in your copy:
  CONNECTION_SECRET_KEY   WIDGET_TOKEN_SECRET   AI_CARD_OVERFLOW_COST
  DODO_PRODUCT_SUB_{STARTER,PRO,CREATOR}_ANNUAL
```

Without `CONNECTION_SECRET_KEY`, stored integration credentials decrypt to
nothing, the Cal.com request goes out **unauthenticated**, and Cal.com answers
`200` with an empty list. *"You have no bookings"* and *"you are not logged in"*
are the same response.

That happened on 2026-08-08: a cancellation script reported `upcoming: 0` locally
and found a live booking the moment it ran on the server.

**So run anything touching Cal.com, widget tokens or stored credentials ON THE
SERVER**, not locally — unless you deliberately copy those keys down:

```bash
scp -i ~/.ssh/soundinked ubuntu@15.134.108.140:/opt/soundinked/app/.env .env.prod
grep -oE '^[A-Z_0-9]+=' .env.prod | sort > /tmp/a     # names only, never values
grep -oE '^[A-Z_0-9]+=' .env      | sort > /tmp/b
diff /tmp/a /tmp/b
```

---

## Where everything else lives

| | |
|---|---|
| `WORKSTATION.md` | the long version of this file, with the reasoning |
| `Soundinkedcore.md` | the engineering log — **read before any big change, add a dated entry after** |
| `LOCAL.md` | running the full stack locally (Docker + Vite on :5173) |
| `DEPLOY.md` | server setup and CI/CD — note its auto-deploy claim is currently false |

Other things worth knowing, collected the hard way:

- `scripts/deploy.sh` resets file modes; it has silently un-executabled a cron
  script before. After a deploy touching `scripts/`, check
  `ls -l scripts/hermes_watchdog.sh` still shows `x`.
- Smoke tests use Redis **DB 15**. Never DB 0 — that is production's.
- `widget.js` is served `max-age=14400`, so a returning visitor keeps the old one
  for up to 4 hours. Cache-bust in tests; the scripts in `tests/e2e/` already do.
- Playwright must be run from `frontend/` — that is where it is installed.
