---
name: transcribe
description: Transcribe audio/video files or URLs using Groq Whisper. Process with Ollama for summaries. Generate context-aware synthesis cards using qwen3.5:cloud. URL cache deduplication prevents redundant transcriptions.
type: skill
---

# Transcribe Skill

## When to Use This Skill
| Task | Use |
|------|-----|
| Transcribe audio/video file | ✅ |
| Transcribe YouTube/Vimeo URL | ✅ |
| Check URL cache before transcribing | ✅ |
| Generate synthesis cards for output | ✅ |
| Custom synthesis from transcript | ✅ |
| Debug worker or queue issues | ✅ |
| Check task status | ✅ |

## Model Roles
| Model | Purpose |
|-------|---------|
| Groq Whisper (whisper-large-v3) | Speech-to-text |
| Ollama minimax-m2.7:cloud | Summarization |
| Ollama qwen3.5:cloud | Content detection + synthesis cards |

## Architecture
FastAPI (8002)
│
├── URL submitted → check url_cache first
│       ├── HIT → fake progress → return cached result
│       └── MISS → Celery queue
│
└── Celery Queue → 8 Workers
│
├── Groq Whisper → transcript
├── Save to Supabase transcriptions table
├── Save to url_cache (URL only)
└── Update Redis task status

## Decision Tree
Input
│
├── File (MP3, WAV, M4A, MP4, MKV, AVI) → POST /transcribe/file
├── URL (YouTube, Vimeo, yt-dlp compat) → POST /transcribe/url
│       └── Check url_cache first!
└── Plain text → POST /transcribe/process
│
└── All async → task_id → poll GET /status/{task_id}

## API Reference
**Base URL**: `http://localhost:8002`

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/transcribe/file` | ✅ | Upload file |
| POST | `/transcribe/url` | ✅ | Transcribe URL (cache checked first) |
| POST | `/transcribe/process` | ✅ | Process transcript |
| GET | `/status/{task_id}` | ✅ | Poll status |
| GET | `/outputs` | ✅ | List output folders |
| GET | `/generate/detect-type/{task_id}` | ✅ | Detect content type |
| GET | `/generate/card/{task_id}/{card_id}` | ✅ | Get/generate synthesis card |
| POST | `/generate/custom/{task_id}` | ✅ | Custom synthesis |
| GET | `/profile/stats` | ✅ | Usage stats |
| GET | `/profile/transcriptions` | ✅ | Last 10 transcriptions |
| GET | `/health` | ❌ | Health check |
| GET | `/dashboard-stats` | ✅ | Worker stats |
| GET | `/usage-stats` | ✅ | Daily/weekly usage |

## Synthesis Card Types

| Content Type | Cards |
|-------------|-------|
| news | News Summary, Key Facts, Opinion Analysis, Timeline |
| meeting | Meeting Summary, Action Items, Decisions Made, Next Steps |
| project | Project Overview, Key Points, Project Phases, Risks |
| client_discovery | Meeting Summary, Client Requirements, Proposal Points, Budget Indicators |
| tutorial | Summary, Key Steps, Prerequisites, Tips & Warnings |
| interview | Overview, Key Quotes, Main Topics, Conclusions |
| podcast | Episode Summary, Key Takeaways, Guest Insights, Topics Covered |
| generic | Summary, Key Points, Notable Quotes |

## Processing Actions

| Action | Description | Extra param |
|--------|-------------|-------------|
| `summarise` | Concise summary | — |
| `clean` | Remove fillers, fix grammar | — |
| `action_items` | Bullet-point tasks | — |
| `translate` | Convert to target language | `language` (required) |

## curl Examples

```bash
# Transcribe file
curl -X POST "http://localhost:8002/transcribe/file" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@/path/to/audio.mp3"

# Transcribe URL (cache checked automatically)
curl -X POST "http://localhost:8002/transcribe/url" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"video_url": "https://youtube.com/watch?v=..."}'

# Poll status
curl "http://localhost:8002/status/{task_id}" \
  -H "Authorization: Bearer $TOKEN"

# Detect content type
curl "http://localhost:8002/generate/detect-type/{task_id}" \
  -H "Authorization: Bearer $TOKEN"

# Get synthesis card
curl "http://localhost:8002/generate/card/{task_id}/key_facts" \
  -H "Authorization: Bearer $TOKEN"

# Custom synthesis
curl -X POST "http://localhost:8002/generate/custom/{task_id}" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Extract all prices mentioned"}'
```

## Diagnostics

```bash
# Container health
docker ps --format "table {{.Names}}\t{{.Status}}"

# Redis health
docker exec transcriber_redis redis-cli ping

# Queue depth
docker exec transcriber_redis redis-cli llen celery

# Active tasks
docker exec transcriber_redis redis-cli --scan --pattern "task:*"

# Worker logs
docker compose logs -f worker-1

# Restart all
cd /mnt/external/Projects/Transcriber
docker compose down && docker compose up -d

# Restart API only
docker compose restart api
```

## Error Handling

| Situation | Action |
|-----------|--------|
| API unreachable | "Service not running at port 8002" |
| Task failed | Read `error` from `/status/{task_id}` |
| Ollama unavailable | Transcript saves; synthesis skipped |
| Supabase save fails | Logged, task still completes |
| Groq rate limit (429) | Surface error, suggest retry |
| Cache hit fake progress | 14s total: download(3) extract(2) transcribe(5) summarize(4) |

## File Writing Rules

- Never use Write tool on files > 5KB
- Use str_replace for existing files
- Use bash + python3 heredoc for large new files
- Never retry failed Write tool — switch strategy immediately