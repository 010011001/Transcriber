# =============================================================================
# Transcriber — Groq cloud Whisper + Ollama
# No local GPU required. Transcription runs via Groq API.
# =============================================================================
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies (ffmpeg for audio extraction, yt-dlp for downloads, nodejs for yt-dlp JS runtime)
RUN apt-get update && apt-get install -y \
    ffmpeg \
    curl \
    nodejs \
    && curl -Ls https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o /usr/local/bin/yt-dlp \
    && chmod a+x /usr/local/bin/yt-dlp \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies (includes groq SDK, no torch/whisper needed)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ ./app/
COPY static/ ./static/

# Ensure directories exist
RUN mkdir -p /app/uploads /app/outputs

# Expose port
EXPOSE 8000

# Runtime settings
ENV PYTHONUNBUFFERED=1
ENV HOST=0.0.0.0
ENV PORT=8002

# Run the application
CMD uvicorn app.main:app --host 0.0.0.0 --port $PORT --reload
