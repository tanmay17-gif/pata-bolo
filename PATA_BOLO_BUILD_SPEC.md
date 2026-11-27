# Pata Bolo: Build Spec (for Codex / Antigravity)

**One line:** India's voice address. A person says where they are in their own words (even whispered, in a mix of languages). The app returns a map pin plus a DIGIPIN and then guides the driver or ambulance to them by voice, using landmarks, in the driver's language.

**Contest:** Round 2 prototype. Deadline 30 Nov 2026, 11:59 pm IST. **One submission only.** Put this file in the repo root as `AGENTS.md` (or `docs/SPEC.md`).

---

## 0. Agent rules (read first)

1. Read this whole file, then build **phase by phase (section 11)**. Finish each phase's acceptance checks before starting the next. **Commit after every phase**, with small and frequent commits. The repo must show real work done during the hackathon.
2. The app **must start and show its main screen with zero environment variables and zero keys.** A missing key shows a "key not set" chip and a working fallback. It must never crash.
3. Write our own code. No template with small edits. Target 1,500+ lines of real code (the contest minimum is about 300).
4. Prefer free services that need no key. Keep dependencies few. Never commit secrets.
5. When something is ambiguous, pick the simplest option that keeps the demo reliable and log it in `docs/DECISIONS.md`.
6. The README must claim only what is actually implemented.

## 1. Contest constraints (from the Build Requirements screen)

- Public GitHub repo with `docker-compose.yml` at the root. `docker compose up --build` must start everything.
- The app starts and shows its main screen without secret keys. A feature that needs a key shows "key not set".
- About 300+ lines of our own code. A starter template with small changes fails.
- Demo video on YouTube. A live link is optional. **A third deliverable is not visible in the screenshot. Ask the team for it.**
- Single submission by 30 Nov, 11:59 pm.

## 2. Round 2 problem statement

> Round 2 problem statement: **build our Round 1 project.** The prototype must match the Round 1 submission (Activity 1 idea, Activity 2 prompt, Activity 3 impact), so keep to the flow in this spec: voice to pin to DIGIPIN to driver guidance.

## 3. Product

**Problem:** An Indian address is something you explain, not write ("Hari Sweets ke saamne, neele mandir ke peeche"). Delivery riders, cab drivers and ambulances lose time on repeated "kahan ho?" calls, often in a language they don't share. Many people (unmapped lanes, new colonies, villages, informal settlements) have no usable address.

**Users:** (a) Customer or patient speaking Hindi/Hinglish/English/Marathi/Tamil, often in noise or whispering. (b) Driver or rider with busy hands and possibly a different language. (c) Emergency caller.

**Differentiators (build all):**
1. **Spoken landmarks become a pin.** The geometry understands saamne, peeche and paas relative to the nearest road (section 6).
2. **App-free driver link** with voice guidance by landmark in the driver's own language ("Neele mandir ke baad left lo"). No telephony and no app install.
3. **Living landmark memory.** Confirmed arrivals teach it how people really name places, and it exports GeoJSON.
4. **Whisper mode** for crowded homes, trains and discreet help.
5. **Works with no keys.** DIGIPIN is computed offline. Parsing is rule-based. An LLM is optional.
6. **Emergency screen** with DIGIPIN, coordinates, a call-112 link and a WhatsApp/SMS share.
7. **Teach mode** for places with no map data. GPS gives the pin and the user names it, so an addressless place gets an address.

## 4. Architecture

Single container. FastAPI serves the API and the built React app.

```
Browser (React+Vite+TS, Leaflet)
  ├─ Web Speech API: SpeechRecognition (STT) + speechSynthesis (TTS)  [no key]
  ├─ Geolocation, getUserMedia (level meter, whisper mode)
  └─ calls /api/*
FastAPI (Python 3.12)
  ├─ parser (rule-based lexicon; optional LLM adapter)
  ├─ resolver (Overpass candidates, fuzzy match, road-relative geometry, DIGIPIN)
  ├─ guidance (OSRM route + landmark phrases)
  └─ SQLite (landmark memory)
External, all free/no key: OpenStreetMap tiles, Overpass API (with mirrors), Nominatim, OSRM demo server
```

