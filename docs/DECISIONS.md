# Design Decisions

This document records decisions made during the Pata Bolo hackathon build.

---

## Decision Log

### 2026-11-27 — Phase 0

**D1: Single-container architecture**
Chose FastAPI + React in one Docker container (multi-stage build). Avoids the complexity of service orchestration for a hackathon prototype. OSRM and Overpass are accessed as free public APIs.

**D2: SQLite for memory**
SQLite with aiosqlite was chosen over Postgres to keep the stack minimal. The DB file defaults to `/app/data/patabolo.db` in Docker and `./data/patabolo.db` locally so local dev/tests work without root permissions.

**D3: Rule-based parser as primary**
The spec requires rules to pass golden tests with LLM off. The LLM adapter is an optional enhancement that validates its output against the same Pydantic schema.

**D4: digipinpy for DIGIPIN**
Using the official `digipinpy` package (installed via PyPI `digipinpy>=1.7.0`, imported as `digipin`) rather than reimplementing. Formatted DIGIPINs (`39J-49L-L8T4`) are stripped of hyphens before decoding since `digipin.decode` expects the 10-character unhyphenated code.

**D5: Web Speech API (browser-side STT/TTS) for Phases 0–5**
No server-side STT in original phases. Keeps the app key-free and fast to deploy. Upgraded to on-device models in Stages 1–4.

**D6: Leaflet for maps**
Plain Leaflet using free OSM tiles. Satisfies the "no keys needed" requirement.

**D7: React Router for SPA routing**
Used `react-router-dom` v6 for client-side routing (`/d/:digipin`, `/memory`, `/emergency`). FastAPI serves `/app/static` (or local `frontend/dist`) and falls back to `index.html` for non-API routes while returning 404 on unknown `/api/*` paths.

### 2026-11-27 — Phases 1 to 5

**D8: Proper name preservation vs colour stripping**
"Hari" is both an inflected Hindi word for green and a very common Indian proper noun (e.g. "Hari Sweets"). Only `hara`/`hare`/`हरा` are treated as green so proper names like "Hari Sweets" are never stripped.

**D9: Segment-level road projection & hypothesis product**
Landmarks project onto the closest point on nearby OSM highway segments rather than only road nodes, per-landmark. Ambiguous `front_or_opposite` ("saamne") expands into 2 hypotheses (`+15m` and `+35m`), and up to 8 combinations are evaluated with `1/sigma^2` and `1/acc^2` inverse-variance weights.

**D10: `aiosqlite` connection lifecycle**
Because `await aiosqlite.connect(...)` already starts the background worker thread, entering `async with db:` afterward raises `RuntimeError: threads can only be started once`. Explicit `await db.commit()` and `finally: await db.close()` are used cleanly.

**D11: No secrets committed**
`.env.example` documents all optional keys. `.gitignore` excludes `.env`, `.venv/`, `node_modules/`, `frontend/dist/`, and SQLite DB files.

---

### 2026-11-27 — Stages 1–4 (Ship-ready improvements)

**D12: STT model choice — IndicConformer sherpa-onnx int8**
Primary: `Docglasses-AI/indic-conformer-600m-sherpa-onnx-int8` — MIT licence, publically available, no gating. int8 quantization reduces RAM and load time substantially. Fallback: `parismitaglobalsolutions/indicconformer-sherpa-onnx`, then language-specific fallbacks for hi (`ngiftsun/indicconformer-hi-int8-sherpa`) and ta (`csndhanasekar/sherpa-onnx-indicconformer-ta-int8`). All verified as non-gated and MIT-licensed (AI4Bharat base).

**D13: TTS model choice — Meta MMS VITS ONNX via itantra-packs**
`Mr66/itantra-packs` provides pre-packaged `.itpack` zip files with manifest.json, ONNX model, and tokens.txt — the most convenient packaging for sherpa-onnx. MMS (Massively Multilingual Speech) is CC-BY-NC-4.0: non-commercial only. This is stated prominently in README and THIRD_PARTY.md. For English, using `rhasspy/piper-voices` (en_US-lessac-medium, MIT).

**D14: Dockerfile models stage ordered before app code**
The `models-download` stage copies only `backend/models.json` and `scripts/download_models.py` before downloading — so changing application code doesn't invalidate the model download layer. Models are baked to `/opt/models` (read-only in image). Runtime volume at `/app/data/models` takes priority, allowing hot-patching without rebuilding.

**D15: `ARG PRELOAD_MODELS=1` default**
Default is to bake models for evaluator convenience. `PRELOAD_MODELS=0` builds a "lite" image (~200 MB) that starts immediately with browser fallbacks — useful for development and CI.

**D16: In-memory rate limiting (not Redis)**
A simple per-IP sliding-window counter in memory is sufficient for a single-container prototype. Resets on restart — acceptable for a hackathon. For production scale, replace with Redis.

