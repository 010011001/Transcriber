# =============================================================================
# Transcriber — Groq cloud Whisper + Ollama
# No local GPU required. Transcription runs via Groq API.
# =============================================================================
FROM python:3.11-slim

WORKDIR /app

# CHANGE 3: Pin yt-dlp to a specific version via ARG so builds are reproducible.
# "latest" can silently break all transcription if a bad release ships.
# Keep aligned with requirements.txt, whose pip install replaces this executable.
# Verified 2026-11-10 against full YouTube audio downloads, not just --test.
ARG YTDLP_VERSION=2026.10.26

# Install system dependencies:
#   - ffmpeg: audio extraction
#   - curl/ca-certificates/gnupg: fetch yt-dlp + Node repo key
#   - nodejs (Node 20 from NodeSource): yt-dlp's required JS runtime for YouTube.
#     Debian's apt `nodejs` is too old for modern yt-dlp, so we use NodeSource.
# Deno version — yt-dlp's SUPPORTED JS runtime for solving YouTube's "n-challenge".
# Node is marked "unsupported" by yt-dlp's challenge solver; Deno is required to
# get audio/video formats for many videos (otherwise only thumbnails are offered).
ARG DENO_VERSION=v2.8.3

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    ca-certificates \
    unzip \
    # CHANGE 3: Download pinned version instead of /releases/latest/download/yt-dlp
    && curl -Ls https://github.com/yt-dlp/yt-dlp/releases/download/${YTDLP_VERSION}/yt-dlp -o /usr/local/bin/yt-dlp \
    && chmod a+x /usr/local/bin/yt-dlp \
    # Install Deno (single static binary) as the JS challenge solver runtime
    && curl -fsSL -o /tmp/deno.zip https://github.com/denoland/deno/releases/download/${DENO_VERSION}/deno-x86_64-unknown-linux-gnu.zip \
    && unzip -o /tmp/deno.zip -d /tmp \
    && install -m755 /tmp/deno /usr/local/bin/deno \
    && rm -f /tmp/deno.zip /tmp/deno \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies (includes groq SDK, no torch/whisper needed)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && test "$(yt-dlp --version)" = "${YTDLP_VERSION}" \
    && python -c "import yt_dlp.version; assert yt_dlp.version.__version__ == '${YTDLP_VERSION}'"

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