**Stack:** Python: `fastapi uvicorn httpx rapidfuzz indic-transliteration digipinpy pydantic pytest`. Frontend: React 18, Vite, TypeScript, `leaflet`, plain CSS (no UI kit).

**Repo tree:**
```
/docker-compose.yml  /Dockerfile  /.env.example  /README.md  /AGENTS.md  /LICENSE(MIT)
/backend/app/{main,config,parser,lexicon.json,resolver,geo,digipin_util,guidance,memory,llm,overpass}.py
/backend/tests/{test_parser,test_resolver,test_digipin}.py
/backend/fixtures/{demo_overpass.json,golden_phrases.json}
/frontend/src/{App.tsx,pages/{Customer,Driver,Memory,Emergency}.tsx,voice/{stt,tts,intents,whisper}.ts,i18n/{hi,en,mr,ta}.json,api.ts,map.tsx}
/scripts/fetch_fixture.py
/docs/DECISIONS.md
```

## 5. Voice layer (the core, so build it first and best)

**STT:** Web Speech API with `lang` in `hi-IN, en-IN, mr-IN, ta-IN`. Hinglish uses `hi-IN`. Never force a pure language. Primary targets are Android Chrome and desktop Chrome/Edge. Handle the `no-speech`, `audio-capture`, `not-allowed` and `network` errors with a friendly message. **A typed input box is always available** as a fallback. The transcript is editable by tap.

**TTS:** `speechSynthesis`. Pick a voice matching the language. If the voice is missing, show the text large and say so. For `hi-IN`, speak **Devanagari** templates, because Roman Hindi is mispronounced. Display Roman and Devanagari both.

**Hands-free state machine:**
`IDLE → LISTENING → PARSING → RESOLVING → READBACK → (CONFIRMED | CORRECTING | DISAMBIGUATING) → SHARE_OFFER → DONE`
After the first mic tap, the whole customer flow works by voice. The app auto-listens after each prompt. After confirmation it speaks the DIGIPIN slowly in groups (3-3-4) and asks "WhatsApp par bhejun?".

**Voice intents** (short token lists in `voice/intents.ts`; extend them):
- yes: haan, ha, ji, sahi, theek, yes, ok, हाँ, सही, ஆமா, होय
- no: nahi, nahin, galat, no, नहीं, இல்லை, नको
- pick: ek/do/teen, one/two/three, एक/दो/तीन, एक/दोन/तीन, ஒன்று/இரண்டு/மூன்று
- app commands: madad/help/emergency/bachao → emergency screen; "driver ko bhejo" → share; "phir se" → repeat
- driver: "phir se bolo" (rephrase with another landmark), "kitna door" (distance), "ruko" (pause)

**Whisper mode** (toggle, also auto-suggested when the input level is very low):
- Open a separate `getUserMedia` stream with `echoCancellation`, `noiseSuppression` and `autoGainControl` on, and show a live level meter ("phone ko munh ke paas rakhein").
- Lower the accept threshold to 0.4 but **always require read-back**.
- Answer back with vibration (`navigator.vibrate`) and large text, with the voice optional.
- Be honest in the UI: browser STT is weaker on whispers. Stretch goal (section 11): server-side STT with gain normalisation.

**Read-back templates** (i18n files). Example for `hi`: `{lm1} के सामने, {lm2} के पीछे, सही है?` Keep every spoken line under 12 words. Have Tamil and Marathi strings checked by a native speaker.

## 6. Resolver algorithm (`parser.py`, `resolver.py`)

