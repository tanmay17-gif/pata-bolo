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

- **Phase 0** – Docker skeleton, FastAPI + React SPA, health check, status chips, language switcher
- **Phase 1** – STT/TTS (Web Speech API), whisper mode, editable transcript, rule-based parser, intents module, 20 golden tests + unit tests
- **Phase 2** – Overpass client (mirrors + cache + fixture), Nominatim `area_hint`, fuzzy matching, multi-hypothesis road-relative geometry, confidence, DIGIPIN, read-back, voice yes/no loop, map with "Why this pin"
- **Phase 3** – Driver share link `/d/{digipin}`, OSRM route, landmark-annotated steps in hi/en/mr/ta, TTS, voice intents, draggable simulate-driver marker
- **Phase 4** – DIGIPIN-snapped SQLite memory, memory map, GeoJSON export, emergency screen (`tel:112`, DIGIPIN, share), whisper mode level meter & vibration feedback
- **Phase 5** – 3-sentence onboarding, keyboard/touch accessibility, demo fixture mode toggle, README, honest limits & pre-submit verification

See `docs/DECISIONS.md` for design decisions.
