# Pata Bolo – पता बोलो

**India's voice address.** Say where you are in your own words — in Hindi, Hinglish, Marathi, Tamil or English, even whispered — and get a map pin, a DIGIPIN, and a voice-guided link for your driver or ambulance.

> **Contest:** Round 2 Prototype · Deadline 30 Nov 2026

---

## The problem in 3 lines

An Indian address is something you *explain*, not write ("Hari Sweets ke saamne, neele mandir ke peeche"). Delivery riders, cabs and ambulances lose time on repeated "kahan ho?" calls, often in a language they don't share. Many places have no usable address at all.

---

## 3-command run (no keys needed)

```bash
git clone <repo-url>
cd pata-bolo
docker compose up --build
# Open http://localhost:8000
```

The app starts and shows its main screen immediately with **zero environment variables**.

---

## What is implemented

1. **Multilingual voice & typed address parser** (`hi-IN`, `en-IN`, `mr-IN`, `ta-IN`) using Web Speech API STT/TTS + rule-based parser (`backend/app/parser.py`, `lexicon.json`) with 20 golden test cases.
2. **Road-relative geometry & DIGIPIN** (`backend/app/resolver.py`, `geo.py`, `digipin_util.py`): resolves Overpass candidates (3-mirror fallback + 24 h cache + offline fixture), expands ambiguous `front_or_opposite` ("saamne") into 2 hypotheses, computes confidence, shows "Why this pin" on a Leaflet map, and generates an offline India Post DIGIPIN (3-3-4 format).
3. **Voice read-back & disambiguation loop**: reads back in Devanagari for Hindi (displaying both Devanagari and Roman), handles `"haan"` / `"nahi"` / `"ek/do/teen"` and teach mode when GPS is good (`<= 30 m`) but no OSM landmark matches.
4. **App-free driver link (`/d/{digipin}?l=<lang>&t=<phrase>`)**: decodes DIGIPIN, fetches OSRM driving route (with straight-line bearing fallback), annotates turns with nearby unused landmarks in Hindi/English/Marathi/Tamil, supports `"phir se bolo"` alternate landmarks, and includes a **Simulate driver** mode with a draggable marker.
5. **Living landmark memory (`/memory`)**: opt-in SQLite alias store ("Help improve the map" toggle, coordinates snapped to the 4 m DIGIPIN cell, no audio or user ID stored) with a map view and `/api/memory.geojson` export.
6. **Emergency screen (`/emergency`)**: huge DIGIPIN, coordinates, landmark phrase, `tel:112` call link, and Web Share / WhatsApp / SMS share.
7. **Whisper mode**: separate `getUserMedia` stream with echoCancellation/noiseSuppression/autoGainControl, live volume meter, auto-suggestion on low mic volume, lower 0.4 acceptance threshold (always with read-back), vibration feedback, and optional silent mode.

---

## Optional keys table

None required. Copy `.env.example` to `.env` only if you want optional enhancements:

| Variable | Effect |
|---|---|
| `GEMINI_API_KEY` | Optional LLM re-parsing (falls back to rules on any error or when unset) |
| `OPENROUTER_API_KEY` | Alternative optional LLM provider (same fallback) |
| `NOMINATIM_EMAIL` | Contact email in Nominatim `User-Agent` when resolving `area_hint` without GPS |
| `DEMO_FIXTURE=1` | Force offline Mumbai demo fixture mode (zero Overpass network calls) |

---

## Architecture

```
Browser (React 18 + Vite + TypeScript + Leaflet)
  ├─ Web Speech API: SpeechRecognition (STT) + speechSynthesis (TTS)  [no key]
  ├─ Geolocation, getUserMedia (level meter, whisper mode)
  └─ calls /api/*
FastAPI (Python 3.12)
  ├─ parser.py     — rule-based lexicon; optional LLM adapter
  ├─ resolver.py   — Overpass candidates, fuzzy match, road-relative geometry, DIGIPIN
  ├─ guidance.py   — OSRM route + landmark-annotated steps
  └─ memory.py     — SQLite alias store + GeoJSON export
External (all free, no key): OpenStreetMap tiles · Overpass API · Nominatim · OSRM demo server
```

Single Docker container. `docker-compose.yml` at the repo root.

---

## Running tests locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
.venv/bin/python3 -m pytest backend/tests/ -v
```

Frontend build:

```bash
cd frontend && npm install && npm run build
```

---

## Data sources and licences

| Source | Licence |
|---|---|
| OpenStreetMap | © OpenStreetMap contributors, ODbL |
| DIGIPIN | India Post (`digipinpy`) |
| OSRM demo server | OSRM project, public demo |
| Nominatim | OpenStreetMap Foundation |
| Overpass API | OpenStreetMap data, ODbL |

---

## Honest limits

- Browser STT works best on **Chrome/Android** and is weaker on whispers and some dialects (a typed fallback and sample phrase chips are always available).
- Tamil and Marathi TTS voices vary by device; large text is displayed whenever a matching TTS voice is missing.
- OSM coverage is thin in some neighbourhoods; the app shows confidence and always reads back.
- The OSRM demo server and Overpass are best-effort public services (automatic fallback to fixture / bearing cue).
- **The emergency screen is not connected to any official emergency system.** Always call `112` directly in an emergency.
- Voice and a 4 m location code are sensitive, so nothing is stored except opt-in alias confirmations snapped to the DIGIPIN cell.

---

*© OpenStreetMap contributors · DIGIPIN by India Post · MIT Licence*
