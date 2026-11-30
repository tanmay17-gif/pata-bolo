# Pata Bolo – पता बोलो

**India's voice address.** Say where you are in your own words — in Hindi, Hinglish, Marathi, Tamil or English, even whispered — and get a map pin, a DIGIPIN, and a voice-guided link for your driver or ambulance.

> **Contest:** Round 2 Prototype · Deadline 30 Nov 2026

---

## Quick start (evaluators)

Start Docker first (on Windows and macOS, open Docker Desktop and wait for **Engine running**), then:

```bash
git clone https://github.com/tanmay17-gif/pata-bolo.git
cd pata-bolo
docker compose up --build
# → http://localhost:8000   (call screen: http://localhost:8000/call)
```

### If it does not start

**First, make sure the Docker engine is running.** Open Docker Desktop (on Linux, start the Docker service), then run this. It must show a **Server** section without errors:

```bash
docker info
```

| You see | Cause | Fix |
|---|---|---|
| `500 Internal Server Error ... dockerDesktopLinuxEngine/_ping`, or `cannot connect to the Docker daemon` | Docker's engine is not running properly; this happens before the project is read | Quit and reopen Docker Desktop and wait for **Engine running**. On Windows, run `wsl --update`, then `wsl --shutdown`, reopen Docker Desktop and check with `docker info` |
| `port is already allocated` | Something else is using port 8000 | Stop that program, then run the command again |
| A long pause during the first build | Voice models are downloading | Wait. To skip them, put `PRELOAD_MODELS=0` in a `.env` file (the app then uses browser speech) |

**No environment variables needed.** The app starts and shows its main screen immediately. For live OpenStreetMap requests, set `CONTACT_EMAIL` and `PUBLIC_URL` so upstream services can identify and contact the client.

The first build downloads on-device STT/TTS models and bakes them into the image (`ARG PRELOAD_MODELS=1` by default). If the download fails for any file, the build still succeeds and the app falls back to browser STT/TTS with a friendly notice — it never crashes.

---

## Get a live public link

```bash
bash scripts/live.sh
# Prints: https://xxxx.trycloudflare.com
```

No account needed. See [docs/DEPLOY.md](docs/DEPLOY.md) for a stable named-tunnel setup.

---

## What is implemented

### Original build (Phases 0–5)
1. **Multilingual voice address parser** (`hi`, `en`, `mr`, `ta`) — rule-based with 20 golden tests + optional LLM enhancement.
2. **Road-relative geometry & DIGIPIN** — Overpass candidates, fuzzy match, multi-hypothesis geometry, 4 m DIGIPIN.
3. **Voice read-back & disambiguation loop** — `haan`/`nahi`/`ek-do-teen`, teach mode.
4. **Driver link `/d/{digipin}`** — OSRM route, landmark-annotated turns in 4 languages, simulate-driver mode.
5. **Memory `/memory`** — SQLite alias store, map, GeoJSON export.
6. **Emergency `/emergency`** — `tel:112`, DIGIPIN, coordinates, Web Share / WhatsApp / SMS.
7. **Whisper mode** — high-pass filter, compression, volume meter, vibration.

### Ship-ready improvements (Stages 1–4)
8. **On-device STT** — IndicConformer (600 M params, int8) via `sherpa-onnx`; baked into Docker image at build time; fallback chain: server → browser → typed.
9. **On-device TTS** — Meta MMS VITS ONNX (Indic voices) + Piper English; script-run splitting for mixed Hindi/Latin text; DIGIPIN spelled character-by-character.
10. **Model registry** — `/api/models` reports per-language state (ready/downloading/unavailable); background downloader; LRU cache; Hindi STT warm-up.
11. **UI redesign** — neutral design tokens (`#F6F7F9` bg, `#C2410C` accent), Lucide icons, self-hosted Inter + Noto Sans, map fills top half, bottom sheet result, Settings sheet, no emoji in DOM.
12. **Security** — CSP, HSTS, X-Frame-Options, rate limiting (sliding window per IP), Cloudflare profiles, input validation, no stack traces in responses.
13. **Circuit breaker** — 3 failures → skip upstream 60 s (Overpass, Nominatim, OSRM).
14. **Signed driver links** — HMAC-SHA256, 6 h TTL, auto-generated key in data volume.
15. **Cloudflare Tunnel** — `--profile live` (quick, no account) and `--profile prod` (named tunnel).
16. **GitHub Actions CI** — ruff, pytest, tsc, npm build, Docker smoke test.

