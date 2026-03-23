# =============================================================================
# STAGE 1: base — heavy dependencies (PyTorch/ROCm, system libs, Whisper model)
# This layer is cached permanently. It will NOT re-run unless you change
# anything in this stage (e.g. updating torch version or requirements.txt).
# =============================================================================
FROM python:3.11-slim AS base

WORKDIR /app

# Install system dependencies (ffmpeg, yt-dlp, and ROCm runtime libraries)
RUN apt-get update && apt-get install -y \
    ffmpeg \
    curl \
    wget \
    clinfo \
    rocminfo \
    && curl -Ls https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o /usr/local/bin/yt-dlp \
    && chmod a+x /usr/local/bin/yt-dlp \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Install PyTorch with ROCm 7.1 support for AMD RX 6400 (gfx1034)
# ⚠️  This is the slow step (~2GB). It only runs once and stays cached.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/rocm7.1

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download Whisper base model
RUN python -c "import whisper; whisper.load_model('base')"

# =============================================================================
# STAGE 2: app — application code only (fast rebuild every time)
# Everything above is reused from cache. Only this section re-runs on rebuild.
# =============================================================================
FROM base AS app

WORKDIR /app

# Copy application code — this is the ONLY layer that changes on normal rebuilds
COPY app/ ./app/
COPY static/ ./static/
COPY uploads/ ./uploads/
COPY outputs/ ./outputs/

# Ensure directories exist
RUN mkdir -p /app/uploads /app/outputs

# Expose port
EXPOSE 8000

# Set environment variables
ENV PYTHONUNBUFFERED=1
ENV HOST=0.0.0.0
ENV PORT=8002
ENV OLLAMA_HOST=http://127.0.0.1:11434
# AMD GPU settings for PyTorch - Navi 24 (RX 6400)
ENV ROCM_PATH=/opt/rocm-7.2.0
ENV HSA_OVERRIDE_GFX_VERSION=10.3.0

# Run the application
CMD uvicorn app.main:app --host 0.0.0.0 --port $PORT
