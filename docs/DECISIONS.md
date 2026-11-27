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

**D5: Web Speech API (browser-side STT/TTS)**
No server-side STT in Phases 0–5 (`faster-whisper` remains a stretch goal). Keeps the app key-free and fast to deploy.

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

## Ambiguities resolved by simplest option

- "Third deliverable" in submission: placeholder note retained in `PATA_BOLO_BUILD_SPEC.md` for team confirmation.
- Marathi & Tamil strings: implemented with lexicon + native-script i18n templates; native speaker verification recommended before final submission.
