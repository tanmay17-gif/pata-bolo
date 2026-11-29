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

### Call Layer (Steps 1–2, committed on master)

- **Step 1** – Backend call layer: in-memory call state (30-min TTL), rule-based intent classifier (LOCATE_CUSTOMER / ASK_LOCATION / ASK_DISTANCE / REPEAT / CONFIRM / DENY / ARRIVED / OTHER) with LLM fallback only on OTHER, structured template translation (hi/en/mr/ta), `POST /api/call`, `POST /api/call/{id}/utterance`, `GET /api/call/{id}`, `GET /api/call-script`, 3-scene scripted fixture, 36 new pytest tests
- **Step 2** – Frontend call layer UI: `/call` route with self-contained layout (no global header/nav); flip card (CSS 3D rotateY 450ms, 150ms crossfade with prefers-reduced-motion, `inert` + aria-hidden on inactive face, aria-live flip announcements); auto-follow state machine (1.2s dwell, manual override disables until reset); customer face (light surface, mic level ring, speech bubbles, pin result card with DIGIPIN grouped 3-3-4 + copy, "Sent to driver", "Not right?", driver link); driver face (dark surface #0E1116, Leaflet map with route + draggable simulate marker, 32px instruction text, Phir se bolo / Pahunch gaya buttons); layer strip (4-node pipeline, traveling dot during processing, expandable sheet with Trace table + "How it connects" SVG diagram — Today vs Next with "Planned, not implemented" label); 3-scene demo runner with scripted fallback; replay bar (play/pause, 1×/2×, range scrubber with aria-valuetext); pitch mode (?pitch=1); "Simulated call. Not connected to a phone network." visible on EVERY screen; Vitest@2 with 9 flip state machine unit tests

### Live locate (supersedes the flip card in Step 2)

- Warm neighbourhood gazetteer with phonetic matching, joint multi-landmark solve, live SSE updates; `/call` is now a split view (customer, driver map, trace) instead of a flip card. See `docs/PLAN_LIVE_LOCATE.md` and `scripts/bench_call.py`.

### Unmapped landmarks (replaces the earlier voice guide and location links)

- A named place the map does not have is marked immediately from the caller's live fix
  (accuracy up to 500 m, stored with it), the door pin goes to the driver, and one question
  is asked in hi/en/mr/ta: in front, left, right or behind. "Yes" keeps it, "no" removes it,
  two unclear answers keep it. No SMS link and no on-screen side/distance card.

- A customer's private door is created only on an explicit spoken or tapped request
  (`wants_door_saved` in `backend/app/voice_answers.py`), never by confirming a pin,
  dragging it or a driver arriving.

### Landmark relation learning

- Unmapped landmarks can be estimated from the caller's GPS plus `saamne`/`opposite`/`peeche`/`paas` relations. Nearby roads are used only to calculate the estimate; no OSM coordinate is copied into the community database.
- Estimates carry uncertainty, can be retracted by that caller, and are shown separately from the private door pin. Trusted community landmarks are available through the call-scoped landmark endpoint.
- The `/call` UI is one flipping phone (customer / driver), an AI-layer timeline and the map; this supersedes the split view and tabs described above.

## Test counts

```
233 pytest tests passing (backend/tests/)
43 vitest tests passing (frontend/src/__tests__/)
npm run build: clean (tsc + vite)
```

See `docs/DECISIONS.md` for design decisions.
See `THIRD_PARTY.md` for model attributions.
See `docs/DEPLOY.md` for deployment runbook.
