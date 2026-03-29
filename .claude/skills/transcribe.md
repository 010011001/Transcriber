---
name: transcribe
description: Transcribe audio/video files or URLs to text using Groq cloud Whisper, with Ollama LLM processing for summaries, cleaning, action items, and translation.
type: skill
---

# Transcribe Skill

Use this skill when you need to:
- Transcribe audio or video files to text
- Transcribe video URLs (YouTube, Vimeo, etc.) to text
- Generate summaries of transcribed content
- Clean up transcripts (remove filler words, fix grammar)
- Extract action items from transcripts
- Translate transcripts to different languages

## Architecture

```
FastAPI Gateway (8002) --> Redis Queue --> 8 Celery Workers
                                              |
                                              +-> Groq Cloud Whisper (speech-to-text)
                                              +-> Ollama (LLM processing)
```

- **Groq Whisper**: Cloud-based speech-to-text (whisper-large-v3 model)
- **Ollama**: Local or cloud LLM for summaries and processing (configurable model)
- **Redis**: Message broker and task result storage
- **8 Workers**: Distributed task processing with unique Groq API keys for rate limits

## API Integration

Base URL: `http://localhost:8002`

### Transcription Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/transcribe/file` | Upload audio/video file for transcription |
| POST | `/transcribe/url` | Transcribe from video URL |
| POST | `/transcribe/process` | Process transcript (summarize, clean, extract actions, translate) |
| GET | `/status/{task_id}` | Check transcription task status |
| GET | `/outputs` | List all output folders |

### Dashboard & Stats Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/health` | Health check |
| GET | `/dashboard-stats` | Active tasks and last transcription stats |
| GET | `/transcriber-dashboard` | Dashboard web UI |
| GET | `/usage-stats` | Daily and weekly usage statistics (GST timezone) |

## Example: Transcribe a File

```bash
# Upload file
curl -X POST "http://localhost:8002/transcribe/file" \
  -F "file=@/path/to/video.mp4" \
  -F "source_name=my_video"

# Check status
curl "http://localhost:8002/status/{task_id}"

# List outputs
curl "http://localhost:8002/outputs"
```

## Example: Transcribe a URL

```bash
curl -X POST "http://localhost:8002/transcribe/url" \
  -H "Content-Type: application/json" \
  -d '{"video_url": "https://youtube.com/watch?v=...", "source_name": "optional_name"}'
```

## Example: Process Transcript

```bash
# Summarize
curl -X POST "http://localhost:8002/transcribe/process" \
  -H "Content-Type: application/json" \
  -d '{"transcript": "...", "action": "summarise"}'

# Extract action items
curl -X POST "http://localhost:8002/transcribe/process" \
  -H "Content-Type: application/json" \
  -d '{"transcript": "...", "action": "action_items"}'

# Translate
curl -X POST "http://localhost:8002/transcribe/process" \
  -H "Content-Type: application/json" \
  -d '{"transcript": "...", "action": "translate", "language": "Spanish"}'
```

## Processing Actions

| Action | Description |
|--------|-------------|
| `summarise` | Generate a concise summary |
| `clean` | Remove filler words and fix grammar |
| `action_items` | Extract bullet-point tasks |
| `translate` | Translate to specified language (requires `language` parameter) |

## Checking Worker Status

```bash
# List running containers
docker ps --format "table {{.Names}}\t{{.Status}}"

# Check Redis connectivity
docker exec transcriber_redis redis-cli ping

# View worker logs
docker compose logs -f worker-1
docker compose logs -f worker-2
# ... up to worker-8
```

## Service Health

```bash
# API health
curl http://localhost:8002/health

# Dashboard stats (active tasks, last transcription)
curl http://localhost:8002/dashboard-stats

# Usage statistics
curl http://localhost:8002/usage-stats
```

## Restart Services

```bash
cd /mnt/external/Projects/Transcriber

# Full restart (API + workers + Redis)
docker compose down && docker compose up -d

# Restart API only
docker compose restart api

# Restart specific worker
docker compose restart worker-1
```
