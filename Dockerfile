# =============================================================================
# Transcriber — Groq cloud Whisper + Ollama
# No local GPU required. Transcription runs via Groq API.
# =============================================================================
FROM python:3.11-slim

WORKDIR /app

# CHANGE 3: Pin yt-dlp to a specific version via ARG so builds are reproducible.
# "latest" can silently break all transcription if a bad release ships.
# Bumped 2026-06-23: YouTube changes fast; a modern yt-dlp is required to cope
# with bot-detection + the new mandatory JS-runtime extraction.
ARG YTDLP_VERSION=2026.06.09

# Install system dependencies:
#   - ffmpeg: audio extraction
#   - curl/ca-certificates/gnupg: fetch yt-dlp + Node repo key
#   - nodejs (Node 20 from NodeSource): yt-dlp's required JS runtime for YouTube.
#     Debian's apt `nodejs` is too old for modern yt-dlp, so we use NodeSource.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    ca-certificates \
    gnupg \
    && mkdir -p /etc/apt/keyrings \
    && curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key | gpg --dearmor -o /etc/apt/keyrings/nodesource.gpg \
    && echo "deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_20.x nodistro main" > /etc/apt/sources.list.d/nodesource.list \
    && apt-get update && apt-get install -y --no-install-recommends nodejs \
    # CHANGE 3: Download pinned version instead of /releases/latest/download/yt-dlp
    && curl -Ls https://github.com/yt-dlp/yt-dlp/releases/download/${YTDLP_VERSION}/yt-dlp -o /usr/local/bin/yt-dlp \
    && chmod a+x /usr/local/bin/yt-dlp \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies (includes groq SDK, no torch/whisper needed)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ ./app/
# CHANGE 2: REMOVED "COPY static/ ./static/" — static/ is mounted as a volume
# in docker-compose.yml so copying it into the image is redundant and slows builds.

# Ensure directories exist
RUN mkdir -p /app/uploads /app/outputs

# CHANGE 4: Fixed EXPOSE from 8000 → 8002 to match the actual port the app runs on.
EXPOSE 8002

# Runtime settings
ENV PYTHONUNBUFFERED=1
ENV HOST=0.0.0.0
ENV PORT=8002

# CHANGE 5: Add a non-root user for security. Running as root inside a container
# is a security risk — if the container is compromised, the attacker gets root.
RUN useradd -m -u 1000 appuser \
    && chown -R appuser:appuser /app
USER appuser

# CHANGE 1: Replaced --reload with --workers 1.
# --reload is a development-only flag that watches files and restarts the server.
# In production it wastes CPU and can cause unexpected restarts.
CMD uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1
