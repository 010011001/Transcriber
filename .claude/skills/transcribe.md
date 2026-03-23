---
name: transcribe
description: Transcribe audio/video files or URLs to text and generate AI-powered summaries using local Whisper and Ollama. Handles file uploads, YouTube/Vimeo URLs, and provides summarization, cleaning, action item extraction, and translation.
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

## When to Use This Skill

Invoke this skill when the user asks you to:
- "Transcribe this audio/video file"
- "Transcribe this YouTube video"
- "Summarize this transcript"
- "Extract action items from this text"
- "Clean up this transcript"
- "Translate this to [language]"

## API Integration

The Transcriber API runs at `http://localhost:8002` and provides these endpoints:

### Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/transcribe/file` | Upload audio/video file for transcription |
| POST | `/transcribe/url` | Transcribe from video URL |
| POST | `/transcribe/process` | Process transcript (summarize, clean, extract actions, translate) |
| GET | `/outputs` | List all output folders |
| GET | `/status/{task_id}` | Check transcription task status |

### Example: Transcribe a File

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

### Example: Transcribe a URL

```bash
curl -X POST "http://localhost:8002/transcribe/url" \
  -H "Content-Type: application/json" \
  -d '{"video_url": "https://youtube.com/watch?v=...", "source_name": "optional_name"}'
```

### Example: Process Transcript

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
| `summarise` | Generate a concise summary of the transcript |
| `clean` | Remove filler words and fix grammar |
| `action_items` | Extract bullet-point tasks and todos |
| `translate` | Translate to specified language (requires `language` parameter) |

## Implementation

This skill uses the local FastAPI transcription service with:
- **Whisper** (`base` model) for speech-to-text transcription
- **Ollama** (`minimax-m2.7:cloud`) for AI processing
- **yt-dlp** for video URL downloading
- **FFmpeg** for audio extraction

## Service Status

To check if the service is running:
```bash
curl http://localhost:8002/health
```

To restart the service (requires Docker):
```bash
cd /mnt/external/Projects/Transcriber && docker compose down && docker compose up -d
```