### Marking places the map does not have

When a named place is not found and the customer's phone gives a location (500 m or
better), Pata Bolo marks it from that live location, sends the door to the driver and
asks one question in Hindi, English, Marathi or Tamil: in front, left, right or behind?
The point is stored with its accuracy, never copies an OSM coordinate, and is removed on
a "no". With no usable location, the customer is asked to allow it or tap the map.

The `/call` interface retains its simulated-call notice and uses the calm,
material-led Apple reference: restrained motion, a 44 px minimum action target,
and reduced-motion-friendly transitions. It is still a simulated call, not a
telephony integration.

---

## Model licences

| Model | Licence | Notes |
|-------|---------|-------|
| IndicConformer (AI4Bharat) | **MIT** | STT; may redistribute |
| Meta MMS VITS Indic | **CC-BY-NC-4.0** | TTS; **non-commercial only** |
| Piper English (rhasspy) | **MIT** | English TTS |

> [!WARNING] The Meta MMS Indic voices (hi, mr, ta TTS) are **CC-BY-NC-4.0 — non-commercial use only**. For commercial deployment, replace them with a commercially-licensed TTS model using the `TTS_HTTP_URL` adapter.

See [THIRD_PARTY.md](THIRD_PARTY.md) for full attributions.

---

## Measured performance

> Fill these in after a full Docker build on the target host. Never guess.

| Metric | Value |
|--------|-------|
| Docker image size (PRELOAD_MODELS=1) | — |
| Docker image size (PRELOAD_MODELS=0, lite) | — |
| Build time, first (models downloaded) | — |
| Build time, cached (code change only) | — |
| RSS memory, 1 STT recognizer | — |
| RSS memory, 2 STT recognizers | — |
| p50 TTS latency (12 words, cached) | — |
| p50 STT latency (5 s clip, CPU) | target < 2 s |

---

### Call-layer resolver live check — 28 Nov 2026

Measured in the current checkout at the device's live GPS fix (±35 m). The landmark name and coordinates are omitted from this repository trace. The call returned in **4,028 ms**. No neighborhood tile was warm: the public Overpass endpoint returned HTTP 502 (capacity), and its two mirrors timed out. Photon and Nominatim returned candidates; because the match remained low-confidence, the app asked the customer to choose on the map or from real nearby options and did not send a final pin.

| Trace step | ms | Result |
|---|---:|---|
| Intent classification | 7.3 | Rule match: `LOCATE_CUSTOMER` |
| Local neighborhood index | 1.7 | No warm tile |
| Overpass primary | 979.4 | HTTP 502; capacity response |
| Nominatim | 1,511.1 | HTTP 200; 4 candidates |
| Photon | 1,640.5 | HTTP 200; 2 candidates |
| Overpass mirror 1 | 4,004.3 | Timed out |
| Overpass mirror 2 | 4,004.0 | Timed out |
| Candidate ranking | 0.2 | 3 candidates, Photon and Nominatim |
| Resolver total | 4,018.9 | Low-confidence result withheld for customer selection |
| Utterance endpoint | 4,028 | HTTP 200 |

Upstream timings overlap because sources run concurrently, so they do not sum to the endpoint duration. The target is under 3 s with a warm neighborhood index; that path could not be measured in this run because Overpass did not populate the cache. The live cold run stayed under the 8 s resolver budget. A separate mocked regression checks that a call returns with a status when every upstream hangs.

