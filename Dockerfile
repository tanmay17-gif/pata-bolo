# ── Stage 1: Build React frontend ──────────────────────────────────────────
FROM node:20-slim AS frontend-build
WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci --legacy-peer-deps; else npm install --legacy-peer-deps; fi

COPY frontend/ ./
RUN npm run build

# ── Stage 2: Download models (cached layer, before app code) ───────────────
FROM python:3.12-slim AS models-download
WORKDIR /opt/models-build

ARG PRELOAD_MODELS=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install huggingface_hub for downloading
RUN pip install --no-cache-dir "huggingface_hub==0.23.4"

# Copy only what's needed for model download
COPY backend/models.json /opt/models-build/backend/models.json
COPY scripts/download_models.py /opt/models-build/scripts/download_models.py

# Download models with BuildKit cache mount (HF cache survives rebuilds)
# If PRELOAD_MODELS=0, skip entirely for a lite image
RUN --mount=type=cache,target=/root/.cache/huggingface \
    if [ "$PRELOAD_MODELS" = "1" ]; then \
        mkdir -p /opt/models && \
        MODELS_DIR=/opt/models \
        DOWNLOAD_TIMEOUT=600 \
        python /opt/models-build/scripts/download_models.py \
            --lang hi,mr,ta,en \
            --kind stt,tts \
            --target /opt/models \
        || echo "WARNING: Some models failed to download; app will fall back to browser STT/TTS"; \
    else \
        echo "PRELOAD_MODELS=0: skipping model download (lite mode)"; \
        mkdir -p /opt/models; \
    fi

# Non-fatal build-time smoke test
RUN if [ "$PRELOAD_MODELS" = "1" ]; then \
        python -c " \
import json, pathlib; \
m = pathlib.Path('/opt/models/MANIFEST.json'); \
data = json.loads(m.read_text()) if m.exists() else {}; \
ok = sum(1 for v in data.values() if v == 'ok'); \
print(f'Smoke test: {ok}/{len(data)} models ready'); \
" || echo "Smoke test skipped (no manifest)"; \
    fi

# ── Stage 3: Python runtime ─────────────────────────────────────────────────
FROM python:3.12-slim AS runtime
WORKDIR /app

# Create non-root user
RUN groupadd -r appuser && useradd -r -g appuser appuser

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install sherpa-onnx first (platform-specific wheel)
RUN pip install --no-cache-dir "sherpa-onnx>=1.10.0" || \
    echo "WARNING: sherpa-onnx not available on this platform; server STT/TTS disabled"

# Install Python dependencies
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy app code
COPY backend/ ./backend/
COPY --from=frontend-build /app/frontend/dist ./static

# Copy baked models (read-only; never mounted as a volume)
COPY --from=models-download /opt/models /opt/models

# Create data directory for runtime volume
RUN mkdir -p /app/data/models /app/data/tts_cache /app/data/backups && \
    chown -R appuser:appuser /app/data

# Copy docs
COPY docs/ ./docs/ 2>/dev/null || true
COPY scripts/ ./scripts/ 2>/dev/null || true

EXPOSE 8000

# Switch to non-root
USER appuser

CMD ["uvicorn", "backend.app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--proxy-headers", \
     "--timeout-graceful-shutdown", "10"]
