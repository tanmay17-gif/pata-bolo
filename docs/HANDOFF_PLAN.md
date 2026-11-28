# Pata Bolo – Build Plan (handoff brief)

Read this whole file, then AGENTS.md, then docs/PLAN_LIVE_LOCATE.md. Work phase by phase. After every phase:
run the checks in "Definition of done", then commit (small commits, message ends with the attribution line
from the session). Never break `docker compose up --build` with zero env vars. Deadline: 30 Nov 2026.

## 1. Product in one line
Tell your address once in your own words; every driver after that reaches your exact door with no
"kahan ho?" call, because an AI sits in the driver–customer call, understands the landmark you say,
pins it on the driver's screen live, and learns the exact spot from every completed delivery.

## 2. Why this wins (keep every decision consistent with this)
- Real cost: failed/late deliveries and repeated calls for every delivery, cab and ambulance in India.
- OpenStreetMap misses most local landmarks ("Ramu chai", "neela gate"). We build our OWN landmark
  dataset from customers' live GPS and drivers' arrival GPS. That dataset is the moat and the B2B product
  (API for delivery, ride-hailing, e-commerce, ambulance).
- Every delivery makes the map better. Second order to the same unmapped stall resolves instantly.

## 3. Current state (verify first, do not redo)
Done and uncommitted on `master` (commit it first as "Phase A: live-locate resolver + call UI"):
- Backend: `gazetteer.py` (phonetic, IDF name matching), resolver joint solve + identity-based confidence,
  warm area index (`overpass.fetch_area_index`, `neighborhood.get_local_index(wait_s)`), call state keeps
  customer GPS + area hint, OSRM guidance off the critical path, SSE `GET /api/call/{id}/events`,
  parser locality extraction, pooled HTTP client, memory bbox query, rate-limit header fix.
- Benchmark `scripts/bench_call.py`: 0/100 → 99/100 turns within 40 m. `scripts/eval_resolver.py`: 80/80.
- Frontend: `/call` rebuilt as `frontend/src/pages/call/*` (split view, one Leaflet map, SSE). Build passes,
  37 vitest pass. The last CSS polish pass was interrupted: review `styles/call.css` visually and finish it.
- Not done: server STT warm-up (sherpa/numpy not installed locally – do not touch without testing in Docker).
Docs to fix while committing: AGENTS.md still describes the flip card; update it to the split view.

## 4. Architecture

### 4.1 Data (SQLite, new file `data/pata_landmarks.db`, separate from OSM caches for ODbL reasons)
- `landmarks(id, name_raw, name_norm, phon_key, category, lat, lng, sigma_m, n_obs, n_sources,
  status['candidate'|'trusted'], created_at, last_seen)` – our community landmark layer.
- `landmark_obs(id, landmark_id, lat, lng, acc_m, relation, source['customer_gps'|'driver_arrival'|
  'customer_drag'], caller_hash, ts)` – raw observations; landmark position = robust weighted estimate
  (weights 1/acc², driver_arrival x2, drop outliers > 3σ, recompute on insert).
- `home_pins(caller_hash PRIMARY KEY, lat, lng, digipin, directions_text, lang, confirmations, updated_at)`
  – PRIVATE. `caller_hash = HMAC-SHA256(server_secret, E.164 phone)`. Never returned to anyone except in
  that caller's own call session. No raw phone numbers or audio are stored anywhere.
- Trust rule: a landmark is visible to OTHER callers only when `status='trusted'`
  (≥2 independent caller_hashes, or ≥1 driver_arrival). Candidates are used only for their creator.
- Relation correction: customer says "Ramu chai ke peeche" while standing at the door → the stall is in
  front of them; store obs at the customer position with relation='behind' and sigma 40 m; when road
  geometry is available, shift by the inverse of the relation offset (geo.constraint_point).

### 4.2 Resolution order inside one call turn (all merged as candidates into the existing joint solve)
1. Caller's private home pin (if the caller is known and says home/ghar/default, or says nothing new).
2. Trusted community landmarks + the caller's own candidates (new `community.py`, phonetic lookup reuses
   `gazetteer.name_quality`). Source prior: trusted 1.0, own candidate 0.9.
