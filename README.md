# SoundInked — AI Transcription Platform

A cloud-powered transcription and AI content generation platform. Upload audio/video files or paste any YouTube URL to get accurate transcripts, AI-generated summaries, action items, proposals, translations, and more — all accessible from a clean React dashboard at [soundinked.com](https://soundinked.com).

---

## Features

- **URL & File Transcription** — Paste any YouTube or video URL, or upload an audio/video file directly. Powered by Groq Whisper for fast, accurate transcription.
- **Global URL Cache** — Transcriptions are cached globally. If another user already transcribed the same URL, you get the result instantly at zero credit cost.
- **Studio AI Cards** — Auto-detects transcript topic and generates contextual AI content: summaries, action items, proposals, statements of work, cost estimates, follow-up emails, and more.
- **Translation** — Translates non-English transcripts to English automatically. Results are cached per transcript.
- **Live Transcription** — Real-time microphone and system audio capture with live segment display and save to your transcript library.
- **Subscription Tiers** — Free, Free Trial, Basic, and Pro plans with credit-based usage and Stripe-powered billing.
- **Admin Dashboard** — Internal admin panel for user management, credit monitoring, and system health.

YouTube ingestion settings, troubleshooting and rollout checks are documented in
[YouTube downloads](docs/YOUTUBE_DOWNLOADS.md).

---

## Tech Stack

**Backend**
- [FastAPI](https://fastapi.tiangolo.com/) — async Python API server
- [Celery](https://docs.celeryq.dev/) + [Redis](https://redis.io/) — distributed task queue for transcription jobs
- [Groq Whisper](https://groq.com/) — cloud speech-to-text API
- Codex worker / [Ollama](https://ollama.com/) — configurable LLM inference; see [worker setup and rollback](docs/CODEX_WORKER.md)
- [Supabase](https://supabase.com/) — PostgreSQL database + auth + row-level security
- [Stripe](https://stripe.com/) — subscription billing and webhooks

**Frontend**
- [React 19](https://react.dev/) + [Vite](https://vitejs.dev/) — fast, modern frontend
- [TypeScript](https://www.typescriptlang.org/)
- [Tailwind CSS](https://tailwindcss.com/)

**Infrastructure**
- [Docker](https://www.docker.com/) + Docker Compose — multi-container orchestration (API + 8 Celery workers + Redis)
- [Cloudflare Tunnel](https://www.cloudflare.com/products/tunnel/) — secure public access at soundinked.com

---

## Project Structure

```
├── app/                        # FastAPI backend
│   ├── config/                 # Settings and prompt dictionaries
│   │   ├── __init__.py         # Pydantic settings (env vars)
│   │   └── prompts.py          # AI card prompt templates (30 action types)
│   ├── middleware/             # Auth and rate limiting
│   ├── models/                 # Pydantic request/response schemas
│   ├── repositories/           # Redis data access layer
│   │   └── task_repository.py  # Task state read/write
│   ├── routes/                 # API route handlers
│   │   ├── transcribe.py       # File + URL transcription endpoints
│   │   ├── generate.py         # AI card generation endpoints
│   │   ├── live.py             # Live transcription session endpoints
│   │   ├── admin.py            # Admin dashboard endpoints
│   │   └── auth.py             # Authentication endpoints
│   ├── services/               # Business logic
│   │   ├── transcription_service.py
│   │   ├── generation_service.py
│   │   ├── groq_key_pool.py    # Multi-key Groq API pool with rate limiting
│   │   └── ollama_processor.py
│   └── worker/
│       └── tasks.py            # Celery transcription tasks
├── frontend/                   # React + Vite frontend
│   └── src/
│       ├── pages/              # TranscriptView, LiveTranscript, Profile, etc.
│       ├── components/         # Shared UI components
│       └── hooks/              # Custom React hooks
├── db/                         # Database schema and migrations
│   ├── supabase_schema.sql     # Full PostgreSQL schema with RLS policies
│   └── migration_01.sql        # Credit system migration
├── tests/                      # E2E and integration tests
│   └── frontend_e2e.py         # Playwright full-stack E2E test suite (9 flows)
├── scripts/                    # Utility scripts
├── docker-compose.yml          # Multi-container orchestration
├── Dockerfile                  # API + worker image
└── requirements.txt            # Python dependencies
```

---

## Prerequisites

- [Docker](https://www.docker.com/) and Docker Compose
- A [Groq API key](https://console.groq.com/) (one per Celery worker — up to 8)
- A [Supabase](https://supabase.com/) project with the schema from `db/supabase_schema.sql`
- An [Ollama](https://ollama.com/) instance running and accessible
- A [Stripe](https://stripe.com/) account for billing (optional for local dev)
- A [Cloudflare](https://www.cloudflare.com/) tunnel for public access (optional)

---

## Getting Started

### 1. Clone the repository

```bash
git clone https://github.com/010011001/Transcriber.git
cd Transcriber
```

### 2. Configure environment

```bash
cp .env.example .env
```

Edit `.env` and fill in your keys. At minimum:

```env
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key
GROQ_API_KEY_1=your-groq-key
REDIS_URL=redis://redis:6379/0
OLLAMA_MODEL=your-model-name
```

See `.env.example` for the full list of required variables.

### 3. Set up the database

Apply the schema to your Supabase project via the SQL editor:

```
db/supabase_schema.sql
```

### 4. Start the application

```bash
docker compose up --build
```

This starts:
- `api` — FastAPI server on port 8002
- `redis` — Redis broker
- 8 × `celery_worker` — parallel transcription workers

### 5. Start the frontend

```bash
cd frontend
npm install
npm run dev
```

Frontend runs at `http://localhost:5173` by default.

---

## Subscription Tiers

| Tier | AI Cards | Translation | Credits |
|------|----------|-------------|---------|
| Free | ❌ Blocked | ✅ | 5 (monthly reset) |
| Free Trial | ✅ (trial period) | ✅ | 5 |
| Basic | ✅ | ✅ | Purchased |
| Pro | ✅ | ✅ | Purchased |

Credits are deducted per transcription job. Cache hits cost zero credits.

---

## Celery Workers & Groq Key Pool

The app runs 8 Celery workers, each assigned its own Groq API key (`GROQ_API_KEY_1` through `GROQ_API_KEY_8`). Each key is rate-limited to `GROQ_RPM_LIMIT` (default 18) and `GROQ_RPD_LIMIT` (default 1900) to stay safely below Groq's hard limits. Workers automatically retry with exponential backoff on 429 responses.

---

## Running Tests

```bash
cd tests
source venv/bin/activate
python frontend_e2e.py
```

The Playwright E2E suite covers 9 flows: auth, URL transcription, global cache hit, topic detection, AI card generation, AI card caching, translation, live transcript, and tier restriction.

---

## Environment Variables

See `.env.example` for the full reference. Key variables:

| Variable | Description |
|----------|-------------|
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase service role key (bypasses RLS) |
| `GROQ_API_KEY_1..8` | Groq API keys, one per worker |
| `GROQ_RPM_LIMIT` | Requests per minute per key (default: 18) |
| `GROQ_RPD_LIMIT` | Requests per day per key (default: 1900) |
| `OLLAMA_MODEL` | Ollama model name for AI generation |
| `OLLAMA_RPM_LIMIT` | Ollama requests per minute (default: 10) |
| `REDIS_URL` | Redis connection URL |
| `STRIPE_SECRET_KEY` | Stripe secret key for billing |
| `STRIPE_WEBHOOK_SECRET` | Stripe webhook signing secret |
| `FRONTEND_URL` | Frontend origin for CORS (e.g. https://soundinked.com) |
| `ADMIN_EMAIL` | Admin account email |
| `ADMIN_JWT_SECRET` | Secret for admin JWT tokens |

---

## Security

- Row-level security (RLS) enforced on all Supabase tables
- Supabase service role key used server-side only — never exposed to the frontend
- CORS restricted to explicit allowed origins (no wildcard)
- Non-root Docker user (`appuser`) in all containers
- Groq API keys isolated per worker — one key compromise does not affect others
- `.env` is gitignored — never committed

---

## License

Private — all rights reserved.