**6.1 Parse (rule-based first, LLM optional).**
1. Normalise: lowercase, NFKC, strip fillers ("main", "hoon", "yahan", "I'm at", "मी ... आहे", "naan ... irukken").
2. Find relation markers from `lexicon.json`. In Hindi, Marathi and Tamil the marker follows the noun ("X ke saamne"). In English it precedes ("in front of X"). Each entry has `position: pre|post`.
3. The landmark text is the span next to the marker. Pull colour/size words ("neela", "blue", "bada", "purana") out into `hints.color`.
4. Infer category by keyword: mandir/temple/kovil → `place_of_worship`; masjid; church; gurudwara; school/vidyalaya/शाळा; hospital/dawakhana; petrol pump; bank/ATM; chowk/circle/naka; bus stand/station; sweets/bakery/medical/kirana/chai/paan.
5. Extras: `gate` (doosra gate, second gate), `floor` (teesri manzil, 3rd floor), `wing`. An area like "Andheri mein" becomes `area_hint`.
6. Output: `[{text, relation, category, hints, extras}]`. Relations: `front_or_opposite` (Hindi "saamne" is ambiguous), `opposite` (explicit), `behind`, `near`, `above`, `below`, `inside`, `after`.
7. If `GEMINI_API_KEY` or `OPENROUTER_API_KEY` is set, an LLM may re-parse into the same pydantic schema and its output is validated. On any error fall back to rules. **Rules alone must pass the golden tests.**

**Lexicon seed** (agent extends; native speaker verifies Marathi and Tamil):
```
hi: front_or_opposite ["ke saamne","ke samne","के सामने","सामने"]; behind ["ke peeche","ke pichhe","के पीछे"];
    near ["ke paas","ke bagal mein","ke nazdeek","के पास","बगल"]; above ["ke upar","ऊपर"]; after ["ke baad"]
en: opposite ["opposite","across from"]; front_or_opposite ["in front of"]; behind ["behind"]; near ["near","next to","beside"]
mr: front_or_opposite ["समोर"]; behind ["मागे"]; near ["जवळ","शेजारी"]
ta: front_or_opposite ["எதிரில்","edhirila"]; behind ["பின்னால்","pinnaadi"]; near ["பக்கத்தில்","pakkathula","அருகில்"]
```

**6.2 Candidates.** One Overpass call around the GPS fix. Radius is 1500 m, or 3000 m if GPS accuracy is above 100 m. Query `nwr["name"](around:R,lat,lng); out center tags 400;` plus nearby `way["highway"]` with `out geom` for roads. Try mirrors in order (overpass-api.de, overpass.kumi.systems, overpass.private.coffee), 10 s timeout each. Cache by geohash7 + radius for 24 h. If all fail or `DEMO_FIXTURE=1`, use `fixtures/demo_overpass.json` and show an "offline demo data" chip. Without GPS, use `area_hint` through Nominatim (send a User-Agent, 1 request per second), else ask the user to tap the map.

**6.3 Match.** For each parsed landmark, score every candidate name: `rapidfuzz` `token_set_ratio` and `partial_ratio` on a normalised string. Normalisation means transliterating Devanagari/Tamil to Latin with `indic-transliteration`, collapsing vowel variants (Hari, Hary, हरि), and dropping words like "the", "shop" and "store". Also check `name:en`, `name:hi` and `alt_name`. Add a category-match boost, a nearness-to-GPS prior (exponential decay), and **memory aliases** (section 8). Colour-only descriptors such as "neela mandir" are matched by category (nearest `place_of_worship`), never by name.

