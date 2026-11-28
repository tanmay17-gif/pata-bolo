# Plan: Live call location assistant (accuracy, speed, interface)

## Evidence (baseline: scripts/bench_call.py, 20 live-OSM cases x 5 scenarios via POST /api/call/{id}/utterance)
- 0/100 turns produced a pin. Every turn returned `low_confidence`, and the call layer withholds the pin.
- Root cause 1: score = name x category x brand x proximity, so a perfect name match 150 m from GPS scores 0.65 and
  confidence 0.56 < the 0.8 gate. Distance is treated as doubt about identity.
- Root cause 2: GPS prior weight 1/acc^2 outweighs a "near" landmark (score/40^2); the pin is dragged 110 m toward GPS.
- Cold turns spend 1-2.6 s in upstream fan-out per landmark, sequential across landmarks; geocoders throttled 1 req/s.
- The /call page never uses the on-device IndicConformer STT (Call.tsx creates STTSession without preferServer).

## Decisions (alternatives compared; chosen option first)
1. Retrieval: warm per-area gazetteer (one names query 1200 m + one roads-with-geometry query 600 m at call start,
   indexed in memory with phonetic keys and token IDF) > hedged live queries > current fan-out-all.
   Network is a staged fallback only when the local result is weak: Overpass landmark query + Photon in parallel,
   Nominatim only if both return nothing.
2. Ranking: IDF-weighted, phonetic, coverage-aware token matching (rare tokens like "hari" outweigh generic
   "sweets"/"bank"); category factor; brand penalty only when a spoken brand mismatches; distance prior
   sigma = clamp(1.5*acc, 150, 1500) used for ranking only.
3. Joint solve: top-5 candidates per landmark, all combinations (<=125), pairwise compactness term (landmarks in one
   phrase should be within ~150 m), relation geometry per candidate. GPS ranks candidates but never moves the pin.
4. Confidence measures identity (name quality, category, margin over runner-up solution, landmark agreement,
   plausibility vs GPS radius), not raw distance. ok when high with margin; else alternatives (disambiguate) or ask.
5. Speed: pooled HTTP client; per-call warm-up awaited <=1.5 s; landmarks resolved concurrently; grid-quantised cache
   keys; OSRM guidance moved off the critical path and pushed via SSE.
6. Context: CallState keeps customer GPS (acc <= 1000 m) and the spoken area hint across turns.
7. Speech: /call uses the server IndicConformer when ready (browser fallback), silence endpoint 1200 -> 700 ms,
   recognizer warm-up at startup, numpy WAV decode. No hotwords: the model is CTC (sherpa-onnx has no biasing for it);
   STT name errors are absorbed by phonetic gazetteer matching instead.
8. Interface: replace the flip card with a split view (desktop: customer call panel | live driver map | driver card +
   trace; phone: map hero + tabs). One Leaflet instance with ResizeObserver. Provisional pin -> confirmed pin popup
   (name, relation, DIGIPIN, confidence, alternatives). Real stage timings. Draggable correction.

## API contract (backend <-> frontend)
- POST /api/call {customer_lang, driver_lang, gps?} -> adds `warming: bool`.
- POST /api/call/{id}/utterance request adds optional `area_hint` (<=80 chars).
  Response keeps every existing field and adds `alternatives: [{name, lat, lng, distance_m, score}]`,
  `guide_pending: bool`, `timings_ms: {intent, resolve, total}`.
- GET /api/call/{id}/events (text/event-stream): `event: state`, data `{kind, state}`; kind in
  `pin | guide | utterance | heartbeat`; state = GET /api/call/{id} body. Clients fall back to the POST response.

## Validation
- scripts/bench_call.py before/after. Targets: clean+noisy >= 90% within 40 m, decoy/coarse >= 80%,
  warm turn p50 < 150 ms, cold turn p95 < 2.5 s at default simulated latency.
- scripts/eval_resolver.py stays >= 90% within 30 m. Existing pytest + vitest stay green; new tests for gazetteer,
  joint solve, confidence, call-state context, SSE and UI components.
