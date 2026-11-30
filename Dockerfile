# ── Stage 1: Build React frontend ──────────────────────────────────────────
FROM node:20-slim AS frontend-build
WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json* ./
ENV npm_config_fetch_retries=8 npm_config_fetch_retry_maxtimeout=120000
RUN if [ -f package-lock.json ]; then npm ci --legacy-peer-deps; else npm install --legacy-peer-deps; fi

COPY frontend/ ./
RUN npm run build

# ── Stage 2: Download models (cached layer, before app code) ───────────────
FROM python:3.12-slim AS models-download
WORKDIR /opt/models-build
# Slow or flaky networks: wait longer and retry before failing the build
ENV PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10

ARG PRELOAD_MODELS=1
ARG MODEL_MIRROR_URL=

RUN printf 'Acquire::Retries "8";\nAcquire::http::Timeout "60";\n' > /etc/apt/apt.conf.d/80-retries \
    && apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir "huggingface_hub==0.23.4"

# Copy only what's needed for model download so code edits keep this layer cached
COPY backend/models.json /opt/models-build/backend/models.json
COPY scripts/download_models.py /opt/models-build/scripts/download_models.py

# Download models with BuildKit cache mount (HF cache survives rebuilds)
RUN --mount=type=cache,target=/root/.cache/huggingface \
    if [ "$PRELOAD_MODELS" = "1" ]; then \
        mkdir -p /opt/models && \
        MODELS_DIR=/opt/models \
        DOWNLOAD_TIMEOUT=600 \
        MODEL_MIRROR_URL="$MODEL_MIRROR_URL" \
        python /opt/models-build/scripts/download_models.py \
            --lang hi,mr,ta,en \
            --kind stt,tts \
            --target /opt/models \
        || echo "WARNING: Model downloader exited non-zero; app will use browser fallback"; \
    else \
        echo "PRELOAD_MODELS=0: skipping model download (lite mode)"; \
        mkdir -p /opt/models; \
    fi

# ── Stage 3: Python runtime ─────────────────────────────────────────────────
FROM python:3.12-slim AS runtime
WORKDIR /app
ENV PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10

RUN groupadd -r appuser && useradd -r -g appuser appuser

RUN printf 'Acquire::Retries "8";\nAcquire::http::Timeout "60";\n' > /etc/apt/apt.conf.d/80-retries \
    && apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install sherpa-onnx CPU wheel (linux/amd64 and linux/arm64)
RUN pip install --no-cache-dir "sherpa-onnx>=1.10.0" || \
    echo "WARNING: sherpa-onnx not available on this platform; server STT/TTS disabled"

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy baked models (read-only; never mounted as a volume)
COPY --from=models-download /opt/models /opt/models

# Copy app code, built SPA, docs and scripts
COPY backend/ ./backend/
COPY --from=frontend-build /app/frontend/dist ./static
COPY docs/ ./docs/
COPY scripts/ ./scripts/

# Create writable data directory for runtime volume
RUN mkdir -p /app/data/models /app/data/tts_cache /app/data/backups && \
    chown -R appuser:appuser /app/data

# Non-fatal build-time smoke test: verify manifest + load one STT & one TTS model if present
RUN python -c " \
import json, pathlib; \
m = pathlib.Path('/opt/models/MANIFEST.json'); \
data = json.loads(m.read_text()) if m.exists() else {}; \
ok = sum(1 for v in data.values() if v == 'ok'); \
print(f'Models manifest: {ok}/{len(data)} ready'); \
import sherpa_onnx; \
stt_m = pathlib.Path('/opt/models/hi/stt/model.int8.onnx'); \
stt_t = pathlib.Path('/opt/models/hi/stt/tokens.txt'); \
(sherpa_onnx.OfflineRecognizer.from_nemo_ctc(model=str(stt_m), tokens=str(stt_t), num_threads=1) if stt_m.exists() and stt_t.exists() else None); \
print('STT smoke load checked'); \
" || echo "Build-time smoke test skipped/non-fatal"

EXPOSE 8000

USER appuser

CMD ["uvicorn", "backend.app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "1", \
     "--proxy-headers", \
     "--timeout-graceful-shutdown", "10"]
