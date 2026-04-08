---
name: transcribe
description: Transcribe audio/video files or URLs using Groq cloud Whisper. Process transcripts with Ollama LLM for summaries, cleaning, action items, and translation. 8 Celery workers process tasks async via Redis queue.
type: skill
---

# Transcribe Skill

## When to Use This Skill

| Task | Use this skill |
|------|---------------|
| Transcribe audio/video file | ✅ |
| Transcribe YouTube/Vimeo URL | ✅ |
| Summarize a transcript | ✅ |
| Clean up transcript text | ✅ |
| Extract action items | ✅ |
| Translate a transcript | ✅ |
| Check task status | ✅ |
| Debug worker or queue issues | ✅ |

## Architecture
FastAPI Gateway (8002)
│
└── Redis Queue
│
└── 8 Celery Workers (each with unique Groq API key)
│
├── Groq Whisper (whisper-large-v3) — speech-to-text
├── Ollama (minimax-m2.7:cloud) — LLM processing
├── FFmpeg — audio extraction
└── yt-dlp — URL downloads

Output saved to: `/mnt/external/Projects/Transcriber/outputs/{YYYY-MM-DD}_{source_name}/`

## Decision Tree
Input received
│
├── File? (MP3, WAV, M4A, MP4, MKV, AVI)  →  POST /transcribe/file
├── URL? (YouTube, Vimeo, yt-dlp compat)   →  POST /transcribe/url
└── Plain text?                             →  POST /transcribe/process
│
└── All async → receive task_id → poll GET /status/{task_id}

## API Reference

**Base URL**: `http://localhost:8002`

### Transcription

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/transcribe/file` | ✅ | Upload file |
| POST | `/transcribe/url` | ✅ | Transcribe from URL |
| POST | `/transcribe/process` | ✅ | Process existing transcript |
| GET | `/status/{task_id}` | ✅ | Poll task status |
| GET | `/outputs` | ✅ | List output folders |

### Stats & Monitoring

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| GET | `/health` | ❌ | Service health check |
| GET | `/dashboard-stats` | ✅ | Active tasks + last transcription |
| GET | `/usage-stats` | ✅ | Daily/weekly usage (GST timezone) |
| GET | `/profile/stats` | ✅ | Groq token + audio usage (today/month) |
| GET | `/profile/transcriptions` | ✅ | Last 10 completed transcriptions |

## Task Status Values

| Status | Meaning |
|--------|---------|
| `pending` | Queued, not yet picked up by worker |
| `processing` | Worker actively running |
| `completed` | Done — transcript available |
| `failed` | Error — check `error` field in response |

## curl Examples

### Transcribe a File
```bash
curl -X POST "http://localhost:8002/transcribe/file" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@/path/to/video.mp4" \
  -F "source_name=my_video"
```

### Transcribe a URL
```bash
curl -X POST "http://localhost:8002/transcribe/url" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"video_url": "https://youtube.com/watch?v=...", "source_name": "optional_name"}'
```

### Poll Status
```bash
curl "http://localhost:8002/status/{task_id}" \
  -H "Authorization: Bearer $TOKEN"
```

### Process Transcript
```bash
# Summarize
curl -X POST "http://localhost:8002/transcribe/process" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"transcript": "...", "action": "summarise"}'

# Translate
curl -X POST "http://localhost:8002/transcribe/process" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"transcript": "...", "action": "translate", "language": "Spanish"}'
```

## Processing Actions

| Action | Description | Extra param |
|--------|-------------|-------------|
| `summarise` | Concise summary | — |
| `clean` | Remove fillers, fix grammar | — |
| `action_items` | Bullet-point task extraction | — |
| `translate` | Convert to target language | `language` (required) |

## Diagnostics

```bash
# Container health
docker ps --format "table {{.Names}}\t{{.Status}}"

# Redis health
docker exec transcriber_redis redis-cli ping

# Queue depth
docker exec transcriber_redis redis-cli llen celery

# Scan active task keys
docker exec transcriber_redis redis-cli --scan --pattern "task:*"

# Worker logs
docker compose logs -f worker-1   # repeat for worker-2 through worker-8
```

## Service Management

```bash
cd /mnt/external/Projects/Transcriber

# Full restart
docker compose down && docker compose up -d

# Restart API only
docker compose restart api

# Restart specific worker
docker compose restart worker-1
```

## Error Handling

| Situation | Action |
|-----------|--------|
| API unreachable | Report "Service not running at port 8002" |
| Task failed | Read `error` field from `/status/{task_id}` and report exactly |
| Ollama unavailable | Transcript saves; summary skipped — do not retry |
| Redis down | Workers cannot consume — check broker config |
| Groq rate limit (429) | Surface error, suggest retry after cooldown |
| Worker silent failure | Check worker logs — likely unlogged Celery exception |