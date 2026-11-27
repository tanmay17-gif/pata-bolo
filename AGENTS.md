# Pata Bolo – Agent & Submission Spec

This file is included per the contest requirement (place `AGENTS.md` at the repo root).

For the full build specification, see [PATA_BOLO_BUILD_SPEC.md](PATA_BOLO_BUILD_SPEC.md).

## Quick start for judges

```bash
docker compose up --build
# → http://localhost:8000
```

No environment variables needed. The app starts and shows its main screen immediately.

## What the agent built

### Original build (Phases 0–5, committed on master)

- **Phase 0** – Docker skeleton, FastAPI + React SPA, health check, status chips, language switcher
- **Phase 1** – STT/TTS (Web Speech API), whisper mode, editable transcript, rule-based parser, intents module, 20 golden tests + unit tests
- **Phase 2** – Overpass client (mirrors + cache + fixture), Nominatim `area_hint`, fuzzy matching, multi-hypothesis road-relative geometry, confidence, DIGIPIN, read-back, voice yes/no loop, map with "Why this pin"
- **Phase 3** – Driver share link `/d/{digipin}`, OSRM route, landmark-annotated steps in hi/en/mr/ta, TTS, voice intents, draggable simulate-driver marker
- **Phase 4** – DIGIPIN-snapped SQLite memory, memory map, GeoJSON export, emergency screen (`tel:112`, DIGIPIN, share), whisper mode level meter & vibration feedback
- **Phase 5** – 3-sentence onboarding, keyboard/touch accessibility, demo fixture mode toggle, README, honest limits & pre-submit verification

### Ship-ready improvements (Stages 1–4)

- **Stage 1** – On-device IndicConformer STT (sherpa-onnx int8) + Meta MMS VITS TTS baked into Docker image at build time; model registry with LRU cache and background downloader; `/api/stt`, `/api/tts`, `/api/models` endpoints; fallback chain: server → browser → typed
- **Stage 2** – Full UI redesign: neutral design tokens, Lucide icons, self-hosted fonts (Inter + Noto Sans), live map fills top half, Settings sheet, bottom sheet result, no emoji in DOM, server STT/TTS chain wired to frontend
- **Stage 3** – Security headers (CSP, HSTS, X-Frame-Options), per-IP rate limiting, circuit breaker for upstreams, signed driver links (HMAC-SHA256), Cloudflare Tunnel profiles, .env.prod.example, DEPLOY.md runbook
- **Stage 4** – Loadtest script, GitHub Actions CI (pytest + tsc + docker smoke), updated README/DECISIONS.md/AGENTS.md, 99 total passing tests

## Test counts

```
99 pytest tests passing (backend/tests/)
npm run build: clean (tsc + vite)
```

See `docs/DECISIONS.md` for design decisions.
See `THIRD_PARTY.md` for model attributions.
See `docs/DEPLOY.md` for deployment runbook.