## Optional keys table

None required. Copy `.env.example` to `.env` only if you want optional enhancements:

| Variable | Effect |
|---|---|
| `GEMINI_API_KEY` | Optional LLM re-parsing (falls back to rules on any error) |
| `OPENROUTER_API_KEY` | Alternative LLM provider |
| `CONTACT_EMAIL` | Contact detail in the shared OpenStreetMap-family User-Agent |
| `PUBLIC_URL` | Public app URL used as the OpenStreetMap-family Referer and in the User-Agent |
| `REPO_URL` | Repository URL used in the User-Agent when no public URL is configured |
| `NOMINATIM_EMAIL` | Email query parameter for Nominatim |
| `OVERPASS_URLS` | Comma-separated Overpass interpreter endpoints |
| `DEMO_FIXTURE=1` | Force offline demo fixture |
| `STT_PROVIDER=browser` | Disable server STT |
| `TTS_PROVIDER=browser` | Disable server TTS |
| `PRELOAD_MODELS=0` | Lite image (no baked models) |
| `ADMIN_TOKEN` | Enables admin endpoints (memory export, metrics) |
| `TUNNEL_TOKEN` | Cloudflare named tunnel token |

---

## Architecture

```
Browser (React 18 + TypeScript + Vite + Leaflet + Lucide)
  ├─ /api/stt  (server IndicConformer) → browser SpeechRecognition → typed
  ├─ /api/tts  (server MMS VITS)       → browser speechSynthesis
  └─ Geolocation, getUserMedia (level meter, whisper)

FastAPI (Python 3.12)
  ├─ model_registry.py  — model state, background download, LRU cache
  ├─ stt_engine.py      — sherpa-onnx OfflineRecognizer (lazy, LRU 2)
  ├─ tts_engine.py      — sherpa-onnx VITS + http adapter + cache
  ├─ parser.py          — rule-based multilingual; optional LLM adapter
  ├─ resolver.py        — Overpass, fuzzy match, road-relative geometry, DIGIPIN
  ├─ guidance.py        — OSRM route + landmark-annotated steps
  ├─ memory.py          — SQLite alias store + GeoJSON export
  └─ middleware/        — security headers, rate limiting, request logging

Docker (multi-stage)
  ├─ frontend-build  — Node 20, npm ci, vite build
  ├─ models-download — huggingface_hub, download + bake /opt/models
  └─ runtime         — Python 3.12-slim, non-root, proxy-headers

External (all free, no key): OpenStreetMap tiles · Overpass API · Nominatim · OSRM
```

---

## Call Layer (`/` & `/call`)

The Call Layer demonstrates Pata Bolo mediating a live conversation between a customer and a delivery driver on one responsive screen:

