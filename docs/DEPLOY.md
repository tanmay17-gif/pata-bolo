# Pata Bolo – Deploy Runbook

> [!IMPORTANT] Evaluators: just run `docker compose up --build` from a fresh clone. No `.env` needed.

## Quick start (evaluator)

```bash
git clone https://github.com/tanmay17-gif/pata-bolo.git
cd pata-bolo
docker compose up --build
# → http://localhost:8000
```

The first build downloads STT/TTS models (~500 MB) into the image. Subsequent rebuilds use Docker's layer cache — models are not re-downloaded unless `Dockerfile` changes.

## Get a live public link

```bash
bash scripts/live.sh
# Prints: https://xxxx.trycloudflare.com
```

This uses Cloudflare's free Quick Tunnel — no account required. The URL is temporary (session-based).

## Stable public link (Cloudflare named tunnel)

1. Create a free Cloudflare account at [dash.cloudflare.com](https://dash.cloudflare.com)
2. Add a domain or use Cloudflare's free `*.pages.dev`
3. Create a tunnel in Zero Trust → Networks → Tunnels
4. Copy the tunnel token
5. Set `TUNNEL_TOKEN` in your `.env.prod` file
6. Start: `docker compose --profile prod up -d`

Enable "Always use HTTPS" in Cloudflare SSL/TLS settings.

## Environment variables

See [`.env.example`](.env.example) for all variables and their defaults.
See [`.env.prod.example`](.env.prod.example) for a production template.

## Lite mode (no models, low memory)

```bash
PRELOAD_MODELS=0 STT_PROVIDER=browser TTS_PROVIDER=browser docker compose up --build
```

App starts with ~100 MB RAM. Uses browser's built-in speech APIs.

## Measured performance (fill in from your run)

| Metric | Value |
|--------|-------|
| Docker image size (full) | — |
| Docker image size (lite, PRELOAD_MODELS=0) | — |
| Build time (first, with model download) | — |
| Build time (cached, code change only) | — |
| RSS memory, 1 STT recognizer loaded | — |
| RSS memory, 2 STT recognizers loaded | — |
| p50 TTS latency (12 words) | — |
| p50 STT latency (5 s clip) | — |

> [!NOTE] Measure with `docker stats` and `time docker compose build`. Never guess these numbers.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| Build fails on model download | Models use a fallback chain. Set `PRELOAD_MODELS=0` for a lite build. |
| `sherpa-onnx` not found | Only available for linux/amd64 and linux/arm64. Dev Mac uses browser fallback. |
| App crashes on start | Check `docker compose logs app`. Missing writeable `/app/data`? |
| STT returns 503 | Model still downloading. Status at `GET /api/models`. Browser STT is used as fallback. |
| Map shows no results | Overpass API may be slow. Enable demo mode in Settings. |
| Port 8000 in use | `docker compose down` or change `ports:` in `docker-compose.yml`. |

## Privacy

- Audio is processed in memory and never written to disk or sent to third-party services.
- Transcripts are never logged.
- Coordinates are never logged.
- Confirmed pins are stored in SQLite in `/app/data/patabolo.db` (the named volume).
- The GeoJSON export endpoint requires `ADMIN_TOKEN` if set.

## Backup

SQLite DB is backed up daily to `/app/data/backups/` (kept 7 days) if `ADMIN_TOKEN` is set.
The `pata_data` Docker volume persists across restarts.

## Uptime monitoring

Use UptimeRobot (free) pointing to `https://your-domain/api/health`. Set interval to 5 min.

## Mobile test checklist

- [ ] Allow microphone permission when prompted
- [ ] Allow location permission when prompted
- [ ] Speak a Hindi landmark phrase
- [ ] Confirm the DIGIPIN read back
- [ ] Tap "Share with driver"
- [ ] Open the driver link on another device

## Notes

- **Marathi and Tamil strings**: recommend native-speaker review before final submission.
- **MMS Indic TTS**: CC-BY-NC licence — non-commercial use only. See `THIRD_PARTY.md`.
- **IndicConformer STT**: MIT licence. See `THIRD_PARTY.md`.
- **Host uptime**: trycloudflare.com tunnels are session-based. For 24/7 availability, use a named tunnel or VPS.
