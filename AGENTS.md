# Pata Bolo – Agent & Submission Spec

This file is included per the contest requirement (place `AGENTS.md` at the repo root).

For the full build specification, see [docs/SPEC.md](docs/SPEC.md) or the original `PATA_BOLO_BUILD_SPEC.md`.

## Quick start for judges

```bash
docker compose up --build
# → http://localhost:8000
```

No environment variables needed. The app starts and shows its main screen immediately.

## What the agent built

- **Phase 0** – Docker skeleton, FastAPI + React SPA, health check, status chips, language switcher
- **Phase 1** – STT/TTS (Web Speech API), whisper mode, editable transcript, rule-based parser, intents module, 15+ golden tests
- **Phase 2** – Overpass client (mirrors + cache + fixture), fuzzy matching, geometry, confidence, DIGIPIN, read-back, voice yes/no loop, map with "Why this pin"
- **Phase 3** – Driver share link `/d/{digipin}`, OSRM route, landmark-annotated steps, TTS in hi/en/mr/ta, simulate-driver button
- **Phase 4** – SQLite memory, GeoJSON export, emergency screen, whisper mode level meter, vibration feedback
- **Phase 5** – Onboarding, accessibility, demo fixture mode, README, pre-submit checklist

See `docs/DECISIONS.md` for design decisions.