**6.4 Geometry (the clever part).** For a matched landmark L, find the closest road point and let `v` be the unit vector from L to it.
- front → L + 15 m·v. opposite (across the road) → L + 35 m·v. behind → L − 20 m·v. near → L (sigma 40 m).
- `front_or_opposite` creates **two hypotheses**. Each ambiguous landmark gives at most 2 hypotheses, so a 3-landmark phrase has at most 8 combinations.
- For each combination, take the weighted mean of the constraint points plus the **GPS prior**, with weight 1/accuracy². Keep the combination with the smallest weighted residual.
- `pin` = the winning mean. `radius_m = clamp(sqrt(residual), 10, 60)`.
- `confidence = 0.5*mean(match_score) + 0.25*(1 - clamp(residual/100)) + 0.15*min(1, n_landmarks/2) + 0.10*gps_agreement`. Chip: green ≥ 0.8, amber 0.6 to 0.8, red below 0.6.
- Return the constraint points so the UI can draw a **"Why this pin"** explainer on the map.

**6.5 Disambiguation.** If the top 2 candidates for a landmark are within 0.08 score and more than 100 m apart, ask by voice: "Do Hari Sweets mile. Station wale ya main road wale?" Label each option by nearest named road, `addr:street` or area. The user answers "ek/do" or by naming it.

**6.6 Teach mode.** If there is no landmark match but GPS accuracy is 30 m or better, accept the GPS pin, show its DIGIPIN, and ask "Yahan ko aap kya kehte hain?" Save the answer to memory.

**6.7 DIGIPIN.** Use `digipinpy` (official spec). Do not reimplement it. Test that encode then decode round-trips within 5 m and compare with the examples in India Post's official repo README. Display grouped 3-3-4 with a copy button.

## 7. Driver guidance (`guidance.py`, `Driver.tsx`)

- The share link is `/d/{digipin}?l=<lang>&t=<url-encoded final landmark phrase>`. It is stateless, needs no app and no login, and opens on any phone. Decode the DIGIPIN to the pin on the client or via `/api/decode`.
- The driver picks a language (hi/en/mr/ta) and taps "Kahan hain?". Their GPS (`watchPosition`) is the start point.
- Route from the OSRM demo server: `https://router.project-osrm.org/route/v1/driving/{lng},{lat};{lng},{lat}?steps=true&geometries=geojson&overview=full`. On failure, fall back to a straight-line bearing and distance cue.
- For each turn, pick the best landmark within 35 m of the maneuver point. Rank by temple, mosque, school, hospital, petrol pump, bank, named shop, chowk. Don't reuse a landmark. Phrase: `"{landmark} ke baad {left/right} lo"` in the driver's language. If there is no landmark, use "200 meter sidhe".
- Advance the step when the driver is within 25 m of the maneuver. The last step is: "Pahunch gaye. {customer phrase}, {gate/floor}."
- Driver voice intents: "phir se bolo" (rephrase with another landmark), "kitna door", "ruko".
- "Arrived" button posts `/api/arrived` and feeds memory (section 8).
- To demo without a real driver, add a **"Simulate driver"** button with a draggable marker. It is needed for the video.

## 8. Memory, emergency, share

**Memory (SQLite):** `aliases(id, alias_norm, alias_raw, lang, digipin, lat, lng, confirmations, first_seen, last_seen)`. Upsert on confirm or Arrived and increment `confirmations`. The resolver adds alias candidates within the search radius with score `min(1, 0.6 + 0.1*confirmations)`. Store no audio and no user ID, and snap coordinates to the DIGIPIN cell. A visible toggle "Help improve the map" defaults ON for the hackathon build and is documented in the README. `/memory` shows a list, a map, and a **GeoJSON export** (the "give back to OpenStreetMap" story).

**Emergency:** a big red button, and the transcript triggers (madad/help/bachao) jump to it. The screen shows a huge DIGIPIN, coordinates, the landmark phrase, `tel:112`, and a share via `navigator.share`, WhatsApp (`https://wa.me/?text=`) and SMS. State plainly in the UI and README that this is **not integrated** with any official emergency system.

**Share link text:** DIGIPIN + `https://maps.google.com/?q=lat,lng` (a plain link, no key) + the driver link.

## 9. API