**D17: Design system — neutral cool palette, single accent**
Previous UI was orange/cream with emoji. New design: `#F6F7F9` background, `#C2410C` accent (orange-red), no colour other than red for emergency. All emoji removed from DOM. Lucide icons at stroke-width 1.75 throughout. Self-hosted fonts (`@fontsource`) cover Latin, Devanagari, and Tamil without CDN dependency.

**D18: Signed driver links with auto-generated key**
HMAC-SHA256 signing prevents link forging. The key is auto-generated and stored in the data volume on first start. Users can override with `DRIVER_LINK_SECRET`. TTL default 6 hours — covers a typical delivery window.

**D19: Privacy-first logging**
Transcripts, audio, and coordinates are never logged. Access log records only method, path (not body), status code, and latency. Audio is processed in memory and immediately discarded.

**D20: Browser STT/TTS always as fallback**
Server STT/TTS (sherpa-onnx) is loaded lazily per language. The fallback chain is: server → browser speech API → typed input. This guarantees the app is always usable regardless of model availability.

---

## Call Layer decisions (Steps 1–2)

**D21: Simulated call — no telephony**
The call layer (`/call`) is a UI simulation. It does not connect to any phone network, SIP provider, or telephony API. The line `"Simulated call. Not connected to a phone network."` is visible on every screen of the call experience at all times, including pitch mode (`?pitch=1`) and during the scripted demo.

**D22: Half-duplex mic during TTS**
When Pata Bolo is speaking (server or browser TTS), the customer mic is paused and displays `"Pata Bolo is speaking"`. This prevents TTS audio from being re-captured by the STT session.

**D23: Rule-based intent classifier — LLM only on OTHER**
The rule parser covers all 8 intents (`LOCATE_CUSTOMER`, `ASK_LOCATION`, `ASK_DISTANCE`, `REPEAT`, `CONFIRM`, `DENY`, `ARRIVED`, `OTHER`) using phrase patterns from `backend/app/lexicon.json` in `hi/en/mr/ta`. LLM classification is invoked only when the rule parser returns `OTHER`, behind a 4-second timeout and Pydantic schema validation.

**D24: Template translation — no MT API**
Driver instructions are generated from landmark-annotated step templates in `hi/en/mr/ta`. No free-text machine translation API is used, keeping output predictable and avoiding cloud dependency.

**D25: Responsive shared call view**
The retired flip-card presentation has been superseded by a shared desktop view and responsive Call / AI / Driver tabs. This keeps both callers, the map, and the active reasoning stage inspectable without waiting for an animation.

**D26: Call state in-memory, 30-min TTL, no transcripts logged**
Call state (`call_id` → languages, active pin, action history) is stored in-process memory with a 30-minute TTL. Transcripts and coordinates are never persisted or logged.

**D27: Vitest@2 for call UI tests**
Vitest v2 is used because the project builds on `vite@5.4` (Vitest v5+ requires Vite 6+). Reducer, API, popup, and call-page behaviour are covered in the frontend test suite.

**D28: Pitch mode via `?pitch=1`**
Pitch mode hides the top bar chrome, keeps the simulated call notice visible, shows a single `"Start demo"` CTA, and requests a screen wake lock via `navigator.wakeLock.request('screen')`.

**D29: `notify` action kind and confidence gate**
When `LOCATE_CUSTOMER` resolves with green confidence (`status == "ok"`), the layer marks `pin_confirmed = True` and emits a `notify` action addressed only to `driver` (carrying title, landmark body, distance, coordinates, radius, DIGIPIN, confidence, and driver link), while the customer receives only `show` ("Sent to driver"). Low-confidence, ambiguous, or teach results stay on the customer face via `ask` and never emit `notify`. `GUIDE_CUSTOMER` is a stub returning `"Not available yet."` without routing the customer.

**D30: Relation estimates stay distinct from private doors**
An unmapped landmark may be estimated from the caller's live fix, nearby road geometry, relation phrase, or optional compass heading. Its stored uncertainty combines GPS and relation uncertainty. The estimate is a community observation that the reporting caller can retract; the customer's door pin is never substituted with that estimate and remains private.

---

## Ambiguities resolved by simplest option

- "Third deliverable" in submission: placeholder note retained in `PATA_BOLO_BUILD_SPEC.md` for team confirmation.
- Marathi & Tamil strings: implemented with lexicon + native-script i18n templates; native speaker verification recommended before final submission.
- MMS CC-BY-NC licence for a "non-commercial" contest prototype: included with prominent disclosure. For commercial use, replace with MIT/Apache-licensed TTS.
- Privacy policy page (`/privacy`): placeholder route — legal review recommended before public launch.
