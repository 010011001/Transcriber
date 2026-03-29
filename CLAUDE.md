# Audio/Video Transcriber

A local-first transcription application using OpenAI Whisper for speech-to-text and Ollama (llama3.2) for transcript processing.

## Architecture

```
Transcriber/
├── app/
│   ├── main.py              # FastAPI app entry point
│   ├── config.py            # Settings from environment
│   ├── models.py            # Pydantic request/response models
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── transcribe.py    # /transcribe/* endpoints
│   │   └── status.py        # /status/* endpoints
│   └── services/
│       ├── __init__.py
│       ├── audio_extractor.py  # FFmpeg audio extraction
│       ├── downloader.py       # yt-dlp URL downloads
│       ├── whisper.py          # Local Whisper transcription
│       ├── ollama_processor.py # Ollama LLM processing
│       └── output_manager.py   # File output organization
├── static/
│   ├── index.html           # 2-tab UI (Transcribe + Process)
│   ├── style.css
│   └── app.js
├── uploads/                 # Temp audio files (gitkeep)
├── outputs/                 # Final transcripts & summaries
├── tests/
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── CLAUDE.md
```

## Tech Stack

| Component | Technology | Notes |
|-----------|------------|-------|
| API Framework | FastAPI | Async, auto-docs at /docs |
| Transcription | openai-whisper | Local, `base` model |
| Audio Extraction | FFmpeg | 16kHz mono WAV |
| URL Downloads | yt-dlp | YouTube, Vimeo, etc. |
| LLM Processing | Ollama | llama3.2 on host |
| Frontend | Vanilla JS | 2-tab interface |

## API Endpoints

### POST /transcribe/file
Upload audio/video file for transcription.

**Request:** `multipart/form-data`
- `file`: Audio or video file
- `source_name` (optional): Custom name for output folder

**Response:**
```json
{
  "task_id": "uuid",
  "status": "pending",
  "transcript": null,
  "summary": null,
  "output_folder": null
}
```

### POST /transcribe/url
Transcribe from video URL.

**Request:**
```json
{
  "video_url": "https://youtube.com/watch?v=...",
  "source_name": "optional_custom_name"
}
```

**Response:** Same as `/transcribe/file`

### POST /transcribe/process
Process a transcript with Ollama.

**Request:**
```json
{
  "transcript": "text to process",
  "action": "summarise|clean|action_items|translate",
  "language": "Spanish"
}
```

**Response:**
```json
{
  "result": "processed text",
  "action": "summarise"
}
```

### GET /outputs
List all output folders.

**Response:**
```json
[
  {"folder_name": "2026-03-21_meeting", "date": "2026-03-21", "source": "meeting"},
  {"folder_name": "2026-03-20_lecture", "date": "2026-03-20", "source": "lecture"}
]
```

### GET /status/{task_id}
Poll for transcription status.

**Response:**
```json
{
  "task_id": "uuid",
  "status": "completed",
  "transcript": "transcribed text",
  "summary": "generated summary",
  "output_folder": "/app/outputs/2026-03-21_meeting",
  "error": null
}
```

## Ollama Integration

- **Host:** `host.docker.internal:11434` (from inside Docker)
- **Model:** `llama3.2`
- **Actions:**
  - `summarise` - Generate concise summary
  - `clean` - Remove filler words, fix grammar
  - `action_items` - Extract bullet point tasks
  - `translate` - Translate to target language

## Output Structure

```
outputs/
├── 2026-03-21_meeting/
│   ├── transcript.txt    # Full transcription
│   └── summary.txt       # Ollama-generated summary
└── 2026-03-21_lecture/
    ├── transcript.txt
    └── summary.txt
```

Folder naming: `{YYYY-MM-DD}_{source_name}`
- Source name for files: filename without extension
- Source name for URLs: video title (sanitized)

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| OLLAMA_HOST | `http://host.docker.internal:11434` | Ollama server URL |
| MAX_FILE_SIZE_MB | `500` | Max upload size |
| LOG_LEVEL | `INFO` | Logging verbosity |
| HOST | `0.0.0.0` | Server bind address |
| PORT | `8000` | Server port |

## Docker Deployment

```bash
# Build and run
docker compose build
docker compose up -d

# View logs
docker compose logs -f

# Stop
docker compose down
```

The container runs on **port 8002** (port 8000 is used by Supabase).
Access at: http://localhost:8002

The container:
- Connects to host's Ollama via `host.docker.internal`
- Persists `uploads/` and `outputs/` as Docker volumes

## Local Development

```bash
# Install dependencies
pip install -r requirements.txt

# Run Ollama (host machine)
ollama serve
ollama pull llama3.2

# Run the app
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

## Frontend UI

**Tab 1 - Transcribe:**
- Toggle: File Upload vs Video URL
- Source name field (auto-filled, editable)
- Transcribe button
- Status steps: Uploading → Transcribing → Summarising → Saving → Done
- Results: transcript textarea, summary textarea, download/copy buttons

**Tab 2 - Process:**
- Paste transcript textarea
- 4 action buttons: Summarise | Clean up | Action items | Translate
- Language input (for translate)
- Output textarea with copy button

## Key Files

- `app/services/whisper.py` - Local Whisper transcription (no API key needed)
- `app/services/ollama_processor.py` - All LLM operations
- `app/services/output_manager.py` - Organized file output
- `app/routes/transcribe.py` - Main transcription flow

## Docker Architecture (Updated March 2026)

Split architecture for reliability - Docker engine stays on fast internal SSD, project data on external HDD.

| Component | Location |
|-----------|----------|
| Docker Engine | `/var/lib/docker` (internal SSD) |
| Redis data | `/mnt/external/docker-data/redis` |
| n8n data | `/mnt/external/docker-data/n8n-data` |
| Supabase DB | `/mnt/external/docker-data/supabase-db` |
| Supabase storage | `/mnt/external/docker-data/supabase-storage` |
| Transcriber outputs | `/mnt/external/Projects/Transcriber/outputs` |
| Transcriber uploads | `/mnt/external/Projects/Transcriber/uploads` |
| Redis backups | `/mnt/external/docker-data/backups` |

**Why split?** Internal SSD for Docker engine gives fast image pulls and builds. External HDD stores large persistent data (redis, n8n, supabase, outputs) protecting against data loss if internal drive fails.

## Docker Architecture (Updated March 2026)

| Component | Location |
|-----------|----------|
| Docker Engine | `/var/lib/docker` (internal NVMe drive) |
| Redis data | `/mnt/external/docker-data/redis` |
| n8n data | `/mnt/external/docker-data/n8n-data` |
| Supabase DB | `/mnt/external/docker-data/supabase-db` |
| Supabase storage | `/mnt/external/docker-data/supabase-storage` |
| Transcriber outputs | `/mnt/external/Projects/Transcriber/outputs` |
| Transcriber uploads | `/mnt/external/Projects/Transcriber/uploads` |
| Redis backups | `/mnt/external/docker-data/backups` |

### Why Split Architecture?
- **Internal (/var/lib/docker)**: Fast NVMe SSD for Docker engine (images, layers, build cache)
- **External (/mnt/external)**: HDD for persistent data (volumes, outputs, uploads)
- Protects against Docker corruption on external drive
- Preserves data even if Docker images need rebuilding
