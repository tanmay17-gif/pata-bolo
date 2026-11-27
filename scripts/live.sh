#!/usr/bin/env bash
# Pata Bolo – quick live link via Cloudflare Tunnel (no account needed)
# Usage: bash scripts/live.sh

set -e
COMPOSE="docker compose"

echo "Building and starting Pata Bolo..."
$COMPOSE --profile live up -d --build

echo "Waiting for app to be healthy..."
for i in $(seq 1 30); do
  if $COMPOSE exec app python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" 2>/dev/null; then
    echo "App is healthy!"
    break
  fi
  sleep 2
done

echo ""
echo "Looking for Cloudflare Tunnel URL..."
sleep 5
URL=$($COMPOSE logs cloudflared-quick 2>&1 | grep -oE 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' | tail -1)

if [ -n "$URL" ]; then
  echo ""
  echo "========================================"
  echo "   Live URL: $URL"
  echo "========================================"
  echo ""
  echo "Share this URL with evaluators. The link works for the duration of this session."
else
  echo "Tunnel URL not found yet. Check: docker compose --profile live logs cloudflared-quick"
fi
