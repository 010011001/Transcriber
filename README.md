# Transcriber

An entirely offline, privacy-first Audio and Video Transcriber built with **FastAPI**, **PyTorch**, **OpenAI Whisper**, and **Ollama**. 

Transcriber allows you to upload local media files or stream directly from video links (via `yt-dlp`), transcribing them highly accurately using local GPU power. Once transcribed, the application seamlessly pipes the text to a local LLM via Ollama for intelligent summarization, action item extraction, and formatting.

![Transcriber UI Dashboard](https://github.com/010011001/Transcriber/blob/main/static/dashboard.html) *(Preview Image Placeholder)*

## Features

- 🔒 **100% Offline & Private**: Zero cloud APIs! Whisper and Ollama run entirely on your local hardware.
- 🚀 **Hardware Accelerated**: Native support for AMD ROCm 7.1 out of the box (optimized for Navi 24 / RX 6400 GPUs).
- 📹 **URL Streaming**: Automatically extract and download audio from YouTube and dozens of other sites using built-in `yt-dlp`.
- 📊 **Transcriber Dashboard**: Monitor live processing activities and track your daily/weekly GPU token utilization & transcription durations in a beautiful 2-column CSS Grid layout.
- 📝 **Intelligent Post-Processing**: Automatically generate summaries from lengthy transcripts using Ollama.
- 🐳 **Lightning Fast Docker Deployment**: Multi-stage Docker builds cache the massive 5GB+ PyTorch binaries, enabling instantaneous sub-second application rebuilds.

## Tech Stack

- **Backend**: FastAPI (Python), Uvicorn, asyncio
- **AI/ML Base**: PyTorch (ROCm), OpenAI Whisper (Base/Small)
- **AI/LLM Base**: Ollama Server
- **Frontend**: Vanilla HTML5, CSS3, Javascript
- **Media Processing**: FFmpeg, yt-dlp

## Prerequisites

Before deploying, ensure your host machine has the following tools available:
1. [Docker](https://docs.docker.com/engine/install/) & Docker Compose
2. [Ollama](https://ollama.com/) running locally (e.g., exposed on `http://127.0.0.1:11434`)
3. A supported AMD or NVIDIA GPU with host driver arrays passed through (`/dev/kfd`, `/dev/dri`).

## Installation & Deployment

1. **Clone the repository**
   ```bash
   git clone https://github.com/010011001/Transcriber.git
   cd Transcriber
   ```

2. **Configure Environment**
   Ensure `docker-compose.yml` points to your locally running Ollama instance and exposes your GPU architecture correctly.

3. **Deploy the application**
   ```bash
   docker compose up --build -d
   ```
   *Note: The initial build will take several minutes as it pulls the PyTorch AMD ROCm dependencies. Future application-layer rebuilds are instant.*

4. **Access the Dashboard**
   Navigate to `http://localhost:8002` in your web browser.

## Project Structure

```text
├── app/
│   ├── main.py        # FastAPI endpoints and route integration
│   ├── models.py      # Pydantic schemas and Task enums
│   ├── routes/        # Transcribe, processing, and status logic
│   └── services/      # Whisper interface, Ollama processor, Downloader
├── static/
│   ├── index.html     # Main Transcription UI
│   ├── dashboard.html # Transcriber Live Activity & Usage Dashboard
│   ├── style.css      # Core aesthetics
│   └── app.js         # Async polling and DOM manipulations
├── outputs/           # Destination for generated transcripts & logs
├── uploads/           # Ephemeral storage for incoming media clips
├── Dockerfile         # Multi-stage container definitions
└── docker-compose.yml # Container orchestration and GPU passthrough
```

## Security & Privacy
All tasks log their statistics locally to `transcription_logs.txt` and specific `.txt` records within the `outputs/` folder. This local data tracks metadata like origin IPs and token duration, and is heavily protected via `.gitignore` to prevent leaking your private usage analytics to source control.

---
*Built for local empowerment.*
