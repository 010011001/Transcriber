# Running SoundInked locally

Run the full stack on your own machine to test changes **before** they reach
production (EC2). This uses the same Docker images as prod, plus the Vite dev
server for a fast UI hot-reload loop. Production config is untouched.

> The backend talks to the **real** Supabase/Groq/etc. (there's no separate
> local database). Use a test account and test-mode keys where you can.

## One-time setup

1. **Environment file**
   ```bash
   cp .env.example .env
   ```
   Fill in at least: `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_ANON_KEY`,
   one `GROQ_API_KEY_1`, and any feature you want to exercise (Ollama keys, Dodo, etc.).
   You can leave the rest blank.

2. **Local Docker override** (publishes the API port so Vite can reach it)
   ```bash
   cp docker-compose.override.yml.example docker-compose.override.yml
   ```
   This file is gitignored and local-only. Production never has it, so prod is unaffected.

## Run it

```bash
# 0. Python venv (3.11, matching the Dockerfile and CI)
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

# The browser the end-to-end tests drive - `npm ci` does NOT install it:
#   cd frontend && npx playwright install chromium

# 1. Start the backend stack (api on :8002, redis, 8 workers, hermes, beat)
docker compose up -d
docker compose ps          # all should be healthy after ~30s

# 2. Start the frontend dev server (separate terminal)
cd frontend
npm ci
npm run dev                # Vite on http://localhost:5173
```

Open **http://localhost:5173**. The Vite dev server proxies `/api`, `/auth`,
`/ws`, etc. to `http://127.0.0.1:8002` (the published API). The backend already
allows `localhost:5173` via CORS.

> **Do not set `VITE_API_URL`** for local dev — leaving it unset makes the app
> use relative paths through the Vite proxy. (`VITE_API_URL` is only for the
> production build.)

## Notes

- **Logs:** `docker compose logs -f api` (or `worker-1`, etc.).
- **Code changes:** `app/` and `hermes/` are bind-mounted, so Python changes are
  picked up on container restart: `docker compose restart api worker-1`. Frontend
  changes hot-reload automatically under `npm run dev`.
- **Rebuild needed only** when you change `Dockerfile` or `requirements*.txt`:
  `docker compose build && docker compose up -d`.
- **Data dirs:** uploads go to `./uploads`, Redis to `./redis-data` (both gitignored).
- **Stop everything:** `docker compose down`.
- **Prod-like check (optional):** to run nginx on :80 locally like prod, start with
  `docker compose --profile prod-like up -d` (you'll need to build the frontend into
  `static/` first: `cd frontend && npm run build`).

## Before you push

```bash
# Backend tests (what CI runs)
.venv/bin/python -m pytest tests/unit

# Frontend lint + build (what CI runs)
cd frontend && npm run lint && npm run build
```

If both pass locally, CI should pass too.

> ⚠️ **CI is not running.** The repo's GitHub Actions minutes ran out on
> 2026-08-06 and every workflow now fails two seconds in, before executing a
> step — so merges to `main` no longer auto-deploy either, despite what
> `DEPLOY.md` says. Until the billing is fixed, the two commands above are the
> **only** gate, and deploys are by hand:
>
> ```bash
> ssh -i <key> ubuntu@15.134.108.140 'cd /opt/soundinked/app && ./scripts/deploy.sh'
> ```
>
> Setting up a different machine? Start with `WORKSTATION.md`.