```
GET  /api/health                      → {ok:true}
GET  /api/config                      → {stt:"browser", llm:false, overpass:"live|cached|fixture", demo:false}
POST /api/resolve  {transcript, lang, gps:{lat,lng,acc}|null, whisper, area_hint?}
   → {status:"ok|ambiguous|no_match|low_confidence|teach", pin:{lat,lng,radius_m}, digipin, confidence,
      parsed:[...], candidates:[{name,lat,lng,score,source}], constraints:[{lat,lng,kind}],
      readback:{text,lang}, question?:{text,options:[{label,lat,lng}]}}
POST /api/confirm  {pin, digipin, aliases:[{text,lang}]}
GET  /api/decode?digipin=...          → {lat,lng}
GET  /api/guide?from=lat,lng&to=lat,lng&lang=hi → {steps:[{text,lat,lng,landmark}], distance_m}
POST /api/arrived  {digipin, lat, lng, aliases?}
GET  /api/memory | /api/memory.geojson
```
The main screen shows status chips: `Speech: browser ✓`, `AI parser: offline (add GEMINI_API_KEY to enhance)`, `Map data: live/cached/demo`.

## 10. Failure handling (judges will test these)

| Situation | Behaviour |
|---|---|
| Empty or low-confidence transcript | "Thoda paas se bolo." Retry twice, then typed input or tap-on-map |
| Whisper mode | Lower threshold 0.4, always read back |
| User says "nahi" | "Kaunsa landmark galat hai?" Show top 3 candidates, pick by "ek/do/teen" |
| Two matches | Disambiguation question (6.5) |
| No match | Ask for another landmark. If GPS is good, use teach mode (6.6) |
| No GPS | Use `area_hint`, else tap-on-map |
| Overpass down | Mirrors, then cache, then fixture, with a visible chip |
| No TTS voice | Large text and a note |
| Browser lacks STT | Typed input plus the "Try a sample phrase" chips |
| Driver unclear | Rephrase with another landmark, speak slower, then show the DIGIPIN as text |
| No internet | DIGIPIN encode/decode still works; show cached results |

## 11. Phases (acceptance checks are mandatory)

**Phase 0: skeleton (target day 1, morning).** Dockerfile (multi-stage: node build, then python runtime serving `/app/static` with SPA fallback). `docker-compose.yml` with one service on port 8000, a healthcheck, and env passthrough using `${VAR:-}` defaults. `.env.example`. Home screen with status chips and a language switcher.
*Accept:* a fresh clone runs `docker compose up --build` with no `.env`; `localhost:8000` shows Home; `/api/health` returns 200.

**Phase 1: voice and parser (day 1).** STT, TTS, typed fallback, editable transcript, level meter, the intents module, the rule-based parser, and 10+ golden tests.
*Accept:* all golden tests pass with the LLM off; Chrome `hi-IN` fills the transcript from speech.

**Phase 2: resolver and DIGIPIN (day 1 to 2).** Overpass client with mirrors, cache and fixture; fuzzy match; geometry; confidence; read-back; the voice yes/no loop; map with "Why this pin"; DIGIPIN card.
*Accept:* 5 fixture cases resolve within 40 m of the expected point; read-back is spoken; "haan" confirms; DIGIPIN round-trips within 5 m.

**Phase 3: driver link (day 2).** `/d/...` page, OSRM route, landmark phrases in hi/en/mr/ta, TTS, intents, simulate-driver button.
*Accept:* opens on a phone; speaks 3+ landmark steps in Hindi and one other language; "phir se bolo" gives a different landmark.

**Phase 4: memory, emergency, share, whisper (day 2 to 3).** All of section 8 and the whisper mode.
*Accept:* confirm increments the alias count and changes a later resolve; GeoJSON export works; the emergency screen shows `tel:112` and a working share link.

**Phase 5: polish and ship (day 3 to 4).** Onboarding in 3 sentences, big-button accessibility, empty/error states, demo fixture mode, README, screenshots/GIF, deploy for a live link (optional), record the video.
*Accept:* the section 15 checklist is fully ticked.