- **Simulated call**: This is a UI simulation (`"Simulated call. Not connected to a phone network."` is displayed on every screen). It does not connect to any telephony API or phone network.
- **One phone, two faces**: the phone flips between the **Customer** (light, conversation, mic) and the **Driver** (dark, large instruction, ETA, `Phir se bolo` / `Pahunch gaya`). It follows whoever Pata Bolo is talking to (1.2 s minimum dwell); choosing a face by hand turns following off until re-enabled. Reduced motion uses a crossfade.
- **The layer in between**: a live timeline of the current turn (Heard, Understood, Found, Asked, Pinned, Sent, Learned) built only from real responses, with a tag for where each pin came from, beside the map on desktop.
- **Smaller screens**: tablets switch between Steps and Map beside the phone; on phones the phone fills the screen and an AI bar opens a sheet with both.
- **Driver asks → Customer answers**: When the driver asks where the customer is (`ASK_LOCATION`) with no confirmed pin, Pata Bolo asks the customer in their language; only a confirmed pin reaches the driver. Low-confidence results go to the customer for confirmation first.
- **Places the map does not have**: saying “SR Tower ke saamne” marks that place at once from the customer's live location (any fix of 500 m or better, stored with its accuracy), sends the door to the driver, and asks one question: in front, left, right or behind? Works in Hindi, English, Marathi and Tamil, by voice or tap.
- **Your door, only on request**: a door is stored only when the customer says “save this as my door” (Hindi, English, Marathi or Tamil) or taps that button. Confirming a pin, dragging it or a driver arriving never creates one, so rides and pickups leave no door behind.
- **Landmark learning**: “Front” is taken from the nearest road (or the phone heading); the private door pin stays at the caller's position. A “no” removes the mark, and other callers see a landmark only once trusted (a driver arrived, or two callers reported it).
- **Scripted demo**: Tap **Run demo** to run the 3-scene scripted Hindi → Tamil call through `/api/call` (with offline fixture fallback in `backend/fixtures/call_script.json`).
- **Pitch mode**: Open `/?pitch=1` (or `/call?pitch=1`) to hide top-bar chrome, keep the simulated call notice visible, request a screen wake lock, and show a single **Start demo** action.

---

## Lite mode

```bash
PRELOAD_MODELS=0 STT_PROVIDER=browser TTS_PROVIDER=browser docker compose up --build
```

App starts with ~100 MB RAM. Uses browser's built-in speech APIs.

---

## Running tests locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
.venv/bin/python3 -m pytest backend/tests/ -v
```

Frontend:
```bash
cd frontend && npm install && npx vitest run && npm run build
```

### Location resolver evaluation

Refresh the live OSM-backed cases and run the evaluation:

```bash
.venv/bin/python scripts/eval_resolver.py --refresh-live --json
```

The refresh stores raw Photon responses under the git-ignored `.cache/resolver_eval/` directory and writes deterministic copies to `backend/tests/fixtures/resolver_eval/`. Running `python scripts/eval_resolver.py` replays those checked-in copies offline. The current set has 20 named POIs: 7 around Bengaluru CBD, 7 around central Delhi, and 6 around central Pune, with five phrases in each supported language. Each POI coordinate is used as a simulated true point, and GPS fixes are offset by 0, 50, 150, and 400 m in four cardinal directions.

**Measured 28 Nov 2026:** 80/80 pins were within 30 m of their reference POI (100%); median error 7.3 m, p95 21.3 m, maximum 21.4 m, and 0 ambiguous samples. These are deterministic synthetic GPS-offset results against live OSM POI records, not field accuracy or a measure of speech-recognition quality. The replay is part of `backend/tests/test_resolver_eval.py`.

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

- Browser STT works best on Chrome/Android; weaker on whispers and some dialects. Typed fallback always available.
- Tamil and Marathi TTS voices vary by device; text is always displayed as a fallback.
- OSM coverage is thin in some areas; app shows confidence and always reads back.
- Relation-based landmark positions are estimates, not verified addresses. They become community-visible only after an arrival or corroboration from a second caller; the customer's door location is never shared through the community layer.
- Compass-based estimates depend on the device exposing a calibrated heading. Without a usable road or heading, Pata Bolo asks the caller to place the landmark instead.
- Public Overpass, Nominatim, and Photon services are best-effort and may return capacity errors, block requests, or time out. Production deployments should self-host Overpass or Nominatim, or use a regional OSM extract; fixture data is reserved for explicit demo mode.
- **The emergency screen is not connected to any official emergency system. Always call 112 directly.**
- Marathi and Tamil strings need native-speaker review before final submission.
- Server STT/TTS only available when `sherpa-onnx` is installable on the platform (linux/amd64, linux/arm64).

---

*© OpenStreetMap contributors · DIGIPIN by India Post · MIT Licence*
*MMS Indic voices: CC-BY-NC-4.0 (Meta Research) — non-commercial only*
