# Design Decisions

This document records decisions made during the Pata Bolo hackathon build.

---

## Decision Log

### 2026-11-27 — Phase 0

**D1: Single-container architecture**
Chose FastAPI + React in one Docker container (multi-stage build). Avoids the complexity of service orchestration for a hackathon prototype. OSRM and Overpass are accessed as free public APIs.

**D2: SQLite for memory**
SQLite with aiosqlite was chosen over Postgres to keep the stack minimal. The DB file is in a Docker volume at `/app/data/patabolo.db`.

**D3: Rule-based parser as primary**
The spec requires rules to pass golden tests with LLM off. The LLM adapter is an optional enhancement that validates its output against the same Pydantic schema.

**D4: digipinpy for DIGIPIN**
Using the official `digipinpy` package rather than reimplementing, as specified. Encoded/decoded results are tested to round-trip within 5m.

**D5: Web Speech API (browser-side STT/TTS)**
No server-side STT in Phase 0–4. `faster-whisper` is a stretch goal. This keeps the app key-free and fast to deploy.

**D6: Leaflet for maps**
Plain Leaflet (no Mapbox, no Google Maps), using free OSM tiles. Satisfies the "no keys needed" requirement.

**D7: React Router for SPA routing**
Used `react-router-dom` v6 for client-side routing (`/d/:digipin`, `/emergency`, etc.). The FastAPI backend has an SPA fallback that serves `index.html` for all non-API paths.

**D8: Confidence threshold whisper**
Lowered to 0.4 in whisper mode (spec §5). Normal threshold is 0.5. The UI always shows a read-back regardless of mode.

**D9: Overpass mirror order**
Tried overpass-api.de first (most reliable), then kumi.systems, then private.coffee. 10 s timeout each. Cache for 24 h by geohash-7 approximation.

**D10: No secrets committed**
`.env.example` documents all optional keys. `.gitignore` excludes `.env` and the SQLite DB file.

---

## Ambiguities resolved by simplest option

- "Third deliverable" in submission: assumed to be the demo video or a live link. Will clarify with organisers.
- Marathi parser: markers added per spec §6; native speaker verification is a post-hackathon task. The UI notes this honestly.