**Stretch (only if time remains):** optional server-side STT (`faster-whisper` behind a compose profile, or the Sarvam API if a key is set); WebSocket live driver position; PWA offline cache.

**Timeline:** 27 Nov Phases 0 to 2. 28 Nov Phases 3 to 4. 29 Nov Phase 5, video, deploy. 30 Nov final clean-clone test and **submit by early evening, not at 11:59 pm.**

## 12. Tests

- `golden_phrases.json` seeds (expand to 20):
  1. "Main Hari Sweets ke saamne hoon, neele mandir ke peeche" → Hari Sweets `front_or_opposite`; mandir `behind` (colour hint blue)
  2. "I'm near Axis Bank ATM, opposite the petrol pump" → ATM `near`; petrol pump `opposite`
  3. "Sai Hospital ke bagal wali gali mein, doosra gate" → hospital `near`; gate 2
  4. "Station ke paas, Domino's ke upar, teesri manzil" → station `near`; Domino's `above`; floor 3
  5. "मी शाळेच्या समोर आहे, मंदिराजवळ" → school `front_or_opposite`; temple `near`
  6. "நான் பஸ் ஸ்டாண்ட் எதிரில் இருக்கேன்" → bus stand `front_or_opposite`
- Resolver tests run on the fixture (deterministic, no network). DIGIPIN round-trip test. An API smoke test of `/api/health` and `/api/config` with no env.

## 13. Docker and deploy notes

- No keys are required at runtime. `.env.example` lists optional `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `NOMINATIM_EMAIL`, `DEMO_FIXTURE`.
- The mic and geolocation need **HTTPS or localhost**. To test on a phone during development, use `cloudflared tunnel --url http://localhost:8000` (free). A live link needs a free HTTPS host that runs Docker (for example Hugging Face Spaces, Docker SDK, or Render).
- At dev time run `scripts/fetch_fixture.py` for the demo neighbourhood and **commit the fixture** so the video never depends on Overpass.
- Attribution in the UI footer: © OpenStreetMap contributors; DIGIPIN by India Post.

## 14. README and demo video

**README:** the problem in 3 lines, a GIF, the 3-command run, "no keys needed", an optional keys table, the architecture, the data sources and licences, honest limits, and the team.

**Video (about 2 min):**
0:00 Hook: someone on a "kahan ho?" call, lost. 0:15 Customer whispers in Hinglish, the transcript appears, then the pin, DIGIPIN and "Why this pin". 0:50 Read-back and "haan", then share to the driver on WhatsApp. 1:05 Driver link in Tamil or Hindi: "Neele mandir ke baad left lo"; "phir se bolo". 1:30 Arrived, and the memory count goes up. 1:40 Emergency screen. 1:50 Close: free, no keys, one command, built for India.

## 15. Pre-submit checklist

- [ ] Public repo; `docker-compose.yml` at the root; no `.env` committed; `git log -p | grep -i "key\|secret"` is clean.
- [ ] A fresh clone in a new folder runs `docker compose up --build` with no env, and the main screen loads.
- [ ] The mic works on localhost in Chrome; the typed fallback works in Firefox.
- [ ] Network off or Overpass blocked: the fixture fallback shows a chip and the demo still works.
- [ ] More than 300 lines of own code; commit history spans the hackathon.
- [ ] The video is public or unlisted and the link opens. The third deliverable is done.
- [ ] Submit once.

## 16. Honest limits (state them in the README)

Browser STT works best on Chrome/Android and is weaker on whispers and some dialects. Tamil and Marathi TTS voices vary by device. OSM coverage is thin in some neighbourhoods, so the app shows confidence and always reads back. The OSRM demo server and Overpass are best-effort public services. The emergency screen is not connected to any official service. Voice plus a 4 m location code is sensitive, so nothing is stored by default except the opt-in alias memory.