3. OSM warm gazetteer (existing). 4. Photon/Nominatim staged fallback (existing).
5. Nothing matched + good live GPS (acc ≤ 30 m) → "teach": pin = live GPS, ask "Is this your gate?",
   on yes create home pin + candidate landmarks from the parsed names.
Show the source on every candidate: "Your saved door", "Local landmark (community, N confirmations)",
"OpenStreetMap", "Your live location".

### 4.3 Learning loop
- Customer confirms ("haan" / taps Confirm) → upsert home pin, add `customer_gps` obs for parsed landmarks.
- Customer drags pin → obs source `customer_drag` (acc 10).
- Driver taps "Pahunch gaya" (POST /api/arrived with call_id) → driver GPS becomes the strongest evidence:
  update home pin (weighted), add `driver_arrival` obs, promote landmarks to trusted when rule met.
- Endpoints: `POST /api/call` accepts optional `caller` (simulated phone number in demo); `DELETE
  /api/me` (caller-scoped) deletes home pin + their observations. `GET /api/landmarks.geojson` exports
  trusted community landmarks only (no home pins).

### 4.4 Call bridge
- Demo: the simulated two-party call stays (clearly labelled "Simulated call. Not connected to a phone
  network." on every screen).
- Real path (document in the "How it connects" panel as Planned, not implemented): masked-number call
  via a telephony provider media stream → VAD → streaming STT → intent → resolver → SSE to driver app.

## 5. UI: two real call screens with the AI layer between them
Design principles: looks like a phone call, not a dashboard. No gradients, no purple, no emoji, no glow
cards, no generic "AI" sparkles. One restrained palette from tokens.css, tabular numbers, real data only.

Desktop (>1024): three columns.
- Left: CUSTOMER phone (light). Call header (name, timer, language), live captions as speech bubbles
  (interim text italic), big mic button with level ring, end-call/mute/speaker visual controls,
  "Save my door" sheet (shows live GPS accuracy, OSM map, drag pin, voice directions).
- Center: AI LAYER, narrow vertical "bridge" showing the current turn as a live pipeline with real timings:
  Heard (transcript) → Understood (landmark chips: name + relation, e.g. "Ramu chai · behind") →
  Matched (each candidate with its source badge and score) → Pinned (confidence %, why: distance agreement,
  name match) → Sent to driver. Each stage fills in as the response/SSE arrives; failures show plainly.
  Below: "What the AI learned" after confirmation/arrival (e.g. "Ramu chai: 3 confirmations, now trusted").
- Right: DRIVER phone (dark #0E1116). Map hero with pin popup (place, relation phrase, DIGIPIN 3-3-4,
  confidence), next instruction 32 px, "Phir se bolo" / "Pahunch gaya", call controls.
Tablet: customer | driver, AI layer as a collapsible strip between headers. Phone (≤480): tabs
Customer | AI | Driver, map persistent on the Driver tab, notice always visible.
Keep: pitch mode, demo runner (3 scenes; add scene 4 "unmapped stall learned on the first order, instant on
the second"), replay bar, trace sheet, i18n hi/en/mr/ta, a11y rules already in place (one live region per
type, 44 px targets, reduced motion, focus ring).

## 6. Phases
- A. Commit current work (section 3), fix AGENTS.md, finish call.css polish. Accept: build + tests green.
- B. `community.py` + DB schema + resolver integration (4.1, 4.2). Accept: new bench scenario
  "unmapped stall": turn 1 teach → confirm → turn 2 by a different simulated caller after a driver arrival
  resolves within 25 m; OSM-only scenarios stay ≥ 99/100.
- C. Learning loop + endpoints (4.3) + privacy (hash, delete, no home pin leakage – add a test that caller B
  can never receive caller A's home pin).
- D. UI (section 5) wired to the new sources/badges and learning panel.
- E. Docs: README (honest limits: community data starts empty, demo seeds clearly labelled), AGENTS.md,
  DECISIONS.md entries, 90-second demo script for the 4 scenes.

## 7. Definition of done (every phase)
```
cd backend && ../.venv/bin/python -m pytest -q          # all pass
.venv/bin/python scripts/eval_resolver.py              # ≥ 90 % (currently 100 %)
.venv/bin/python scripts/bench_call.py                 # no regression vs .cache/bench/after2.json
cd frontend && npm run build && npx vitest run         # clean
```
Do not add large test suites; one focused regression test per new behaviour. Keep zero-key startup.
